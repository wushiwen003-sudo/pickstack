/* App 库前端逻辑：对接自建 /api/appdb2/* */
(function () {
  'use strict';

  /* API 根地址。占位符 {{api_origin}} 在构建时由 build_site.py 替换：
     - 本机开发 / 同域部署 → 空串，走相对路径
     - 静态站与 API 分域（Cloudflare 上就是这种）→ 填 Worker 的完整 origin
     这么设计是为了不把部署拓扑写死在前端里。 */
  var API = ('{{api_origin}}' || '').replace(/\/+$/, '') + '/api/appdb2/';
  var $ = function (s) { return document.querySelector(s); };
  var esc = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };

  // ---------- 数字格式化 ----------
  function num(n) {
    if (n == null) return '–';
    n = +n;
    if (n >= 1e8) return (n / 1e8).toFixed(n >= 1e9 ? 0 : 1) + '亿';
    if (n >= 1e4) return (n / 1e4).toFixed(n >= 1e5 ? 0 : 1) + '万';
    return Math.round(n).toLocaleString('en-US');
  }
  function money(n) {
    if (n == null) return '–';
    n = +n;
    if (n >= 1e6) return '$' + (n / 1e6).toFixed(1) + 'M';
    if (n >= 1e3) return '$' + (n / 1e3).toFixed(1) + 'K';
    return '$' + Math.round(n);
  }
  function pct(n) { return n == null ? '–' : (n > 0 ? '+' : '') + (+n).toFixed(1) + '%'; }
  function days(n) {
    if (n == null) return '–';
    n = +n;
    if (n >= 365) return (n / 365).toFixed(1) + ' 年';
    return n + ' 天';
  }

  // ---------- 状态 ----------
  var S = {
    view: 'home',      // home | list | app | board
    home: null,
    list: null,
    filters: {},
    app: null,
    board: null,
    store: '',
    sort: 'rev',
    offset: 0,
    loading: false,
  };

  var PRESETS = [
    { k: 'all', t: '全部', f: {} },
    { k: 'early', t: '早鸟新品', f: { age_max_days: 180, rev_min: 1000 } },
    { k: 'fresh10k', t: '上架 3 个月 · 月入过 1 万', f: { age_max_days: 90, rev_min: 10000 } },
    { k: 'fresh100k', t: '今年上架 · 月入过 10 万', f: { age_max_days: 365, rev_min: 100000 } },
    { k: 'ads', t: '正在投广告', f: { ads: 'active' } },
    { k: 'small', t: '小团队', f: { small_team: 1 } },
  ];
  var SORTS = [
    ['rev', '按月收入'], ['growth', '按增速'], ['newest', '按上架时间'],
    ['rating', '按评分'], ['downloads', '按下载量'],
  ];

  // ---------- 请求 ----------
  function qs(f, extra) {
    var p = new URLSearchParams();
    Object.keys(f || {}).forEach(function (k) {
      var v = f[k];
      if (v == null || v === '' || v === false) return;
      p.set(k, v === true ? '1' : v);
    });
    Object.keys(extra || {}).forEach(function (k) { p.set(k, extra[k]); });
    return p.toString();
  }
  function api(path) {
    return fetch(API + path).then(function (r) { return r.json(); });
  }

  // ---------- toast ----------
  var toastT = 0;
  function toast(msg) {
    var el = $('#toast');
    $('#toastTx').textContent = msg;
    el.classList.add('on');
    clearTimeout(toastT);
    toastT = setTimeout(function () { el.classList.remove('on'); }, 2400);
  }

  // ---------- 复制 ----------
  function copy(text, cb) {
    function fb() {
      var ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); if (cb) cb(); } catch (e) {}
      document.body.removeChild(ta);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(cb || function () {}, fb);
    } else fb();
  }

  // ---------- 提示词 ----------
  function installPrompt() {
    return window.__PROMPT_FREE__ || '请帮我运行 npx skills add ' + (window.__REPO__ || 'stringers') + ' 安装。';
  }
  function askPrompt(d) {
    return '帮我深度调研一下 ' + d.name + '（' + location.origin + '/appdb/#app/' + d.key +
      '）：它怎么起量的、靠什么收钱、在投哪些广告、用户差评集中在哪？我想做同类产品，该从哪里切入？';
  }

  // ---------- 迷你走势 ----------
  function sparkSVG(v) {
    var a = (v || []).filter(function (x) { return x; });
    if (a.length < 3) return '';
    var w = 64, h = 24, mx = Math.max.apply(null, a), mn = Math.min.apply(null, a);
    var rg = mx - mn || 1;
    var pts = a.map(function (x, i) {
      return (i / (a.length - 1) * w).toFixed(1) + ',' + (h - (x - mn) / rg * (h - 4) - 2).toFixed(1);
    }).join(' ');
    var up = a[a.length - 1] >= a[0];
    var col = up ? 'var(--up)' : 'var(--bad)';
    return '<svg class="spark" viewBox="0 0 ' + w + ' ' + h + '" preserveAspectRatio="none">' +
      '<polyline points="' + pts + '" fill="none" stroke="' + col + '" stroke-width="1.6" ' +
      'stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }

  // ---------- 渲染：首页 ----------
  function homeHTML() {
    var H = S.home;
    if (!H) return '<div class="nil">载入中…</div>';
    var h = '';
    h += '<div class="sec-hd"><h2>' + num(H.total) + ' 个 App</h2>' +
      '<span>' + H.ncat + ' 个品类 · 数据 ' + esc(H.snap || '') + '</span></div>';
    h += '<div class="cats">';
    H.cats.slice(0, 36).forEach(function (c) {
      h += '<div class="cat" data-cat="' + esc(c.category) + '">' +
        '<div class="cat-t"><b>' + esc(c.category) + '</b><span>' + num(c.n) + ' 个</span></div>' +
        '<div class="cat-m"><i>今年新增 <b>' + num(c.fresh) + '</b></i><i>近 90 天 <b>' + num(c.d90) + '</b></i></div>' +
        '<div class="ics">' + (c.top || []).slice(0, 4).map(function (t) {
          return '<img src="' + esc(t.icon || '') + '" alt="" loading="lazy" onerror="this.style.visibility=\'hidden\'">';
        }).join('') + '</div></div>';
    });
    h += '</div>';
    h += '<div class="sec-hd"><h2>按条件看</h2><span>点一下筛一批</span></div>';
    h += '<div class="chips">' + PRESETS.map(function (p) {
      return '<button class="chip" data-preset="' + p.k + '">' + esc(p.t) + '</button>';
    }).join('') + '</div>';
    return h;
  }

  // ---------- 渲染：列表 ----------
  function rowHTML(d) {
    var tags = '';
    if (d.ads_active > 0) tags += '<span class="tg up">在投 ' + d.ads_active + ' 条广告</span>';
    if (d.age_days != null && d.age_days <= 180) tags += '<span class="tg gd">上架 ' + days(d.age_days) + '</span>';
    if (d.growth_pct != null && Math.abs(d.growth_pct) >= 15) {
      tags += '<span class="tg ' + (d.growth_pct > 0 ? 'up' : 'bd') + '">增速 ' + pct(d.growth_pct) + '</span>';
    }
    if (d.grade) tags += '<span class="tg nt">' + esc(d.grade) + ' 级</span>';
    return '<div class="row" data-key="' + esc(d.key) + '">' +
      '<img class="ico" src="' + esc(d.icon || '') + '" alt="" loading="lazy" onerror="this.style.visibility=\'hidden\'">' +
      '<div class="row-i"><div class="row-n">' + esc(d.name) +
      '<small>' + esc(d.developer || '') + (d.category ? ' · ' + esc(d.category) : '') + '</small></div>' +
      '<div class="row-d">' + esc(d.what || '') + '</div></div>' +
      '<div class="row-tags">' + tags + '</div>' +
      sparkSVG(d.spark) +
      '<div class="row-r"><b class="num">' + money(d.rev) + '</b><small>估算月收入</small></div></div>';
  }

  function listHTML() {
    var L = S.list;
    if (!L) return '<div class="nil">载入中…</div>';
    var f = S.filters, h = '';
    h += '<div class="btop"><button class="back" id="goHome">← 返回 App 库</button></div>';
    h += '<div class="toolbar"><h2>' + esc(f.title || 'App 列表') + '</h2>' +
      '<span class="cnt">共 ' + num(L.total) + ' 个，显示 ' + L.items.length + ' 个</span><span class="sp"></span>' +
      '<div class="seg" id="storeSeg">' +
      [['', '全部'], ['ios', 'App Store'], ['play', 'Google Play']].map(function (o) {
        return '<button data-store="' + o[0] + '" class="' + (S.store === o[0] ? 'on' : '') + '">' + o[1] + '</button>';
      }).join('') + '</div>' +
      '<select class="sel" id="sortSel">' + SORTS.map(function (o) {
        return '<option value="' + o[0] + '"' + (S.sort === o[0] ? ' selected' : '') + '>' + o[1] + '</option>';
      }).join('') + '</select></div>';
    if (L.stats) {
      h += '<div class="chips"><span class="chip">品类 ' + num(L.stats.n) + ' 个</span>' +
        '<span class="chip">平均月入 ' + money(L.stats.avg_rev) + '</span>' +
        '<span class="chip">最高 ' + money(L.stats.max_rev) + '</span>' +
        '<span class="chip">平均评分 ' + (L.stats.avg_rating || 0).toFixed(2) + '</span></div>';
    }
    h += '<div class="rows">' + L.items.map(rowHTML).join('') + '</div>';
    if (L.items.length < L.total) {
      h += '<div class="more"><button class="btn g" id="loadMore">再加载 30 个</button></div>';
    }
    return h;
  }

  // ---------- 渲染：详情 ----------
  function detailHTML() {
    var d = S.app;
    if (!d) return '<div class="nil">载入中…</div>';
    var h = '';
    h += '<div class="btop"><button class="back" id="goBack">← 返回</button></div>';
    h += '<div class="dhead"><img src="' + esc(d.icon || '') + '" alt="">' +
      '<div class="dh"><h1>' + esc(d.name) + '</h1>' +
      '<div class="sub">' + esc(d.what || '') + '</div>' +
      '<div class="meta">' +
      (d.developer ? '<span>' + esc(d.developer) + '</span>' : '') +
      (d.category ? '<span>' + esc(d.category) + '</span>' : '') +
      '<span>' + (d.store === 'ios' ? 'App Store' : 'Google Play') + '</span>' +
      (d.release_date ? '<span>上架 ' + esc(d.release_date) + '</span>' : '') +
      (d.grade ? '<span>' + esc(d.grade) + ' 级</span>' : '') +
      '</div>' +
      '<div class="dacts">' +
      '<button class="btn sm" id="askAI">复制提问 · 让 AI 深度调研</button>' +
      '<button class="btn sm g" id="askWave">复制提问 · 分析这条赛道</button>' +
      (d.url ? '<a class="btn sm g" href="' + esc(d.url) + '" target="_blank" rel="noopener">商店页 ↗</a>' : '') +
      '</div></div></div>';

    h += '<div class="kpis">' +
      '<div><b class="num">' + money(d.rev) + '</b><span>估算月收入</span>' +
      '<em>区间 ' + money(d.rev_lo) + ' – ' + money(d.rev_hi) + '</em></div>' +
      '<div><b class="num">' + num(d.downloads_month) + '</b><span>月下载</span>' +
      '<em>' + (d.downloads_basis === 'model' ? '模型估算' : esc(d.downloads_basis || '')) + '</em></div>' +
      '<div><b class="num">' + (d.rating == null ? '–' : d.rating) + '</b><span>评分</span>' +
      '<em>' + num(d.ratings) + ' 条评价</em></div>' +
      '<div><b class="num">' + days(d.age_days) + '</b><span>上架至今</span>' +
      '<em>增速 ' + pct(d.growth_pct) + '</em></div></div>';

    h += '<div class="grid2">';
    h += '<div class="card"><h3>关键信息</h3><dl class="kv">' +
      '<dt>开发者</dt><dd>' + esc(d.developer || '–') + '（名下 ' + num(d.dev_apps) + ' 个 App，合计 ' + money(d.dev_rev) + '/月）</dd>' +
      '<dt>品类</dt><dd>' + esc(d.category || '–') + (d.genre ? ' · ' + esc(d.genre) : '') + '</dd>' +
      '<dt>美区畅销榜</dt><dd>总榜 ' + (d.us_grossing_overall || '–') + ' / 品类榜 ' + (d.us_grossing_cat || '–') +
      '（' + (d.grossing_countries || '–') + ' 个国家在榜）</dd>' +
      '<dt>广告</dt><dd>' + (d.ads_checked
        ? '在投 ' + (d.ads_active || 0) + ' 条 · 近 7 天新增 ' + (d.ads_new_7d || 0) + ' 条 · 最长投放 ' + (d.ads_longest_days || '–') + ' 天'
        : '未核查') + '</dd>' +
      '<dt>价格</dt><dd>' + (d.price ? '$' + d.price : '免费') + (d.has_iap ? ' · 含内购' : '') + '</dd>' +
      (d.why ? '<dt>调研结论</dt><dd>' + esc(d.why) + '</dd>' : '') +
      '</dl></div>';

    var comps = d.competitors || [];
    h += '<div class="card"><h3>同品类竞品</h3>' +
      (comps.length ? comps.map(function (c) {
        return '<div class="mini" data-key="' + esc(c.key) + '"><img src="' + esc(c.icon || '') + '" alt="" loading="lazy">' +
          '<b>' + esc(c.name) + '</b><span>' + money(c.rev) + '/月</span></div>';
      }).join('') : '<div class="note">暂无同品类数据</div>') + '</div>';
    h += '</div>';

    var sib = d.dev_other || [];
    if (sib.length) {
      h += '<div class="card" style="margin-top:26px"><h3>同开发者的其他 App</h3>' +
        sib.map(function (c) {
          return '<div class="mini" data-key="' + esc(c.key) + '"><img src="' + esc(c.icon || '') + '" alt="" loading="lazy">' +
            '<b>' + esc(c.name) + '</b><span>' + money(c.rev) + '/月</span></div>';
        }).join('') + '</div>';
    }

    h += '<div class="card" style="margin-top:26px"><h3>商店截图</h3>' +
      '<div class="shots" id="shots"><div class="note">载入中…</div></div></div>';

    h += '<p class="note">收入与下载为模型估算值，区间反映估算不确定性；实际数值以商店后台为准。' +
      '本页数据来自本地克隆库（' + num(S.home ? S.home.total : 0) + ' 个 App）。</p>';
    return h;
  }

  // ---------- 渲染：清单页 ----------
  function boardHTML() {
    var b = S.board;
    if (!b) return '<div class="nil">载入中…</div>';
    if (b.error) return '<div class="btop"><button class="back" id="goHome">← 返回 App 库</button></div><div class="nil">' + esc(b.error) + '</div>';
    var tot = b.items.reduce(function (s, x) { return s + (x.rev || 0); }, 0);
    var h = '<div class="btop"><button class="back" id="goHome">← 返回 App 库</button>' +
      '<button class="btn sm" id="copyBoard">复制清单链接</button></div>';
    h += '<div class="bhd"><h1>' + esc(b.title || '选品清单') + '</h1>' +
      '<p>' + b.items.length + ' 个正在起量的方向，带估算月收入和一句点评。</p>' +
      '<div class="bsum"><span>合计月入 <b>' + money(tot) + '</b></span>' +
      '<span>中位 <b>' + money(b.items.length ? b.items.map(function (x) { return x.rev || 0; })
        .sort(function (a, c) { return a - c; })[Math.floor(b.items.length / 2)] : 0) + '</b></span>' +
      '<span>数据 <b>' + esc(b.snap || '') + '</b></span></div></div>';
    h += '<div class="rows">' + b.items.map(rowHTML).join('') + '</div>';
    return h;
  }

  // ---------- 主渲染 ----------
  function render() {
    var el = $('#main');
    var h = S.view === 'app' ? detailHTML()
      : S.view === 'list' ? listHTML()
      : S.view === 'board' ? boardHTML()
      : homeHTML();
    el.innerHTML = h;
    $('#hdP').textContent = S.view === 'home'
      ? '全球 iOS & Android App 商业数据 · 每天更新'
      : (S.view === 'app' && S.app ? S.app.name : (S.filters.title || 'App 库'));
    if (S.view === 'app' && S.app) loadShots(S.app.key);
    bind();
  }

  function loadShots(key) {
    api('store?key=' + encodeURIComponent(key)).then(function (r) {
      var box = $('#shots');
      if (!box) return;
      var shots = (r && r.shots) || [];
      box.innerHTML = shots.length
        ? shots.map(function (s) { return '<img src="' + esc(s) + '" alt="" loading="lazy">'; }).join('')
        : '<div class="note">这个 App 没有收录截图。</div>';
    }).catch(function () {
      var box = $('#shots');
      if (box) box.innerHTML = '<div class="note">截图载入失败。</div>';
    });
  }

  // ---------- 事件绑定 ----------
  function bind() {
    var b;
    if ((b = $('#goHome'))) b.onclick = function () { goHome(); };
    if ((b = $('#goBack'))) b.onclick = function () { history.back(); };
    if ((b = $('#loadMore'))) b.onclick = function () { loadMore(); };
    if ((b = $('#sortSel'))) b.onchange = function () { S.sort = this.value; reload(); };
    if ((b = $('#storeSeg'))) {
      b.querySelectorAll('button').forEach(function (x) {
        x.onclick = function () { S.store = this.dataset.store; reload(); };
      });
    }
    document.querySelectorAll('.cat').forEach(function (c) {
      c.onclick = function () { openList({ category: this.dataset.cat }, this.dataset.cat); };
    });
    document.querySelectorAll('.chip[data-preset]').forEach(function (c) {
      c.onclick = function () {
        var p = PRESETS.filter(function (x) { return x.k === this.dataset.preset; }.bind(this))[0];
        if (p) openList(p.f, p.t);
      };
    });
    document.querySelectorAll('.row[data-key],.mini[data-key]').forEach(function (r) {
      r.onclick = function () { openApp(this.dataset.key); };
    });
    if ((b = $('#askAI'))) b.onclick = function () {
      copy(askPrompt(S.app), function () { toast('已复制提问，粘贴给你的 AI 即可'); });
    };
    if ((b = $('#askWave'))) b.onclick = function () {
      var d = S.app;
      copy('帮我分析「' + (d.category || d.name) + '」这条赛道（' + location.origin + '/appdb/#app/' + d.key +
        '）：谁领头、后进者里谁赚到钱了、现在还能不能跟？给我一个小团队能做的切入角度。',
        function () { toast('已复制提问，粘贴给你的 AI 即可'); });
    };
    if ((b = $('#copyBoard'))) b.onclick = function () {
      copy(location.href, function () { toast('已复制清单链接'); });
    };
  }

  // ---------- 路由动作 ----------
  function goHome() {
    S.view = 'home'; S.filters = {}; S.offset = 0;
    history.replaceState(null, '', '/appdb/');
    render();
  }

  function openList(f, title) {
    S.view = 'list';
    S.filters = Object.assign({}, f, { title: title });
    S.offset = 0;
    S.list = null;
    history.pushState({ v: 'list', f: f, t: title }, '', '/appdb/#list');
    render();
    reload();
  }

  function reload() {
    var f = Object.assign({}, S.filters, { store: S.store || undefined, sort: S.sort });
    delete f.title;
    api('list?' + qs(f, { limit: 30, offset: S.offset })).then(function (r) {
      if (!S.list || S.offset === 0) S.list = r;
      else { S.list.items = S.list.items.concat(r.items); S.list.total = r.total; }
      render();
    });
  }

  function loadMore() {
    S.offset += 30;
    var btn = $('#loadMore');
    if (btn) { btn.disabled = true; btn.textContent = '加载中…'; }
    reload();
  }

  function openApp(key) {
    S.view = 'app'; S.app = null;
    history.pushState({ v: 'app', k: key }, '', '/appdb/#app/' + encodeURIComponent(key));
    render();
    api('app?key=' + encodeURIComponent(key)).then(function (d) {
      if (d && !d.error) { S.app = d; render(); }
      else { S.app = { name: key, key: key }; render(); }
    });
  }

  function openBoard(id) {
    S.view = 'board'; S.board = null;
    history.pushState({ v: 'board', id: id }, '', '/appdb/#b/' + encodeURIComponent(id));
    render();
    api('board?id=' + encodeURIComponent(id)).then(function (d) { S.board = d; render(); });
  }

  // ---------- 搜索 ----------
  var sgT = 0;
  function bindSearch() {
    var inp = $('#q'), box = $('#sg');
    inp.addEventListener('input', function () {
      var v = this.value.trim();
      clearTimeout(sgT);
      if (v.length < 2) { box.innerHTML = ''; return; }
      sgT = setTimeout(function () {
        api('suggest?q=' + encodeURIComponent(v)).then(function (r) {
          var items = (r && r.items) || [];
          if (!items.length) { box.innerHTML = ''; return; }
          box.innerHTML = '<div class="sg">' + items.map(function (x) {
            return '<div class="sg-i" data-key="' + esc(x.key) + '"><img src="' + esc(x.icon || '') + '" alt="">' +
              '<b>' + esc(x.name) + '</b><span>' + esc(x.developer || '') + ' · ' + money(x.rev) + '</span></div>';
          }).join('') + '</div>';
          box.querySelectorAll('.sg-i').forEach(function (el) {
            el.onmousedown = function (e) { e.preventDefault(); box.innerHTML = ''; openApp(this.dataset.key); };
          });
        });
      }, 220);
    });
    inp.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        var v = this.value.trim();
        if (v) { box.innerHTML = ''; openList({ q: v }, '搜索「' + v + '」'); }
      } else if (e.key === 'Escape') box.innerHTML = '';
    });
    inp.addEventListener('blur', function () { setTimeout(function () { box.innerHTML = ''; }, 180); });
    $('#srchBtn').onclick = function () {
      var v = inp.value.trim();
      if (v) { box.innerHTML = ''; openList({ q: v }, '搜索「' + v + '」'); }
    };
  }

  // ---------- 安装按钮 ----------
  function bindInstall() {
    var b = $('#inst');
    b.onclick = function () {
      var self = this;
      copy(installPrompt(), function () {
        self.classList.add('ok');
        self.querySelector('.bd span').textContent = '已复制';
        toast('已复制，粘贴发给你的 AI 即可装好');
        setTimeout(function () {
          self.classList.remove('ok');
          self.querySelector('.bd span').textContent = '发给 AI 安装';
        }, 2200);
      });
    };
  }

  // ---------- 初始化 ----------
  function boot() {
    bindSearch();
    bindInstall();
    $('#hdH').onclick = goHome;

    var h = location.hash || '';
    var m;
    if ((m = /^#app\/(.+)$/.exec(h))) {
      S.home = null;
      api('home').then(function (d) { S.home = d; openApp(decodeURIComponent(m[1])); });
    } else if ((m = /^#b\/(.+)$/.exec(h))) {
      api('home').then(function (d) { S.home = d; openBoard(decodeURIComponent(m[1])); });
    } else {
      api('home').then(function (d) { S.home = d; render(); });
    }

    window.addEventListener('popstate', function (e) {
      var st = e.state;
      if (st && st.v === 'app') { S.view = 'app'; S.app = null; render(); openApp(st.k); }
      else if (st && st.v === 'board') openBoard(st.id);
      else if (st && st.v === 'list') { S.view = 'list'; S.filters = Object.assign({}, st.f, { title: st.t }); S.list = null; render(); reload(); }
      else goHome();
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
