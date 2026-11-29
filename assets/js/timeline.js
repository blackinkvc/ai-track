/* 统一时间线：按阶段 / 层 / 是否范式改变过滤，滚动时高亮当前年份。
   过滤只碰 DOM 属性，不重排数据，所以刷新后回到默认状态也不会错位。 */
(function () {
  var root = document.querySelector('.blk-tl');
  if (!root) return;

  var rows = [].slice.call(root.querySelectorAll('.tl-row'));
  var groups = [].slice.call(root.querySelectorAll('.tl-yg'));
  var eras = [].slice.call(root.querySelectorAll('.tl-era'));
  var countEl = root.querySelector('[data-role="count"]');
  var flagBtn = root.querySelector('[data-role="flag"]');
  var state = { stage: 'all', layer: 'all', flag: false };

  function apply() {
    var n = 0;
    rows.forEach(function (r) {
      var ok = true;
      if (state.stage !== 'all' && r.dataset.stage !== state.stage) ok = false;
      if (ok && state.layer !== 'all' && r.dataset.layer !== state.layer) ok = false;
      if (ok && state.flag && r.dataset.flag !== '1') ok = false;
      r.hidden = !ok;
      if (ok) n++;
    });

    // 空的年份组要整组收起，否则会剩一条空轴和一个孤零零的年份
    groups.forEach(function (g) {
      g.hidden = !g.querySelector('.tl-row:not([hidden])');
    });

    // 阶段头跟着它后面那段年份组走；全空就不显示这个阶段
    eras.forEach(function (e) {
      var any = false, el = e.nextElementSibling;
      while (el && !el.classList.contains('tl-era')) {
        if (el.classList.contains('tl-yg') && !el.hidden) any = true;
        el = el.nextElementSibling;
      }
      e.hidden = !any;
    });

    if (countEl) countEl.textContent = n + ' 条';
  }

  root.querySelectorAll('.tl-seg').forEach(function (seg) {
    var role = seg.dataset.role;
    seg.addEventListener('click', function (ev) {
      var b = ev.target.closest('button');
      if (!b || !seg.contains(b)) return;
      seg.querySelectorAll('button').forEach(function (x) {
        x.classList.toggle('on', x === b);
      });
      if (role === 'stage') state.stage = b.dataset.v;
      else state.layer = b.dataset.v;
      apply();
    });
  });

  if (flagBtn) {
    flagBtn.addEventListener('click', function () {
      state.flag = !state.flag;
      flagBtn.setAttribute('aria-pressed', state.flag ? 'true' : 'false');
      apply();
    });
  }

  // 滚动时让年份刻度条跟上：滚到哪一年，刻度就高亮哪一格
  if ('IntersectionObserver' in window && groups.length) {
    var links = {};
    root.querySelectorAll('.tl-scale a').forEach(function (a) {
      links[(a.getAttribute('href') || '').slice(1)] = a;
    });
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        var a = links[en.target.id];
        if (!a || a.classList.contains('on')) return;
        root.querySelectorAll('.tl-scale a.on').forEach(function (x) {
          x.classList.remove('on');
        });
        a.classList.add('on');
        // 刻度条本身也横向滚，别让当前年跑出可视区
        var sc = a.parentNode;
        var r = a.getBoundingClientRect(), sr = sc.getBoundingClientRect();
        if (r.left < sr.left || r.right > sr.right) {
          sc.scrollLeft += (r.left - sr.left) - sr.width / 2 + r.width / 2;
        }
      });
    }, { rootMargin: '-120px 0px -72% 0px' });
    groups.forEach(function (g) { io.observe(g); });
  }

  apply();
})();
