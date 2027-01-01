# Joint Command host runtime

This is a Windows x64, Direct3D 11 integration for one tested GOH 1.069.0 executable. It uses [ReShade 6.9.1](https://github.com/crosire/reshade/tree/v6.9.1) as a source dependency. The build registers one built-in frame callback. It has no effect pipeline, settings UI, external add-on discovery, keyboard shortcuts or simulated input. The game's executable and Steam settings remain unchanged.

## Build

Use Visual Studio 2022 C++ Build Tools with the Windows SDK, CMake 3.23 or newer, Python 3 and Git. From the Joint Command project root, use a separate build directory.

```powershell
git clone --branch v6.9.1 --depth 1 https://github.com/crosire/reshade.git ../jc-reshade
git -C ../jc-reshade submodule update --init --depth 1 --jobs 5
cmake -S native -B ../jc-native-build -G "Visual Studio 17 2022" -A x64 "-DRESHADE=$((Resolve-Path ../jc-reshade).Path)"
cmake --build ../jc-native-build --config Release --parallel 4
ctest --test-dir ../jc-native-build -C Release --output-on-failure
```

`profile_reshade.py` checks for upstream revision `564c6c1b0c5fe5861ce3adc3ce8573ef9ecd492a` and generates the reduced configuration in the build tree. The DXGI code shares COM declarations with other Direct3D backends. Only the Direct3D 11 present callback runs Joint Command. Keep the license notices in `Runtime/THIRD-PARTY.txt` with the binary.

For a new local build, set `RUNTIME_HASH` in `src/native_release.py` to the lowercase SHA-256 of `../jc-native-build/Release/JointCommandRuntime.dll`, copy that exact DLL to `Runtime`, then rebuild the Python app. Automatic replacement accepts only known, pinned Joint Command runtimes. Remove other versions with their matching package before upgrading. The installer deliberately declines other graphics add-ons and unknown DLLs. Run build.ps1 with -Output pointing to a dedicated build directory to embed Runtime in the EXE. Normal startup provisions both components on either PC. All players need matching enabled content.

## Scope and verification

* **Settings** stores the three host choices in the local Joint Command folder. Each launch snapshots the choices. With automatic loading off, the bridge waits for the correct profile, campaign and save digest. With map automation off, it waits for the host to open the co-op lobby without opening or submitting the map. With **Auto Steam invites** off, the app passes zero invitation IDs for every seat. All three options preserve squad registrations. Uninstall removes recognized local components and persists until Reinstall.
* Both sides of the bridge check the game binary. The installer uses an exclusive file creation in the game's x64 directory. Exit GOH before installing or removing it.
* A local host action starts a short, renewed request tied to one process, profile, save digest, campaign and team. Closing Joint Command or losing the connection withdraws the request. A network peer cannot select the host's launch path or call game functions through this interface.
* The game checks the Conquest browser for the requested save. Its map picker must report a real Confirm before the lobby Start command. The host launches the match.
* The bridge subscribes before opening the map picker. It checks Steam lobby entry, fresh lobby data and the host's current GoH lobby, then verifies ownership, membership and each friend's identity. A new Steam join string can also be used after five seconds. It only requests invites while the co-op lobby is visible. Steam rejections get up to two retries after two and four seconds. An accepted request or existing member ends that player's attempts. After 45 seconds the bridge reports which players still need manual invites.
* On Windows the Steamworks callback base must keep both Run overloads in declaration order. The native invite test exercises dispatch through this interface with simulated Steam responses. Confirm receipt with a real friend when testing a release.
* The transfer planner acts only on this round's marked ally units and one to three matching teammates. Each seat has its own markers and transfer confirmations. A missing, extra, duplicated or changed name blocks automatic handoff. The observed game owner confirms the transfer. A display name alone does not verify a Steam account. Use a private session with trusted players.
* The app watches for a fresh multiplayer battle, stop and scoreboard in the local GoH log. It clicks a single recognized Exit button only while GoH is in front. The bridge returns a clean campaign page to Home. Unknown layouts and unsaved edits need manual navigation. Before replacing the combined slot, the app checks the completed campaign and original profile and saves each player's result for delivery.
* Recheck native integration after game updates. The standalone C++ tests cover group selection and acknowledgement logic. A real battle with each party size is needed to verify the live transfer and final mission records on each game build.
