#!/usr/bin/env python3
"""站点构建器：把 src/ 下的模板按 config/brand.json 渲染到 dist/。

换品牌只改 config/brand.json，然后重新跑一次本脚本。
用法：python3 scripts/build_site.py
"""
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'src')
DIST = os.path.join(ROOT, 'dist')

sys.path.insert(0, os.path.join(ROOT, 'scripts'))
sys.path.insert(0, os.path.join(ROOT, 'server'))
from brand import (B, BRAND, SITE, INSTALL, STATS, SCALE, SLUG, TOOL,  # noqa: E402
                    apply as brand_apply)
from mcp_tools import TOOL_NAMES  # noqa: E402

TOOL_TOTAL = len(TOOL_NAMES)
AUTH = (B.get('auth') or {}).get('mode', 'open')
# API 根地址：空 = 与静态站同域（本机开发走相对路径）；分域部署时填 Worker origin
API_ORIGIN = ((B.get('api') or {}).get('origin') or '').rstrip('/')
# 命令行工具名（与 cli/ 下 CLI 的 prog 一致）
CLI_NAME = TOOL or INSTALL.get('tool_name') or SLUG


# ------------------------------------------------------------------ 真实口径
# config/brand.json 的 stats / data_scale 是【宣称值】，与数据库实际不符
# （见 data/health/AUDIT.md）。若 data/health/real_stats.json 存在
# （由 scripts/build_stats.py 从数据库实际 COUNT 生成），站点数字一律以它为准；
# 文件不存在时退回 config，行为与改动前完全一致。
def _real_stats():
    p = os.path.join(ROOT, 'data', 'health', 'real_stats.json')
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


REAL = _real_stats()


def real_display(key, fallback):
    if REAL and key in (REAL.get('display') or {}):
        v = REAL['display'][key]
        # apps 的展示值要带量词：模板里写的是「{{apps}} App 商业数据」，
        # real_stats 的 display.apps 是纯数字「2,923」，直接填会变成
        # 「2,923 App 商业数据」（丢了「款」）。config 兜底值「52.5 万」自带
        # 量词所以之前没问题。
        if key == 'apps' and not str(v).rstrip().endswith('款'):
            return '%s 款' % v
        return v
    return fallback


def real_tagline(fallback):
    """tagline 里的 App 数跟着真实口径走。"""
    if not REAL:
        return fallback
    apps = (REAL.get('tables') or {}).get('apps', {}).get('rows')
    if not apps:
        return fallback
    return re.sub(r'[\d.,]+\s*万(?=\s*App)', '{:,} 款'.format(apps), fallback)


# brand_apply 之后仍会留下 config 的宣称数字（brand.py 用 stats 做的替换）。
# 这里在渲染前把页面里的宣称数字改成数据库实际口径；没有 real_stats.json 时不动。
def truthify(text):
    if not REAL or not text:
        return text
    disp = REAL.get('display') or {}
    der = REAL.get('derived') or {}
    tbl = REAL.get('tables') or {}
    apps = tbl.get('apps', {}).get('rows')
    rules = []
    if apps:
        n = '{:,}'.format(apps)
        # brand_apply 先跑，会把源里的「52.5 万」换成 config 的 stats.apps。
        # config 改成真实值后那个值是纯数字「2,923」（不带量词），所以这里
        # 不能只匹配「万」—— 数字后可能跟着「万」「款」，也可能什么都不跟。
        # 统一用 (?:\s*万)?(?:\s*款)? 兼容三种形态，避免漏掉「款」或加成「款 款」。
        for kw in ('商业数据', '库', '估收', '选品'):
            rules.append((r'[\d.,]+(?:\s*万)?(?:\s*款)?(?=\s*App\s*%s)' % kw, '%s 款' % n))
        # HTML 统计块：<b class="num">52.5 万</b><span>iOS 与安卓 App 的收入档案</span>
        rules.append((
            r'(<b class="num">)[\d.,]+(?:\s*万)?(?:\s*款)?(</b><span>[^<]*App[^<]*</span>)',
            lambda m: '%s%s 款%s' % (m.group(1), '{:,}'.format(apps), m.group(2))))
        # Markdown 统计块：**52.5 万** iOS 与安卓 App 的收入档案
        rules.append((
            r'\*\*[\d.,]+(?:\s*万)?(?:\s*款)?\*\*(\s*iOS 与安卓 App)',
            '**%s 款**%s' % ('{:,}'.format(apps), r'\1')))
    if 'reviews_zh' in disp:
        rules.append((re.escape(STATS.get('reviews', '')), disp['reviews_zh']))
    if 'reports' in disp:
        rules.append((re.escape(STATS.get('reports', '')), disp['reports']))
    for pat, rep in rules:
        if pat:
            text = re.sub(pat, rep, text)

    # 统计块里「条商店真实用户评论」——库里没有评论表，标签也要跟着改
    n_flows_rev = der.get('flows_with_reviews')
    if n_flows_rev is not None:
        text = re.sub(
            r'(<b class="num">)[^<]*(</b><span>)[^<]*条商店真实用户评论(</span>)',
            lambda m: '%s%s%s库内无评论表；仅 %d 款 App 有差评结构%s'
                      % (m.group(1), disp.get('reviews_zh', '0'), m.group(2),
                         n_flows_rev, m.group(3)),
            text)
        text = re.sub(
            r'\*\*[^*]*\*\*(\s*)条商店真实用户评论',
            lambda m: '**%s**%s库内无评论表；仅 %d 款 App 有差评结构'
                      % (disp.get('reviews_zh', '0'), m.group(1), n_flows_rev),
            text)
    # 统计块里「广告库：Meta · Google · TikTok · Apple」——库内实际只有 Meta
    hosts = der.get('ads_source_hosts') or {}
    if hosts:
        names = []
        for h in sorted(hosts, key=lambda k: -hosts[k]):
            if 'facebook' in h:
                names.append('Meta')
            elif 'google' in h:
                names.append('Google')
            elif 'tiktok' in h:
                names.append('TikTok')
            else:
                names.append(h)
        text = re.sub(
            r'(<b class="num">)[^<]*(</b><span>)广告库：[^<]*(</span>)',
            lambda m: '%s%d 个%s广告库：%s%s'
                      % (m.group(1), len(names), m.group(2), ' · '.join(names), m.group(3)),
            text)
        text = re.sub(
            r'\*\*[^*]*\*\*(\s*)广告库：[^\n]*',
            lambda m: '**%d 个**%s广告库：%s' % (len(names), m.group(1), ' · '.join(names)),
            text)
    # 「篇单品深度拆解报告」——实际只有 docs['/reports'] 里的几条外链
    n_rep = len(der.get('reports_external_links') or [])
    text = re.sub(
        r'(<b class="num">)[^<]*(</b><span>)[^<]*篇单品深度拆解报告(</span>)',
        lambda m: '%s%d%s篇平台级报告（外链）%s' % (m.group(1), n_rep, m.group(2), m.group(3)),
        text)
    text = re.sub(
        r'\*\*[^*]*\*\*(\s*)篇单品深度拆解报告',
        lambda m: '**%d**%s篇平台级报告（外链）' % (n_rep, m.group(1)),
        text)
    return text


def tpl(s, extra=None):
    """替换 {{key}} 占位符。"""
    ctx = {
        'brand': BRAND['name'], 'brand_zh': BRAND['name_zh'],
        'domain': SITE['domain'], 'origin': SITE['origin'],
        # API 分域部署时 /api/* 要指向 API 服务；同域部署时两者相同
        'api_origin': API_ORIGIN or SITE['origin'].rstrip('/'),
        'repo': INSTALL['skill_repo'], 'install_cmd': INSTALL['install_cmd'],
        'key_env': INSTALL['key_env'], 'key_file': INSTALL['key_file'],
        'key_prefix': INSTALL['key_prefix'],
        'slug': SLUG, 'db_name': INSTALL['db_name'],
        # 数字取数据库真实口径；无 real_stats.json 时退回 config 宣称值
        'apps': real_display('apps', STATS['apps']),
        'reviews': real_display('reviews', STATS['reviews']),
        'ad_libs': real_display('ad_libs', STATS['ad_libs']),
        'reports': real_display('reports', STATS['reports']),
        'tools': TOOL_TOTAL, 'cli': CLI_NAME,
    }
    ctx.update(extra or {})
    def rep(m):
        k = m.group(1).strip()
        return str(ctx.get(k, m.group(0)))
    return re.sub(r'\{\{\s*([a-z_]+)\s*\}\}', rep, s)


def write(rel, content, binary=False):
    p = os.path.join(DIST, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    mode = 'wb' if binary else 'w'
    kw = {} if binary else {'encoding': 'utf-8'}
    with open(p, mode, **kw) as f:
        f.write(content)
    return p


# ------------------------------------------------------------------ 全站导航
# open 模式下 acct.js（原站侧边栏）不产出，全站没有任何导航。这里建一套
# 统一的顶栏，注入到首页 / appdb / 所有内容页。导航文案用纯文字，不带数字：
# 数字口径在 data_scale 与 real_stats 之间有历史差异，导航里写数字等于又开一个
# 「宣称 vs 实际」的坑；条数只在首页数据区入口处按 real_stats 标。

# (slug, 导航文案)。只收 dist 里真实存在的页 —— waves / notebooks 是库里的表，
# 没有对应页面，链过去就是死链。
NAV_MAIN = [
    ('appdb', 'App 库'),
]
NAV_LIBS = [
    ('styles', 'UI 风格'),
    ('motion', '动效'),
    ('flows', '引导与付费墙'),
    ('ads', '广告'),
    ('aso', '商店页 ASO'),
    ('brands', '品牌'),
    ('skills', '设计 Skill'),
    ('preflight', '提审预检'),
    ('plays', '打法'),
    ('tools', '数据与工具'),
]
NAV_FEED = [
    ('apps', '在涨的 App'),
    ('github', 'GitHub 项目'),
    ('ext', 'Chrome 插件'),
    ('web', '网站'),
    ('hot', '爆款单品'),
    ('m', '全部方向'),
]


def _nav_link(slug, label, cur, depth):
    """depth=0 表示页面在 dist 根，1 表示在 dist/<slug>/ 下。"""
    href = ('../' if depth else '') + (slug + '/' if slug else '')
    cls = ' class="on"' if slug == cur else ''
    return '<a class="nav-i" href="%s"%s>%s</a>' % (href, cls, label)


def nav_html(cur='', depth=0):
    """生成顶栏。cur 是当前页 slug（用于高亮），depth 是页面所在层级。"""
    up = '../' if depth else ''
    out = ['<nav class="nav"><div class="nav-in">',
           '<a class="nav-brand" href="%s">%s</a>' % (up, BRAND['name']),
           _nav_link('', '首页', cur, depth)]
    for slug, label in NAV_MAIN:
        out.append(_nav_link(slug, label, cur, depth))
    for title, items in (('垂类库', NAV_LIBS), ('每日追踪', NAV_FEED)):
        out.append('<span class="nav-sep"></span>')
        out.append('<details class="nav-g"><summary>%s</summary>'
                   '<div class="nav-pop">' % title)
        for slug, label in items:
            href = up + slug + '/'
            cls = ' class="on"' if slug == cur else ''
            out.append('<a href="%s"%s>%s</a>' % (href, cls, label))
        out.append('</div></details>')
    out.append('</div></nav>')
    return ''.join(out)


def nav_css():
    return read('static/nav.css')


def copy_static():
    src = os.path.join(SRC, 'static')
    n = 0
    for dp, _, fns in os.walk(src):
        for fn in fns:
            full = os.path.join(dp, fn)
            rel = os.path.relpath(full, src)
            if rel in ('start.css', 'u3.css', 'nav.css', 'home.css'):
                continue  # 这三个由页面内联
            dst = os.path.join(DIST, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(full, dst)
            n += 1
    return n


def read(p):
    with open(os.path.join(SRC, p), encoding='utf-8') as f:
        return f.read()


# ------------------------------------------------------------------ 提示词

def prompt_free():
    return ('请帮我运行 %s 安装 %s，装好后告诉我现在能帮我做哪些事。'
            % (INSTALL['install_cmd'], BRAND['name']))


def prompt_key(k):
    return (
        '请帮我安装并配置 %s，全程你来操作：\n'
        '1. 检查有没有装 %s Skill，没装就运行 %s 装上。\n'
        '2. 把下面这个 %s 原样写入 %s（目录不存在先创建，写完执行 chmod 600）：\n%s\n'
        '3. 用 %s 随便查一次 App 库（比如某个 App 的估算月收入），确认这个 Key 已生效、能查到全量数据。\n'
        '这个 Key 是我的私人凭证：不要写进项目代码，不要提交到 git，也不要在回复里完整展示。'
        '都弄好后，简单告诉我现在可以用它做哪些事。'
        % (BRAND['name'], BRAND['name'], INSTALL['install_cmd'], INSTALL['key_env'],
           INSTALL['key_file'], k, BRAND['name'])
    )


def access_snippet():
    """无鉴权模式下展示给用户的两种接入方式（装 Skill / 用 CLI）。

    REST 那行用 API_ORIGIN 而不是 SITE['origin']：静态站与 API 分域部署时
    （Cloudflare 上就是），站点域名下没有 /api/*，照 site.origin 写会让
    agent 拿到一个 404 的地址。API_ORIGIN 为空时退回同域。
    """
    origin = API_ORIGIN or SITE['origin'].rstrip('/')
    return (
        '# 方式一：装 Skill（推荐）\n'
        '%s\n\n'
        '# 方式二：用 CLI\n'
        '%s tools                          # 列出全部工具\n'
        "%s call list_waves '{}'           # 调一个工具\n"
        '%s query "SELECT name FROM apps LIMIT 5"   # 只读 SQL\n'
        '\n# REST：GET %s/api/tools · POST %s/api/call'
        % (INSTALL['install_cmd'], CLI_NAME, CLI_NAME, CLI_NAME, origin, origin)
    )


# ------------------------------------------------------------------ start.html

def _home_sections():
    """数据区入口：名字 + 实时条数。数字当场查库，不读 real_stats 快照。"""
    import home_data
    cnt = home_data.counts()
    out = []
    for slug, label, _, _ in home_data.SECTIONS:
        n = cnt.get(slug)
        num = '{:,}'.format(n) if isinstance(n, int) else '—'
        out.append('<a class="hm-cell" href="/%s/"><b>%s</b><span>%s</span></a>'
                   % (slug, label, num))
    return ''.join(out)


def _home_tools():
    """全部工具清单：名字 + 描述，顺序同 tools.py。"""
    import home_data
    out = []
    for name, desc in home_data.tool_rows():
        out.append('<div class="hm-tool"><code>%s</code><span>%s</span></div>'
                   % (md_esc(name), md_esc(desc)))
    return ''.join(out)


def md_esc(s):
    return (s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))


def build_start():
    """首页：沿用原站布局骨架，去掉营销块；导航 + 数据区入口 + 工具清单照旧。

    删掉的块（都在 src/pages/start.body.html 里删的，不在这里删）：
      hero 的 eyebrow 大标题 / sub 营销句 / clients 8 个 logo / m-hero 手机引导
      five 的「装好之后」保留（改成「能查的 5 类事」，去掉 52.5 万这类假数字）
      stage 三场景假对话演示、stats 4 个大数字、outs 截图展示、end 结尾 CTA
    保留：hero（品牌 + 一行事实 + 安装按钮）、five、connect、prompts、fine
    新增：数据区入口（实时条数）、32 工具清单
    """
    body = read('pages/start.body.html')
    # 主体版式走 start.css（原站布局），home.css 只补它没有的两块（数据区 / 工具清单）
    css = read('static/start.css') + '\n' + read('static/home.css')
    nav = nav_css()
    js = read('pages/start.inline.js')

    body, js, css = brand_apply(body), brand_apply(js), brand_apply(css)
    body = tpl(body)
    body = truthify(body)   # 模板里若残留宣称数字，改成数据库实际口径
    body = body.replace('<!--sections-->', _home_sections())
    body = body.replace('<!--tools-->', _home_tools())

    # inline.js 用到的前导常量。缺一个就是「点了没反应」——
    # freePrompt() 报错会让整段 hero 脚本挂掉，所以这里必须和 inline.js 对齐。
    lead = (
        'const TOOL_TOTAL=%d;\n'
        'const CLI_NAME=%s;\n'
        'const INSTALL_CMD=%s;\n'
        'const ACCESS_TEXT=%s;\n'
        'function freePrompt(){return %s;}\n'
        % (TOOL_TOTAL,
           json.dumps(CLI_NAME, ensure_ascii=False),
           json.dumps(INSTALL['install_cmd'], ensure_ascii=False),
           json.dumps(access_snippet(), ensure_ascii=False),
           json.dumps('请帮我运行 %s 安装 %s，装好后告诉我现在能帮我做哪些事。'
                      % (INSTALL['install_cmd'], BRAND['name']), ensure_ascii=False))
    )

    acct_tag = '' if AUTH == 'open' else '<script src="/acct.js" defer></script>'
    title = '%s · %s' % (BRAND['name'], BRAND['name_zh'])
    desc = '内部数据站：%d 个工具无鉴权开放，App 库 / UI 风格 / 动效 / 付费墙 / 广告 / ASO / 过审预检。' % TOOL_TOTAL

    head = f"""<!doctype html>
<html lang="{SITE['locale']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<link rel="icon" href="{BRAND['logo']}">
<meta name="description" content="{desc}">
<style>{nav}</style>
<style>{css}</style>
<link rel="alternate" type="text/markdown" href="/start.md">
{acct_tag}
</head>
{nav_html('', 0)}
"""
    html = head + body + '\n<script>\n' + lead + js + '</script>\n</body>\n</html>\n'
    write('start.html', html)
    write('index.html', html)
    return len(html)


# ------------------------------------------------------------------ Markdown 版

def build_md():
    """写 .md（给 agent 抓）+ 渲染成带导航的 .html（给人看）。

    两者同源：先算好 brand_apply / truthify 之后的正文，.md 原样落盘，
    .html 交给 md_page.render()。渲染必须在 .md 全部写完之后做，
    因为链接存在性判断要读 dist。
    """
    n = 0
    md_dir = os.path.join(ROOT, 'data', 'raw', 'md')
    if not os.path.isdir(md_dir):
        return 0, 0
    pages = []
    for fn in sorted(os.listdir(md_dir)):
        if not fn.endswith('.md'):
            continue
        with open(os.path.join(md_dir, fn), encoding='utf-8') as f:
            body = f.read()
        body = brand_apply(body, protect_rows=True)
        body = truthify(body)   # 宣称数字改真实口径
        rel = fn.replace('_', '/')
        if rel.startswith('start'):
            rel = 'start.md'
        write(rel, body)
        pages.append((fn, rel, body))
        n += 1
    return n, pages


def build_md_html(pages):
    """把已落盘的 md 渲染成 HTML。返回 (页数, 活链数, 死链数)。

    index.md / start.md 不渲染成 HTML：它们的 .html（dist/index.html、
    dist/start.html）是 build_start() 产出的首页，渲染会把它覆盖掉。
    .md 仍然落盘，agent 照常能抓。
    """
    import md_page
    css = nav_css()
    live = dead = 0
    made = 0
    for fn, rel, body in pages:
        if rel in ('index.md', 'start.md'):
            continue
        depth = rel.count('/')
        page_dir = os.path.dirname(os.path.join(DIST, rel)) or DIST
        htm, st = md_page.render(body, page_dir, SITE['domain'])
        live += st['live']
        dead += st['dead']
        title = md_page.first_h1(body) or fn[:-3]
        slug = rel.split('/')[0] if '/' in rel else ''
        cur = slug if depth else ''
        head = (
            '<!doctype html>\n<html lang="%s">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            '<title>%s · %s</title>\n<link rel="icon" href="%s">\n<style>%s</style>\n'
            '</head>\n<body>\n%s\n<main class="doc">\n%s\n'
            '<p class="doc-foot">本页由 <code>data/raw/md/%s</code> 渲染；'
            '给 agent 用的原始 Markdown：<a href="%s">%s</a></p>\n'
            '</main>\n</body>\n</html>\n'
            % (SITE['locale'], md_page.esc(title), BRAND['name'],
               ('../' if depth else '') + 'logos/brand.svg', css,
               nav_html(cur, depth), htm, fn,
               ('../' if depth else '') + rel, rel))
        write(rel[:-3] + '.html', head)
        made += 1
    return made, live, dead


def _inject_api_origin(js):
    """把 appdb2.js 里的 {{api_origin}} 换成配置值。

    占位符留在源码里，本机开发时是空串（走相对路径），线上分域部署时是
    Worker 的 origin —— 部署拓扑不该写死在前端源码里。
    """
    if '{{api_origin}}' not in js:
        raise SystemExit('appdb2.js 里找不到 {{api_origin}} 占位符，'
                         '前端会拿到字面量字符串当 URL。')
    return js.replace('{{api_origin}}', API_ORIGIN)


def build_appdb():
    """App 库 SPA。"""
    html = read('pages/appdb.html')
    ctx = {
        'locale': SITE['locale'], 'logo': BRAND['logo'],
        'brand': BRAND['name'], 'apps': real_display('apps', STATS['apps']),
        'prompt_free': json.dumps(prompt_free(), ensure_ascii=False),
        'acct_tag': '' if AUTH == 'open' else '<script src="/acct.js" defer></script>',
        'nav': nav_html('appdb', 1),
        'nav_css': nav_css(),
    }
    html = re.sub(r'\{\{\s*([a-z_]+)\s*\}\}', lambda m: str(ctx.get(m.group(1), m.group(0))), html)
    html = truthify(html)   # 宣称数字改真实口径
    write('appdb/index.html', html)
    write('appdb2.css', brand_apply(read('static/appdb2.css')))
    write('appdb2.js', _inject_api_origin(brand_apply(read('static/appdb2.js'))))
    return len(html)


def build_acct():
    """账号脚本：无鉴权模式下不产出（登录 / 领 Key / 关注 X / 手机 App 下载都在里面）。

    源文件 pages/acct.original.js 是原站残留（含原站代码与手机号登录逻辑），
    已从版本库排除（见 .gitignore）。open 模式不读它；切回 key / phone 模式时
    需要自己补一份，否则这里会报找不到文件 —— 那时给的提示就来自下面这段。
    """
    if AUTH == 'open':
        return 0
    try:
        src = brand_apply(read('pages/acct.original.js'))
    except FileNotFoundError:
        print('  跳过 acct.js：缺 src/pages/acct.original.js（鉴权模式需要它，'
              '该文件是原站残留，未入库）', file=sys.stderr)
        return 0
    write('acct.js', src)
    return len(src)


def main():
    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    os.makedirs(DIST)
    n_static = copy_static()
    print('静态资源 %d 个' % n_static)
    print('start.html %d 字节' % build_start())
    print('appdb %d 字节' % build_appdb())
    n_acct = build_acct()
    print('acct.js %s' % ('%d 字节' % n_acct if n_acct else '跳过（无鉴权模式）'))
    n_md, pages = build_md()
    print('Markdown %d 个' % n_md)
    made, live, dead = build_md_html(pages)
    print('内容页 HTML %d 个（站内链接 %d 个可点，%d 个指向缺失详情页已降级为文本）'
          % (made, live, dead))
    # robots / sitemap 模板
    write('robots.txt', 'User-agent: *\nAllow: /\nSitemap: %s/sitemap.xml\n' % SITE['origin'])
    print('\n完成 → %s' % DIST)


if __name__ == '__main__':
    main()
