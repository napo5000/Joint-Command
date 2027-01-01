# Build Joint Command

For a ready-to-play copy, [download the Windows ZIP](https://github.com/napo5000/Joint-Command/releases/download/v1.19/Joint-Command-1.19.zip).

## Windows build

Use 64-bit Python 3.12 with Tk and PowerShell. From the repository root, run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\build.ps1 -Python .\.venv\Scripts\python.exe
```

Before each release, update `VERSION` in [app_version.py](../src/app_version.py). The build uses that exact label in window titles, Windows file properties, the offline guide and the ZIP filename.

The build produces `out\dist\Joint Command.exe` and a versioned download such as `out\dist\Joint-Command-1.01.zip`. The executable keeps its name so the tools inside the ZIP can launch it. When publishing, link the download buttons to the versioned asset and keep a copy named `Joint-Command.zip` for existing links.

The app embeds the DLL in [Runtime](../Runtime) and the campaign names. Resource icons, unit cards and 3D previews come from the player's installed game and active mods. The build checks the DLL against [the pinned hash](../src/native_release.py). To compile the DLL yourself, follow the [native build instructions](../native/README.md) first. They include the ReShade revision and C++ tests.

## Run and test

The entry point is [src/manager.py](../src/manager.py). Normal startup installs the game integration. Use the following commands for tests and a local sandbox that skips installation. Some tests and the sandbox read installed Steam game assets.

```powershell
Push-Location src
try {
    ..\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
} finally {
    Pop-Location
}
.\.venv\Scripts\python.exe -B src\manager.py --sandbox
```

Press **F8** in Joint Command, choose **2**, **3** or **4 players**, then select **Create sample lobby → Connect allies**. Switch windows with **Host** and **P2–P4**. Build each army yourself or use **Ready allies** and **Ready host**. Select **Simulate load → Finish battle** to check the separate results. The sandbox reads the active GoH mods and uses temporary profiles. **Open GOH** exports a real test campaign to your game profile.

For automated checks of the packaged app, use these flags on a PC with the supported game installed.

```powershell
$exe = Resolve-Path '.\out\dist\Joint Command.exe'
foreach ($flags in '--smoke', '--host-smoke', '--campaign-smoke', '--party-smoke',
                   '--builder-smoke', '--offline-smoke', '--offline-smoke --viewer-smoke', '--sandbox-smoke') {
    $process = Start-Process -FilePath $exe -ArgumentList $flags -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode) { throw "Failed $flags" }
}
```

The local checks simulate player connections. Verify Steam invitations, unit ownership and battle results on separate PCs before relying on a new game build.
