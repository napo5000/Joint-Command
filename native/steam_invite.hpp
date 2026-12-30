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
struct Listener {
    virtual void run(void *data) {
        auto event=static_cast<Enter*>(data);
        if(event && event->response==1) lobby.store(event->lobby);
    }
    virtual void result(void *data,bool failed,Id) { if(!failed) run(data); }
    virtual int size() { return sizeof(Enter); }
    unsigned char flags=0;
    int callback=504;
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
    const char *(*presence)(void*,Id,const char*)=nullptr;
    bool (*inviteGame)(void*,Id,const char*)=nullptr;
    void (*listen)(Listener*,int)=nullptr;
    void (*stop)(Listener*)=nullptr;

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
        JC_STEAM(presence,ISteamFriends_GetFriendRichPresence);
        JC_STEAM(inviteGame,ISteamFriends_InviteUserToGame);
        JC_STEAM(listen,RegisterCallback);
        JC_STEAM(stop,UnregisterCallback);
#undef JC_STEAM
        return user && friends && match && account && relationship && name && owner &&
               members && member && invite && listen && stop;
    }
    std::string connect(Id self) const {
        auto value=presence?presence(friends,self,"connect"):nullptr;
        return value && strnlen_s(value,256)<256?value:"";
    }
};

struct Invitation {
    Steam api;
    Listener listener;
    Id target=0,self=0,deadline=0;
    std::string before,expected;
    bool active=false;
    Result outcome=Result::Manual;

    void cancel() {
        if(active) api.stop(&listener);
        active=false;
        listener.lobby.store(0);
    }
    void begin(Id recipient,const std::string &persona) {
        cancel();
        outcome=Result::Manual;
        if(recipient<=individual || recipient>individual+0xffffffffull || persona.empty() || !api.bind()) return;
        arm(recipient,persona);
    }
    void arm(Id recipient,const std::string &persona) {
        self=api.account(api.user);
        if(!self || recipient==self) return;
        target=recipient;
        expected=persona;
        before=api.connect(self);
        deadline=0;
        api.listen(&listener,504);
        active=true;
        outcome=Result::Waiting;
    }
    Result finish(Result value) {
        cancel();
        return outcome=value;
    }
    Result poll(Id now) {
        if(!active) return outcome;
        if(!deadline) deadline=now+15000;
        if(now>deadline || api.account(api.user)!=self) return finish(Result::Manual);
        if(api.relationship(api.friends,target)!=3) return Result::Waiting;
        const char *persona=api.name(api.friends,target);
        if(!persona || expected!=persona) return Result::Waiting;
        const auto lobby=listener.lobby.load();
        if(lobby) {
            if(api.owner(api.match,lobby)!=self) return Result::Waiting;
            int n=api.members(api.match,lobby);
            if(n<1 || n>250) return Result::Waiting;
            bool found=false;
            for(int i=0;i<n;++i){
                auto id=api.member(api.match,lobby,i);
                if(id==target) return finish(Result::Present);
                if(id==self) found=true;
            }
            if(!found) return Result::Waiting;
            return finish(api.invite(api.match,lobby,target)?Result::Sent:Result::Manual);
        }
        // Some games publish a Steam join string instead of a matchmaking lobby.
        // Only use newly published data from the host game's own presence.
        if(now+10000>=deadline && api.inviteGame) {
            auto value=api.connect(self);
            if(!value.empty() && value!=before)
                return finish(api.inviteGame(api.friends,target,value.c_str())?Result::Sent:Result::Manual);
        }
        return Result::Waiting;
    }
};
}
