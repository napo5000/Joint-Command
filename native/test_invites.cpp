#include "steam_invite.hpp"
#include <cstdlib>
using namespace invites;
static void check(bool ok){ if(!ok) std::abort(); }
constexpr Id host=individual+10, guest=individual+11;
// Dispatch like SteamAPI_RegisterCallback's consumer, through CCallbackBase.
// Calling a concrete Listener method directly does not exercise vtable order.
__declspec(noinline) static void deliver(CallbackBase &callback,void *data){
    callback.Run(data);
}
__declspec(noinline) static void failedCall(CallbackBase &callback,void *data){
    callback.Run(data,true,1);
}
int main(){
    Invitation i;
    static int calls=0,registered=0;
    static bool already=false,match=true,success=true;
    static const char *presence="";
    static Id owner=host;
    i.api.account=[](void*){return host;};
    i.api.name=[](void*,Id){return match?"Guest":"Other";};
    i.api.relationship=[](void*,Id user){return user==guest?3:0;};
    i.api.owner=[](void*,Id){return owner;};
    i.api.members=[](void*,Id){return already?2:1;};
    i.api.member=[](void*,Id,int n){return n?guest:host;};
    i.api.listen=[](CallbackBase *listener,int event){
        check((event==504 || event==505) && listener->callback==event && listener->GetCallbackSizeBytes()==24);
        ++registered;
    };
    i.api.stop=[](CallbackBase*){--registered;};
    i.api.invite=[](void*,Id lobby,Id user){
        check(lobby==42 && user==guest);
        ++calls;
        return success;
    };
    i.api.presence=[](void*,Id,const char*){return presence;};
    i.api.inviteGame=[](void*,Id user,const char *value){
        check(user==guest && std::string(value)=="new");
        ++calls;
        return true;
    };
    Enter event{42,0,false,1};
    failedCall(i.listener,&event);
    check(!i.listener.lobby.load());
    deliver(i.listener,&event);
    check(i.listener.lobby.load()==42);
    i.cancel();
    // Turning invitations off for the next lobby also clears a pending one.
    i.arm(guest,"Guest");
    i.begin(0,"Guest");
    deliver(i.listener,&event);
    check(!registered && i.poll(200)==Result::Manual && calls==0);
    i.cancel(); // Clear the simulated late callback before testing arm() directly.
    auto enter=[&]{
        i.arm(guest,"Guest");
        check(i.poll(100)==Result::Waiting);
        deliver(i.listener,&event);
        return i.poll(200);
    };
    check(enter()==Result::Sent && i.poll(300)==Result::Sent && calls==1 && !registered);
    already=true;
    check(enter()==Result::Present && calls==1);
    already=false;
    match=false;
    check(enter()==Result::Waiting && i.poll(46000)==Result::Manual && calls==1);
    match=true;
    owner=guest;
    check(enter()==Result::Waiting && i.poll(46000)==Result::Manual && calls==1);
    owner=host;
    success=false;
    check(enter()==Result::Waiting && i.poll(300)==Result::Waiting && calls==2);
    success=true;
    check(i.poll(2200)==Result::Sent && i.poll(5000)==Result::Sent && calls==3 && !registered);
    success=false;
    check(enter()==Result::Waiting && i.poll(2200)==Result::Waiting);
    check(i.poll(6200)==Result::Manual && calls==6 && !registered);
    success=true;
    presence="old";
    i.arm(guest,"Guest");
    check(i.poll(100)==Result::Waiting && i.poll(6000)==Result::Waiting);
    presence="new";
    check(i.poll(7000)==Result::Sent && calls==7 && !registered);
    i.arm(guest,"Guest");
    i.cancel();
    deliver(i.listener,&event);
    i.poll(400);
    check(calls==7 && !registered);

    // An early event survives a popup. No call until page_session is visible.
    i.arm(guest,"Guest");
    deliver(i.listener,&event);
    check(i.poll(100,false)==Result::Waiting && i.poll(17000,false)==Result::Waiting && calls==7);
    check(i.poll(18000)==Result::Sent && calls==8 && !registered);

    // A fresh lobby data callback can recover a missed enter. Member
    // updates, failed refreshes and public lobby data do not authorize a send.
    i.arm(guest,"Guest");
    LobbyData change{42,guest,1};
    deliver(i.updates,&change);
    check(i.poll(100)==Result::Waiting);
    change={42,42,0};
    deliver(i.updates,&change);
    check(i.poll(200)==Result::Waiting);
    owner=guest;
    change.success=1;
    deliver(i.updates,&change);
    check(i.poll(300)==Result::Waiting && calls==8);
    owner=host;
    check(i.poll(400)==Result::Sent && calls==9 && !registered);

    static Id room=42,game=400750;
    i.api.playing=[](void*,Id user,FriendGameInfo *out){
        check(user==host);
        out->game=game;
        out->lobby=room;
        return true;
    };
    i.arm(guest,"Guest");
    deliver(i.updates,&change);
    check(i.poll(100)==Result::Waiting && i.poll(46000)==Result::Manual && calls==9);
    room=0;
    i.arm(guest,"Guest");
    room=42;
    game=1;
    check(i.poll(100)==Result::Waiting && calls==9);
    game=400750;
    check(i.poll(18000)==Result::Sent && calls==10 && !registered);
    // Recheck membership before every retry.
    success=false;
    check(enter()==Result::Waiting && calls==11);
    already=true;
    check(i.poll(3000)==Result::Present && calls==11 && !registered);
    already=false;

    // Each guest owns a separate listener. One missing friend must not
    // prevent the remaining requests, or cause a repeated invite.
    Invitation team[3];
    static unsigned invited=0;
    for(unsigned n=0;n<3;++n) {
        auto &seat=team[n];
        seat.api=i.api;
        seat.api.relationship=[](void*,Id user){return user==guest+1?0:3;};
        seat.api.invite=[](void*,Id lobby,Id user){
            check(lobby==42 && user>=guest && user<=guest+2);
            unsigned bit=1u<<(user-guest);
            check(!(invited&bit));
            invited|=bit;
            return true;
        };
        seat.arm(guest+n,"Guest");
    }
    check(registered==6);
    for(auto &seat:team) deliver(seat.listener,&event);
    check(team[2].poll(500)==Result::Sent);
    check(team[1].poll(500)==Result::Waiting);
    check(team[0].poll(500)==Result::Sent);
    check(team[2].poll(600)==Result::Sent && invited==5 && registered==2);
    check(team[1].poll(46000)==Result::Manual && !registered);
}
