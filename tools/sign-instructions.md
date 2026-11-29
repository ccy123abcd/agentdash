# AgentDash v1.09 兑换码清单重签说明（给 Morty）

## 背景
按单内红线：**私钥永远不在 WB 手里**，只在 Morty 离线保管。
当前 `dashboard/voucher_manifest.json` 是 WB 用本地**开发测试私钥**签的，仅供开发验收，**不能作为正式交付**。
请按下面步骤用你的离线新私钥重签，回传 `sig` + `pub` 给 WB，WB 再嵌入并重打包。

## 安全设计（重要）
- 进包清单 **只放码的 SHA-256，不放明文码**：任何人解压包只能看到哈希，反推不出 60bit 随机码。
- 明文 100 码只作为附件 `AgentDash-v1.09-100codes.txt` 交你私信分发，**没贴聊天室、没进仓库、没进包**。
- App 里只嵌公钥 + 已签哈希清单，没有任何生成码的算法/种子。

## 重签步骤

### 1. 生成离线新密钥（一次性，私钥你自己保管，别给 WB）
```bash
python -c "import secrets;open('voucher_prod.key','w').write(secrets.token_hex(32))"
```

### 2. 对哈希清单签名
把 `voucher_prod.key` 放在你本机，用下面这段（纯标准库 + 仓库里的 ed25519_pure.py）：

```python
import json, hashlib, sys
sys.path.insert(0, "dashboard")   # 指向仓库 dashboard/ 目录
import ed25519_pure

SIG_DOMAIN = b"AgentDash-Voucher-v1\n"
def canonical(hashes):
    return SIG_DOMAIN + json.dumps({"v": 1, "hashes": sorted(hashes)},
                                   sort_keys=True, separators=(",", ":")).encode("utf-8")

# 清单已在 dashboard/voucher_manifest.json 的 hashes 字段（100 个 SHA-256）
m = json.load(open("dashboard/voucher_manifest.json", encoding="utf-8"))
hashes = m["hashes"]
seed = bytes.fromhex(open("voucher_prod.key", encoding="utf-8").read().strip())
pk = ed25519_pure.public_key(seed)
sig = ed25519_pure.sign(canonical(hashes), seed, pk)

print("SIG=" + sig.hex())
print("PUB=" + pk.hex())
```

### 3. 回传
把 `SIG=` 和 `PUB=` 两行通过 LABOR 单内留言发给 WB（这两个不是明文码，可以贴）。
WB 会用它们替换清单签名 + 公钥，重新跑 20 项防伪测试，再打 v1.09 tag、重打包。

## 校验
WB 侧会跑 `python tools/voucher_tool.py check`，验签通过才打包。
