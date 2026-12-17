#!/usr/bin/env python3
"""生成 dist/llms.txt 与 dist/sitemap.xml —— 只列 dist 里真实存在的页面。

为什么不用 data/raw/md/llms.txt
-------------------------------
那份是原站残留：177 个站内链接里 156 个在本库不存在（/en/ 英文版 55 个、
ads_814_index.json 之类的机器索引、/flows/<slug>/ 逐条详情页）。原样发布
等于让 agent 去抓 156 个 404 —— 比不发布更糟。

做法：扫 dist/ 实际落盘的 .md / .html，标题取每个文件的一级标题，描述取
紧跟的引用块。链接存在性用文件系统判断，不靠记忆。

llms.txt 的格式遵循 llmstxt.org：H1 站名 + 引用块简介 + 若干 H2 分组 +
`- [标题](url): 描述` 列表。

必须在 build_site.py 之后跑（要读 dist）。
用法：python3 scripts/build_llms.py
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, 'dist')

sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from brand import BRAND, SITE, INSTALL, B  # noqa: E402

ORIGIN = SITE['origin'].rstrip('/')
API_ORIGIN = ((B.get('api') or {}).get('origin') or ORIGIN).rstrip('/')
# 两个数字都现查，不写死：工具数来自代码，App 数来自库
TOTAL_TOOLS = None
APPS_N = 0
try:
    sys.path.insert(0, os.path.join(ROOT, 'server'))
    from mcp_tools import TOOL_NAMES
    TOTAL_TOOLS = len(TOOL_NAMES)
except Exception:  # noqa: BLE001
    pass
try:
    import sqlite3
    _db = os.path.join(ROOT, 'data', 'pickstack.db')
    if os.path.exists(_db):
        _c = sqlite3.connect(_db)
        APPS_N = _c.execute('SELECT COUNT(*) FROM apps').fetchone()[0]
        _c.close()
except Exception:  # noqa: BLE001
    pass

# 分组：(H2 标题, [dist 相对路径...])。路径必须真实存在，脚本会校验。
GROUPS = [
    ('每日追踪', ['index.md', 'today.md', 'plays/index.md', 'all.md']),
    ('App 商业数据', ['apps/index.md', 'appdb/index.html', 'github/index.md',
                      'ext/index.md', 'web/index.md', 'hot/index.md', 'm/index.md']),
    ('设计与素材库', ['styles/index.md', 'motion/index.md', 'flows/index.md',
                      'ads/index.md', 'aso/index.md', 'brands/index.md',
                      'skills/index.md', 'preflight/index.md']),
    ('接入方式', ['tools/index.md', 'about.md', 'reports.md']),
]


# 注入到每页顶部的 agent 元信息行（各页共用同一句），不适合当描述
_META_PREFIX = ('来源:', '给 agent:')
# 全站通用简介的开头 —— 20 个页面的引用块里都有这一句，llms.txt 里每条
# 都写它等于没写，跳过
_GENERIC_PREFIX = '值得做每天追踪哪些小产品突然涨起来了'


def head_of(path):
    """取页面的标题 + 一句有区分度的描述。

    标题：md 取一级标题；html 取 <title>。
    描述：优先取 md 里「来源:」之后的第一个引用行（各页不同）；退化时取
    <meta name="description">。不用「给 agent:」那行 —— 它在 20 个页面上
    是同一句话，llms.txt 里每条都写同一句等于没写。
    """
    full = os.path.join(DIST, path)
    with open(full, encoding='utf-8') as f:
        text = f.read()

    if path.endswith('.html'):
        m = re.search(r'<title>(.*?)</title>', text, re.S)
        title = re.sub(r'\s+', ' ', m.group(1)).strip() if m else path
        m = re.search(r'<meta name="description" content="(.*?)"', text, re.S)
        desc = re.sub(r'\s+', ' ', m.group(1)).strip() if m else ''
        return title or path, desc

    lines = text.split('\n')
    title = ''
    desc = ''
    for ln in lines:
        if not title and ln.startswith('# '):
            title = ln[2:].strip()
            continue
        if not title or not ln.startswith('>'):
            continue
        d = ln.lstrip('> ').strip()
        if not d or d.startswith(_META_PREFIX):
            continue
        # 各页引用块结构不统一：榜单页是「来源 / 通用简介 / 给 agent」，
        # 素材库页只有「来源 / 自己的描述」。所以按内容判：命中通用简介那句
        # 就跳过，而不是按位置跳过第一个。
        if d.startswith(_GENERIC_PREFIX):
            continue
        desc = d
        break
    return title or path, desc


def url_of(path):
    """md 路径 -> 对外 URL。目录页用目录形式，根页用 /。"""
    if path.endswith('/index.md'):
        return '%s/%s/' % (ORIGIN, path[:-len('index.md')].rstrip('/'))
    if path.endswith('/index.html'):
        return '%s/%s/' % (ORIGIN, path[:-len('index.html')].rstrip('/'))
    if path in ('index.md', 'index.html'):
        return ORIGIN + '/'
    return '%s/%s' % (ORIGIN, path)


def build_llms():
    out = ['# %s（%s）' % (BRAND['name'], BRAND['name_zh']), '']
    tools = '，全部 %d 个工具开放' % TOTAL_TOOLS if TOTAL_TOOLS else ''
    out.append('> 移动端 App 商业情报站：%s 款 App 的估算月收入 / 评分 / 下载 / 赛道，'
               '加 UI 风格、动效、引导付费墙、常青广告、ASO、品牌设计、过审预检共 15 个库。'
               % '{:,}'.format(APPS_N))
    out.append('> 每个页面都有 Markdown 版本：把 `.html` 换成 `.md`（目录页加 `index.md`）。')
    out.append('> 接入：装 Skill `%s`，或直接调 HTTP —— GET %s/api/tools、'
               'POST %s/api/call%s，无需登录、无需 API Key。'
               % (INSTALL.get('install_cmd') or ('npx skills add %s' % INSTALL['skill_repo']),
                  API_ORIGIN, API_ORIGIN, tools))
    out.append('')

    missing = []
    for h2, paths in GROUPS:
        rows = []
        for p in paths:
            if not os.path.exists(os.path.join(DIST, p)):
                missing.append(p)
                continue
            title, desc = head_of(p)
            rows.append((url_of(p), title, desc))
        if not rows:
            continue
        out.append('## %s' % h2)
        out.append('')
        for url, title, desc in rows:
            if len(desc) > 160:
                desc = desc[:157].rstrip() + '…'
            out.append('- [%s](%s)%s' % (title, url, (': ' + desc) if desc else ''))
        out.append('')

    if missing:
        print('  注意：这些路径 dist 里没有，已跳过：%s' % '、'.join(missing),
              file=sys.stderr)

    with open(os.path.join(DIST, 'llms.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(out).rstrip() + '\n')
    return len(out)


def build_sitemap():
    """列出所有 HTML 页 + md 孪生页。"""
    urls = []
    for dirpath, _dirs, files in os.walk(DIST):
        for fn in sorted(files):
            if not (fn.endswith('.html') or fn.endswith('.md')):
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), DIST).replace(os.sep, '/')
            if rel in ('index.html',):
                urls.append((ORIGIN + '/', '1.0'))
            elif rel.endswith('/index.html'):
                urls.append(('%s/%s/' % (ORIGIN, rel[:-len('index.html')].rstrip('/')), '0.8'))
            elif rel == 'start.html':
                continue          # 与 index.html 同内容，不重复列
            elif rel.endswith('.html'):
                urls.append(('%s/%s' % (ORIGIN, rel), '0.7'))
    urls.sort()
    body = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u, pri in urls:
        body.append('  <url><loc>%s</loc><priority>%s</priority></url>' % (u, pri))
    body.append('</urlset>')
    with open(os.path.join(DIST, 'sitemap.xml'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(body) + '\n')
    return len(urls)


def main():
    if not os.path.isdir(DIST):
        raise SystemExit('缺 dist/，先跑 python3 scripts/build_site.py')
    n = build_llms()
    print('llms.txt %d 行' % n)
    print('sitemap.xml %d 个 URL' % build_sitemap())
    return 0


if __name__ == '__main__':
    sys.exit(main())
