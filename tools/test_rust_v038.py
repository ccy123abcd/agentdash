#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.38 闸门：底部网络图标——有推流即视为链路已通，按首选 USB 显示。

验证：
  1) 版本 >= r0.38 / CHANGELOG；
  2) dashboard/index.html 的 paintRail() 增加 streamOn 判定（mic/cam on 且非 wifi → USB 绿）；
  3) 用 Node 实跑 paintRail() 状态组合（mic/cam on + link=other → USB，wifi → WiFi，无推流无探测 → 离线等）；
  4) i18n parity 四项空（未新增可见文案）；
  5) 敏感扫描零命中；
  6) 若 zip 已构建，核对包内 index.html / VERSION。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
INDEX = os.path.join(ROOT, "dashboard", "index.html")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.38.zip")
OK = FAIL = 0

NODE_HARNESS = r'''
const fs = require("fs");
const html = fs.readFileSync(process.argv[1], "utf8");
const m = html.match(/function paintRail\(\)\{[\s\S]*?\n\}/);
if (!m) { console.log("NOFUNC"); process.exit(2); }
let state, railCam, railMic, railUsb, railWifi;
function rset(id, cls, val){ state[id] = { cls, val }; }
function rico(name){ state.ico = name; }
function T(k){ return k; }
eval(m[0] + "\n;globalThis.__paint = paintRail;");
function run(c, mic, usb, wifi){
  railCam = c; railMic = mic; railUsb = usb; railWifi = wifi;
  state = {};
  globalThis.__paint();
  return state.riNet.cls + "|" + state.riNet.val + "|" + state.ico;
}
const cases = [
  ["mic on link=other -> USB", {on:true,link:"other"}, {}, false, false, "ok|USB|usb"],
  ["cam on link=other -> USB", {on:true,link:"other"}, {on:false}, false, false, "ok|USB|usb"],
  ["cam on link=usb -> USB", {on:true,link:"usb"}, {}, false, false, "ok|USB|usb"],
  ["mic on link=wifi -> WiFi", {}, {on:true,link:"wifi"}, false, false, "warn|WiFi|wifi"],
  ["none on no probe -> offline", {}, {}, false, false, "bad|st_offline|wifi"],
  ["none on usb probe -> USB", {}, {}, true, false, "ok|USB|usb"],
  ["none on wifi probe -> WiFi", {}, {}, false, true, "warn|WiFi|wifi"],
];
let fail = 0;
for (const [name, c, mic, usb, wifi, exp] of cases){
  const got = run(c, mic, usb, wifi);
  const ok = got === exp;
  if (!ok) fail++;
  console.log((ok ? "PASS " : "FAIL ") + name + " got=" + got + " exp=" + exp);
}
console.log("NODE_RESULT pass=" + (cases.length - fail) + " fail=" + fail);
process.exit(fail ? 1 : 0);
'''


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main():
    global OK, FAIL
    print("== r0.38 network rail icon: streaming implies link up -> USB ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.38", digits.isdigit() and int(digits) >= 38, rv)
    check("CHANGELOG 已记 r0.38", "## r0.38" in text(os.path.join(RUST, "CHANGELOG.md")))

    html = text(INDEX)
    check("paintRail 增加 streamOn 判定", "const streamOn = !!(c.on || m.on);" in html)
    check("USB 判定：link=usb 或 有推流且非 wifi",
          "if (link === 'usb' || (streamOn && link !== 'wifi'))" in html)
    check("wifi 仍走黄 WiFi 分支", "else if (link === 'wifi')" in html)
    check("两条都不通仍是红 st_offline", "T('st_offline')" in html)
    check("注释标注 r0.38 与原因", "r0.38：" in html and "link_of()" in html)

    node = shutil.which("node")
    check("node 可用", bool(node), str(node))
    if node:
        p = subprocess.run([node, "-e", NODE_HARNESS, INDEX],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=30)
        out = p.stdout + p.stderr
        check("Node 实跑 paintRail 状态组合 7/7",
              p.returncode == 0 and "NODE_RESULT pass=7 fail=0" in out, out.strip()[-400:])

    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项全空（未新增文案）", all(not x for x in parity.values()), str(parity))

    priv = re.compile(r'(?i)(sk-[A-Za-z0-9]{16,}|AGENTDASH-[A-Z0-9]{4}-|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)')
    check("敏感零命中: dashboard/index.html", not priv.search(html))

    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            names = z.namelist()
            member = "AgentDash-Rust-r0.38/dashboard/index.html"
            check("zip 内带修正后的看板",
                  member in names and "const streamOn = !!(c.on || m.on);" in
                  z.read(member).decode("utf-8", "replace"))
            check("zip 内 VERSION = r0.38",
                  "AgentDash-Rust-r0.38/VERSION" in names and
                  z.read("AgentDash-Rust-r0.38/VERSION").decode().strip() == "r0.38")
    else:
        print("SKIP zip 未构建（打包后重跑本闸门）")

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
