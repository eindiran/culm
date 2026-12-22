+++
id = "orcaslicer-install-layout-on-windows"
topic = "Where OrcaSlicer is installed on Windows"
confidence = "medium"
recheck = 'On Windows: dir "%ProgramFiles%\OrcaSlicer\orca-slicer.exe" "%ProgramFiles%\OrcaSlicer\resources\profiles" "%APPDATA%\OrcaSlicer\user"'

[[stem]]
provenance = "command"
run = "gh api -H 'Accept: application/vnd.github.raw' 'repos/OrcaSlicer/OrcaSlicer/contents/src/CMakeLists.txt?ref=dfc60440986cab7b407261485df24e4a9a746ca5' | grep -F 'OUTPUT_NAME \"orca-slicer\"'"
output = '''
    set_target_properties(OrcaSlicer PROPERTIES OUTPUT_NAME "orca-slicer")
        OUTPUT_NAME "orca-slicer"
'''
observed = "2026-12-22"
expires = "2031-12-22"

[[stem]]
provenance = "command"
run = "gh api -H 'Accept: application/vnd.github.raw' 'repos/OrcaSlicer/OrcaSlicer/contents/CMakeLists.txt?ref=dfc60440986cab7b407261485df24e4a9a746ca5' | grep -E 'DESTINATION \"\\./resources\"|CPACK_PACKAGE_NAME \"|CPACK_PACKAGE_INSTALL_DIRECTORY'"
output = '''
    install(DIRECTORY "${SLIC3R_RESOURCES_DIR}/" DESTINATION "./resources")
set (CPACK_PACKAGE_NAME "OrcaSlicer")
set (CPACK_PACKAGE_INSTALL_DIRECTORY ${CPACK_PACKAGE_NAME})
'''
observed = "2026-12-22"
expires = "2031-12-22"

[[stem]]
provenance = "post"
url = "https://github.com/OrcaSlicer/OrcaSlicer/issues/18296"
quote = 'Downloader registration: Path of binary: C:\Program Files\OrcaSlicer\orca-slicer.exe'
observed = "2026-12-22"
expires = "2027-01-21"

[[stem]]
provenance = "post"
url = "https://github.com/OrcaSlicer/OrcaSlicer/issues/12275"
quote = 'AppData\Roaming\OrcaSlicer\user\default\machine'
observed = "2026-12-22"
expires = "2027-01-21"
+++

On Windows, OrcaSlicer is installed in `C:\Program Files\OrcaSlicer` as
`orca-slicer.exe`, with its presets under `resources\profiles` beside it. The presets a
user saves are under `%APPDATA%\OrcaSlicer\user`. `culm.apps.orca` takes these as the
defaults on Windows.

Medium: the executable's name, the resources directory and the installer's directory
name are from OrcaSlicer's build files at one commit, and the two full paths from the
logs in users' reports.
