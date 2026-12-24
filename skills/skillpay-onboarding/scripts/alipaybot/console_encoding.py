"""Keep JSON notices and diagnostics readable in Windows host pipes."""

import sys


def configure_console_utf8():
    """Use UTF-8 for real console/pipe streams; leave host-owned captures alone."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")
