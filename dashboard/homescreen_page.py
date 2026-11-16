# -*- coding: utf-8 -*-
"""v0.43：iPhone「添加到主屏幕」专用引导页 /homescreen?k=<token>。

为什么需要它（2026-11-12 真机实测两次失败后的结论）：
  index.html 第 12 行引了 /manifest.json，manifest 的 start_url 是 "/"（无 k）；
  grabToken() 又会把 ?k= 从地址栏抹掉，而 iOS 主屏幕 Web Clip 是独立存储
  容器，读不到 Safari 那份 localStorage。于是无论用户在 Safari 里粘贴多完整
  的参数、还是用「快捷指令」跳过去再添加，落地页只要是 index.html，
  桌面图标启动时就永远拿不到 token → 数据接口 403 → 看起来「无效」。

这个页面怎么破：
  - 它**不引用 manifest.json、不加载 index.html 的任何脚本**，所以 iOS
    「添加到主屏幕」保存的就是当前这个带 ?k= 的地址（没有 start_url 可覆盖）。
  - 普通 Safari 打开时**停在说明页不跳转**，让用户在这一页执行「添加到主屏幕」。
  - 从桌面图标启动（navigator.standalone / display-mode:standalone）时，
    自动 location.replace('/?k=...') 把 token 交给看板；grabToken() 会把 token
    种进 **Web Clip 自己**的 localStorage，之后每次启动都能读到（双保险：
    即便某天 iOS 又改用 start_url 覆盖了地址，Web Clip 自己也已有 token）。
  - 页面 HTML **绝不含 token**：token 只存在于 URL，JS 从 location.search 读。
    服务端只有 k == TOKEN 才渲染有效页，否则只给一句「链接无效」，
    不会把 TOKEN 泄漏给匿名请求。

设计边界：零新依赖、零新进程、纯 HTML，由 8865 现有服务渲染；
文案单一信源 i18n.py（hs_* 键，中英成对）。
"""
from html import escape

import i18n

_STEPS = """  <div class="card">
    <div class="step"><span>1</span><p>__HS_STEP1__</p></div>
    <div class="step"><span>2</span><p>__HS_STEP2__</p></div>
  </div>
  <div class="card warn">__HS_OLD__</div>
  <div class="card note">__HS_NOTE__</div>
  <a id="open" class="btn" href="#">__HS_OPEN__</a>
  <div class="tip">__HS_WARN__</div>
  <div id="standalone" class="jump">__HS_REDIRECT__</div>
"""

_BAD = """  <div class="card bad">
    <b>__HS_BAD__</b>
    <p>__HS_BAD_HINT__</p>
  </div>
"""

_TPL = """<!doctype html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="AgentDash">
<meta name="theme-color" content="#0d1117">
<link rel="apple-touch-icon" href="/icons/app-192.png">
<title>__HS_TITLE__ · AgentDash</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0d1117;color:#e8eaed;font:15px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;padding:38px 18px 46px}
.wrap{max-width:560px;margin:0 auto}
h1{font-size:21px;font-weight:500;margin:0 0 6px}
.sub{color:#9aa0a6;font-size:13px;margin:0 0 26px}
.card{background:#161b22;border:1px solid #2c3239;border-radius:14px;padding:20px;margin-bottom:14px}
.step{display:flex;align-items:flex-start;gap:14px;margin:4px 0 16px}
.step:last-child{margin-bottom:0}
.step span{flex:0 0 27px;height:27px;line-height:27px;text-align:center;border-radius:50%;background:#24483f;color:#c9f0e0;font-size:14px}
.step p{margin:2px 0 0}
.warn{border-color:#6a5326;background:#211d16;color:#e3cf9c;font-size:13px}
.note{color:#a9b6c2;font-size:13px}
.bad{border-color:#6a3030;background:#221818}
.bad b{color:#f0b4b4;font-weight:500}
.bad p{color:#a9b6c2;font-size:13px;margin:10px 0 0}
.btn{display:block;text-align:center;text-decoration:none;background:#24483f;color:#c9f0e0;border:1px solid #3a6a5b;border-radius:10px;padding:13px;margin-top:6px;font-size:14px}
.tip{color:#7c838b;font-size:12px;text-align:center;margin-top:18px;line-height:1.6}
.jump{display:none;text-align:center;color:#c9f0e0;font-size:14px;margin-top:20px}
</style>
</head>
<body>
<div class="wrap">
  <h1>__HS_TITLE__</h1>
  <p class="sub">__HS_SUB__</p>
__BODY__</div>
<script>
(function(){
  var ok = __VALID__, u = new URL(location.href), k = u.searchParams.get('k') || '';
  if (!ok || !k) return;
  var dash = '/?k=' + encodeURIComponent(k) + (u.hash || '');
  var btn = document.getElementById('open');
  if (btn) btn.href = dash;
  var standalone = (window.navigator.standalone === true) ||
      (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches);
  if (standalone) {
    var j = document.getElementById('standalone');
    if (j) j.style.display = 'block';
    location.replace(dash);
  }
})();
</script>
</body>
</html>
"""

_KEYS = (
    "hs_title", "hs_sub", "hs_step1", "hs_step2", "hs_old", "hs_note",
    "hs_open", "hs_warn", "hs_redirect", "hs_bad", "hs_bad_hint",
)


def render(lang="zh", valid=False):
    """返回引导页 HTML。valid=False 时只给「链接无效」，绝不注入 token。"""
    loc = i18n.normalize_locale(lang)
    s = i18n.ui_strings(loc)
    html = _TPL.replace("__BODY__", _STEPS if valid else _BAD)
    html = html.replace("__LANG__", "zh-CN" if loc == "zh" else "en")
    for key in _KEYS:
        html = html.replace("__%s__" % key.upper(), escape(s.get(key, "")))
    html = html.replace("__VALID__", "true" if valid else "false")
    return html
