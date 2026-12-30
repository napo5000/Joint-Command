#pragma once
#include <windows.h>
#include <cstdint>
#include <string>
#include <type_traits>

// GOH 1.069.0 x64 only. The bridge checks the full image on disk before
// enabling callbacks. No modification of executable code or game data.
namespace goh {
using Ptr=void*;
inline const uintptr_t image = reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr));

template<class Fn> Fn method(uintptr_t rva) {
    return reinterpret_cast<Fn>(image+rva);
}
template<class T> T field(Ptr object, size_t offset) {
    return *reinterpret_cast<const T*>(static_cast<const unsigned char*>(object)+offset);
}

static_assert(sizeof(std::string)==32 && sizeof(void*)==8);
enum Result : LONG {
    Idle=0, Loading=1, Loaded=2, Map=3, Lobby=4, Live=5, Submitting=6, Cancelled=7,
    Finished=8, Returning=9, Menu=10,
    Unsupported=-1, BadRequest=-2, WrongScreen=-3, Changed=-4, Missing=-5,
    Incompatible=-6, Unexpected=-7, WrongThread=-8, Ambiguous=-9,
    Stopped=-10, Handoff=-11
};

inline bool is(Ptr object, uintptr_t table) {
    return object && field<uintptr_t>(object,0)==image+table;
}

inline Ptr currentPage() {
    auto gui=method<Ptr(*)()>(0x171ae0)();
    return gui ? method<Ptr(*)(Ptr)>(0x34a330)(gui) : nullptr;
}

inline bool enabled(Ptr control) {
    return control && (field<unsigned>(control,0x48)&6)==6;
}

inline bool campaignPage(Ptr page) {
    return is(page,0x103e4c0) && field<Ptr>(page,0x438) &&
        field<uintptr_t>(page,0x28)==image+0x103e5a8;
}

inline bool cooperative(Ptr page) {
    return field<unsigned char>(page,0x4e8)==1;
}

inline bool openPicker(Ptr page) {
    if(!campaignPage(page) || !enabled(field<Ptr>(page,0x488))) return false;
    if(!cooperative(page)){
        // DynamicCampaign's own co-op command and normal refresh path.
        if(!enabled(field<Ptr>(page,0x468))) return false;
        struct Command {uintptr_t source; unsigned id; unsigned pad; Ptr sender;};
        Command toggle{0,0x19,0,field<Ptr>(page,0x468)};
        method<void(*)(Ptr,const Command&)>(0x184f60)(static_cast<char*>(page)+0x28,toggle);
    }
    if(currentPage()!=page || !cooperative(page)) return false;
    method<void(*)(Ptr)>(0x113d10)(field<Ptr>(page,0x438));
    return true;
}

inline Ptr picker(Ptr page,Ptr campaign) {
    if(!is(page,0x1049630)) return nullptr;
    auto map=field<Ptr>(page,0x1c8);
    return is(map,0x1028270) && field<Ptr>(map,0x1d0)==campaign ? map : nullptr;
}

// Register one listener on this popup's Confirm control via GEM's own
// notification list. Its weak links are maintained and released by GEM.
// A default point, hover, changed highlight or closing X is not a confirmation.
struct Confirmation {
    struct Notification {int64_t event; int command,active; Ptr sender;};
    using Callback=void(*)(Confirmation*,const Notification&);
    Callback *interfaceTable=nullptr;
    uintptr_t reserved[2]{};
    Ptr weakLinks=nullptr;
    unsigned lock=0;
    Ptr sender=nullptr;
    bool confirmed=false;

    static void receive(Confirmation *self,const Notification &n) noexcept {
        if(self->sender && n.sender==self->sender && n.event==7 && n.command==8)
            self->confirmed=true;
    }
    bool listen(Ptr map) {
        auto button=field<Ptr>(map,0x238);
        if(!button) return false;
        if(sender==button) return true;
        if(sender || weakLinks) return false;
        static Callback table[0x110/sizeof(Callback)+1]{};
        table[0x110/sizeof(Callback)]=receive;
        interfaceTable=table;
        sender=button;
        method<void(*)(Ptr,Confirmation*,int,int)>(0xac2c50)(button,this,7,8);
        return weakLinks!=nullptr;
    }
    void reset() {sender=nullptr;confirmed=false;}
};
static_assert(offsetof(Confirmation,weakLinks)==0x18 && offsetof(Confirmation,lock)==0x20);

inline bool submitLocation(Ptr page,Ptr view) {
    if(!campaignPage(page) || !cooperative(page) || field<Ptr>(page,0x438)!=view ||
       !enabled(field<Ptr>(page,0x498))) return false;
    // Conquest's own Start routine performs validation, saves the selection,
    // and opens the co-op room. It does not launch the room's battle.
    method<void(*)(Ptr)>(0x186280)(page);
    return true;
}

// Close the same top page as GUI's normal close command. Only a finished,
// clean Conquest page stacked above Home is eligible, never a live match,
// result dialog, an unsaved edit, or the Steam session itself.
inline bool returnHome(Ptr page) {
    if(!campaignPage(page) || enabled(field<Ptr>(page,0x478))) return false;
    auto gui=method<Ptr(*)()>(0x171ae0)();
    auto base=field<Ptr*>(gui,0x30), end=field<Ptr*>(gui,0x38);
    if(!base || end-base!=2 || base[1]!=page || !is(base[0],0x107b420)) return false;
    method<void(*)(Ptr,Ptr,bool,bool)>(0x349ed0)(gui,page,true,false);
    return true;
}

// Same browser as the Conquest load page. Avoid Continue, whose parameter
// comes from the newest entry instead of the named save.
inline Result load(const std::string& slot) {
    if(!is(currentPage(),0x107b420)) return WrongScreen;
    auto browser=method<Ptr(*)()>(0x119110)();
    if (!browser) return Missing;
    method<void(*)(Ptr)>(0xd6b60)(browser);
    auto file=method<Ptr(*)(Ptr,const std::string&)>(0xd6190)(browser,slot);
    if (!file) return Missing;
    auto vtable=field<Ptr>(file,0);
    const auto check=field<int(*)(Ptr)>(vtable,0x28);
    if (reinterpret_cast<uintptr_t>(check)!=image+0xf7d50 || check(file)!=0)
        return Incompatible;
    // Queue GOH's page loader with a copy of the verified slot key.
    method<void(*)(const std::string&)>(0x184100)(slot);
    return Loading;
}
}
