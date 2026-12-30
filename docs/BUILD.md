# Build Joint Command Online

For a ready-to-play copy, [download the Windows ZIP](https://github.com/napo5000/Joint-Command/releases/latest/download/Joint-Command-Online.zip).

## Windows build

Use 64-bit Python 3.12 with Tk and PowerShell. From the repository root, run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\build.ps1 -Python .\.venv\Scripts\python.exe
```

The build produces `out\dist\Joint Command Online.exe` and `out\dist\Joint-Command-Online.zip`. The ZIP includes the executable, offline instructions, optional tools and runtime notices. Keep this asset name when creating a GitHub release so the download link continues to work.

The app embeds the DLL in [Runtime](../Runtime), the campaign names and the five images used by [pack_views.py](../src/pack_views.py). The build checks the DLL against [the pinned hash](../src/native_release.py). To compile the DLL yourself, follow the [native build instructions](../native/README.md) first. They include the ReShade revision and C++ tests.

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

The sandbox uses temporary campaigns. **Open GOH** exports a test campaign to your game profile. For automated checks of the packaged app, use these flags on a PC with the supported game installed.

```powershell
$exe = Resolve-Path '.\out\dist\Joint Command Online.exe'
foreach ($flags in '--smoke', '--host-smoke', '--campaign-smoke', '--party-smoke',
                   '--builder-smoke', '--offline-smoke', '--offline-smoke --viewer-smoke', '--sandbox-smoke') {
    $process = Start-Process -FilePath $exe -ArgumentList $flags -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode) { throw "Failed $flags" }
}
```

The local checks simulate player connections. Verify Steam invitations, unit ownership and battle results on separate PCs before relying on a new game build.
