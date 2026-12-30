#pragma once

// The lower four bits still describe the original launch and deployment mode.
// Older runtimes reject the new options instead of ignoring a manual choice.
namespace navigation {
constexpr unsigned manualLoad=16, manualMap=32;
constexpr bool valid(unsigned flags) {
    const auto mode=flags & ~(manualLoad|manualMap);
    return !flags || mode==1 || mode==3 || mode==7 || mode==11 || mode==15;
}
constexpr bool loadSave(unsigned flags) {return !(flags & manualLoad);}
constexpr bool openMap(unsigned flags) {return (flags & 1) && !(flags & manualMap);}
}
