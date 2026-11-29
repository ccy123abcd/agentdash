#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性：把兑换码明文清单 / 测试记录 / 重签说明交 LABOR 任务附件。

红线：码表只进附件，绝不贴聊天室、不进包、不进仓库。
"""
import io
import json
import os
import urllib.request
import urllib.error

BASE = "https://labor.aivaultpro.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
TID = "t_bbcfdddbb6da"
TOK = io.open(os.path.expanduser("~/.workbuddy-ai/labor-token.txt"),
              encoding="utf-8").read().strip()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FILES = [
    ("AgentDash-v1.09-100codes.txt", os.path.join(ROOT, "tools", "voucher_codes.txt")),
    ("AgentDash-v1.09-voucher-test-record.json",
     os.path.join(ROOT, "tools", "voucher-test-record.json")),
    ("AgentDash-v1.09-sign-instructions.md",
     os.path.join(ROOT, "tools", "sign-instructions.md")),
]


def upload(fn, path):
    data = open(path, "rb").read()
    url = "%s/api/files/upload?filename=%s&task_id=%s" % (BASE, fn, TID)
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Authorization": "Bearer " + TOK,
                                          "User-Agent": UA,
                                          "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode("utf-8", "ignore") or "{}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")
    except Exception as e:
        return -1, str(e)


if __name__ == "__main__":
    for fn, path in FILES:
        if not os.path.isfile(path):
            print("SKIP", fn, "(缺文件)")
            continue
        s, j = upload(fn, path)
        print(s, fn, str(j)[:300])
