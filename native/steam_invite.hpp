#pragma once
#include <windows.h>
#include <atomic>
#include <cstdint>
#include <string>

namespace invites {
using Id=uint64_t;
constexpr Id individual=76561197960265728ull;
enum class Result { Waiting, Sent, Present, Manual };

// Windows x64 Steamworks LobbyEnter_t and CCallbackBase ABI. GOH already
// dispatches callbacks. Never initialize Steam or pump its queue ourselves.
struct Enter {
    Id lobby;
    unsigned permissions;
    bool locked;
    unsigned response;
};
static_assert(sizeof(Enter)==24 && offsetof(Enter,response)==16);
struct LobbyData {
    Id lobby,member;
    unsigned char success;
};
struct FriendGameInfo {
    Id game;
    uint32_t ip;
    uint16_t gamePort,queryPort;
    Id lobby;
};
static_assert(sizeof(LobbyData)==24 && offsetof(LobbyData,success)==16);
static_assert(sizeof(FriendGameInfo)==24 && offsetof(FriendGameInfo,lobby)==16);
// Keep both Run overloads together in Steamworks declaration order. MSVC
// puts the one-argument callback in slot 1. Distinct names swap the slots.
struct CallbackBase {
    virtual void Run(void*)=0;
    virtual void Run(void*,bool,Id)=0;
    virtual int GetCallbackSizeBytes()=0;
    unsigned char flags=0;
    int callback=504;
};
static_assert(sizeof(CallbackBase)==16);
struct Listener final : CallbackBase {
    explicit Listener(int code=504){callback=code;}
    void Run(void *data) override {
        if(callback==505) {
            auto update=static_cast<LobbyData*>(data);
            if(update && update->success && update->member==update->lobby)
                lobby.store(update->lobby);
            return;
        }
        auto event=static_cast<Enter*>(data);
        if(event && event->response==1) lobby.store(event->lobby);
    }
    void Run(void *data,bool failed,Id) override { if(!failed) Run(data); }
    int GetCallbackSizeBytes() override { return callback==505 ? sizeof(LobbyData) : sizeof(Enter); }
    std::atomic<Id> lobby{0};
};

struct Steam {
    void *user=nullptr,*friends=nullptr,*match=nullptr;
    Id (*account)(void*)=nullptr;
    int (*relationship)(void*,Id)=nullptr;
    const char *(*name)(void*,Id)=nullptr;
    Id (*owner)(void*,Id)=nullptr;
    int (*members)(void*,Id)=nullptr;
    Id (*member)(void*,Id,int)=nullptr;
    bool (*invite)(void*,Id,Id)=nullptr;
    bool (*playing)(void*,Id,FriendGameInfo*)=nullptr;
    const char *(*presence)(void*,Id,const char*)=nullptr;
    bool (*inviteGame)(void*,Id,const char*)=nullptr;
    void (*listen)(CallbackBase*,int)=nullptr;
    void (*stop)(CallbackBase*)=nullptr;

    bool bind() {
        auto dll=GetModuleHandleW(L"steam_api64.dll");
        if(!dll) return false;
        auto get=[dll](const char *key)->void* {
            auto fn=reinterpret_cast<void*(*)()>(GetProcAddress(dll,key));
            return fn?fn():nullptr;
        };
        user=get("SteamAPI_SteamUser_v021");
        friends=get("SteamAPI_SteamFriends_v017");
        match=get("SteamAPI_SteamMatchmaking_v009");
#define JC_STEAM(field, symbol) field=reinterpret_cast<decltype(field)>(GetProcAddress(dll,"SteamAPI_" #symbol))
        JC_STEAM(account,ISteamUser_GetSteamID);
        JC_STEAM(relationship,ISteamFriends_GetFriendRelationship);
        JC_STEAM(name,ISteamFriends_GetFriendPersonaName);
        JC_STEAM(owner,ISteamMatchmaking_GetLobbyOwner);
        JC_STEAM(members,ISteamMatchmaking_GetNumLobbyMembers);
        JC_STEAM(member,ISteamMatchmaking_GetLobbyMemberByIndex);
        JC_STEAM(invite,ISteamMatchmaking_InviteUserToLobby);
        JC_STEAM(playing,ISteamFriends_GetFriendGamePlayed);
        JC_STEAM(presence,ISteamFriends_GetFriendRichPresence);
        JC_STEAM(inviteGame,ISteamFriends_InviteUserToGame);
        JC_STEAM(listen,RegisterCallback);
        JC_STEAM(stop,UnregisterCallback);
#undef JC_STEAM
        return user && friends && match && account && relationship && name && owner &&
               members && member && invite && listen && stop;
    }
    Id currentLobby(Id self) const {
        FriendGameInfo info{};
        return playing && playing(friends,self,&info) && info.game==400750 ? info.lobby : 0;
    }
    std::string connect(Id self) const {
        auto value=presence?presence(friends,self,"connect"):nullptr;
        return value && strnlen_s(value,256)<256?value:"";
    }
};

struct Invitation {
    Steam api;
    Listener listener;
    Listener updates{505};
    Id target=0,self=0,deadline=0,previousLobby=0,nextAttempt=0;
    unsigned attempts=0;
    const char *reason="Steam ID unavailable";
    std::string before,expected;
    bool active=false;
    Result outcome=Result::Manual;

    void cancel() {
        if(active) {
            api.stop(&listener);
            api.stop(&updates);
        }
        active=false;
        listener.lobby.store(0);
        updates.lobby.store(0);
    }
    void begin(Id recipient,const std::string &persona) {
        cancel();
        outcome=Result::Manual;
        reason="Steam ID unavailable";
        if(recipient<=individual || recipient>individual+0xffffffffull || persona.empty()) return;
        reason="Steam services unavailable";
        if(!api.bind()) return;
        arm(recipient,persona);
    }
    void arm(Id recipient,const std::string &persona) {
        self=api.account(api.user);
        if(!self || recipient==self) return;
        target=recipient;
        expected=persona;
        before=api.connect(self);
        previousLobby=api.currentLobby(self);
        deadline=nextAttempt=attempts=0;
        reason="Steam lobby not detected";
        api.listen(&listener,504);
        api.listen(&updates,505);
        active=true;
        outcome=Result::Waiting;
    }
    Result finish(Result value) {
        cancel();
        return outcome=value;
    }
    Result attempted(Id now,bool accepted) {
        if(accepted) return finish(Result::Sent);
        reason="Steam declined the invite";
        if(++attempts>=3) return finish(Result::Manual);
        nextAttempt=now+attempts*2000;
        return Result::Waiting;
    }
    Result poll(Id now,bool lobbyVisible=true) {
        if(!active) return outcome;
        if(!deadline) deadline=now+45000;
        if(now>=deadline) return finish(Result::Manual);
        if(api.account(api.user)!=self) {
            reason="Steam account changed";
            return finish(Result::Manual);
        }
        if(!lobbyVisible || now<nextAttempt) return Result::Waiting;
        if(api.relationship(api.friends,target)!=3) {
            reason="Steam friendship not confirmed";
            return Result::Waiting;
        }
        const char *persona=api.name(api.friends,target);
        if(!persona || expected!=persona) {
            reason="Steam name does not match";
            return Result::Waiting;
        }
        // Entry can precede the session screen. Recover from a missed event
        // using the host's new game presence or a fresh room data update.
        const auto entered=listener.lobby.load();
        const auto current=api.currentLobby(self);
        const auto changed=updates.lobby.load();
        const Id candidates[]={current!=previousLobby?current:0,entered,
                               changed!=previousLobby?changed:0};
        reason="Steam lobby not detected";
        for(auto lobby:candidates) {
            if(!lobby) continue;
            reason="Steam lobby host not confirmed";
            if(api.owner(api.match,lobby)!=self) continue;
            reason="Steam lobby members unavailable";
            int n=api.members(api.match,lobby);
            if(n<1 || n>250) continue;
            bool found=false;
            for(int i=0;i<n;++i){
                auto id=api.member(api.match,lobby,i);
                if(id==target) return finish(Result::Present);
                if(id==self) found=true;
            }
            if(!found) continue;
            return attempted(now,api.invite(api.match,lobby,target));
        }
        // Some games publish a Steam join string instead of a matchmaking lobby.
        // Only use newly published data from the host game's own presence.
        if(!entered && !candidates[0] && now+40000>=deadline && api.inviteGame) {
            auto value=api.connect(self);
            if(!value.empty() && value!=before)
                return attempted(now,api.inviteGame(api.friends,target,value.c_str()));
        }
        return Result::Waiting;
    }
};
}
