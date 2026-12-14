#!/usr/bin/env python3
"""把 data/raw/md/ 下的 Markdown 渲染成带统一导航的 HTML 页。

为什么需要：15 个内容页（styles / flows / ads / aso / motion / brands / skills /
preflight / plays / tools / apps / github / hot / web / m / ext）原本只有 .md，
浏览器直接打开是纯文本，没法浏览。

只支持这批 md 实际用到的语法（实测统计：无表格、无代码块、无图片、无 HTML 标签）：
  # / ## / ###   标题
  >              引用块（连续行合并）
  - / 1.         列表；带 2 空格缩进的续行并入上一条
  行内           [文字](链接)、**加粗**、`代码`

死链处理（关键）：这批 md 里有 7098 个链接指向我们没有的详情页
（apps 3859 / github 1416 / ext 594 / styles 301 / motion 265 / m 193 / web 167 /
flows 166 / plays 52 …）。渲染时逐个判断目标是否存在：
  - 存在（目录页 / .md / .html / appdb）→ 正常 <a href>，站内链接改成相对路径
  - 不存在 → 降级成 <span class="nolink">，保留文字但不可点
不做「猜一个相近页面」的兜底：把用户送到不相干的页面比不可点更糟。

零依赖，只用标准库。
用法：python3 scripts/md_page.py [--check]
"""
import html
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MD_DIR = os.path.join(ROOT, 'data', 'raw', 'md')
DIST = os.path.join(ROOT, 'dist')

# 渲染时需要把绝对站内链接改成相对路径，否则 file:// 打开会指到线上域名。
# 目标是否存在由 exists() 判断，不依赖这里的映射。
LINK = re.compile(r'\[([^\]]*)\]\(([^)\s]+)\)')
BOLD = re.compile(r'\*\*([^*]+)\*\*')
CODE = re.compile(r'`([^`]+)`')
HEAD = re.compile(r'^(#{1,3})\s+(.*)$')
UL = re.compile(r'^-\s+(.*)$')
OL = re.compile(r'^(\d+)\.\s+(.*)$')


def esc(s):
    return html.escape(s, quote=False)


def inline(text, page_dir, stats, domain=None):
    """行内标记：链接 / 加粗 / 代码。链接目标不存在时降级为不可点文本。

    domain 是当前品牌的域名（来自 config/brand.json 的 site.domain）。
    站内链接 = 域名等于它，或等于原站 stringers.io —— 后者会出现是因为
    榜单数据行被 protect_rows 保护，域名按原样保留（见 brand.py 的 restore）。
    """
    out, pos = [], 0
    for m in LINK.finditer(text):
        out.append(_marks(text[pos:m.start()]))
        label, url = m.group(1), m.group(2)
        href = _resolve(url, page_dir, domain)
        if href is None:
            stats['dead'] += 1
            out.append('<span class="nolink" title="本页数据里没有这个详情页">%s</span>'
                       % _marks(label))
        else:
            stats['live'] += 1
            attrs = ''
            if url.startswith('http') and not _is_site(url, domain):
                attrs = ' target="_blank" rel="noopener"'
            out.append('<a href="%s"%s>%s</a>' % (esc(href), attrs, _marks(label)))
        pos = m.end()
    out.append(_marks(text[pos:]))
    return ''.join(out)


def _marks(s):
    """加粗与行内代码（先转义，再放标签）。"""
    s = esc(s)
    s = BOLD.sub(r'<strong>\1</strong>', s)
    s = CODE.sub(r'<code>\1</code>', s)
    return s


# 站内域名。原站域名要一起认：md 里的榜单数据行被 brand.py 的 protect_rows
# 保护，域名按原样保留成 stringers.io（那是抓取时记下的出处），但它们指向的
# 仍是「我们站内的详情页」——只不过那些详情页我们没有，所以要降级成不可点文本。
# 只认当前品牌域名的话，换品牌后这批链接会全部被当成外链，死链降级失效。
SITE_DOMAINS = ('stringers.io',)


def _is_site(url, domain=None):
    """url 是否指向本站（当前品牌域名或原站域名）。"""
    for d in ([domain] if domain else []) + list(SITE_DOMAINS):
        if d and d in url:
            return True
    return False


def _resolve(url, page_dir, domain=None):
    """把链接解析成本地可访问的路径；目标不存在返回 None。

    page_dir 是当前页在 dist 里的目录（如 dist/styles），用于算相对路径。
    """
    if url.startswith('#') or url.startswith('mailto:'):
        return url
    path = url
    if url.startswith('http'):
        if not _is_site(url, domain):
            return url                      # 真外链，原样保留
        # 取域名之后的部分。域名可能带端口或子域，用最长匹配去掉。
        for d in sorted(([domain] if domain else []) + list(SITE_DOMAINS),
                        key=len, reverse=True):
            if d and d in url:
                path = url.split(d, 1)[1]
                break
    path = path.split('#')[0].split('?')[0]
    if not path:
        return None
    tgt = os.path.normpath(os.path.join(DIST, path.lstrip('/')))
    # 目录 → index.md / index.html 都算存在（.md 会被同批渲染成 .html）
    cands = [tgt]
    if os.path.isdir(tgt) or not os.path.splitext(tgt)[1]:
        cands += [os.path.join(tgt, 'index.md'), os.path.join(tgt, 'index.html')]
    if path.endswith('.md'):
        cands.append(tgt[:-3] + '.html')
    for c in cands:
        if os.path.exists(c):
            rel = os.path.relpath(c, page_dir).replace(os.sep, '/')
            if c.endswith('.md'):
                rel = rel[:-3] + '.html'
            return rel
    return None


def render(md_text, page_dir, domain=None):
    """返回 (html_body, stats)。domain 是当前品牌域名（site.domain）。"""
    stats = {'live': 0, 'dead': 0}
    lines = md_text.split('\n')
    out = []
    i = 0
    n = len(lines)

    def flush_list(items, ordered):
        if not items:
            return
        tag = 'ol' if ordered else 'ul'
        out.append('<%s>' % tag)
        for it in items:
            out.append('<li>%s</li>' % inline(it, page_dir, stats, domain))
        out.append('</%s>' % tag)

    while i < n:
        raw = lines[i]
        line = raw.rstrip()
        if not line.strip():
            i += 1
            continue

        m = HEAD.match(line)
        if m:
            lvl = len(m.group(1))
            out.append('<h%d>%s</h%d>' % (lvl, inline(m.group(2), page_dir, stats, domain), lvl))
            i += 1
            continue

        if line.lstrip().startswith('>'):
            buf = []
            while i < n and lines[i].lstrip().startswith('>'):
                buf.append(lines[i].lstrip()[1:].strip())
                i += 1
            out.append('<blockquote>%s</blockquote>'
                       % inline(' '.join(x for x in buf if x), page_dir, stats, domain))
            continue

        mo = OL.match(line)
        mu = UL.match(line)
        if mo or mu:
            ordered = bool(mo)
            items = []
            while i < n:
                cur = lines[i].rstrip()
                m2 = OL.match(cur) if ordered else UL.match(cur)
                if not m2 and not cur.strip():
                    # 列表项之间夹空行（styles / apps 这批 md 就是这么写的：
                    # 每条之间空一行）。空行不能当结束，否则 301 条会被拆成 301 个
                    # <ul>，浏览器给每层加一次缩进，看上去就是逐级往右漂。
                    # 往前看：下一个非空行仍是同类列表项 → 跳过空行继续收；
                    # 是别的东西（标题 / 段落 / 另一种列表）→ 列表到此为止。
                    j = i
                    while j < n and not lines[j].strip():
                        j += 1
                    nxt = lines[j].rstrip() if j < n else ''
                    if j < n and (OL.match(nxt) if ordered else UL.match(nxt)):
                        i = j
                        continue
                    break
                if m2:
                    items.append(m2.group(2) if ordered else m2.group(1))
                    i += 1
                    # 2 空格缩进的续行并入上一条（apps / github / ext 的说明行）
                    while i < n and lines[i].startswith('  ') and lines[i].strip() \
                            and not OL.match(lines[i]) and not UL.match(lines[i]):
                        items[-1] += ' ' + lines[i].strip()
                        i += 1
                    continue
                break
            flush_list(items, ordered)
            continue

        # 普通段落：连续非空行合并
        buf = []
        while i < n and lines[i].strip() \
                and not HEAD.match(lines[i].rstrip()) \
                and not lines[i].lstrip().startswith('>') \
                and not OL.match(lines[i].rstrip()) \
                and not UL.match(lines[i].rstrip()):
            buf.append(lines[i].strip())
            i += 1
        if buf:
            out.append('<p>%s</p>' % inline(' '.join(buf), page_dir, stats, domain))

    return '\n'.join(out), stats


def first_h1(md_text):
    """取第一个 # 标题做页面标题；没有就返回 None。"""
    for line in md_text.split('\n'):
        m = HEAD.match(line.rstrip())
        if m and len(m.group(1)) == 1:
            return re.sub(r'\*\*|`', '', m.group(2)).strip()
    return None


if __name__ == '__main__':
    print('本模块由 scripts/build_site.py 调用。', file=sys.stderr)
    sys.exit(0)
