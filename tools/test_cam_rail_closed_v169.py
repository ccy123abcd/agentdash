#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.69 / r0.32 闸门：摄像头关闭后左下角显示黄色关闭态，不显示异常。

后端在正常关闭后会留下 error=peer_closed；前端 paintRail 以前只看 error，
把「用户主动关闭」误报成红色 st_error。这里锁住：只有 on=true 时带 error
才算异常，关闭一律 warn + st_closed。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "dashboard", "index.html")
VERSION = os.path.join(ROOT, "VERSION")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def rail_state(c):
    """与 paintRail 的摄像头分支保持同一判定顺序。"""
    if c.get("on") and c.get("error"):
        return "bad", "st_error"
    if c.get("on") and float(c.get("fps") or 0) > 0.5:
        return "ok", "st_normal"
    if c.get("on"):
        return "warn", "st_nosignal"
    return "warn", "st_closed"


def main():
    global OK, FAIL
    print("== v1.69 / r0.32 camera rail closed-state gate ==")
    html = open(INDEX, encoding="utf-8").read()
    check("paintRail 只在 on=true 时把 error 当异常",
          "if (c.on && c.error)" in html and "if (c.error)" not in html)
    check("关闭态仍走黄色 st_closed",
          "rset('riCam', 'warn', T('st_closed'))" in html)
    check("注释写明 peer_closed 是正常关闭残留",
          "peer_closed" in html and "不是异常" in html)
    check("VERSION 已到 1.69",
          open(VERSION, encoding="utf-8").read().strip() == "1.69")

    cases = [
        ({"on": False, "error": "peer_closed", "fps": 8.2}, ("warn", "st_closed")),
        ({"on": False, "error": "", "fps": 0}, ("warn", "st_closed")),
        ({"on": True, "error": "auth_failed", "fps": 0}, ("bad", "st_error")),
        ({"on": True, "error": "", "fps": 10}, ("ok", "st_normal")),
        ({"on": True, "error": "", "fps": 0}, ("warn", "st_nosignal")),
    ]
    for st, want in cases:
        got = rail_state(st)
        check("状态判定 %r" % st, got == want, "got=%r want=%r" % (got, want))

    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    if isinstance(parity, dict):
        parity_empty = all(not v for v in parity.values())
    else:
        parity_empty = all(not x for x in parity)
    check("中英 parity 四项全空", parity_empty, str(parity))
    check("st_closed / st_error 中英齐全",
          all(k in i18n.UI_ZH and k in i18n.UI_EN for k in ("st_closed", "st_error")))

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
