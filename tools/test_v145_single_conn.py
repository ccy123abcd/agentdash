# -*- coding: utf-8 -*-
"""v1.45: only one active mic connection may feed the VB-CABLE.

Regression for the 2026-12-02 incident: two AgentDash APKs (old package left
installed) both streamed to port 8869 -> doubled bitrate, half frames dropped,
poor recognition. The bridge must close the previous connection when a new one
takes over, and an evicted connection must never close the new one's sink.

Mock-only: never touches the real 8869 port or a sound card.
"""
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dashboard"))
import mic_bridge as mb  # noqa: E402

PASS = 0
FAIL = 0


def ck(ok, label, actual=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]  ", label)
    else:
        FAIL += 1
        print("  [FAIL]", label, "->", actual)


class LiveSock:
    """A connection that stays alive until shutdown/close is called on it."""
    def __init__(self):
        self.shutdown_called = False
        self.closed = False
        self.ev = threading.Event()
        self.buf = (mb.MAGIC + (48000).to_bytes(4, "big") +
                    bytes([0, 1, 0, 16]) + (20).to_bytes(4, "big"))
        self.step = 0

    def settimeout(self, *a):
        pass

    def setsockopt(self, *a):
        pass

    def shutdown(self, how):
        self.shutdown_called = True
        self.ev.set()

    def close(self):
        self.closed = True
        self.ev.set()

    def recv(self, n):
        if self.step == 0:
            self.step = 1
            return self.buf
        self.ev.wait(5)
        raise ConnectionError("closed by takeover")


def main():
    print("== v1.45 single-active-connection gates ==")
    version = open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip()
    ck(version == "1.45", "VERSION is 1.45", version)
    src = open(os.path.join(ROOT, "dashboard", "mic_bridge.py"), encoding="utf-8").read()
    ck("_CUR_SOCK = None" in src, "_CUR_SOCK global exists")
    ck("old_sock.shutdown(socket.SHUT_RDWR)" in src, "old socket is shut down on takeover")
    ck("if mine:\n            _close_sink()" in src,
       "evicted connection does not close the active sink")

    sink_closed = []
    mb.USB_ONLY = False
    mb._lic_ok = lambda *a, **k: True
    mb._close_sink = lambda: sink_closed.append(1)
    mb._write_status = lambda: None
    mb._ensure_sink = lambda r: True

    s1 = LiveSock()
    t1 = threading.Thread(target=mb._serve_conn,
                          args=(s1, ("192.168.254.49", 43822)), daemon=True)
    t1.start()
    time.sleep(0.4)
    ck(mb._CUR_SOCK is s1, "first connection becomes active")

    s2 = LiveSock()
    t2 = threading.Thread(target=mb._serve_conn,
                          args=(s2, ("192.168.254.49", 43824)), daemon=True)
    t2.start()
    time.sleep(0.5)
    ck(mb._CUR_SOCK is s2, "second connection takes over")
    ck(s1.shutdown_called and s1.closed, "previous socket shut down and closed")
    ck(len(sink_closed) == 0, "evicted connection did not close active sink",
       len(sink_closed))

    print("\n%d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
