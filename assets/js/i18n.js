/* ============================================================
   i18n.js —— 中 / EN 一键切换
   ------------------------------------------------------------
   不做词典、不做模板：需要翻译的元素自己在生成期带上 data-en，
   这里是唯一的运行时实现。理由是这个站的文案都出自三个生成器，
   在生成器里写双语比在 JSON 里维护一份 key 表更不容易漏。

   英文模式只覆盖「界面」——导航、板块名、榜单标题与说明、按钮、页脚。
   报告与档案的正文仍是中文，页面顶部会有一条说明，不假装已经翻译完。

   约定：
     data-en="English"          替换元素内容（允许内联标签）
     data-en-title="..."        title
     data-en-aria="..."         aria-label
     data-en-ph="..."           placeholder
   切回中文时用首次切换前存下的 data-zh-*，不依赖重新生成。
   ============================================================ */
(function () {
  var D = document, R = D.documentElement;
  var KEY = 'moshan_lang';
  var ATTRS = [['title', 'title'], ['aria', 'aria-label'], ['ph', 'placeholder']];

  var lang = 'zh';
  try {
    if (localStorage.getItem(KEY) === 'en') lang = 'en';
  } catch (e) {}
  var m = location.search.match(/[?&]lang=(en|zh)\b/);
  if (m) lang = m[1];

  function swapAttr(el, srcAttr, target, on, zhKey) {
    if (!el.hasAttribute(srcAttr)) return;
    if (on) {
      if (!el.hasAttribute(zhKey)) el.setAttribute(zhKey, el.getAttribute(target) || '');
      el.setAttribute(target, el.getAttribute(srcAttr));
    } else if (el.hasAttribute(zhKey)) {
      el.setAttribute(target, el.getAttribute(zhKey));
    }
  }

  function apply(l) {
    var on = l === 'en';
    R.setAttribute('data-lang', l);
    R.setAttribute('lang', on ? 'en' : 'zh-CN');

    var nodes = D.querySelectorAll('[data-en]');
    for (var i = 0; i < nodes.length; i++) {
      var n = nodes[i];
      if (on) {
        if (!n.hasAttribute('data-zh')) n.setAttribute('data-zh', n.innerHTML);
        n.innerHTML = n.getAttribute('data-en');
      } else if (n.hasAttribute('data-zh')) {
        n.innerHTML = n.getAttribute('data-zh');
      }
    }
    for (var a = 0; a < ATTRS.length; a++) {
      var src = 'data-en-' + ATTRS[a][0], tgt = ATTRS[a][1];
      var els = D.querySelectorAll('[' + src + ']');
      for (var j = 0; j < els.length; j++) {
        swapAttr(els[j], src, tgt, on, 'data-zh-' + ATTRS[a][0]);
      }
    }
    note(on);
    var btn = D.querySelector('[data-pb="lang"]');
    if (btn) {
      btn.textContent = on ? 'EN' : '中';
      btn.setAttribute('title', on ? '切回中文' : 'Switch to English');
      btn.setAttribute('aria-label', on ? '切回中文' : 'Switch to English');
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
  }

  /* 英文模式顶部那条说明：只出现在有正文的页面，可关掉 */
  function note(on) {
    var n = D.querySelector('.i18n-note');
    if (!on) {
      if (n) n.hidden = true;
      return;
    }
    if (!n) {
      var main = D.querySelector('main');
      if (!main) return;
      n = D.createElement('div');
      n.className = 'i18n-note';
      n.innerHTML = '<span><b>Interface in English.</b> Report and dossier bodies are still '
        + 'in Chinese — the translation is being rolled out section by section.</span>'
        + '<button type="button" aria-label="Dismiss">×</button>';
      n.querySelector('button').addEventListener('click', function () { n.hidden = true; });
      main.parentNode.insertBefore(n, main);
    }
    n.hidden = false;
  }

  function set(l, remember) {
    lang = l === 'en' ? 'en' : 'zh';
    apply(lang);
    if (remember) {
      try { localStorage.setItem(KEY, lang); } catch (e) {}
      // 让 search.js 这类后建面板跟着换文案
      try { D.dispatchEvent(new CustomEvent('lang:change', { detail: lang })); } catch (e) {}
    }
  }

  var btn = D.querySelector('[data-pb="lang"]');
  if (btn) {
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      set(lang === 'en' ? 'zh' : 'en', true);
    });
  }

  apply(lang);
  if (lang === 'en') {
    try { D.dispatchEvent(new CustomEvent('lang:change', { detail: 'en' })); } catch (e) {}
  }
  window.I18N = { get: function () { return lang; }, set: set };
})();
