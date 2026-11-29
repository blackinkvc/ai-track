/* ============================================================
   search.js —— 全站搜索（⌘K）
   ------------------------------------------------------------
   索引在 assets/search-index.json（tools/build_search.py 生成），
   第一次打开面板才 fetch，不占首屏。

   匹配不做分词：中文按子串，多个关键词用空格分开、全部命中才算。
   在 292 条、每条约 400 字的规模上，子串扫描是一次 O(n) 的
   indexOf 循环，比引一个分词库快得多，也不会切错词。
   ============================================================ */
(function () {
  var D = document;
  var btn = D.querySelector('[data-pb="search"]');
  if (!btn) return;

  /* 站点根：pagebar.js 一定在 <root>/assets/js/ 下，从它的 src 反推，
     比让每个生成器都给 body 写一个 data-root 稳。 */
  var s = D.querySelector('script[src*="assets/js/pagebar.js"]');
  var ROOT = s ? s.src.replace(/assets\/js\/pagebar\.js.*$/, '') : (location.origin + '/');
  var INDEX_URL = ROOT + 'assets/search-index.json';

  var docs = null, loading = false, failed = false;
  var box = null, input = null, list = null, hint = null, count = null;
  var active = -1, hits = [];

  function esc(t) {
    return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  /* 命中词包 <mark>：先转义再插标签，顺序不能反 */
  function mark(text, terms) {
    var out = esc(text);
    for (var i = 0; i < terms.length; i++) {
      var t = esc(terms[i]);
      if (!t) continue;
      out = out.replace(new RegExp(t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi'),
                        function (m) { return '<mark>' + m + '</mark>'; });
    }
    return out;
  }

  function score(d, terms) {
    var t = d.t.toLowerCase(), x = d.x.toLowerCase(), sec = (d.s || '').toLowerCase();
    var sum = 0;
    for (var i = 0; i < terms.length; i++) {
      var q = terms[i], it = t.indexOf(q), ix = x.indexOf(q), is = sec.indexOf(q);
      if (it < 0 && ix < 0 && is < 0) return -1;
      if (it === 0) sum += 40;
      else if (it > 0) sum += 24;
      if (is >= 0) sum += 8;
      if (ix >= 0) sum += 6;
    }
    // 同分时板块页、档案优先于长报告，首页置顶
    if (d.k === '板块') sum += 6;
    if (d.k === '档案') sum += 3;
    return sum;
  }

  /* 摘要窗口：围绕第一个命中词开窗，命中在很后面时也能看见上下文 */
  function snippet(d, terms) {
    var x = d.x || '';
    var at = -1;
    for (var i = 0; i < terms.length; i++) {
      var p = x.toLowerCase().indexOf(terms[i]);
      if (p >= 0 && (at < 0 || p < at)) at = p;
    }
    if (at < 60) return { text: x.slice(0, 116), cut: false };
    var from = Math.max(0, at - 34);
    return { text: x.slice(from, from + 116), cut: from > 0 };
  }

  function render(q) {
    // 索引还没回来：面板一开就敲字会走到这里（慢网下尤其常见），
    // 以前直接读 docs.length 会抛空引用，结果列表整个不出现。
    if (!docs) {
      list.innerHTML = '';
      hint.hidden = false;
      hint.innerHTML = failed
        ? '索引没加载成功。跑一次 <code>python3 tools/build_search.py</code> 再刷新。'
        : '正在载入索引…';
      count.textContent = '';
      hits = []; active = -1;
      return;
    }
    var terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) {
      list.innerHTML = '';
      hint.hidden = false;
      hint.innerHTML = '<b>搜什么</b>：板块名（硬件 / 公司）、报告标题里的词（CoWoS）、'
        + '公司或人名（台积电 / 林俊旸）、指标（HBM 带宽）。<br>多个词用空格分开，'
        + '会按「全部命中」筛。';
      count.textContent = docs.length + ' 条可搜';
      active = -1; hits = [];
      return;
    }

    var scored = [];
    for (var i = 0; i < docs.length; i++) {
      var sc = score(docs[i], terms);
      if (sc >= 0) scored.push([sc, docs[i]]);
    }
    scored.sort(function (a, b) { return b[0] - a[0]; });
    hits = scored.slice(0, 24).map(function (x) { return x[1]; });
    active = hits.length ? 0 : -1;

    if (!hits.length) {
      list.innerHTML = '';
      hint.hidden = false;
      hint.innerHTML = '没找到「<b>' + esc(q) + '</b>」。可以试试更短的词，'
        + '或者只搜公司 / 指标名。';
      count.textContent = '0 条';
      return;
    }

    hint.hidden = true;
    list.innerHTML = hits.map(function (d, i) {
      var sn = snippet(d, terms);
      return '<li><a class="srch-r' + (i === 0 ? ' on' : '') + '" href="' + ROOT + d.u + '">'
        + '<span class="srch-k">' + esc(d.k) + '</span>'
        + '<b>' + mark(d.t, terms) + '</b>'
        + '<span class="srch-s">' + esc(d.s) + ' · ' + (sn.cut ? '…' : '')
        + mark(sn.text, terms) + '</span></a></li>';
    }).join('');
    count.textContent = scored.length + ' 条' + (scored.length > 24 ? '，显示前 24' : '');
    paint();
  }

  function paint() {
    var as = list.querySelectorAll('.srch-r');
    for (var i = 0; i < as.length; i++) as[i].classList.toggle('on', i === active);
    if (as[active]) {
      var r = as[active].getBoundingClientRect(), c = list.parentNode.getBoundingClientRect();
      if (r.bottom > c.bottom - 6) list.parentNode.scrollTop += r.bottom - c.bottom + 12;
      else if (r.top < c.top + 6) list.parentNode.scrollTop -= c.top - r.top + 12;
    }
  }

  function move(step) {
    if (!hits.length) return;
    active = (active + step + hits.length) % hits.length;
    paint();
  }

  function go() {
    if (active >= 0 && hits[active]) location.href = ROOT + hits[active].u;
  }

  function build() {
    box = D.createElement('div');
    box.className = 'srch';
    box.hidden = true;
    box.innerHTML =
      '<div class="srch-mask" data-x="1"></div>' +
      '<div class="srch-panel" role="dialog" aria-modal="true" aria-label="搜索全站">' +
        '<div class="srch-in">' +
          '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.4"/>' +
          '<path d="M15.8 15.8 20 20"/></svg>' +
          '<input type="search" class="srch-q" autocomplete="off" spellcheck="false" ' +
            'placeholder="搜板块、报告、档案、公司名…" aria-label="搜索关键词">' +
          '<kbd>ESC</kbd>' +
        '</div>' +
        '<div class="srch-scroll"><p class="srch-hint"></p><ul class="srch-list"></ul></div>' +
        '<div class="srch-foot"><span>↑↓ 选择 · ↵ 打开 · Esc 关闭</span>' +
          '<span class="srch-count"></span></div>' +
      '</div>';
    D.body.appendChild(box);
    input = box.querySelector('.srch-q');
    list = box.querySelector('.srch-list');
    hint = box.querySelector('.srch-hint');
    count = box.querySelector('.srch-count');

    input.addEventListener('input', function () { render(input.value.trim()); });
    list.addEventListener('click', function (e) { if (e.target.closest('a')) close(); });
    box.addEventListener('click', function (e) {
      if (e.target.getAttribute('data-x')) close();
    });
    box.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); move(1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
      else if (e.key === 'Enter') { e.preventDefault(); go(); }
      else if (e.key === 'Escape') { e.preventDefault(); close(); }
    });
  }

  function syncLang() {
    // 英文模式下把面板文案也换掉（i18n.js 只处理静态 DOM，面板是后建的）
    if (!box) return;
    var en = D.documentElement.getAttribute('data-lang') === 'en';
    input.placeholder = en ? 'Search sections, reports, dossiers…' : '搜板块、报告、档案、公司名…';
    box.querySelector('.srch-foot span').textContent =
      en ? '↑↓ select · ↵ open · Esc close' : '↑↓ 选择 · ↵ 打开 · Esc 关闭';
  }

  function open() {
    if (!box) build();
    box.hidden = false;
    D.documentElement.classList.add('srch-open');
    syncLang();
    input.value = '';
    input.focus();
    if (docs) { render(''); return; }
    if (failed) { hint.innerHTML = '索引没加载成功。跑一次 <code>python3 tools/build_search.py</code> 再刷新。'; return; }
    hint.hidden = false;
    hint.textContent = '正在载入索引…';
    if (loading) return;
    loading = true;
    fetch(INDEX_URL).then(function (r) { return r.json(); }).then(function (j) {
      docs = j.docs || [];
      loading = false;
      render(input.value.trim());
    }).catch(function () {
      loading = false; failed = true;
      hint.hidden = false;
      hint.innerHTML = '索引没加载成功。跑一次 <code>python3 tools/build_search.py</code> 再刷新。';
    });
  }

  function close() {
    if (!box || box.hidden) return;
    box.hidden = true;
    D.documentElement.classList.remove('srch-open');
    btn.focus({ preventScroll: true });
  }

  btn.addEventListener('click', function (e) { e.stopPropagation(); open(); });

  D.addEventListener('keydown', function (e) {
    var tag = (e.target.tagName || '').toLowerCase();
    var typing = tag === 'input' || tag === 'textarea' || e.target.isContentEditable;
    if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) {
      e.preventDefault();
      if (box && !box.hidden) close(); else open();
    } else if (e.key === '/' && !typing) {
      e.preventDefault(); open();
    } else if (e.key === 'Escape' && box && !box.hidden) {
      close();
    }
  });

  // 语言切换后同步面板里的英文
  D.addEventListener('lang:change', syncLang);
})();
