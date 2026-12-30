// Single built-in ReShade add-on. No effect runtime or external add-on discovery.
#include "addon_manager.hpp"
#include "runtime_manager.hpp"
#include <windows.h>
#include <filesystem>
#include <mutex>

// Shared by DXGI factory and adapter, normally defined in the D3D12 entry point.
std::recursive_mutex g_dxgi_adapter_mutex;
void joint_frame(HWND window) noexcept;

namespace reshade {
bool addon_all_loaded = true;
std::vector<void *> addon_event_list[static_cast<unsigned>(addon_event::max)];
std::vector<addon_info> addon_loaded_info;
thread_local const addon_info *addon_current = nullptr;
static void present(api::command_queue *, api::swapchain *chain) {
    if (chain && chain->get_device()->get_api()==api::device_api::d3d11)
        joint_frame(static_cast<HWND>(chain->get_hwnd()));
}
void load_addons() {
    static std::once_flag once;
    std::call_once(once, [] {
        addon_event_traits<addon_event::finish_present>::decl cb=&present;
        addon_event_list[static_cast<unsigned>(addon_event::finish_present)].push_back(reinterpret_cast<void*>(cb));
    });
}
void unload_addons() {}
bool has_loaded_addons() {return false;}
addon_info *find_addon(const void *) {return nullptr;}
void create_effect_runtime(api::swapchain *, api::command_queue *, bool) {}
void destroy_effect_runtime(api::swapchain *) {}
void init_effect_runtime(api::swapchain *) {}
void reset_effect_runtime(api::swapchain *) {}
void present_effect_runtime(api::swapchain *) {}
}

bool resolve_path(std::filesystem::path &path, std::error_code &ec, const std::filesystem::path &base) {
    if (path.empty()) return false;
    path=std::filesystem::canonical(base/path,ec);
    return !ec;
}
