#!/usr/bin/env python3
"""生成 `?pick=` 对比看板页（skills / styles / aso / motion 共用一套模板）。

为什么需要
----------
skill 文档里多处让 agent 把一个 `?pick=<slug,slug>&q=…&s=…&w=…&tags=…` 链接
交给用户（design-skills.md 的核心交付物就是它）。但站点是纯静态渲染的 md，
页面里没有任何 JS —— 实测 `dist/skills/index.html` 的 `<script>` 标签数为 0，
所以这些深链参数**完全不生效**：用户点进去只是普通列表页，选不中任何参考。
agent 交付的最后一公里断了。

这个脚本给每个库额外产出一个 `pick/index.html`：自包含（内嵌 JSON + 原生 JS，
不依赖任何外部资源），按 URL 参数渲染对比看板。

参数约定（与 design-skills.md 的生成脚本严格一致，不要改）：
    pick   逗号分隔的 slug，按推荐顺序
    q      标题（8–24 个中文字符）
    s      结论（40–80 个中文字符）
    w      `|` 分隔的逐条理由，与 pick 一一对应、顺序一致
    tags   逗号分隔的短标签

只渲染库里真实存在的 slug；不存在的会在页面上明确列出来（而不是静默丢弃），
因为 agent 拼错 slug 时需要看得见。**绝不编造**：卡片上没有的字段一律不显示，
原站承诺的「60fps 录屏 / 左无右有对比」本库没有数据，看板不提供。

用法：
    python3 scripts/build_pick.py              # 全部
    python3 scripts/build_pick.py --lib skills # 单个
"""
import argparse
import json
import os
import re
import sqlite3
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, 'dist')
DB = os.path.join(ROOT, 'data', 'pickstack.db')

# 每个库的：数据来源、详情页 URL 模板、标题、slug 字段名
LIBS = {
    'skills': {
        'src': 'tar',
        'tar': os.path.join(DIST, 'skills', 'data', 'skills-cards.tar.gz'),
        'detail': '/skills/cards/{slug}.md',
        'title': '开源设计 Skill 对比看板',
        'unit': '个 Skill',
    },
    'styles': {
        'src': 'db',
        'table': 'styles',
        'detail': '/styles/cards/{slug}.md',
        'title': 'UI 风格对比看板',
        'unit': '套风格',
    },
    'aso': {
        'src': 'db',
        'table': 'aso_apps',
        'detail': '/aso/reports/{slug}.md',
        'title': '商店页参考对比看板',
        'unit': '款 App',
    },
    'motion': {
        'src': 'db',
        'table': 'motions',
        'detail': '/motion/?m={slug}',
        'title': '动效对比看板',
        'unit': '条动效',
    },
}

# 卡片头部 `- Key: value` 的行
META_RE = re.compile(r'^-\s*([A-Za-z][\w \-]*?)\s*:\s*(.*)$')
SEC_RE = re.compile(r'^##\s+(.+?)\s*$')


# ---------------------------------------------------------------- 解析
def parse_card(text):
    """把一张卡片的 md 拆成 (meta dict, sections dict)。"""
    meta, secs = {}, {}
    cur = None
    for line in text.splitlines():
        m = SEC_RE.match(line)
        if m:
            cur = m.group(1)
            secs[cur] = []
            continue
        if cur is None:
            m = META_RE.match(line)
            if m:
                meta[m.group(1).strip()] = m.group(2).strip()
        else:
            secs[cur].append(line)
    return meta, {k: '\n'.join(v).strip() for k, v in secs.items()}


def bullets(text):
    """把 `- xxx` 列表段拆成字符串数组；非列表段按行拆。"""
    out = []
    for line in (text or '').splitlines():
        line = line.strip()
        if not line:
            continue
        out.append(line[2:].strip() if line.startswith(('- ', '* ')) else line)
    return out


def load_skills():
    """从 tar.gz 读 736 张卡。只取渲染要用的字段，不整份塞进页面。"""
    path = LIBS['skills']['tar']
    cards = {}
    with tarfile.open(path) as t:
        for name in t.getnames():
            if not name.endswith('.md'):
                continue
            raw = t.extractfile(name).read().decode('utf-8', 'replace')
            meta, secs = parse_card(raw)
            slug = meta.get('Slug') or os.path.basename(name)[:-3]
            # Summary 第一行是标题式结论，其后才是正文段落 —— 拆开渲染，
            # 否则 white-space:pre-line 会把两者排成两段同样字号的散行，读起来很散。
            summ = secs.get('Summary', '')
            head, _, rest = summ.partition('\n')
            cards[slug] = {
                'slug': slug,
                'name': raw.splitlines()[0].lstrip('# ').strip(),
                'tier': meta.get('Tier', ''),
                'badge': meta.get('Badge', ''),
                'cat': meta.get('Cat', ''),
                'stack': meta.get('Stack', ''),
                'stars': meta.get('Stars', ''),
                'license': meta.get('License', ''),
                'repo': meta.get('Repo', ''),
                'install': meta.get('Install', ''),
                'tagline': head.strip(),
                'summary': rest.strip(),
                'best': bullets(secs.get('Best for', '')),
                'avoid': bullets(secs.get('Avoid', '')),
            }
    return cards


def load_db(lib):
    """从库里读。不同表的列不一样，按实际有的列取，缺的一律给空。"""
    cfg = LIBS[lib]
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    table = cfg['table']
    cols = {r[1] for r in con.execute('PRAGMA table_info("%s")' % table)}
    # slug 来源：styles / motions 有 slug 列；aso_apps 只有 id（详情页按纯 id 取）
    if 'slug' in cols:
        key = 'slug'
    elif 'id' in cols:
        key = 'id'
    else:
        con.close()
        raise SystemExit('%s 表没有 slug / id 列，实际列：%s' % (table, sorted(cols)))
    rows = con.execute('SELECT * FROM "%s"' % table).fetchall()
    con.close()
    cards = {}
    for r in rows:
        d = dict(r)
        slug = str(d.get(key) or '').strip()
        if not slug:
            continue
        item = {'slug': slug}
        for f in ('name', 'title', 'sub', 'description', 'summary', 'tier',
                  'badge', 'cat', 'stack', 'stars', 'license', 'repo',
                  'install', 'mode', 'mood', 'material', 'primary_color',
                  'tone', 'one', 'rat', 'ratn', 'dev', 'category_zh',
                  'play_url', 'poster', 'featured'):
            if f in d and d[f] not in (None, ''):
                item[f] = d[f]
        # aso_apps：截图 URL 在 raw.shots 里（Apple CDN 全分辨率直链）
        raw = d.get('raw')
        if raw:
            try:
                rj = json.loads(raw)
            except Exception:  # noqa: BLE001
                rj = {}
            shots = rj.get('shots') or []
            if shots:
                item['shots'] = shots[:4]
            if rj.get('vid'):
                item['vid'] = rj['vid']
            if rj.get('ico'):
                item['ico'] = rj['ico']
        body = d.get('body')
        if body:
            meta, secs = parse_card(body)
            summ = secs.get('Summary', '')
            if summ:
                head, _, rest = summ.partition('\n')
                item['tagline'] = head.strip()
                item['summary'] = rest.strip()
            item['best'] = bullets(secs.get('Best for', ''))
            item['avoid'] = bullets(secs.get('Avoid', ''))
            for f in ('Tier', 'Badge', 'License', 'Stars', 'Repo', 'Install',
                      'Stack', 'Cat'):
                if f in meta:
                    item[f.lower()] = meta[f]
        cards[slug] = item
    return cards


# ---------------------------------------------------------------- 页面
PAGE = r"""<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ · __BRAND__</title>
<link rel="icon" href="../../logos/brand.svg">
<style>
__NAVCSS__
:root{--bg:#0d0f12;--panel:#151920;--line:#252b35;--fg:#e8ebf0;--dim:#9aa4b2;
--acc:#4c8dff;--ok:#3fb950;--warn:#d29922;--bad:#f85149}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
main{max-width:1080px;margin:0 auto;padding:28px 20px 80px}
h1{font-size:24px;margin:0 0 6px}
.lead{color:var(--dim);margin:0 0 18px;font-size:14px}
.tags{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 18px}
.tag{border:1px solid var(--line);border-radius:999px;padding:2px 10px;
font-size:12px;color:var(--dim)}
.verdict{background:var(--panel);border:1px solid var(--line);border-left:3px solid var(--acc);
border-radius:8px;padding:14px 16px;margin:0 0 24px}
.verdict b{display:block;font-size:12px;color:var(--dim);font-weight:600;
letter-spacing:.04em;margin-bottom:4px}
.grid{display:grid;gap:16px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px 18px}
.card.top{border-color:var(--acc)}
.chead{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.rank{font-size:13px;font-weight:700;color:var(--acc);min-width:26px}
.cname{font-size:17px;font-weight:650}
.cslug{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;color:var(--dim)}
.pills{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 10px}
.pill{font-size:11px;border-radius:4px;padding:1px 7px;background:#1d232d;color:var(--dim)}
.pill.t-S{background:#12321c;color:var(--ok)}
.pill.t-A{background:#12283d;color:var(--acc)}
.pill.t-B{background:#33290f;color:var(--warn)}
.why{background:#10141a;border-radius:6px;padding:10px 12px;margin:10px 0;font-size:14px}
.why b{color:var(--acc)}
.sec{margin:10px 0 0}
.sec>b{display:block;font-size:12px;color:var(--dim);margin-bottom:3px}
.sec ul{margin:0;padding-left:18px}
.sec li{margin:2px 0;font-size:13.5px}
.sec.avoid li{color:#ffb4ac}
.sum{color:var(--dim);font-size:13.5px;margin:8px 0 0}
.tagline{font-size:15px;font-weight:600;margin:10px 0 2px;color:var(--fg)}
.links{margin-top:12px;display:flex;flex-wrap:wrap;gap:8px}
.links a,.btn{font-size:12px;border:1px solid var(--line);border-radius:6px;
padding:3px 9px;color:var(--fg);text-decoration:none;background:#10141a;cursor:pointer}
.links a:hover,.btn:hover{border-color:var(--acc)}
.shots{display:flex;gap:10px;overflow-x:auto;margin:12px 0 4px;padding-bottom:4px}
.shots img{height:300px;width:auto;border-radius:8px;border:1px solid var(--line);flex:0 0 auto}
.shots video{height:300px;border-radius:8px;border:1px solid var(--line);flex:0 0 auto;background:#000}
.shots iframe{height:300px;width:300px;border-radius:8px;border:1px solid var(--line);
flex:0 0 auto;background:#000}
.swatch{display:inline-block;width:11px;height:11px;border-radius:3px;
border:1px solid var(--line);vertical-align:-1px;margin-right:4px}
.empty{border:1px dashed var(--line);border-radius:10px;padding:40px 20px;text-align:center;color:var(--dim)}
.miss{background:#2d1618;border:1px solid #5c2428;border-radius:8px;padding:12px 16px;margin:0 0 18px;font-size:14px}
.miss code{font-family:ui-monospace,Menlo,monospace;color:#ffb4ac}
.foot{margin-top:34px;padding-top:16px;border-top:1px solid var(--line);
color:var(--dim);font-size:12.5px}
.foot a{color:var(--acc)}
</style>
</head>
<body>
__NAV__
<main>
<h1 id="t"></h1>
<p class="lead" id="sub"></p>
<div class="tags" id="tags"></div>
<div class="verdict" id="verdict" hidden><b>结论先说</b><span id="s"></span></div>
<div class="miss" id="miss" hidden></div>
<div class="grid" id="grid"></div>
<div class="foot">
本页按 URL 参数渲染，数据全部来自库内实测字段，未做补写。
给 agent 的原始卡片：<a href="../../__LIB__/index.md">__LIB__/index.md</a> ·
全站索引 <a href="../../llms.txt">llms.txt</a>
</div>
</main>
<script>
var CARDS = __CARDS__;
var META = __META__;
var UNIT = META.unit, DETAIL = META.detail;

function q(name){
  var m = new RegExp('[?&]' + name + '=([^&#]*)').exec(location.search);
  return m ? decodeURIComponent(m[1].replace(/\+/g, ' ')) : '';
}
function esc(s){
  return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
  });
}
function list(arr){
  if(!arr || !arr.length) return '';
  return '<ul>' + arr.map(function(x){return '<li>' + esc(x) + '</li>';}).join('') + '</ul>';
}
function pill(txt, cls){
  return txt ? '<span class="pill ' + (cls||'') + '">' + esc(txt) + '</span>' : '';
}
function stars(n){
  n = parseInt(n, 10);
  if(!n) return '';
  return n >= 1000 ? (n/1000).toFixed(n >= 10000 ? 0 : 1).replace(/\.0$/,'') + 'k' : String(n);
}

var P = q('pick').split(',').map(function(s){return s.trim();}).filter(Boolean);
var W = q('w') ? q('w').split('|') : [];
var TAGS = q('tags').split(',').map(function(s){return s.trim();}).filter(Boolean);
var TITLE = q('q'), VERDICT = q('s');

document.title = (TITLE || META.title) + ' · ' + META.brand;
document.getElementById('t').textContent = TITLE || META.title;
document.getElementById('sub').textContent = P.length
  ? ('共 ' + P.length + ' ' + UNIT + '，按推荐顺序排列。')
  : '没有 pick 参数 —— 下面是本库前 12 项，用 ?pick=slug1,slug2 指定要看哪些。';
document.getElementById('tags').innerHTML = TAGS.map(function(t){
  return '<span class="tag">' + esc(t) + '</span>';
}).join('');
if(VERDICT){
  document.getElementById('verdict').hidden = false;
  document.getElementById('s').textContent = VERDICT;
}

var found = [], missing = [];
P.forEach(function(s){ (CARDS[s] ? found : missing).push(s); });
if(!P.length){
  found = Object.keys(CARDS).slice(0, 12);
}
if(missing.length){
  var m = document.getElementById('miss');
  m.hidden = false;
  m.innerHTML = '库里没有这些 slug（拼错了，或已被移除）：' +
    missing.map(function(s){return '<code>' + esc(s) + '</code>';}).join('、') +
    '。其余照常显示。';
}

document.getElementById('grid').innerHTML = found.map(function(slug, i){
  var c = CARDS[slug];
  var name = c.name || c.title || slug;
  var tier = (c.tier || '').toUpperCase();
  var why = W[i] || '';
  var pills = [
    pill(tier ? 'Tier ' + tier : '', tier ? 't-' + tier : ''),
    pill(c.badge), pill(c.cat || c.category_zh, ''), pill(c.stack),
    pill(stars(c.stars) ? '★ ' + stars(c.stars) : ''),
    pill(c.license ? '协议 ' + c.license : ''),
    pill(c.mode),
    pill(c.rat ? '评分 ' + c.rat : ''),
    pill(c.ratn ? stars(c.ratn) + ' 人评' : ''),
    pill(c.dev),
    c.primary_color ? '<span class="pill"><span class="swatch" style="background:' +
      esc(c.primary_color) + '"></span>' + esc(c.primary_color) + '</span>' : ''
  ].join('');
  // 预览：aso 用商店截图；motion 的 play_url 是可交互的 .html 演示页（不是视频文件），
  // 所以用 iframe 嵌，poster 单独当封面图。只放库里真有的 URL。
  var media = '';
  if(c.shots && c.shots.length){
    media = '<div class="shots">' + c.shots.map(function(u){
      return '<img src="' + esc(u) + '" alt="" loading="lazy" referrerpolicy="no-referrer">';
    }).join('') + '</div>';
  } else if(c.play_url){
    media = '<div class="shots"><iframe src="' + esc(c.play_url) + '" loading="lazy" ' +
      'title="' + esc(name) + ' 演示" referrerpolicy="no-referrer"></iframe>' +
      (c.poster ? '<img src="' + esc(c.poster) + '" alt="封面" loading="lazy">' : '') +
      '</div>';
  } else if(c.poster){
    media = '<div class="shots"><img src="' + esc(c.poster) + '" alt="" loading="lazy"></div>';
  }
  var links = '<a href="' + esc(DETAIL.replace('{slug}', slug)) + '" target="_blank" rel="noopener">完整卡片</a>';
  if(c.repo) links += '<a href="' + esc(c.repo) + '" target="_blank" rel="noopener">仓库</a>';
  if(c.install){
    links += '<button class="btn" data-cmd="' + esc(c.install) +
      '">复制安装命令</button>';
  }
  return '<article class="card' + (i < 3 ? ' top' : '') + '">' +
    '<div class="chead"><span class="rank">#' + (i + 1) + '</span>' +
    '<span class="cname">' + esc(name) + '</span>' +
    '<span class="cslug">' + esc(slug) + '</span></div>' +
    (c.sub ? '<div class="cslug">' + esc(c.sub) + '</div>' : '') +
    (pills ? '<div class="pills">' + pills + '</div>' : '') +
    (why ? '<div class="why"><b>为什么适合你：</b>' + esc(why) + '</div>' : '') +
    media +
    (c.tagline ? '<p class="tagline">' + esc(c.tagline) + '</p>' : '') +
    (c.summary ? '<p class="sum">' + esc(c.summary) + '</p>' : '') +
    (c.best && c.best.length ? '<div class="sec"><b>适合</b>' + list(c.best) + '</div>' : '') +
    (c.avoid && c.avoid.length ? '<div class="sec avoid"><b>避坑</b>' + list(c.avoid) + '</div>' : '') +
    '<div class="links">' + links + '</div>' +
  '</article>';
}).join('') || '<div class="empty">没有可显示的条目。</div>';

document.addEventListener('click', function(e){
  var b = e.target.closest ? e.target.closest('[data-cmd]') : null;
  if(!b) return;
  var cmd = b.getAttribute('data-cmd');
  var done = function(){ b.textContent = '已复制'; setTimeout(function(){ b.textContent = '复制安装命令'; }, 1400); };
  if(navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(cmd).then(done, function(){ fallback(cmd, done); });
  } else { fallback(cmd, done); }
});
function fallback(text, cb){
  var ta = document.createElement('textarea');
  ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.appendChild(ta); ta.select();
  try { document.execCommand('copy'); cb(); } catch(err) {}
  document.body.removeChild(ta);
}
</script>
</body>
</html>
"""


def build(lib, nav_html, nav_css, brand):
    cfg = LIBS[lib]
    cards = load_skills() if cfg['src'] == 'tar' else load_db(lib)
    if not cards:
        raise SystemExit('%s：没读到任何卡片' % lib)
    meta = {
        'title': cfg['title'],
        'unit': cfg['unit'],
        'detail': cfg['detail'],
        'brand': brand,
        'lib': lib,
    }
    html = (PAGE
            .replace('__TITLE__', cfg['title'])
            .replace('__BRAND__', brand)
            .replace('__NAVCSS__', nav_css)
            .replace('__NAV__', nav_html)
            .replace('__LIB__', lib)
            .replace('__CARDS__', json.dumps(cards, ensure_ascii=False, separators=(',', ':')))
            .replace('__META__', json.dumps(meta, ensure_ascii=False)))
    out_dir = os.path.join(DIST, lib, 'pick')
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, 'index.html')
    with open(out, 'w', encoding='utf-8') as f:
        f.write(html)
    return out, len(cards), len(html.encode('utf-8'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--lib', choices=sorted(LIBS), action='append')
    a = ap.parse_args()

    import sys
    sys.path.insert(0, os.path.join(ROOT, 'scripts'))
    import build_site as bs

    libs = a.lib or list(LIBS)
    for lib in libs:
        # 导航按「当前在垂类库分组里」高亮；深度 2（/<lib>/pick/）
        nav = bs.nav_html(lib, 2)
        out, n, size = build(lib, nav, bs.nav_css(), bs.BRAND['name'])
        print('%-8s %4d 条  %7.1f KB  %s' % (lib, n, size / 1024.0,
                                            os.path.relpath(out, ROOT)))


if __name__ == '__main__':
    main()
