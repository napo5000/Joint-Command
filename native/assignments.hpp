#pragma once
#include <array>
#include <algorithm>
#include <charconv>
#include <cstdint>
#include <map>
#include <set>
#include <string>
#include <string_view>
#include <vector>

// Independent of GOH's UI, entity addresses and the player slot numbers.
namespace assignments {
using Id=uint16_t;
using Player=uint8_t;
using Counts=std::array<unsigned,5>;
struct Member {
    unsigned stage=0, ordinal=0;
    unsigned key() const {return (stage<<16)|ordinal;}
    explicit operator bool() const {return stage!=0;}
};
struct Registration {
    std::string prefix;
    Counts counts{};
    unsigned total=0;
    bool set(std::string_view key,const Counts &limits,unsigned seat=1) {
        if(!seat || seat>3 || key.size()!=12 || key.find_first_not_of("0123456789abcdef")!=std::string_view::npos)
            return false;
        unsigned sum=0;
        for(auto n:limits){
            if(n>65535-sum) return false;
            sum+=n;
        }
        if(!sum) return false;
        prefix=std::string("jc_")+"hn34"[seat]+std::string(key)+"_";
        counts=limits;
        total=sum;
        return true;
    }
    Member identify(std::string_view tag) const {
        if(!total || tag.size()<prefix.size()+3 || tag.compare(0,prefix.size(),prefix)!=0) return {};
        tag.remove_prefix(prefix.size());
        if(tag[0]<'1'||tag[0]>'5'||tag[1]!='_'||tag[2]=='0') return {};
        unsigned stage=tag[0]-'0',index=0;
        auto end=tag.data()+tag.size();
        auto parsed=std::from_chars(tag.data()+2,end,index);
        if(parsed.ec!=std::errc{} || parsed.ptr!=end || !index || index>counts[stage-1]) return {};
        return {stage,index};
    }
};
struct Actor {
    Member member;
    Id id;
    Player owner;
    bool available,vehicle;
    std::vector<Id> crew;
};
struct Transfer {
    std::vector<Id> units;
    Id vehicle=0;
};
struct Ticket {
    Id id=0;
    unsigned attempts=0;
    uint64_t next=0;
    bool acknowledged=false;
};
struct Round {
    Registration registry;
    std::map<unsigned,Ticket> tickets;
    unsigned acknowledged=0;
    unsigned stalled=0;
    // Return at most one transfer per sample. An accepted request is not
    // proof of ownership: only an observed recipient counts as delivered.
    Transfer plan(const std::vector<Actor>& actors,Player host,Player ally,uint64_t now) {
        if(host>=18 || ally>=18 || host==ally) return {};
        std::map<Id,const Actor*> byId;
        std::set<unsigned> seen;
        std::set<Id> mounted;
        for(const auto& a:actors) {
            if(!a.member || !a.id || !byId.emplace(a.id,&a).second ||
               !seen.insert(a.member.key()).second) return {};
            mounted.insert(a.crew.begin(),a.crew.end());
        }
        stalled=0;
        for(auto &a:actors) {
            auto &ticket=tickets[a.member.key()];
            if(ticket.id==0) {
                ticket.id=a.id;
                ticket.next=now+500; // allow the complete crew to appear
            }
            if(ticket.id!=a.id || ticket.acknowledged) continue;
            if(a.owner==ally) {
                ticket.acknowledged=true;
                ++acknowledged;
            } else if(ticket.attempts>=3 && now>=ticket.next) ++stalled;
        }
        auto eligible=[&](const Actor &a) {
            const auto &t=tickets.at(a.member.key());
            return a.owner==host && t.id==a.id && !t.acknowledged && t.attempts<3 && t.next<=now;
        };
        Transfer request;
        unsigned stage=0;
        for(const auto &a:actors) {
            if(!a.available || !eligible(a) || mounted.count(a.id)) continue;
            if(a.vehicle) {
                // Never take an unregistered passenger along, even if the
                // vehicle itself belongs to the ally's deployment.
                if(a.crew.empty() || a.crew.size()>64 ||
                   std::set<Id>(a.crew.begin(),a.crew.end()).size()!=a.crew.size()) continue;
                if(!std::all_of(a.crew.begin(),a.crew.end(),[&](Id id) {
                    auto it=byId.find(id);
                    return it!=byId.end() && it->second->member.stage==a.member.stage &&
                           !it->second->vehicle && eligible(*it->second);
                })) continue;
                request={a.crew,a.id};
                break;
            }
            if(!stage) stage=a.member.stage;
            if(a.member.stage==stage && request.units.size()<32) request.units.push_back(a.id);
        }
        auto submitted=[&](Id id) {
            auto &ticket=tickets.at(byId.at(id)->member.key());
            ++ticket.attempts;
            ticket.next=now+4000;
        };
        for(auto id:request.units) submitted(id);
        if(request.vehicle) submitted(request.vehicle);
        return request;
    }
};
}
