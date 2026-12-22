+++
id = "bambu-studio-install-layout-on-windows"
topic = "Where Bambu Studio is installed on Windows"
confidence = "medium"
recheck = 'On Windows: dir "%ProgramFiles%\Bambu Studio\bambu-studio.exe" "%ProgramFiles%\Bambu Studio\resources\profiles\BBL.json" "%ProgramFiles%\Bambu Studio\resources\cert\printer.cer" "%APPDATA%\BambuStudio\user"'

[[stem]]
provenance = "command"
run = "gh api -H 'Accept: application/vnd.github.raw' 'repos/bambulab/BambuStudio/contents/src/CMakeLists.txt?ref=9d78c04efd9d0bb9354c1b7ee547a291c5d9f50e' | grep -F 'BambuStudio_app_gui PROPERTIES OUTPUT_NAME'"
output = '''
    set_target_properties(BambuStudio_app_gui PROPERTIES OUTPUT_NAME "bambu-studio")
'''
observed = "2026-12-22"
expires = "2031-12-22"

[[stem]]
provenance = "command"
run = "gh api -H 'Accept: application/vnd.github.raw' 'repos/bambulab/BambuStudio/contents/CMakeLists.txt?ref=9d78c04efd9d0bb9354c1b7ee547a291c5d9f50e' | grep -A1 -E '^if \\(WIN32\\)$' | grep -B1 -F SLIC3R_RESOURCES_DIR"
output = '''
if (WIN32)
    install(DIRECTORY "${SLIC3R_RESOURCES_DIR}/" DESTINATION "${CMAKE_INSTALL_PREFIX}/resources")
'''
observed = "2026-12-22"
expires = "2031-12-22"

[[stem]]
provenance = "command"
run = "gh api 'repos/bambulab/BambuStudio/contents/resources/cert?ref=9d78c04efd9d0bb9354c1b7ee547a291c5d9f50e' --jq '.[].name'"
output = '''
printer.cer
slicer_base64.cer
'''
observed = "2026-12-22"
expires = "2031-12-22"

[[stem]]
provenance = "post"
url = "https://github.com/bambulab/BambuStudio/issues/6527#issuecomment-3398528888"
quote = 'PS C:\Program Files\Bambu Studio> .\bambu-studio.exe --help'
observed = "2026-12-22"
expires = "2027-01-21"

[[stem]]
provenance = "post"
url = "https://github.com/bambulab/BambuStudio/issues/9682"
quote = 'All profiles that were in `C:\Users\%username%\AppData\Roaming\BambuStudio\user` are missing.'
observed = "2026-12-22"
expires = "2027-01-21"
+++

On Windows, Bambu Studio is installed in `C:\Program Files\Bambu Studio` as
`bambu-studio.exe`, with its presets and certificates under `resources` beside it:
`resources\profiles` and `resources\cert\printer.cer`. The presets a user saves are
under `%APPDATA%\BambuStudio\user`. `culm.apps.studio` takes these as the defaults on
Windows.

Medium: the executable's name and the resources directory are from Bambu Studio's build
files at one commit, and the two directories from users' reports.
