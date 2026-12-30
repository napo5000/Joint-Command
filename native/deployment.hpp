#pragma once
#include "goh.hpp"
#include "assignments.hpp"

// One pinned GOH build, the game's own campaign transfer filter and action.
// Never resolve ownership from the position in a roster or a screen region.
namespace goh {
using namespace assignments;

inline Ptr battle() {
    auto game=method<Ptr(*)()>(0xd2bcc0)();
    return (is(game,0x10925b8) || is(game,0x10922b8)) ? game : nullptr;
}

inline Player localPlayer() {
    Player p=255;
    method<Player*(*)(Player*)>(0xa65060)(&p);
    return p;
}
struct Seat {
    Round round;
    std::string expected;
    uint64_t invitee=0;
    Player recipient=255;
};
using Team=std::vector<Seat>;
using Candidates=std::vector<std::pair<Player,std::string>>;

// A partial party is never enough evidence to start a handoff. Match each
// unique expected name to one eligible teammate, then pin the game IDs.
inline Result match(Team &team,Player host,const Candidates &peers) {
    if(team.empty() || host>=18 || peers.size()>team.size()) return Ambiguous;
    std::set<Player> ids{host};
    std::set<std::string> names;
    for(auto &[id,name]:peers) {
        if(id>=18 || !ids.insert(id).second || name.empty() || !names.insert(name).second)
            return Ambiguous;
    }
    if(peers.size()<team.size())
        return team.front().recipient==255 ? Idle : Ambiguous;
    std::vector<Player> matches;
    for(auto &seat:team) {
        auto it=std::find_if(peers.begin(),peers.end(),[&](const auto &peer){
            return peer.second==seat.expected;
        });
        if(it==peers.end() || !names.erase(seat.expected) ||
           (seat.recipient!=255 && seat.recipient!=it->first)) return Ambiguous;
        matches.push_back(it->first);
    }
    for(size_t i=0;i<team.size();++i) team[i].recipient=matches[i];
    return Live;
}

inline Result teammates(Ptr game,Player local,Team &team) {
    auto first=field<Ptr*>(game,0x160),last=field<Ptr*>(game,0x168);
    if(!first || last<=first || last-first>18 || local>=18) return Idle;
    bool foundHost=false;
    Candidates peers;
    for(;first!=last;++first){
        auto player=*first;
        if(!player) continue;
        auto id=field<Player>(player,4);
        if(id==local){foundHost=true;continue;}
        // Only include players shown in GOH's campaign transfer list.
        if(id<18 && method<bool(*)(Ptr,Ptr)>(0x2442f0)(nullptr,player)){
            const auto &name=*reinterpret_cast<const std::string*>(static_cast<const char*>(player)+8);
            peers.emplace_back(id,name);
        }
    }
    return foundHost ? match(team,local,peers) : Idle;
}

inline Member registration(Ptr actor,const Registration &registry) {
    auto first=field<char*>(actor,0x4e8),last=field<char*>(actor,0x4f0);
    if(!first || last<=first || last-first>0x60*1024 || (last-first)%0x60) return {};
    Member member{};
    for(;first!=last;first+=0x60){
        // GEM tag names are UTF-8 strings. Reading the spelling avoids
        // interning new tags while the multiplayer simulation is running.
        auto length=field<size_t>(first,0x50);
        if(length<20 || length>24 || length>field<size_t>(first,0x58)) continue;
        auto name=field<const char*>(first,0x40);
        if(!name) continue;
        auto match=registry.identify(std::string_view(name,length));
        if(!match) continue;
        if(member) return {};
        member=match;
    }
    return member;
}

// Track registered soldiers and the most recently observed controller.
// Save entity indices can change. MID is the logical ID for this mission.
using Ledger=std::array<unsigned char,65536>;
using Groups=std::array<std::vector<Actor>,3>;
struct DeploymentSample {
    Groups groups;
    std::set<Id> mounted;
    void add(size_t seat,Actor actor) {
        // Host vehicles and captures can carry guest passengers too. Keep
        // their crew out of loose infantry transfers without registering
        // the vehicle for a guest handoff.
        mounted.insert(actor.crew.begin(),actor.crew.end());
        if(actor.member) groups[seat].push_back(std::move(actor));
    }
    Groups finish() {
        for(auto &actors:groups)
            for(auto &actor:actors) if(mounted.count(actor.id)) actor.available=false;
        return std::move(groups);
    }
};
inline Groups deployed(const Team &team,Player host,Ledger *owners) {
    DeploymentSample sample;
    auto world=*reinterpret_cast<Ptr const*>(image+0x15c7d58);
    if(!world || !field<Ptr>(world,0x60)) return {};
    // The ID map uses 16-bit logical actor IDs. Resolve each through the
    // same lookup used by GOH's transfer handler. Keep no actor pointers.
    auto remaining=field<size_t>(world,0x68);
    if(!remaining || remaining>65535) return {};
    auto lookup=method<Ptr(*)(const Id&)>(0xa7c990);
    for(unsigned n=1;n<=65535 && remaining;++n) {
        const Id id=static_cast<Id>(n);
        auto p=lookup(id);
        if(!p) continue;
        --remaining;
        if(!(field<unsigned char>(p,0x30)&2) || field<Id>(p,0xdaa)!=id) continue;
        Member member{};
        size_t seat=0;
        for(size_t i=0;i<team.size();++i) {
            auto found=registration(p,team[i].round.registry);
            if(!found) continue;
            // A single unit cannot be assigned to more than one player.
            if(member) return {};
            member=found;
            seat=i;
        }
        auto owner=field<Player>(p,0xda8);
        if(owners) {
            auto &controlled=(*owners)[id];
            controlled=owner==host ? 1 : 0;
            for(size_t i=0;i<team.size();++i)
                if(owner==team[i].recipient) controlled=static_cast<unsigned char>(2+i);
            if(member) controlled=static_cast<unsigned char>(6+seat);
        }
        auto seating=field<Ptr>(p,0xdc8);
        bool vehicle=seating && method<bool(*)(Ptr)>(0x91b2e0)(seating);
        if(!member && !vehicle) continue;
        auto restriction=member ? field<Ptr>(p,0xde0) : nullptr;
        bool available=restriction && !method<bool(*)(Ptr)>(0x8548e0)(restriction);
        Actor actor{member,id,owner,available,vehicle,{}};
        if(vehicle) {
            auto group=field<Ptr>(seating,0x100);
            if(!group) {
                actor.available=false;
                sample.add(seat,std::move(actor));
                continue;
            }
            auto a=field<Ptr*>(group,0x80),b=field<Ptr*>(group,0x88);
            if(!a || b<=a || b-a>64) actor.available=false;
            else for(;a!=b;++a){
                auto occupant=*a;
                actor.crew.push_back(occupant ? field<Id>(occupant,0xdaa) : 0);
            }
        }
        sample.add(seat,std::move(actor));
    }
    return sample.finish();
}

struct Deployment {
    Team team;
    Ptr instance=nullptr;
    uint64_t next=0;
    bool observeOnly=false;
    Player local=255;
    size_t turn=0;

    Result poll(uint64_t now,std::string &message,Ledger *owners){
        if(now<next) return Idle;
        next=now+500;
        auto game=battle();
        if(!game){
            if(instance || is(currentPage(),0x107b420)) return Stopped;
            return Idle;
        }
        if(instance && instance!=game) return Stopped;
        Player host=localPlayer();
        if(host>=18) return Idle;
        if(local!=255 && host!=local) return Ambiguous;
        if(!observeOnly) {
            auto status=teammates(game,host,team);
            if(status==Ambiguous) return status;
            if(status!=Live) {
                message="Waiting for all eligible allies";
                return Live;
            }
            local=host;
        }
        instance=game;
        auto groups=deployed(team,host,observeOnly ? nullptr : owners);
        size_t visible=0;
        for(auto &actors:groups) visible+=actors.size();
        if(observeOnly) {
            message="Sandbox - "+std::to_string(visible)+" registered ally units visible";
            return Live;
        }
        auto service=method<Ptr(*)()>(0xc85f40)();
        if(!service || team.empty()) return Idle;
        // Submit at most one action per poll. Never mix crew across seats.
        for(size_t offset=0;offset<team.size();++offset) {
            auto i=(turn+offset)%team.size();
            auto &seat=team[i];
            auto request=seat.round.plan(groups[i],host,seat.recipient,now);
            if(request.units.empty()) continue;
            static_assert(sizeof(std::vector<Id>)==24);
            method<void(*)(Ptr,const std::vector<Id>&,const Id&,const Player&)>(0xc8fb00)
                (service,request.units,request.vehicle,seat.recipient);
            turn=(i+1)%team.size();
            break;
        }
        unsigned acknowledged=0,total=0,stalled=0;
        for(auto &seat:team) {
            acknowledged+=seat.round.acknowledged;
            total+=seat.round.registry.total;
            stalled+=seat.round.stalled;
        }
        message=std::to_string(acknowledged)+" / "+std::to_string(total)+" ally units confirmed";
        if(stalled) message+=" - check remaining units in GOH";
        return Live;
    }
};
}
