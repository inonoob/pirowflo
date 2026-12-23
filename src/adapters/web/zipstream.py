"""Many files as one ZIP download, made while it is sent: nothing is written to the SD card and
only one file at a time is in memory, so it also works for several GB on a Pi Zero.

    zipstream.send(handler, "name.zip", entries)

entries yields (name in the ZIP, time as epoch or None, contents as bytes).
"""

import time
import zipfile

STORED = (".gz", ".zip", ".png", ".jpg")      # packed already, not worth packing again


class Chunks:
    """Writes HTTP chunks. The size of the ZIP isn't known before it is made; with chunks the
    browser still notices when the download breaks off, instead of keeping half a file."""

    def __init__(self, out):
        self.out = out

    def write(self, data):
        if data:
            self.out.write(b"%x\r\n" % len(data))
            self.out.write(data)
            self.out.write(b"\r\n")
        return len(data)

    def flush(self):
        self.out.flush()

    def end(self):
        self.out.write(b"0\r\n\r\n")
        self.out.flush()


def write(out, entries):
    """Write the ZIP to anything with write() and flush()."""
    with zipfile.ZipFile(out, "w") as z:
        for name, when, data in entries:
            info = zipfile.ZipInfo(name, time.localtime(when or time.time())[:6])
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_STORED if name.endswith(STORED) else zipfile.ZIP_DEFLATED
            z.writestr(info, data)


def send(handler, filename, entries):
    """Answer a GET request with the ZIP. Raises OSError when the download was broken off."""
    handler.protocol_version = "HTTP/1.1"     # chunks don't exist in 1.0
    handler.close_connection = True
    handler.send_response(200)
    handler.send_header("Content-Type", "application/zip")
    handler.send_header("Content-Disposition", 'attachment; filename="%s"' % filename)
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Transfer-Encoding", "chunked")
    handler.send_header("Connection", "close")
    handler.end_headers()
    out = Chunks(handler.wfile)
    write(out, entries)
    out.end()
