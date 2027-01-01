// Fixed, process-local Conquest protocol. The peer cannot supply addresses,
// commands, paths, UI input or executable code.
#include "deployment.hpp"
#include <bcrypt.h>
#include "steam_invite.hpp"
#include "navigation.hpp"
#include <algorithm>
#include <array>
#include <atomic>
#include <filesystem>
#include <fstream>
#include <string_view>
namespace fs=std::filesystem;
using namespace goh;
namespace {
constexpr char supported[]="81a13de787c1869b766004cdcadb9ff99012f0b1b58b89db9a7741b10b9f059a";
struct Additional {
    assignments::Counts counts;
    char name[256];
    uint64_t invitee;
};
static_assert(sizeof(Additional)==288 && offsetof(Additional,invitee)==280);
struct Channel {
    unsigned magic,pid;
    volatile LONG action,status;
    unsigned thread,window_thread;
    uint64_t heartbeat;
    uint64_t ticket,lease;
    char profile[24],name[96],digest[64];
    unsigned flags;
    assignments::Counts counts;
    char registration[16];
    char ally[256];
    char detail[248];
    char result[64];
    volatile LONG revision;
    DWORD client;
    uint64_t invitee;
    uint32_t extraCount;
    Additional extras[2];
    char reserved[4096-864-2*sizeof(Additional)];
    Ledger owners;
};
static_assert(offsetof(Channel,detail)==528 && offsetof(Channel,client)==844 &&
              offsetof(Channel,invitee)==848 && offsetof(Channel,extras)==864 && offsetof(Channel,owners)==4096 && sizeof(Channel)==69632);
Channel *shared=nullptr;
HANDLE mapping=nullptr;
uint64_t ticket=0;
bool verified=false;
HWND mainWindow=nullptr;

std::string digest(const fs::path &path) {
    std::ifstream f(path,std::ios::binary);
    if(!f) return {};
    BCRYPT_ALG_HANDLE alg=nullptr;
    BCRYPT_HASH_HANDLE h=nullptr;
    if(BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA256_ALGORITHM,nullptr,0)<0) return {};
    bool ok=BCryptCreateHash(alg,&h,nullptr,0,nullptr,0,0)>=0;
    unsigned char buf[32768],hash[32];
    while(ok && f.read(reinterpret_cast<char*>(buf),sizeof(buf)).gcount())
        ok=BCryptHashData(h,buf,static_cast<ULONG>(f.gcount()),0)>=0;
    ok=ok && f.eof() && BCryptFinishHash(h,hash,sizeof(hash),0)>=0;
    if(h) BCryptDestroyHash(h);
    BCryptCloseAlgorithmProvider(alg,0);
    if(!ok) return {};
    constexpr char hex[]="0123456789abcdef";
    std::string result;
    for(auto b:hash){result+=hex[b>>4]; result+=hex[b&15];}
    return result;
}

fs::path home() {
    wchar_t dir[1024]{};
    auto size=GetEnvironmentVariableW(L"USERPROFILE",dir,1024);
    if(!size || size>=1024) return {};
    return fs::path(dir)/L"Documents/My Games/gates of hell";
}

bool atMenu(const fs::path &dir,const std::string &profile) {
    std::ifstream log(dir/"log/game.log",std::ios::binary);
    std::string line;
    bool match=false,menu=false;
    while(std::getline(log,line)){
        auto i=line.find("] ");
        if(i==std::string::npos) continue;
        line.erase(0,i+2);
        if(!line.empty() && line.back()=='\r') line.pop_back();
        if(line.rfind("Loading profile ",0)==0){
            match=line.rfind("Loading profile "+profile+" from file ",0)==0;
            menu=false;
        }
        if(line.rfind("GUI: Activate page ",0)==0) menu=line=="GUI: Activate page page_main";
        if(line.rfind("GUI: Close active normal page page_main",0)==0 ||
           line.rfind("Loading Campaign:",0)==0 || line.rfind("Creating Campaign:",0)==0) menu=false;
    }
    return match && menu;
}

void detail(const char *s) {strncpy_s(shared->detail,s,_TRUNCATE);}

struct Launch {
    std::string slot;
    unsigned flags=0;
    uint64_t since=0;
    std::string profile;
    std::string result;
    DWORD client=0;
    Ptr page=nullptr,view=nullptr;
    bool seenPicker=false;
    std::string initialDigest;
};
Launch launch;
Confirmation confirmation;
Deployment deployment;
std::array<invites::Invitation,3> invitations;
void cancelInvites() {
    for(auto &invitation:invitations) invitation.cancel();
}
bool inviting() {
    return std::any_of(invitations.begin(),invitations.end(),[](const auto &i){return i.active;});
}

void listenForLobby() {
    if(deployment.observeOnly) return;
    for(size_t i=0;i<deployment.team.size();++i) {
        auto &seat=deployment.team[i];
        invitations[i].begin(seat.invitee,seat.expected);
    }
}

const char *inviteStatus() {
    if(inviting()) return "Sending Steam invites...";
    for(const auto &seat:deployment.team)
        if(seat.invitee) return "Steam services unavailable. Invite allies through Steam.";
    return "Invite allies through Steam.";
}

bool loaded() {
    std::ifstream log(home()/"log/game.log",std::ios::binary);
    std::string line;
    bool match=false,profile=false;
    while(std::getline(log,line)){
        auto p=line.find("] ");
        if(p==std::string::npos) continue;
        line.erase(0,p+2);
        if(!line.empty() && line.back()=='\r') line.pop_back();
        if(line.rfind("Loading profile ",0)==0)
            profile=line.rfind("Loading profile "+launch.profile+" from file ",0)==0;
        if(line.rfind("Loading Campaign: ",0)==0)
            match=_stricmp(line.c_str()+18,launch.slot.c_str())==0;
        if(line.rfind("Loading profile ",0)==0 || line.rfind("Creating Campaign:",0)==0 ||
           line=="GUI: Activate page page_main") match=false;
    }
    return profile && match;
}

void report(Result code,const char *message) {
    if(code!=Map && code!=Submitting && code!=Lobby) cancelInvites();
    detail(message);
    InterlockedExchange(&shared->status,code);
    if(code<0 || code==Cancelled || code==Menu) {launch={};confirmation.reset();deployment={};}
}

void advance(uint64_t now) {
    if(launch.slot.empty()) return;
    if(shared->ticket!=ticket || shared->lease<now || shared->lease>now+10000){
        report(Stopped,"Joint Command session ended");
        return;
    }
    if(shared->status==Returning) {
        auto page=currentPage();
        if(is(page,0x107b420)){
            // Windows normally limits which background application can
            // take focus. Return it to the app that requested this round.
            if(mainWindow==GetForegroundWindow() && launch.client && launch.client!=ASFW_ANY)
                AllowSetForegroundWindow(launch.client);
            report(Menu,"Back at the main menu");
            return;
        }
        if(now>launch.since+90000){report(Handoff,"Return to the main menu to finish");return;}
        if(!campaignPage(page) || battle() || now<launch.since+600) return;
        auto path=home()/"profiles"/launch.profile/"campaign"/(launch.slot+".sav");
        if(!loaded() || digest(path)!=launch.result){
            report(Changed,"Result changed");
            return;
        }
        if(!returnHome(page)) report(Handoff,"Return to the main menu to finish");
        return;
    }
    if(shared->status==Finished) return;
    if(shared->status==Live || shared->status==Lobby){
        if(inviting() && shared->status==Lobby) {
            auto page=currentPage();
            if(is(page,0x107b420) || campaignPage(page)) cancelInvites();
            else {
                // A temporary overlay can cover page_session during startup.
                // Keep listening, but only send on the actual lobby page.
                const bool visible=is(page,0x106de60);
                unsigned sent=0;
                std::string manual;
                for(size_t i=0;i<deployment.team.size();++i) {
                    switch(invitations[i].poll(now,visible)) {
                        case invites::Result::Sent: ++sent; break;
                        case invites::Result::Present: break;
                        case invites::Result::Manual:
                            manual+="P"+std::to_string(i+2)+" "+invitations[i].reason+". ";
                            break;
                        default: break;
                    }
                }
                if(!inviting()) {
                    if(!manual.empty()) detail((manual+"Invite manually through Steam.").c_str());
                    else if(!sent) detail("All allies already in the lobby.");
                    else detail((std::to_string(sent)+" Steam invite(s) requested.").c_str());
                }
            }
        }
        if(deployment.team.empty() || now<deployment.next) return;
        std::string message;
        InterlockedIncrement(&shared->revision);
        auto status=deployment.poll(now,message,&shared->owners);
        InterlockedIncrement(&shared->revision);
        if(status==Stopped) report(Finished,"Waiting for the completed campaign save");
        else if(status==Ambiguous) report(Finished,"Ally changed or unmatched - use manual transfer");
        else if(status==Live) report(Live,message.c_str());
        return;
    }
    auto top=currentPage();
    if(shared->status==Loading){
        const bool manual=!navigation::loadSave(launch.flags);
        if(now>launch.since+(manual ? 900000 : 90000)){report(Stopped,"Could not confirm the Conquest load");return;}
        if(!campaignPage(top)) return;
        if(!loaded()) {
            if(manual) report(WrongScreen,"Load the prepared campaign");
            return;
        }
        if(manual && digest(home()/"profiles"/launch.profile/"campaign"/(launch.slot+".sav"))!=launch.initialDigest) {
            report(Changed,"Prepared save changed");
            return;
        }
        launch.page=top;
        launch.view=field<Ptr>(top,0x438);
        launch.since=now;
        report(Loaded,launch.flags & navigation::manualMap ?
               "Select Co-op, choose a map and start the lobby in GOH." : "Conquest loaded");
        // Subscribe before the co-op toggle or map picker can create the room.
        listenForLobby();
    }else if(shared->status==Loaded && (launch.flags & navigation::manualMap)){
        // Observe the host's own navigation. Never toggle Co-op, open the
        // picker, bind Confirm or submit the location on this path.
        if(is(top,0x106de60)) {
            if(!loaded()) {report(Handoff,"Campaign changed");return;}
            report(Lobby,inviteStatus());
        }else if(is(top,0x107b420) || now>launch.since+900000 ||
                 (campaignPage(top) && (top!=launch.page || field<Ptr>(top,0x438)!=launch.view))) {
            report(Handoff,"No matching co-op lobby");
        }
    }else if(shared->status==Loaded && navigation::openMap(launch.flags) && now>=launch.since+700){
        if(top!=launch.page || !openPicker(top)){
            report(Handoff,"Open co-op and select a battle in GOH");
            return;
        }
        launch.since=now;
        report(Map,"Choose a battle location");
    }else if(shared->status==Map){
        auto map=picker(top,launch.view);
        if(map){
            launch.seenPicker=true;
            if(!confirmation.listen(map)) {
                report(Handoff,"Use Start after confirming the location");
                return;
            }
            detail(confirmation.confirmed?"Location confirmed":"Choose a location and press Confirm");
            return;
        }
        if(!launch.seenPicker){
            if(now>launch.since+5000)
                report(Handoff,"Confirm the battle in GOH");
            return;
        }
        if(!confirmation.confirmed){
            report(Cancelled,"Map closed without confirming");
            return;
        }
        confirmation.reset();
        if(top!=launch.page || !loaded() || !submitLocation(top,launch.view)){
            report(Handoff,"Confirm the battle in GOH");
            return;
        }
        launch.since=now;
        report(Submitting,"Opening the co-op lobby");
    }else if(shared->status==Submitting){
        if(is(top,0x106de60)) {
            report(Lobby,inviteStatus());
        }else if(now>launch.since+90000) report(Handoff,"Check the lobby in GOH");
    }
}

Result request() {
    const std::string profile(shared->profile,strnlen_s(shared->profile,sizeof shared->profile));
    const std::string slot(shared->name,strnlen_s(shared->name,sizeof shared->name));
    if(!shared->ticket || profile.empty() || profile.size()>20 ||
       profile.find_first_not_of("0123456789")!=std::string::npos || slot.empty() ||
       slot.size()>=sizeof shared->name || slot.find_first_of("/\\:*?\"<>|")!=std::string::npos ||
       slot=="." || slot==".." || slot.back()=='.' || slot.back()==' ' ||
       std::any_of(slot.begin(),slot.end(),[](unsigned char c){return c<32 || c>=127;}))
        return BadRequest;
    auto flags=shared->flags;
    if(!navigation::valid(flags)) return BadRequest;
    Deployment candidate;
    if(flags&2u) {
        const auto extraCount=(flags&8u) ? shared->extraCount : 0;
        if(shared->registration[12] || extraCount>2 || ((flags&8u) && !extraCount)) return BadRequest;
        candidate.observeOnly=(flags&4u)!=0;
        std::set<std::string> names;
        std::set<uint64_t> invitees;
        uint32_t total=0;
        for(unsigned i=0;i<=extraCount;++i) {
            Seat seat;
            const auto &counts=i ? shared->extras[i-1].counts : shared->counts;
            if(!seat.round.registry.set(std::string_view(shared->registration,12),counts,i+1))
                return BadRequest;
            total+=seat.round.registry.total;
            if(total>65535) return BadRequest;
            if(!candidate.observeOnly) {
                auto name=i ? shared->extras[i-1].name : shared->ally;
                const auto size=strnlen_s(name,sizeof shared->ally);
                if(!size || size>=sizeof shared->ally) return BadRequest;
                seat.expected.assign(name,size);
                seat.invitee=i ? shared->extras[i-1].invitee : shared->invitee;
                if(!names.insert(seat.expected).second ||
                   (seat.invitee && !invitees.insert(seat.invitee).second)) return BadRequest;
            }
            candidate.team.push_back(std::move(seat));
        }
    }
    auto dir=home();
    if(dir.empty() || !atMenu(dir,profile)) return WrongScreen;
    auto path=dir/"profiles"/profile/"campaign"/(slot+".sav");
    const std::string expected(shared->digest,64);
    if(digest(path)!=expected) return Changed;
    if(!is(currentPage(),0x107b420)) return WrongScreen;
    cancelInvites();
    ticket=shared->ticket;
    confirmation.reset();
    launch={};
    const bool automatic=navigation::loadSave(flags);
    detail(automatic ? "Opening verified Conquest slot" : "Load the prepared save in Conquest.");
    auto result=automatic ? load(slot) : Loading;
    if(result==Loading) {
        launch={slot,flags,GetTickCount64(),profile};
        launch.initialDigest=expected;
        launch.client=shared->client;
        shared->owners.fill(0);
        shared->revision=0;
        deployment=std::move(candidate);
    }
    return result;
}

void tick() {
    const auto now=GetTickCount64();
    if(!shared || now<shared->heartbeat+100) return;
    shared->heartbeat=now;
    if(shared->action==1 && InterlockedCompareExchange(&shared->action,2,1)==1){
        Result result=BadRequest;
        if(!verified) result=Unsupported;
        else if(shared->lease>=now && shared->lease<=now+10000 && shared->ticket!=ticket)
            result=request();
        InterlockedExchange(&shared->status,result);
        InterlockedExchange(&shared->action,0);
    }else if(shared->action==3 && InterlockedCompareExchange(&shared->action,2,3)==3){
        if(verified && !launch.slot.empty() && shared->ticket==ticket &&
           shared->lease>=now && shared->lease<=now+10000 &&
           (shared->status==Live || shared->status==Lobby || shared->status==Finished ||
            (shared->status==Loaded && !launch.flags))) {
            launch.result.assign(shared->result,sizeof shared->result);
            launch.since=now;
            report(Returning,"Returning to the main menu");
        }else report(BadRequest,"No active campaign");
        InterlockedExchange(&shared->action,0);
    }else if(!shared->action && verified) advance(now);
}

void start(HWND window) {
    wchar_t exe[1024]{};
    if(!GetModuleFileNameW(nullptr,exe,1024) ||
       _wcsicmp(fs::path(exe).filename().c_str(),L"call_to_arms.exe")!=0) return;
    const auto pid=GetCurrentProcessId();
    const std::wstring key=L"Local\\JointCommand.GOH.3."+std::to_wstring(pid);
    auto h=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Channel),key.c_str());
    if(!h) return;
    if(GetLastError()!=ERROR_ALREADY_EXISTS)
        shared=static_cast<Channel*>(MapViewOfFile(h,FILE_MAP_WRITE,0,0,sizeof(Channel)));
    if(!shared){CloseHandle(h); return;}
    // The view keeps the memory alive, but Windows removes the name when
    // the last handle closes. Keep it open for the game process lifetime.
    mapping=h;
    mainWindow=window;
    shared->pid=pid;
    shared->thread=GetCurrentThreadId();
    shared->window_thread=GetWindowThreadProcessId(window,nullptr);
    verified=digest(exe)==supported;
    if(!verified) shared->status=Unsupported;
    else if(shared->thread!=shared->window_thread) shared->status=WrongThread;
    shared->heartbeat=GetTickCount64();
    InterlockedExchange(reinterpret_cast<volatile LONG*>(&shared->magic),0x31434a47);
}
}

void joint_frame(HWND window) noexcept {
    static std::atomic_flag busy=ATOMIC_FLAG_INIT;
    static bool initialized=false;
    if(!window || busy.test_and_set()) return;
    try {
        if(!initialized) {
            DWORD pid=0;
            RECT r{};
            if(GetWindowThreadProcessId(window,&pid) && pid==GetCurrentProcessId() &&
               GetClientRect(window,&r) && r.right>=640 && r.bottom>=360){
                initialized=true;
                start(window);
            }
        }
        if(shared && window==mainWindow && shared->thread==GetCurrentThreadId() &&
           shared->thread==shared->window_thread) tick();
    } catch(...) {
        launch={};
        if(shared){shared->status=Unexpected; shared->action=0;}
    }
    busy.clear();
}
