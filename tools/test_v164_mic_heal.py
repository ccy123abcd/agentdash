# -*- coding: utf-8 -*-
"""v1.64 麦克风重连闸门：防止「linked=true 但链路已死」卡死。

静态检查改动是否还在，纯读源码，不起服务、不连真机。
真实链路验证靠真机杀 mic_worker 后观察自动恢复（见 CHANGELOG v1.64）。
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS = []
FAIL = []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append((name, detail))


src = io.open(os.path.join(ROOT, "apk", "src", "com", "agentdash", "app",
                           "MicService.java"), encoding="utf-8").read()

ok("短重试常量存在", "WRITE_FAIL_RETRY_MS = 2000L" in src)
ok("连续失败阈值存在", "WRITE_FAIL_GIVEUP = 3" in src)
ok("写失败计数字段存在", "private int writeFails = 0;" in src)

# retryNow 在 linked 分支也要被检查（关键：看门狗的 adb 唤起不能被吞）
linked_guard = "if (retryNow && nowMs < nextRetryAt)"
ok("retryNow 在 linked 分支生效", linked_guard in src)
_pos = src.find(linked_guard)
_block = src[_pos:_pos + 400] if _pos >= 0 else ""
ok("强制重连会拆旧 socket", "closeSocket();" in _block)
ok("强制重连清零退避", "nextRetryAt = 0;" in _block)
ok("强制重连清零失败计数", "writeFails = 0;" in _block)

# 写失败路径：短重试 + 连续失败明确降级
catch_pos = src.find("} catch (Exception e) {", src.find("out.write(new byte[]{"))
catch = src[catch_pos:catch_pos + 1200] if catch_pos >= 0 else ""
ok("写失败计数自增", "writeFails++;" in catch)
ok("写失败达到阈值就降级", "markLinked(false);" in catch)
ok("写失败短重试", "WRITE_FAIL_RETRY_MS" in catch)
ok("降级后回待机退避", "STANDBY_RETRY_MS" in catch)

# 恢复/停止时清计数，避免历史失败次数影响下一轮
write_ok = src.find("firstFailMs = 0;            // v1.05：写成功")
ok("写成功清零失败计数",
   write_ok > 0 and "writeFails = 0;" in src[write_ok:write_ok + 200])
stop = src.find("private void stopAll()")
ok("停服务清零失败计数",
   stop > 0 and "writeFails = 0;" in src[stop:stop + 300])

# 原有行为不许被顺手改掉
ok("原降级迟滞仍在", "UNLINK_GUARD_MS = 8000L" in src and "noteLinkFail();" in src)
ok("待机重试周期仍是3分钟", "STANDBY_RETRY_MS = 3 * 60 * 1000L" in src)
ok("偏好 token 兜底仍在", "savedToken(h)" in src)
ok("握手首帧仍在", "handshakeBytes()" in src)

total = len(PASS) + len(FAIL)
print("=" * 60)
for n, d in PASS:
    print("  [OK] %s" % n)
for n, d in FAIL:
    print("  [FAIL] %s | %s" % (n, d))
print("=" * 60)
print("v1.64 麦克风重连闸门：%d/%d 通过" % (len(PASS), total))
if FAIL:
    sys.exit(1)
