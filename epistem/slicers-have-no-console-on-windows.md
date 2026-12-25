+++
id = "slicers-have-no-console-on-windows"
topic = "Bambu Studio and OrcaSlicer on Windows are built without a console"
confidence = "medium"
recheck = 'On Windows, in PowerShell: & "$env:ProgramFiles\Bambu Studio\bambu-studio.exe" --help prints nothing, and the same with | Out-String prints the help. The same for orca-slicer.exe'

[[stem]]
provenance = "command"
run = "gh api -H 'Accept: application/vnd.github.raw' 'repos/bambulab/BambuStudio/contents/src/CMakeLists.txt?ref=9d78c04efd9d0bb9354c1b7ee547a291c5d9f50e' | grep -E 'add_executable\\(BambuStudio_app_gui|SLIC3R_WRAPPER_NOCONSOLE'"
output = '''
    add_executable(BambuStudio_app_gui WIN32 BambuStudio_app_msvc.cpp ${CMAKE_CURRENT_BINARY_DIR}/BambuStudio.rc)
    target_compile_definitions(BambuStudio_app_gui PRIVATE -DSLIC3R_WRAPPER_NOCONSOLE)
'''
observed = "2026-12-22"
expires = "2031-12-22"

[[stem]]
provenance = "command"
run = "gh api -H 'Accept: application/vnd.github.raw' 'repos/OrcaSlicer/OrcaSlicer/contents/src/CMakeLists.txt?ref=dfc60440986cab7b407261485df24e4a9a746ca5' | grep -E 'add_executable\\(OrcaSlicer_app_gui|SLIC3R_WRAPPER_NOCONSOLE'"
output = '''
    add_executable(OrcaSlicer_app_gui WIN32 OrcaSlicer_app_msvc.cpp ${CMAKE_CURRENT_BINARY_DIR}/OrcaSlicer.rc)
    target_compile_definitions(OrcaSlicer_app_gui PRIVATE "$<$<NOT:$<CONFIG:RelWithDebInfo>>:SLIC3R_WRAPPER_NOCONSOLE>")
'''
observed = "2026-12-22"
expires = "2031-12-22"

[[stem]]
provenance = "post"
url = "https://github.com/bambulab/BambuStudio/issues/6527"
quote = "The terminal is no giving any output for help command or debug"
observed = "2026-12-22"
expires = "2027-01-21"

[[stem]]
provenance = "post"
url = "https://github.com/bambulab/BambuStudio/issues/6527#issuecomment-2841537169"
quote = "This is just an issue of output redirection."
observed = "2026-12-22"
expires = "2027-01-21"

[[stem]]
provenance = "post"
url = "https://github.com/OrcaSlicer/OrcaSlicer/releases/tag/v2.4.0-beta"
quote = "This is especially useful on Windows, where the windowed build provides no console"
observed = "2026-12-22"
expires = "2027-01-21"

[[stem]]
provenance = "source"
path = "src/culm/presets.py"
quote = '''
        return subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_s,
            check=False,
            cwd=workdir,
        )
'''
+++

On Windows, `bambu-studio.exe` and `orca-slicer.exe` are windowed programs: CMake builds
each with `WIN32` and `SLIC3R_WRAPPER_NOCONSOLE`, and neither slicer has a console
build. Started from PowerShell or cmd they print nothing, `--help` included. Their
output arrives when standard output is redirected. `culm slice` starts a slicer with its
output on pipes.

Medium: the build flags are from each slicer's build files at one commit, and the
behavior from a report on Bambu Studio's tracker that a Bambu developer answered and
from OrcaSlicer's release notes.
