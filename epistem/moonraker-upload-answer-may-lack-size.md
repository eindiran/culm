+++
id = "moonraker-upload-answer-may-lack-size"
topic = "Older Moonraker versions leave the file's size out of the upload answer"
confidence = "high"
recheck = "Run the stem's run line with the commit of the Moonraker version in question."

[[stem]]
provenance = "command"
run = "curl -sfL https://raw.githubusercontent.com/Arksine/moonraker/5d856b9/moonraker/components/file_manager/file_manager.py | sed -n 626,635p"
output = '''
        self.notify_sync_lock = None
        return {
            'item': {
                'path': upload_info['filename'],
                'root': "gcodes"
            },
            'print_started': started,
            'print_queued': queued,
            'action': "create_file"
        }
'''
observed = "2026-12-25"
expires = "2036-12-25"

[[stem]]
provenance = "message"
who = "a user of culm"
where = "notes on a test with a Voron Trident, 2026-12-24"
quote = "The upload was fine: the stored file had the right size and the same SHA-256. Moonraker `v0.7.1-660` leaves `size` out of its answer to `/server/files/upload`"
observed = "2026-12-25"
expires = "2036-12-25"
+++

Moonraker v0.7.1-660 (commit 5d856b9) answers POST /server/files/upload with an item
that has only path and root. The size of the stored file is in GET /server/files/list.

High: read in Moonraker's source at that commit, and seen by a user of culm on a printer
that runs it.
