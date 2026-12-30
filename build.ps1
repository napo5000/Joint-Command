param(
    [string]$Output = "$PSScriptRoot\out",
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$work = [IO.Path]::GetFullPath($Output)
$pythonPath = (Get-Command $Python -CommandType Application).Source
$previousCache = $env:PYINSTALLER_CONFIG_DIR
Push-Location $PSScriptRoot
try {
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $work "cache"
    $views = Join-Path $work "builder-views"
    $dist = Join-Path $work "dist"
    $runtime = "Runtime\JointCommandRuntime.dll"
    $hash = (Get-FileHash -LiteralPath $runtime -Algorithm SHA256).Hash.ToLowerInvariant()
    if ((Get-Content -LiteralPath "src\native_release.py" -Raw) -notmatch "RUNTIME_HASH='$hash'") {
        throw "Runtime DLL does not match src/native_release.py. See native/README.md."
    }

    & $pythonPath -B src/pack_views.py $views
    if ($LASTEXITCODE) { throw "Could not prepare army views" }
    $options = @(
        "--onefile", "--windowed", "--noconfirm", "--log-level", "WARN",
        "--name", "Joint Command Online", "--icon", (Resolve-Path "joint_command.ico").Path,
        "--workpath", "$work\build", "--distpath", $dist, "--specpath", $work,
        "--add-data", "$PSScriptRoot\src\campaign_names.txt;.",
        "--add-data", "$PSScriptRoot\$runtime;Runtime",
        "--add-data", "$PSScriptRoot\Runtime\THIRD-PARTY.txt;Runtime",
        "--add-data", "$views;GOH_References/Screenshots/packed",
        "--exclude-module", "winrt", "--exclude-module", "cv2",
        "--exclude-module", "handoff", "--exclude-module", "transfer",
        "--collect-all", "glcontext", "--collect-all", "moderngl", "--collect-all", "_soundfile_data",
        "$PSScriptRoot\src\manager.py"
    )
    & $pythonPath -B -m PyInstaller @options
    if ($LASTEXITCODE) { throw "PyInstaller failed" }

    # Ship only the launcher, player instructions, optional tools and notices.
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $files = [ordered]@{
        "Joint Command Online.exe" = "$dist\Joint Command Online.exe"
        "Start here.txt" = "docs\Start here.txt"
        "Tools/THIRD-PARTY.txt" = "Runtime\THIRD-PARTY.txt"
    }
    foreach ($name in "Install host runtime", "Remove host runtime", "Lobby demo", "UI Sandbox") {
        $files["Tools/$name.cmd"] = "Tools\$name.cmd"
    }
    $zip = Join-Path $dist "Joint-Command-Online.zip"
    $tmp = "$zip.tmp"
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp }
    $archive = [IO.Compression.ZipFile]::Open($tmp, "Create")
    try {
        foreach ($entry in $files.GetEnumerator()) {
            $file = (Resolve-Path -LiteralPath $entry.Value).Path
            [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $file, $entry.Key) | Out-Null
        }
    } finally {
        $archive.Dispose()
    }
    Move-Item -LiteralPath $tmp -Destination $zip -Force
    Write-Output "Player download ready at $zip"
} finally {
    $env:PYINSTALLER_CONFIG_DIR = $previousCache
    Pop-Location
}
