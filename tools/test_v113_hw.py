#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v1.13 第一块（更多硬件数据）验收 + 传感器实况记录。

原则：读不到的传感器如实记 null + 原因，绝不编造数字。
测试机实况写进 tools/v113-hw-test-record.json，随附件交 LABOR。
"""
import os
import sys
import json
import threading
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASH = os.path.join(ROOT, "dashboard")
sys.path.insert(0, DASH)
import i18n                                          # noqa: E402
import hwdata                                        # noqa: E402
import server                                        # noqa: E402
from http.server import ThreadingHTTPServer           # noqa: E402

PASS = FAIL = 0
ROWS = []


def ck(cond, name, expect=None, actual=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name)
    ROWS.append({"item": name, "expect": expect, "actual": actual, "pass": bool(cond)})


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


print("\n[1] 真实传感器采集（本机实测，不造假）")
hwdata.refresh()
h = hwdata.collect()
for k in ("gpu_temp", "cpu_temp", "fan_rpm", "cpu_freq_mhz", "battery_pct",
          "battery_plugged", "refresh_hz", "screen", "ping_ms"):
    print("     %-16s = %s" % (k, h.get(k)))
print("     notes =", h.get("notes"))

# 逐项判定：只要求"有值"的字段类型正确；读不到的必须是 null + 有原因说明
ck(h.get("gpu_temp") is None or 0 <= h["gpu_temp"] <= 120,
   "GPU 温度数值合法或读不到", "null 或 0~120", h.get("gpu_temp"))
ck(h.get("cpu_freq_mhz") is None or h["cpu_freq_mhz"] > 0,
   "CPU 频率数值合法", ">0", h.get("cpu_freq_mhz"))
ck(h.get("battery_pct") is None or 0 <= h["battery_pct"] <= 100,
   "电池百分比合法", "null 或 0~100", h.get("battery_pct"))
ck(h.get("refresh_hz") is None or h["refresh_hz"] >= 30,
   "刷新率数值合法", ">=30", h.get("refresh_hz"))
ck(h.get("ping_ms") is None or h["ping_ms"] >= 0,
   "链路延迟数值合法", ">=0", h.get("ping_ms"))
notes = h.get("notes") or {}
for k in ("cpu_temp", "fan_rpm"):
    if h.get(k) is None:
        ck(bool(notes.get(k)), "%s 读不到时给出原因" % k, "有原因", notes.get(k))

print("\n[2] /api/stats 端到端带出 hw（隔离端口，不碰本机 8865/mic）")
srv = ThreadingHTTPServer(("127.0.0.1", 18768), server.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    req = urllib.request.Request("http://127.0.0.1:18768/api/stats",
                                 headers={"X-Token": server.TOKEN})
    with op.open(req, timeout=12) as r:
        status = r.status
        d = json.loads(r.read().decode("utf-8", "ignore"))
    ck(status == 200, "/api/stats HTTP 200", 200, status)
    hw = d.get("hw") or {}
    ck(bool(hw), "/api/stats 带 hw 字段", "非空", bool(hw))
    ck(hw.get("gpu_temp") is not None, "启动即有 GPU 温度（同步采集）",
       "非 null", hw.get("gpu_temp"))
    ck(hw.get("ping_ms") is not None, "启动即有链路 ping", "非 null", hw.get("ping_ms"))
    req2 = urllib.request.Request("http://127.0.0.1:18768/api/config",
                                  headers={"X-Token": server.TOKEN})
    with op.open(req2, timeout=8) as r:
        cfg = json.loads(r.read().decode("utf-8", "ignore"))
    ck("hw" in (cfg.get("all_blocks") or []), "hw 在模块白名单 all_blocks", "含 hw",
       "hw" in (cfg.get("all_blocks") or []))
    ck("hw" in server.ALLOWED_BLOCK_SIZES and "hw" in server.DEFAULT_BLOCK_SIZES,
       "服务端形态表注册 hw")
finally:
    srv.shutdown()

print("\n[3] 前端接线")
html = read("dashboard/index.html")
ck('data-blk="hw"' in html, "硬件详情卡 DOM")
ck('function renderHw(d)' in html, "renderHw 渲染函数")
ck('renderHw(d);' in html, "tick 调用 renderHw")
ck('hw:    [[2,2]]' in html or "hw:[[2,2]]" in html.replace(" ", ""),
   "前端形态表注册 hw 2×2")
ck("hw: T('blk_hw')" in html, "BLK_NAME 注册 hw")
for i in ("hwGpuTemp", "hwCpuTemp", "hwFan", "hwRefresh", "hwPing", "hwCpuFreq"):
    ck('id="%s"' % i in html, "DOM 节点 %s" % i)
ck("el.title = has ? '' : (notes[key]" in html, "读不到时 title 显示原因")

print("\n[4] 中英文案 + 红线")
par = i18n.check_parity()
ck(not any(par.values()), "i18n check_parity 四项全空")
for k in ("blk_hw", "hw_live", "hw_gpu_temp", "hw_cpu_temp", "hw_fan",
          "hw_refresh", "hw_ping", "hw_cpu_freq", "hw_battery", "hw_unavailable"):
    ck(k in i18n.UI_ZH and k in i18n.UI_EN, "i18n 键 %s 中英都有" % k)
# 红线：APK 不放购买入口（本块未动 APK，确认没有被带出来）
apk_main = read("apk/src/com/agentdash/app/MainActivity.java")
ck("购买" not in apk_main and "open-buy" not in apk_main,
   "APK 侧无购买入口（红线）")

print("\n===== %d passed, %d failed =====" % (PASS, FAIL))

# 传感器实况记录（交 LABOR 附件）
record = {
    "version": "v1.13",
    "block": "hardware-data",
    "test_date": "2026-11-28",
    "machine": "Intel i7-7700HQ / NVIDIA GTX 1060 / 3440x1440@100Hz / Win",
    "sensors": {
        "gpu_temp": {"value": h.get("gpu_temp"), "readable": h.get("gpu_temp") is not None,
                     "source": "nvidia-smi"},
        "cpu_temp": {"value": h.get("cpu_temp"), "readable": h.get("cpu_temp") is not None,
                     "reason": notes.get("cpu_temp")},
        "fan_rpm": {"value": h.get("fan_rpm"), "readable": h.get("fan_rpm") is not None,
                    "reason": notes.get("fan_rpm")},
        "cpu_freq_mhz": {"value": h.get("cpu_freq_mhz"),
                         "readable": h.get("cpu_freq_mhz") is not None, "source": "psutil"},
        "refresh_hz": {"value": h.get("refresh_hz"),
                       "readable": h.get("refresh_hz") is not None,
                       "source": "user32.EnumDisplaySettingsW"},
        "screen": {"value": h.get("screen"), "readable": bool(h.get("screen")),
                   "source": "user32.EnumDisplaySettingsW"},
        "battery": {"value": h.get("battery_pct"), "readable": h.get("battery_pct") is not None,
                    "source": "psutil"},
        "ping_ms": {"value": h.get("ping_ms"), "readable": h.get("ping_ms") is not None,
                    "source": "ping <phone client ip from mic_bridge>",
                    # v1.39 红线：这里是手机私网地址，测试记录会落盘/进包，必须脱敏。
                    "host": "<测试机地址，已脱敏>" if h.get("ping_host") else None},
    },
    "rows": ROWS,
    "summary": "%d passed, %d failed" % (PASS, FAIL),
    "note": "读不到的传感器显示 -- 并在卡片 title 给出原因；未安装第三方传感器库，未改本机环境。",
}
out = os.path.join(ROOT, "tools", "v113-hw-test-record.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(record, f, ensure_ascii=False, indent=2)
print("测试记录已写:", out)

sys.exit(1 if FAIL else 0)
