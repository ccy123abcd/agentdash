"""验证 /api/launch 白名单与启动动作"""
import json
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8865"
# v0.44：每台电脑的 token 可能不同（分发包首启随机生成），别写死
import os
TOKEN = json.load(open(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "apps.json"),
    encoding="utf-8")).get("token", "")


def post(app_id, token=TOKEN):
    body = json.dumps({"id": app_id}).encode()
    r = urllib.request.Request(BASE + "/api/launch", data=body, method="POST",
                               headers={"Content-Type": "application/json",
                                        "X-Token": token})
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


print("1) 无 token          ->", post("wechat", token="bad")[0], "(期望 403)")
print("2) 不存在的 id        ->", post("notepad")[0], "(期望 404)")
print("3) 已在运行的 wechat  ->", post("wechat"))
print("4) 未运行的 obs       ->", post("obs"))
