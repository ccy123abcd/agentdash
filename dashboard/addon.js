/* RustyFiles add-on helper (injected only in addon builds of AgentDash).
 * Free-core pairing UX without a tray icon: floating "Phone setup" entry + pairing confirm bar. */
(function () {
  'use strict';
  if (!window.__AGENT_ADDON__) return;
  var qs = new URLSearchParams(location.search);
  var token = qs.get('k') || '';
  try { token = token || localStorage.getItem('agent_dash_token') || ''; } catch (e) {}
  var uiLang = (window.__AGENT_UI_LANG__ || (window.__RF_LOOK__ && window.__RF_LOOK__.uiLang) || 'en').toLowerCase();
  var zh = uiLang.indexOf('zh') === 0;
  var T = function (en, cn) { return zh ? cn : en; };

  function api(path, opts) {
    opts = opts || {};
    opts.headers = opts.headers || {};
    if (token) opts.headers['X-Token'] = token;
    return fetch(path, opts).then(function (r) { return r.json().catch(function () { return {}; }); });
  }

  /* ---- floating Phone setup button ---- */
  function addSetupButton() {
    if (document.getElementById('addonOnboardingBtn')) return;
    var a = document.createElement('a');
    a.id = 'addonOnboardingBtn';
    a.textContent = T('Phone setup', '手机安装引导');
    a.title = T('Open the 5-step phone setup guide', '打开五步手机安装引导');
    a.href = '/onboarding?app=1' + (token ? '&k=' + encodeURIComponent(token) : '');
    a.style.cssText = 'position:fixed;right:14px;bottom:14px;z-index:9999;padding:8px 14px;border-radius:999px;' +
      'background:var(--grn,#2EA043);color:#fff;font:600 12px "Segoe UI",sans-serif;text-decoration:none;' +
      'box-shadow:0 4px 14px rgba(0,0,0,.35);opacity:.92';
    document.body.appendChild(a);
  }

  /* ---- pairing confirm bar ---- */
  var bar = null;
  function ensureBar() {
    if (bar) return bar;
    bar = document.createElement('div');
    bar.id = 'addonPairBar';
    bar.style.cssText = 'position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:10000;' +
      'display:flex;flex-direction:column;gap:6px;min-width:300px;max-width:90vw;padding:10px 14px;border-radius:12px;' +
      'background:var(--card,#15181D);color:var(--tx,#E6EDF3);border:1px solid var(--line,#242A32);' +
      'box-shadow:0 10px 30px rgba(0,0,0,.5);font:13px "Segoe UI",sans-serif';
    document.body.appendChild(bar);
    return bar;
  }
  function hideBar() { if (bar) { bar.remove(); bar = null; } }
  function btn(label, primary) {
    var b = document.createElement('button');
    b.textContent = label;
    b.style.cssText = 'cursor:pointer;border-radius:8px;padding:5px 12px;font:600 12px "Segoe UI",sans-serif;border:1px solid var(--line,#242A32);' +
      (primary ? 'background:var(--grn,#2EA043);color:#fff;border-color:transparent' : 'background:transparent;color:var(--tx,#E6EDF3)');
    return b;
  }
  function row() {
    var r = document.createElement('div');
    r.style.cssText = 'display:flex;align-items:center;gap:8px;justify-content:space-between';
    return r;
  }
  function renderPair(st) {
    var pending = (st && st.pending) || [];
    if (!pending.length && !(st && st.open)) { hideBar(); return; }
    var el = ensureBar();
    el.innerHTML = '';
    pending.forEach(function (p) {
      var r = row();
      var s = document.createElement('span');
      s.textContent = T('Phone ' + p.ip + ' wants to pair', '手机 ' + p.ip + ' 请求配对');
      r.appendChild(s);
      var ok = btn(T('Approve', '允许'), true);
      ok.onclick = function () {
        api('/api/pair/confirm', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ nonce: p.nonce, allow: true }) })
          .then(function () { poll(); });
      };
      var no = btn(T('Deny', '拒绝'), false);
      no.onclick = function () {
        api('/api/pair/confirm', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ nonce: p.nonce, allow: false }) })
          .then(function () { poll(); });
      };
      r.appendChild(ok); r.appendChild(no);
      el.appendChild(r);
    });
    if (st && st.open && !pending.length) {
      var r2 = row();
      var s2 = document.createElement('span');
      s2.textContent = T('Pairing window open · ' + st.remaining + 's', '配对窗口已打开 · 剩余 ' + st.remaining + ' 秒');
      r2.appendChild(s2);
      var cl = btn(T('Close', '关闭'), false);
      cl.onclick = function () { fetch('/api/pair/close').then(poll); };
      r2.appendChild(cl);
      el.appendChild(r2);
    }
  }
  function poll() {
    fetch('/api/pair/status').then(function (r) { return r.json(); }).then(renderPair).catch(function () {});
  }

  function init() {
    addSetupButton();
    poll();
    setInterval(poll, 1500);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
