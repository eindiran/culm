+++
id = "h2s-reports-emmc-print-support"
topic = "The H2S sets the flag Bambu Studio reads as print from internal storage"
confidence = "medium"
assessed = "2026-12-17"
judged = "a792c89458e82610"
recheck = "With CULM_HOST set and the access code file in place, run the command stem. To settle the open part, upload a file over TCP port 6000 with no USB drive inserted and start it with a brtc://emmc/ url."

[[stem]]
provenance = "command"
run = ".venv/bin/culm-status \"$CULM_HOST\" --json | jq -c '.status | {fun2, sdcard}'"
output = '''
{"fun2":"1177","sdcard":false}
'''
observed = "2026-12-16"
expires = "2027-01-15"

[[stem]]
provenance = "document"
title = "BambuStudio src/slic3r/GUI/DeviceManager.cpp"
revision = "e80c5de18619d4a242c687fe2684c53fe4501ed9"
locator = "line 4901"
quote = "is_support_print_with_emmc = get_flag_bits_no_border(fun2, 0) == 1;"
observed = "2026-12-16"
url = "https://github.com/bambulab/BambuStudio/blob/e80c5de18619d4a242c687fe2684c53fe4501ed9/src/slic3r/GUI/DeviceManager.cpp#L4901"

[[stem]]
provenance = "document"
title = "BambuStudio src/slic3r/GUI/Jobs/PrintJob.cpp"
revision = "e80c5de18619d4a242c687fe2684c53fe4501ed9"
locator = "lines 818-823"
quote = "if (this->has_sdcard || this->could_emmc_print) {"
observed = "2026-12-16"
url = "https://github.com/bambulab/BambuStudio/blob/e80c5de18619d4a242c687fe2684c53fe4501ed9/src/slic3r/GUI/Jobs/PrintJob.cpp#L818-L823"

[[stem]]
provenance = "post"
url = "https://github.com/maziggy/bambuddy/issues/1820#issuecomment-5310499333"
quote = "08:34:28.891  out  request  project_file  seq=20002  file=JOB_NORMAL.gcode.3mf  url=brtc://emmc/JOB_NORMAL.gcode.3mf"
observed = "2026-12-16"
expires = "2027-01-15"
+++

The status report of an H2S on firmware 01.02.00.00 has fun2 1177 (hexadecimal), in
which bit 0 is set. Bambu Studio reads that bit as is_support_print_with_emmc and sends
a LAN print to such a printer when no storage is inserted. For a printer with neither
the bit nor storage it stops with 'Storage needs to be inserted before printing via
LAN.' In a capture from another H2S, the request Bambu Studio then publishes has the url
brtc://emmc/<name>.

Medium: the flag was read from this printer and the Bambu Studio lines at the pinned
commit. Bambu Studio's upload for this case goes to TCP port 6000 inside its closed
network plugin. No upload over that port was tried here, and no report was found of a
client other than Bambu Studio doing it on an H2S.
