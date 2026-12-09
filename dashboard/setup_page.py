# -*- coding: utf-8 -*-
"""v0.27：PC 端 /setup 安装引导页。

场景：用户只下载了电脑端，启动托盘后发现手机没画面，又不会去翻 README。
这个页面由托盘「安装手机端」打开，主动把「还差另一半」说清楚。

零外部依赖：不引 CDN、不联网；官网二维码是构建期生成的静态 PNG，
用 base64 内联，页面本身断网也能显示。文案走 i18n.py 单一语言包。

v0.44：新增「本机连接」卡片。出厂 token 为空、PC 首启随机生成，所以
带 token 的链接和二维码必须运行时动态生成，不能像以前那样写死在静态图里。
segno 随包放在 _vendor/，纯 Python、离线可用。
"""
import base64
import io
import os
import sys
from string import Template

import i18n

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# v0.44：随包附带的纯 Python 二维码库（BSD-3-Clause，见 _vendor/segno-LICENSE.txt）。
# 拿不到就退化为「只给可复制链接、不给二维码」，页面照样能用。
try:
    from _vendor import segno
except Exception:
    segno = None
URL_ZH = "https://aivaultpro.com/zh/agentdash"
URL_EN = "https://aivaultpro.com/agentdash"
APK_PATH = "/download/AgentDash.apk"

HTML = Template("""<!DOCTYPE html>
<html lang="$lang">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AgentDash · $title</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f5f6f8;color:#1b2027;
     font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
     line-height:1.65;padding:32px 20px}
.wrap{max-width:760px;margin:0 auto}
.card{background:#fff;border:1px solid #e3e6ea;border-radius:12px;
      padding:26px 28px;margin-bottom:16px}
h1{font-size:22px;font-weight:500;margin:0 0 8px}
h2{font-size:15px;font-weight:500;margin:22px 0 8px}
p{margin:6px 0;font-size:14px}
.muted{color:#6b7280;font-size:13px}
ol{padding-left:20px;margin:8px 0}
li{font-size:14px;margin:6px 0}
.btn{display:inline-block;background:#185fa5;color:#fff;text-decoration:none;
     padding:11px 22px;border-radius:8px;font-size:15px;margin:8px 0}
.btn:hover{background:#0c447c}
a{color:#185fa5;word-break:break-all}
.qr{width:160px;height:160px;image-rendering:pixelated;
    border:1px solid #e3e6ea;border-radius:8px;background:#fff}
.row{display:flex;gap:26px;align-items:flex-start;flex-wrap:wrap}
ul{padding-left:20px;margin:8px 0}
code{background:#eef1f4;padding:2px 6px;border-radius:4px;font-size:13px}
.pairrow{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap;margin:14px 0}
.pairurl{background:#eef1f4;border:1px solid #dfe3e8;border-radius:6px;padding:9px 11px;
         font-size:13px;word-break:break-all;display:block;margin:6px 0}
.copybtn{background:#185fa5;color:#fff;border:0;border-radius:7px;padding:9px 18px;
         font-size:14px;cursor:pointer}
.copybtn:hover{background:#0c447c}
.warn{color:#a23b2a;font-size:13px}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <h1>$pair_title</h1>
    <p>$pair_sub</p>
    $pair_body
  </div>

  <div class="card">
    <h1>AgentDash · $title</h1>
    <p>$sub</p>
    <h2>$h_steps</h2>
    <ol>
      <li>$step1</li>
      <li>$step2</li>
    </ol>
    <p class="muted">$driver</p>
  </div>

  <div class="card">
    <h2>$manual</h2>
    <a class="btn" href="$apk_path">$download</a>
    <p class="muted">$offline</p>
    <h2>$lan</h2>
    <ul>$links</ul>
  </div>

  <div class="card">
    <div class="row">
      <div>$qr_html</div>
      <div>
        <h2>$qr</h2>
        <p><a href="$url" target="_blank">$url</a></p>
        <p class="muted">$url_label · aivaultpro.com</p>
      </div>
    </div>
  </div>
</div>
</body>
</html>
""")


def _qr_b64(lang):
    p = os.path.join(HERE, "qr_zh.png" if lang == "zh" else "qr_en.png")
    try:
        with open(p, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")
    except Exception:
        return ""


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _dynamic_qr(url):
    """v0.44：把带 token 的本机链接画成 PNG，返回 base64；失败返回空串。"""
    if segno is None:
        return ""
    try:
        buf = io.BytesIO()
        segno.make(url, error="m").save(buf, kind="png", scale=6, border=2)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


def _pair_body(lang, token, ips, port, t):
    """本机连接卡片正文。token 为空（非局域网来源）时只给提示，绝不显示凭证。"""
    import json
    T = lambda k: _esc(t.get(k, k))
    if not token:
        return '<p class="warn">%s</p>' % T("pair_lan_only")

    pairs = [(n, ip) for n, ip in (ips or [])
             if ip and not ip.startswith("127.") and not ip.startswith("169.254.")]
    # iPhone 走 WiFi，别拿 USB 共享的 10.x 地址去生成二维码
    wifi = [ip for n, ip in pairs if "WiFi" in n or n.lower() == "wifi"]
    host = (wifi or [ip for _, ip in pairs] or ["127.0.0.1"])[0]
    url = "http://%s:%d/?k=%s" % (host, port, token)
    shown = "http://%s:%d/?k=****" % (host, port)

    qr = _dynamic_qr(url)
    out = ['<div class="pairrow">']
    if qr:
        out.append("<div><img class='qr' alt='QR' src='data:image/png;base64,%s'>"
                   "<p class='muted'>%s</p></div>" % (qr, T("pair_qr")))
    out.append("<div style='flex:1;min-width:260px'>")
    out.append("<h2>%s</h2>" % T("pair_link"))
    out.append('<a class="pairurl" href="%s">%s</a>' % (_esc(url), _esc(shown)))
    out.append('<button class="copybtn" id="paircopy" type="button" data-url="%s">'
               '%s</button> <span class="muted" id="pairmsg"></span>'
               % (_esc(url), T("pair_copy")))
    out.append("<p class='warn'>%s</p>" % T("pair_warn"))
    out.append("<p class='muted'>%s</p>" % T("pair_hint"))
    out.append("<p class='muted'>%s</p>" % T("pair_upgrade"))
    if pairs:
        out.append("<p class='muted'>%s</p><ul>" % T("setup_lan"))
        for n, ip in pairs[:6]:
            u = "http://%s:%d/?k=%s" % (ip, port, token)
            out.append('<li><a href="%s">%s</a> <span class="muted">%s</span></li>'
                       % (_esc(u), _esc("http://%s:%d/?k=****" % (ip, port)), _esc(n)))
        out.append("</ul>")
    out.append("</div></div>")

    # 复制按钮：clipboard API 不可用时退回 execCommand，别让按钮点了没反应。
    # 文案用 json.dumps 做成 JS 字符串字面量，避免引号把脚本打断。
    copied = json.dumps(t.get("pair_copied", "Copied"), ensure_ascii=False)
    out.append("""<script>
(function(){
  var b=document.getElementById('paircopy'), m=document.getElementById('pairmsg');
  if(!b) return;
  var v=b.getAttribute('data-url')||'';
  function ok(){ m.textContent=__COPIED__; setTimeout(function(){m.textContent='';},1800); }
  function fb(){
    var i=document.createElement('textarea'); i.value=v; document.body.appendChild(i);
    i.select(); try{document.execCommand('copy'); ok();}catch(e){}
    document.body.removeChild(i);
  }
  b.addEventListener('click',function(){
    if(navigator.clipboard && navigator.clipboard.writeText){
      navigator.clipboard.writeText(v).then(ok,fb);
    } else { fb(); }
  });
})();
</script>""".replace("__COPIED__", copied))
    return "".join(out)


def render(lang="zh", ips=None, token="", port=8865):
    """ips: local_ips() 的 [(name, ip), ...]；token: 本机随机 token，空则不显示凭证。"""
    lang = "zh" if lang == "zh" else "en"
    t = i18n.ui_strings(lang)
    url = URL_ZH if lang == "zh" else URL_EN
    T = lambda k: _esc(t.get(k, k))

    links = ""
    for name, ip in (ips or [])[:6]:
        # v1.52：端口不能写死 —— 8865 被系统保留段独占时 server 会换端口，
        # 这里若还指 8865，手机扫码/点链接下载 APK 会直接连不上。
        href = "http://%s:%d%s" % (ip, port, APK_PATH)
        links += ('<li><a href="%s">%s</a> <span class="muted">%s</span></li>'
                  % (_esc(href), _esc(href), _esc(name)))
    if not links:
        links = '<li class="muted">-</li>'

    qr = _qr_b64(lang)
    qr_html = ('<img class="qr" alt="QR" src="data:image/png;base64,%s">' % qr) if qr else ""

    return HTML.substitute(
        lang=lang, title=T("setup_title"), sub=T("setup_sub"),
        pair_title=T("pair_title"), pair_sub=T("pair_sub"),
        pair_body=_pair_body(lang, token, ips, port, t),
        h_steps=T("setup_steps"), step1=T("setup_step1"),
        step2=T("setup_step2"), driver=T("setup_driver"),
        manual=T("setup_manual"), download=T("setup_download"),
        apk_path=APK_PATH, offline=T("setup_offline"),
        lan=T("setup_lan"), links=links, qr=T("setup_qr"),
        qr_html=qr_html, url=_esc(url), url_label=T("setup_url"))
