# -*- coding: utf-8 -*-
"""v0.40：PC 端 /desktop 主界面（电脑端专用说明 + 设置入口）。

背景：托盘右键有 12 项，全是「重启服务」「放行防火墙」这类术语，
用户不知道每个按钮是干嘛的。这个页面把 12 项逐条写清楚，
按「开始使用 / 连接与手机 / 出问题时再点」分组，并给出状态总览、
支持矩阵与版本信息。

设计边界（别越界）：
- 零新依赖、零新进程，纯 HTML，由 8865 现有服务渲染。
- 第一版只做「解释 + 打开已有页面」，**不新增任何执行类动作 API**。
  需要动手的操作仍回托盘菜单点，避免说明页变成第二个控制面板。
- 页面本身免 token（和 /setup 一样）；实时状态只在 URL 带 ?k= 时用
  X-Token 拉取，绝不把 TOKEN 注入到不带 token 的 HTML 里。
- 文案单一信源 i18n.py；中文改了英文必须一起改。
"""
import datetime
import os
import re
import sys
import time
from string import Template

import i18n
import update_check          # v0.41：只取 DEFAULT_PAGE 常量，页面本身不做网络请求

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# (分组文案键, ((条目标题键, 动作类型), ...))；动作类型只有 dash/setup/settings/tray
GROUPS = (
    ("desk_group_start", (
        ("desk_m1", "dash"),
        ("desk_m2", "setup"),
        ("desk_m3", "settings"),
    )),
    ("desk_group_connect", (
        ("desk_m4", "tray"),
        ("desk_m5", "tray"),
        ("desk_m7", "tray"),
    )),
    ("desk_group_trouble", (
        ("desk_m6", "tray"),
        ("desk_m8", "tray"),
        ("desk_m9", "tray"),
        ("desk_m10", "tray"),
        ("desk_m11", "tray"),
        ("desk_m12", "tray"),
    )),
)

HTML = Template("""<!DOCTYPE html>
<html lang="$lang">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>$brand · $title</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f5f6f8;color:#1b2027;
     font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
     line-height:1.65;padding:28px 18px}
.wrap{max-width:820px;margin:0 auto}
.card{background:#fff;border:1px solid #e3e6ea;border-radius:12px;
      padding:22px 26px;margin-bottom:14px}
h1{font-size:21px;font-weight:500;margin:0 0 6px}
h2{font-size:14px;font-weight:500;margin:20px 0 6px;color:#6b7280;
   letter-spacing:.04em}
p{margin:5px 0;font-size:13px}
.muted{color:#6b7280;font-size:12px}
.sw{float:right;font-size:12px;color:#185fa5;text-decoration:none}
.sw span{color:#c3c8cf;padding:0 4px}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:16px}
.mc{background:#f3f5f7;border-radius:8px;padding:10px 12px;min-width:0}
.ml{color:#6b7280;font-size:12px;margin:0}
.mv{font-weight:500;font-size:13px;margin:2px 0 0;word-break:break-word}
.row{display:flex;align-items:center;gap:14px;padding:9px 0;
     border-bottom:1px solid #eef0f3}
.row:last-child{border-bottom:none}
.txt{flex:1;min-width:0}
.nm{font-weight:500;font-size:13px}
.ds{color:#6b7280;font-size:12px;margin:1px 0 0}
.btn{display:inline-block;border:0;background:#185fa5;color:#fff;
     text-decoration:none;font-size:12px;padding:5px 13px;border-radius:6px;
     cursor:pointer;white-space:nowrap;font-family:inherit}
.btn:hover{background:#0c447c}
.tag{font-size:12px;color:#6b7280;background:#f3f5f7;
     border-radius:6px;padding:4px 9px;white-space:nowrap}
.note{background:#fff8e8;color:#7a5310;font-size:12px;
      border-radius:8px;padding:10px 12px;margin-top:12px}
.kv{display:flex;gap:10px;font-size:12px;margin:5px 0}
.kv b{font-weight:500;min-width:96px;color:#6b7280}
code{background:#eef1f4;padding:2px 6px;border-radius:4px;font-size:12px;
     word-break:break-all}
.badge{font-size:11px;padding:2px 7px;border-radius:5px;margin-left:6px}
.ok{background:#e1f5ee;color:#0f6e56}
.warn{background:#faeeda;color:#854f0b}
.bad{background:#fcebeb;color:#a32d2d}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <span class="sw"><a href="$lang_zh">中文</a><span>|</span><a href="$lang_en">EN</a></span>
    <h1>$brand · $title</h1>
    <p class="muted">$sub</p>
    <div class="grid">
      <div class="mc"><p class="ml">$svc_l</p><p class="mv" id="svc">$running</p></div>
      <div class="mc"><p class="ml">$route_l</p><p class="mv" id="route">$unknown</p></div>
      <div class="mc"><p class="ml">$lic_l</p><p class="mv" id="lic">$unknown</p></div>
      <div class="mc"><p class="ml">$sys_l</p><p class="mv">$os_name<span class="badge $os_level">$os_label</span></p></div>
    </div>
    <p class="muted" id="hint" style="margin-top:10px">$from_tray</p>
  </div>

  <div class="card">
    <h2 style="margin-top:0">$status</h2>
    <p class="muted">$menu_hint</p>
    $rows
  </div>

  <div class="card">
    <h2 style="margin-top:0">$note</h2>
    <div class="note">$note_usb</div>
  </div>

  <div class="card">
    <h2 style="margin-top:0">$group_about</h2>
    <p>$matrix_win</p>
    <p>$matrix_and</p>
    <div class="kv"><b>$build</b><span><code>$version</code></span></div>
    <div class="kv"><b>$started</b><span><code>$started_at</code></span></div>
    <p class="muted">$restart_hint</p>
    <div class="note" id="upd" style="display:none;margin-top:12px">
      <span style="font-weight:500">$upd_label</span> · <span id="upd_msg"></span>
      <p class="muted" style="color:inherit;opacity:.85;margin:5px 0 9px">$upd_note</p>
      <a id="upd_link" class="btn" target="_blank" rel="noopener noreferrer" href="$upd_page">$upd_go</a>
    </div>
    <div class="kv"><b>$addr_l</b><span><code id="addr">$addr</code>
      <button class="btn" onclick="copyAddr()">$copy</button></span></div>
  </div>
</div>
<script>
var K = "$token";
var W = {activated:"$lic_act",trial:"$lic_trial",expired:"$lic_exp"};
var R = {usb:"$route_usb",wifi:"$route_wifi",none:"$route_none"};
function setv(id,v){var e=document.getElementById(id);if(e)e.textContent=v;}
function copyAddr(){
  var s=document.getElementById("addr");if(!s)return;
  var t=s.textContent;
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(t).catch(function(){pick(s);});
  }else{pick(s);}
}
function pick(s){
  var r=document.createRange();r.selectNodeContents(s);
  var w=window.getSelection();w.removeAllRanges();w.addRange(r);
}
if(K){
  var h=document.getElementById("hint");if(h)h.style.display="none";
  fetch("/api/license/status",{headers:{"X-Token":K}})
    .then(function(r){return r.json();})
    .then(function(d){setv("lic",W[d.state]||"$unknown");})
    .catch(function(){});
  fetch("/api/net?k="+encodeURIComponent(K))
    .then(function(r){return r.json();})
    .then(function(d){
      var k=(d&&d.usb)?"usb":((d&&d.wifi)?"wifi":"none");
      setv("route",R[k]);
    }).catch(function(){});
}else{
  setv("route","$unknown");setv("lic","$unknown");
}
/* v0.41：只提示有新版本，跳转官网自己下载。ok=false / 断网 / 404 时整块保持隐藏。 */
fetch("/api/update/check",{cache:"no-store"})
  .then(function(r){return r.json();})
  .then(function(d){
    if(!d||!d.ok||!d.has_update)return;
    setv("upd_msg","$upd_has".replace("{v}",d.latest||""));
    var a=document.getElementById("upd_link");
    if(a&&d.page)a.href=d.page;
    var box=document.getElementById("upd");
    if(box)box.style.display="block";
  }).catch(function(){});
</script>
</body>
</html>
""")


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def package_version():
    """版本单一信源：分发包读包根 VERSION（package_pc.py 从 git tag 写出）；
    自用版没这个文件，退而读 CHANGELOG.md 最后一节的右侧版本号。
    绝不手写常量 —— v0.36 起 drift 就是这么修掉的。"""
    p = os.path.join(ROOT, "VERSION")
    try:
        with open(p, encoding="utf-8") as f:
            v = f.read().strip()
        if v:
            return v
    except Exception:
        pass
    try:
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
            text = f.read()
        right = re.findall(r"^##\s*v[\d.]+\s*\u2192\s*(v[\d.]+)", text, re.M)
        if right:
            return right[-1]
        plain = re.findall(r"^##\s*(v[\d.]+)\s", text, re.M)
        if plain:
            return plain[-1]
    except Exception:
        pass
    return "dev"


def os_info():
    """Windows 版本与支持判定。Win10/11 内核都是 10.0，靠 build>=22000 区分。"""
    try:
        v = sys.getwindowsversion()
        major, minor, build = int(v.major), int(v.minor), int(v.build)
    except Exception:
        return "Windows", "warn", ""
    if major > 10 or (major == 10 and build >= 22000):
        return "Windows 11 (build %d)" % build, "ok", ""
    if major == 10:
        return "Windows 10 (build %d)" % build, "ok", ""
    if (major, minor) == (6, 3):
        return "Windows 8.1", "warn", ""
    if (major, minor) == (6, 1):
        return "Windows 7", "bad", ""
    return "Windows %d.%d (build %d)" % (major, minor, build), "bad", ""


def process_started():
    try:
        import psutil
        ts = psutil.Process().create_time()
    except Exception:
        ts = time.time()
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def render(lang="zh", token="", host="", addr=""):
    """host: 浏览器地址栏的 Host；addr: 手机可用的完整地址（server 侧算好）。"""
    lang = "zh" if lang == "zh" else "en"
    t = i18n.ui_strings(lang)
    T = lambda k: _esc(t.get(k, k))
    base = "http://%s/" % (host or "127.0.0.1:8865")
    tk = ("?k=" + _esc(token)) if token else ""
    dash_href = _esc(base + tk)
    settings_href = _esc(base + tk + "#settings")

    rows = []
    for grp, items in GROUPS:
        rows.append('<h2>%s</h2>' % T(grp))
        for name_key, kind in items:
            if kind == "dash":
                act = '<a class="btn" target="_blank" href="%s">%s</a>' % (dash_href, T("desk_open"))
            elif kind == "setup":
                act = '<a class="btn" target="_blank" href="/setup">%s</a>' % T("desk_open")
            elif kind == "settings":
                act = '<a class="btn" target="_blank" href="%s">%s</a>' % (settings_href, T("desk_open"))
            else:
                act = '<span class="tag">%s</span>' % T("desk_tray")
            rows.append(
                '<div class="row"><div class="txt"><div class="nm">%s</div>'
                '<p class="ds">%s</p></div>%s</div>'
                % (T(name_key), T(name_key + "_d"), act))

    os_name, os_level, _ = os_info()
    level_key = {"ok": "desk_os_ok", "warn": "desk_os_warn", "bad": "desk_os_bad"}[os_level]

    return HTML.substitute(
        lang=lang, brand=("AgentDash" if lang == "en" else "AgentDash 灵枢"),
        title=T("desk_title"), sub=T("desk_sub"),
        menu_hint=T("desk_menu_hint"), status=T("desk_status"),
        svc_l=T("desk_service"), route_l=T("desk_route"),
        lic_l=T("desk_license"), sys_l=T("desk_system"),
        running=T("desk_running"), unknown=T("desk_unknown"),
        os_name=_esc(os_name), os_level=os_level, os_label=T(level_key),
        group_about=T("desk_group_about"),
        rows="\n    ".join(rows),
        note=T("desk_note"), note_usb=T("desk_note_usb"),
        matrix_win=T("desk_matrix_win"), matrix_and=T("desk_matrix_and"),
        build=T("desk_build"), version=_esc(package_version()),
        started=T("desk_started"), started_at=_esc(process_started()),
        restart_hint=T("desk_restart_hint"),
        addr_l=T("desk_m4"), addr=_esc(addr or base + tk), copy=T("desk_copy"),
        from_tray=T("desk_from_tray"), token=_esc(token),
        lang_zh=_esc("/desktop?lang=zh" + ("&k=" + token if token else "")),
        lang_en=_esc("/desktop?lang=en" + ("&k=" + token if token else "")),
        lic_act=T("desk_state_activated"), lic_trial=T("desk_state_trial"),
        lic_exp=T("desk_state_expired"),
        route_usb=T("desk_route_usb"), route_wifi=T("desk_route_wifi"),
        route_none=T("desk_route_none"),
        upd_label=T("upd_label"), upd_has=T("upd_has"),
        upd_note=T("upd_note"), upd_go=T("upd_go"),
        upd_page=_esc(update_check.DEFAULT_PAGE),
    )
