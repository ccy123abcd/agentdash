"""托盘最小验证脚本：只证明"图标能出来、右键菜单能弹、退出能清干净"。

用法：python tools/tray_demo.py [存活秒数]
不传秒数就一直留着，等你手动点右键菜单里的"退出"。
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "server"))

from app.tray import Tray  # noqa: E402

tray = Tray("DroidDeck · 骨架验证")

state = {"mic": True}


def toggle_mic():
    state["mic"] = not state["mic"]
    tray.update_tooltip("DroidDeck · 麦克风" + ("已开" if state["mic"] else "已关"))
    print("mic ->", state["mic"], flush=True)


def open_panel():
    print("open panel", flush=True)


def notify():
    tray.notify("DroidDeck", "这是一条气泡提示")
    print("notify", flush=True)


tray.add_item("打开面板", open_panel)
tray.add_item("麦克风 开/关", toggle_mic)
tray.add_separator()
tray.add_item("测试气泡", notify)
tray.add_separator()
tray.add_item("退出", tray.stop)

if not tray.start():
    print("FAIL: 托盘线程没能在 5 秒内就绪", flush=True)
    sys.exit(1)

print(f"OK: 托盘已注册 pid={os.getpid()} hwnd={tray._hwnd}", flush=True)

secs = float(sys.argv[1]) if len(sys.argv) > 1 else 0
if secs:
    time.sleep(secs)
    tray.stop()
    time.sleep(0.5)
    print("stopped", flush=True)
else:
    while tray._hwnd is not None:
        time.sleep(0.3)
    print("exited", flush=True)
