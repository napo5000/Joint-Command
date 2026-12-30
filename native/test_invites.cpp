#include "steam_invite.hpp"
#include <cstdlib>
using namespace invites;
static void check(bool ok){ if(!ok) std::abort(); }
constexpr Id host=individual+10, guest=individual+11;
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
    i.api.listen=[](Listener*,int event){check(event==504);++registered;};
    i.api.stop=[](Listener*){--registered;};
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
    // Turning invitations off for the next lobby also clears a pending one.
    i.arm(guest,"Guest");
    i.begin(0,"Guest");
    i.listener.run(&event);
    check(!registered && i.poll(200)==Result::Manual && calls==0);
    i.cancel(); // Clear the simulated late callback before testing arm() directly.
    auto enter=[&]{
        i.arm(guest,"Guest");
        check(i.poll(100)==Result::Waiting);
        i.listener.run(&event);
        return i.poll(200);
    };
    check(enter()==Result::Sent && i.poll(300)==Result::Sent && calls==1 && !registered);
    already=true;
    check(enter()==Result::Present && calls==1);
    already=false;
    match=false;
    check(enter()==Result::Waiting && i.poll(16000)==Result::Manual && calls==1);
    match=true;
    owner=guest;
    check(enter()==Result::Waiting && i.poll(16000)==Result::Manual && calls==1);
    owner=host;
    success=false;
    check(enter()==Result::Manual && i.poll(300)==Result::Manual && calls==2);
    presence="old";
    i.arm(guest,"Guest");
    check(i.poll(100)==Result::Waiting && i.poll(6000)==Result::Waiting);
    presence="new";
    check(i.poll(7000)==Result::Sent && calls==3 && !registered);
    i.arm(guest,"Guest");
    i.cancel();
    i.listener.run(&event);
    i.poll(400);
    check(calls==3 && !registered);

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
    check(registered==3);
    for(auto &seat:team) seat.listener.run(&event);
    check(team[2].poll(500)==Result::Sent);
    check(team[1].poll(500)==Result::Waiting);
    check(team[0].poll(500)==Result::Sent);
    check(team[2].poll(600)==Result::Sent && invited==5 && registered==1);
    check(team[1].poll(16000)==Result::Manual && !registered);
}
