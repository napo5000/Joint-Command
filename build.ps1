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
    $version = & $pythonPath -B src/app_version.py
    if ($LASTEXITCODE -or $version -notmatch '^\d+\.\d+$') {
        throw "Invalid release number in src/app_version.py"
    }
    Write-Output "Building Joint Command $version"
    $runtime = "Runtime\JointCommandRuntime.dll"
    $hash = (Get-FileHash -LiteralPath $runtime -Algorithm SHA256).Hash.ToLowerInvariant()
    if ((Get-Content -LiteralPath "src\native_release.py" -Raw) -notmatch "RUNTIME_HASH='$hash'") {
        throw "Runtime DLL does not match src/native_release.py. See native/README.md."
    }

    & $pythonPath -B src/pack_views.py $views
    if ($LASTEXITCODE) { throw "Could not prepare army views" }
    # Windows requires four integers, but the display strings keep leading zeros.
    $numbers = [version]$version
    $fixed = "($($numbers.Major), $($numbers.Minor), 0, 0)"
    $metadata = Join-Path $work "version.txt"
    @"
VSVersionInfo(
    ffi=FixedFileInfo(filevers=$fixed, prodvers=$fixed, fileType=1),
    kids=[
        StringFileInfo([StringTable('040904B0', [
            StringStruct('ProductName', 'Joint Command'),
            StringStruct('FileDescription', 'Joint Command $version'),
            StringStruct('OriginalFilename', 'Joint Command.exe'),
            StringStruct('FileVersion', '$version'),
            StringStruct('ProductVersion', '$version')
        ])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])
    ])
"@ | Set-Content -LiteralPath $metadata -Encoding Ascii
    $options = @(
        "--onefile", "--windowed", "--noconfirm", "--log-level", "WARN",
        "--name", "Joint Command", "--icon", (Resolve-Path "joint_command.ico").Path,
        "--version-file", $metadata,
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
    $details = (Get-Item -LiteralPath "$dist\Joint Command.exe").VersionInfo
    if ($details.ProductVersion -ne $version -or $details.FileVersion -ne $version) {
        throw "Windows version information does not match Joint Command $version."
    }

    # Ship only the launcher, player instructions, optional tools and notices.
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $guide = Join-Path $work "Start here.txt"
    $instructions = [IO.File]::ReadAllText("$PSScriptRoot\docs\Start here.txt")
    [IO.File]::WriteAllText($guide, ($instructions -replace '^JOINT COMMAND\b', "JOINT COMMAND $version"))
    $files = [ordered]@{
        "Joint Command.exe" = "$dist\Joint Command.exe"
        "Start here.txt" = $guide
        "Tools/THIRD-PARTY.txt" = "Runtime\THIRD-PARTY.txt"
    }
    foreach ($name in "Install host runtime", "Remove host runtime", "Lobby demo", "UI Sandbox") {
        $files["Tools/$name.cmd"] = "Tools\$name.cmd"
    }
    $zip = Join-Path $dist "Joint-Command-$version.zip"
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
