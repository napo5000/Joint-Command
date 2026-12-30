#include "deployment.hpp"
#include "navigation.hpp"
#include <iostream>
#include <stdexcept>

using namespace assignments;
namespace {
static_assert(navigation::valid(3) && navigation::valid(11|16|32));
static_assert(!navigation::valid(16) && !navigation::valid(3|64));
static_assert(navigation::loadSave(3) && navigation::openMap(3));
static_assert(!navigation::loadSave(3|16) && navigation::openMap(3|16));
static_assert(navigation::loadSave(11|32) && !navigation::openMap(11|32));
static_assert(!navigation::loadSave(11|48) && !navigation::openMap(11|48));
void check(bool ok, const char *what) {
    if(!ok) throw std::runtime_error(what);
}
void markers() {
    Registration r;
    check(!r.set("0123456789ab",{}),"empty round");
    check(!r.set("0123456789ab",{65535,1}),"count overflow");
    check(!r.set("01234_6789ab",{1}),"malformed round");
    check(r.set("0123456789ab",{2,0,1,0,10}) && r.total==13,"registration");
    std::string first="jc_n0123456789ab_1_1";
    check(r.identify(first).key()==Member{1,1}.key(),"first");
    check(r.identify("jc_n0123456789ab_5_10").key()==Member{5,10}.key(),"fifth");
    for(const char *bad:{"jc_p2_1","jc_h0123456789ab_1_1","jc_n1123456789ab_1_1",
        "jc_n0123456789ab_1_0","jc_n0123456789ab_1_01","jc_n0123456789ab_1_3",
        "jc_n0123456789ab_2_1","jc_n0123456789ab_5_11","jc_n0123456789ab_1_1x"})
        check(!r.identify(bad),bad);
    struct Tag {char fields[0x40]{}; std::string name;};
    struct TestActor {char fields[0x4e8]{}; Tag *first, *end;};
    static_assert(sizeof(Tag)==0x60);
    Tag tags[]={{ {}, "player" },{ {}, first },{ {}, first }};
    TestActor actor{{},tags,tags+2};
    check(goh::registration(&actor,r).key()==Member{1,1}.key(),"actor tag lookup");
    actor.end=tags+3;
    check(!goh::registration(&actor,r),"ambiguous actor tags");
}

void waves() {
    Round r;
    check(r.registry.set("0123456789ab",{1,1,1,1,1}),"round");
    constexpr Player host=7,ally=3;
    std::vector<Actor> actors;
    for(Id wave=1;wave<=5;++wave){
        auto id=static_cast<Id>(100+wave);
        actors.push_back({{wave,1},id,host,true,false,{}});
        auto now=10000u*wave;
        check(r.plan(actors,host,ally,now).units.empty(),"spawn delay");
        check(r.plan(actors,host,ally,now+500).units==std::vector<Id>{id},"wrong wave");
        check(r.acknowledged==wave-1,"ack on send");
        actors.back().owner=ally;
        check(r.plan(actors,host,ally,now+510).units.empty() && r.acknowledged==wave,"observed ack");
        actors.back().owner=host; // later manual gift must be left alone
    }
    check(r.plan(actors,host,ally,100000).units.empty(),"transferred twice");
}

void vehicle() {
    Round r;
    std::vector<Actor> team={{{1,1},122,0,true,false,{}},{{1,2},135,0,true,true,{122,145}},
                             {{1,3},145,0,true,false,{}}};
    r.plan(team,0,2,0);
    team[1].crew.push_back(999);
    check(r.plan(team,0,2,500).units.empty(),"unknown passenger");
    team[1].crew.pop_back();
    team[2].owner=8;
    check(r.plan(team,0,2,1000).units.empty(),"foreign crew");
    team[2].owner=0;
    auto request=r.plan(team,0,2,1500);
    check(request.vehicle==135 && request.units==std::vector<Id>{122,145},"whole vehicle");
    for(auto& member:team) member.owner=2;
    check(r.plan(team,0,2,2000).units.empty() && r.acknowledged==3,"crew ack");
}

void boundaries() {
    Round r;
    std::vector<Actor> actors={{{1,1},7,3,true,false,{}}};
    check(r.plan(actors,3,3,1).units.empty() && r.tickets.empty(),"local recipient");
    check(r.plan(actors,3,255,1).units.empty() && r.tickets.empty(),"missing ally");
    actors.push_back(actors[0]);
    check(r.plan(actors,3,4,1).units.empty() && r.tickets.empty(),"duplicate");
    actors.pop_back();
    r.plan(actors,3,4,1);
    actors[0].id=13;
    check(r.plan(actors,3,4,501).units.empty(),"reused registration");
    actors[0].id=7;
    for(int n=0;n<3;++n){
        auto now=501+4000*n;
        check(r.plan(actors,3,4,now-1).units.empty(),"premature retry");
        check(r.plan(actors,3,4,now).units.size()==1,"retry");
    }
    check(r.plan(actors,3,4,12501).units.empty() && r.stalled==1 && !r.acknowledged,"retry limit");
}

void party(){
    constexpr Player host=7;
    const goh::Candidates players={{2,"Green"},{12,"Red"},{6,"Blue"}};
    goh::Team team(3);
    team[0].expected="Red";
    team[1].expected="Blue";
    team[2].expected="Green";
    check(goh::match(team,host,{{2,"Green"}})==goh::Idle,"incomplete team");
    check(goh::match(team,host,{{2,"Green"},{6,"Red"},{3,"Red"}})==goh::Ambiguous,"duplicate names");
    check(goh::match(team,host,{{7,"Green"},{6,"Red"},{3,"Blue"}})==goh::Ambiguous,"host recipient");
    check(goh::match(team,host,players)==goh::Live,"complete team");
    check(team[0].recipient==12 && team[1].recipient==6 && team[2].recipient==2,"seat order");
    check(goh::match(team,host,{{12,"Green"},{2,"Red"},{6,"Blue"}})==goh::Ambiguous,"swapped recipients");
    check(goh::match(team,host,{{12,"Red"},{6,"Blue"}})==goh::Ambiguous,"missing recipient");
    team.pop_back();
    check(goh::match(team,host,{{12,"Red"},{6,"Blue"}})==goh::Live,"two guests");
    check(goh::match(team,host,players)==goh::Ambiguous,"unexpected teammate");
    Registration r;
    for(unsigned seat=1;seat<=3;++seat) {
        check(r.set("0123456789ab",{1},seat),"party registration");
        for(unsigned i=1;i<=3;++i) {
            auto tag=std::string("jc_")+"hn34"[i]+"0123456789ab_1_1";
            check(bool(r.identify(tag))==(seat==i),"wrong guest marker");
        }
    }
    check(!r.set("0123456789ab",{1},4),"too many guests");
    goh::DeploymentSample sample;
    sample.add(0,{{1,1},20,host,true,true,{21}});
    sample.add(1,{{1,1},21,host,true,false,{}});
    auto mixed=sample.finish();
    for(unsigned i=0;i<2;++i) {
        auto &s=team[i];
        s.round.plan(mixed[i],host,s.recipient,0);
        check(s.round.plan(mixed[i],host,s.recipient,500).units.empty(),"mixed ownership crew");
    }
}

void unregisteredVehicles(){
    constexpr Player host=7, ally=3;
    goh::DeploymentSample sample;
    // Check both scan orders. The host vehicle and the captured vehicle
    // carry guest soldiers but neither has a guest registration.
    sample.add(2,{{1,1},31,host,true,false,{}});
    sample.add(0,{{},30,host,false,true,{31}});
    sample.add(0,{{},40,ally,false,true,{41}});
    sample.add(2,{{1,2},41,host,true,false,{}});
    sample.add(2,{{1,3},42,host,true,false,{}});
    auto groups=sample.finish();
    check(groups[0].empty() && groups[2].size()==3,"unregistered vehicle must stay out");
    Round round;
    round.plan(groups[2],host,ally,0);
    check(round.plan(groups[2],host,ally,500).units==std::vector<Id>{42},
          "only dismounted infantry may transfer");
    goh::DeploymentSample later;
    later.add(2,{{1,1},31,host,true,false,{}});
    later.add(2,{{1,2},41,host,true,false,{}});
    auto dismounted=later.finish();
    check(round.plan(dismounted[2],host,ally,1000).units==std::vector<Id>{31,41},
          "passengers can transfer after dismount");
}
}
int main() {
    try { markers(); waves(); vehicle(); boundaries(); party(); unregisteredVehicles(); }
    catch(const std::exception &e) { std::cerr<<e.what()<<'\n'; return 1; }
    return 0;
}
