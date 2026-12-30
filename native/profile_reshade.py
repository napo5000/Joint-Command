"""Generate a headless, fixed add-on profile from an unmodified upstream ReShade tree."""
from pathlib import Path
from subprocess import check_output
import sys

ROOT=Path(sys.argv[1]).resolve()
OUT=Path(sys.argv[2]).resolve()
REVISION='564c6c1b0c5fe5861ce3adc3ce8573ef9ecd492a'
if check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()!=REVISION:
    raise SystemExit('Expected crosire/reshade v6.9.1')

def emit(name,data):
    path=OUT/name
    if not path.exists() or path.read_text('utf8')!=data:
        path.write_text(data,'utf8')

# Retain upstream's DirectX 11 and DXGI registration. Exclude input, networking,
# proxy chaining, external add-ons, optional graphics backends and the shader UI.
main=(ROOT/'source/dll_main.cpp').read_text('utf8')
begin=main.index('\t\t\t// Register modules to hook')
end=main.index('\n\t\t}\n\t\tbreak;\n\tcase DLL_PROCESS_DETACH:',begin)
# Omit user-configurable logging, exception dumps and loader options. Keep
# upstream's check for a conflicting ReShade installation.
check=main.index('\t\t\t// Check if another ReShade instance')
head=(main[:main.index('\t\t\tconst std::filesystem::path module_name =')]+
      '\t\t\tg_reshade_base_path = g_reshade_dll_path.parent_path();\n'+
      main[check:main.index('#ifndef NDEBUG',check)])
dx=main[begin:end]
lines=[line.strip() for line in dx.splitlines()
       if 'hooks::register_module(get_target_path(' in line
       and ('L"d3d11.dll"' in line or 'L"dxgi.dll"' in line)]
if len(lines)!=2:
    raise ValueError('Unexpected upstream DirectX configuration')
direct='''\t\t\tif (_wcsicmp(g_target_executable_path.filename().c_str(), L"call_to_arms.exe") == 0)
\t\t\t\treshade::hooks::register_module(get_system_path() / L"d3d11.dll");
\t\t\treshade::hooks::register_module(get_system_path() / L"dxgi.dll");'''
emit('dll_main.cpp',head+direct+main[end:])
exports=(ROOT/'res/exports.def').read_text('utf8')
active=False
out=['EXPORTS']
for line in exports.splitlines():
    if line.strip().startswith(';'):
        active=line.strip().startswith(('; dxgi.dll','; d3d11.dll'))
    if active and 'On12' not in line:
        out.append(line)
emit('exports.def','\n'.join(out)+'\n')
emit('version.h','#define VERSION_STRING_FILE "6.9.1.0"\n#define VERSION_STRING_PRODUCT "6.9.1"\n')
