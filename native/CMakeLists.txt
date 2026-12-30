cmake_minimum_required(VERSION 3.23)
project(JointCommand LANGUAGES C CXX)
if(NOT WIN32 OR NOT MSVC OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
  message(FATAL_ERROR "Use a 64-bit MSVC toolchain")
endif()
set(CMAKE_MSVC_RUNTIME_LIBRARY MultiThreaded)
set(CMAKE_CXX_STANDARD 17)
find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(RESHADE "" CACHE PATH "ReShade source at v6.9.1")
execute_process(COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/profile_reshade.py"
    "${RESHADE}" "${CMAKE_CURRENT_BINARY_DIR}" COMMAND_ERROR_IS_FATAL ANY)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS profile_reshade.py)
set(src "${RESHADE}/source")
set(deps "${RESHADE}/deps")
add_library(MinHook STATIC
  "${deps}/minhook/src/buffer.c" "${deps}/minhook/src/hook.c"
  "${deps}/minhook/src/trampoline.c" "${deps}/minhook/src/hde/hde64.c")
target_include_directories(MinHook PUBLIC "${deps}/minhook/include")
# DXGI's swap chain implementation shares types with the adjacent D3D backends.
file(GLOB shared_dxgi "${src}/dxgi/*.cpp" "${src}/d3d11/*.cpp" "${src}/d3d10/*.cpp" "${src}/d3d12/*.cpp")
list(FILTER shared_dxgi EXCLUDE REGEX "/(d3d10|d3d12|d3d11on12|d3d12on7)\\.cpp$")
add_library(JointCommandRuntime SHARED
  ${shared_dxgi}
  "${src}/dll_log.cpp" "${src}/dll_resources.cpp" "${src}/ini_file.cpp" "${src}/platform_utils_windows.cpp"
  "${src}/hook.cpp" "${src}/hook_manager.cpp"
  "${CMAKE_CURRENT_BINARY_DIR}/dll_main.cpp" "${CMAKE_CURRENT_BINARY_DIR}/exports.def"
  builtin.cpp bridge.cpp)
target_include_directories(JointCommandRuntime PRIVATE "${src}" "${RESHADE}/include" "${RESHADE}/res"
  "${CMAKE_CURRENT_BINARY_DIR}" "${deps}/utfcpp/source" "${deps}/d3d12/include/directx"
  "${deps}/d3d12on7/include" "${deps}/d3d911on12/include")
target_compile_definitions(JointCommandRuntime PRIVATE RESHADE_ADDON=2 NDEBUG WIN32_LEAN_AND_MEAN
    NOMINMAX _UNICODE UNICODE _GDI32_ _SILENCE_ALL_CXX17_DEPRECATION_WARNINGS)
target_compile_options(JointCommandRuntime PRIVATE /utf-8 /Gy /GF /GR- /MP4)
target_link_options(JointCommandRuntime PRIVATE /OPT:REF /OPT:ICF)
target_link_libraries(JointCommandRuntime PRIVATE MinHook dxguid shlwapi version winmm bcrypt)

include(CTest)
if(BUILD_TESTING)
  add_executable(test_assignments test_assignments.cpp)
  target_compile_definitions(test_assignments PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
  target_compile_options(test_assignments PRIVATE /utf-8)
  add_test(NAME assignments COMMAND test_assignments)
  add_executable(test_invites test_invites.cpp)
  add_test(NAME steam_invites COMMAND test_invites)
endif()
