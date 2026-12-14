#!/usr/bin/env python3
"""把 data/raw/md/ 下的 4 个榜单页解析进 SQLite（ext / hot / web / m）。

为什么单独一个脚本：这几个页面原本只有抓来的静态 .md，页面能看、工具层查不到
（`libs_overview` 里没有对应表）。`imp_self.py` 处理的是 collector 自采的 JSONL，
`build_libs.py` 处理的是原站的 lib JSON，两边都不管这批 md。

4 张表：
  ext_products   589  Chrome 插件：等级 / 可见度 / 打法标签 / 作者 / 用户数 / 评分
  hot_products    14  爆款单品：月收入 + 口径 / 原因 / 是否下过榜
  web_products   162  在涨的网站：等级 / 可见度 / 标签 / 域名 / 全球排名 / 90 天前排名
  directions      90  全部方向：等级 / 标题 / 月收入 + 口径 / 更新日期

幂等：先 DROP 再重建，重跑结果一致。

两个坑（都是实测踩出来的，解析逻辑里已处理）：

1. **序号行被拆成两行**。web 有 9 处、hot 有 1 处，长这样：

       65. V
         **C** [Voetbalnederland / LiveUitslagen](https://...)

   正常是 `65. **C** [Voetbalnederland...](...)` 一行。抓取时按字符截断，序号后面
   只剩标题首字母，其余掉到下一行。按「序号行后面只剩一两个字符」识别，把下一行
   接回来。不接的话这 10 条会整条丢掉（web 162 → 153）。

2. **tags 行里 tag 与作者没有分隔符**。形如：

       小圈子里在传 · 分发打法 产品本身 QUIZONATOR SP Z O O · 10,000 用户 · 评分 3.66(56)

   中间那串「分发打法 产品本身」是标签、紧跟着的是作者，两者之间只有空格。
   已知标签是一个有限集合（5 个），所以从左往右按已知标签剥离，剩下的才是作者。
   不能按空格切 —— 作者名本身带空格（"Truong Nguyen"）。

用法：python3 scripts/imp_md.py [--check]
"""
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from brand import INSTALL  # noqa: E402

MD = os.path.join(ROOT, 'data', 'raw', 'md')
DB = os.path.join(ROOT, 'data', INSTALL['db_name'] + '.db')

# 榜单里出现的打法标签。tags 行里它们和作者名之间没有分隔符，只能按这个集合剥离。
KNOWN_TAGS = ('分发打法', '产品本身', '时机或平台事件', '靠资源', '没跑出来')

# 等级段：m_index.md 用 `## **S** 正在爆发 5 条` 分段，条目的等级从段标题来。
GRADE_HEAD = re.compile(r'^##\s+\*\*([A-Z])\*\*\s+(.+?)\s+(\d+)\s+条\s*$')

SCHEMA = """
-- Chrome 插件榜单（ext_index.md）。
-- grade 是原站给的跟进评级：S 现在就动手 / A 值得跟 / B 可以试 / C 能学到东西 /
-- D 了解一下 / E 别碰。visibility 是「现在被多少人看见了」，越少人知道越有机会。
CREATE TABLE ext_products (
  slug TEXT PRIMARY KEY, rank INTEGER, grade TEXT, name TEXT,
  visibility TEXT, tags TEXT, author TEXT,
  users INTEGER, rating REAL, rating_count INTEGER,
  why TEXT, how_to_follow TEXT, detail_url TEXT
);
CREATE INDEX idx_ext_grade ON ext_products(grade, rank);
CREATE INDEX idx_ext_users ON ext_products(users DESC);

-- 爆款单品（hot_index.md）。
-- rev_basis 区分实收 / 估 —— 实收是支付平台校验过的，估是第三方按下载排名推的，
-- 两者不能混着排序。rev_note 记原样备注（如「MRR 账面数」）。
CREATE TABLE hot_products (
  slug TEXT PRIMARY KEY, rank INTEGER, name TEXT, summary TEXT,
  rev_text TEXT, rev_usd_low REAL, rev_usd_high REAL, rev_basis TEXT, rev_note TEXT,
  reason TEXT, off_chart INTEGER, detail_url TEXT
);
CREATE INDEX idx_hot_rev ON hot_products(rev_usd_high DESC);

-- 在涨的网站（web_index.md）。
-- rank_now / rank_before 是 Tranco 全球排名（数字越小越靠前）。原站写的是
-- 「13.3 万」这种缩写，这里换算成整数方便排序；换不出来的（"前 100 万外"）留 NULL。
CREATE TABLE web_products (
  slug TEXT PRIMARY KEY, rank INTEGER, grade TEXT, name TEXT, domain TEXT,
  visibility TEXT, tags TEXT,
  rank_now INTEGER, rank_before INTEGER,
  why TEXT, how_to_follow TEXT, detail_url TEXT
);
CREATE INDEX idx_web_grade ON web_products(grade, rank);
CREATE INDEX idx_web_rank ON web_products(rank_now);

-- 全部方向（m_index.md）。这批已停止更新，数字停在 2026-11-12。
-- metric_type 区分「钱」（月收入）和「星」（GitHub star）—— 混在一起没法排序。
CREATE TABLE directions (
  slug TEXT PRIMARY KEY, rank INTEGER, grade TEXT, grade_label TEXT,
  title TEXT, updated_on TEXT,
  metric_type TEXT, metric_text TEXT,
  rev_usd REAL, rev_basis TEXT, stars INTEGER,
  detail_url TEXT
);
CREATE INDEX idx_dir_grade ON directions(grade, rank);
CREATE INDEX idx_dir_rev ON directions(rev_usd DESC);
"""


# ------------------------------------------------------------------ 小工具

def js(v):
    """list → JSON 字符串；None 原样。"""
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return v


def money(text):
    """把「$22.3k」「$50k–200k」「$34.1 万」换算成美元数。

    返回 (low, high)。区间取两端，单值则 low == high。解析不出来返回 (None, None)，
    不猜 —— 猜错会让排序看起来对但实际错。
    """
    if not text:
        return None, None
    s = text.strip().lstrip('$€').replace(',', '')
    parts = re.split(r'[–\-—]', s)
    vals = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        m = re.match(r'^([\d.]+)\s*([kKmM万亿]?)$', p)
        if not m:
            return None, None
        v = float(m.group(1))
        u = m.group(2).lower()
        if u == 'k':
            v *= 1e3
        elif u == 'm':
            v *= 1e6
        elif u == '万':
            v *= 1e4
        elif u == '亿':
            v *= 1e8
        vals.append(v)
    if not vals:
        return None, None
    return min(vals), max(vals)


def rank_num(text):
    """「13.3 万」→「133000」；「前 100 万外」→ None（换算不出来就不给数）。"""
    if not text:
        return None
    s = text.strip()
    if '外' in s or '前' in s and '万' in s and not re.search(r'\d', s.replace('100', '')):
        return None
    m = re.match(r'^([\d,]+(?:\.\d+)?)\s*(万|亿)?$', s)
    if not m:
        return None
    v = float(m.group(1).replace(',', ''))
    if m.group(2) == '万':
        v *= 1e4
    elif m.group(2) == '亿':
        v *= 1e8
    return int(v)


def strip_tags(blob):
    """从左往右剥已知标签，返回 (标签列表, 剩下的作者名)。

    tags 行里标签和作者之间只有空格，没有分隔符，所以只能按已知集合剥。
    不能按空格切 —— 作者名本身带空格（"Truong Nguyen"、"Confidence Chigemezu Ofoegbu"）。
    """
    tags = []
    rest = blob.strip()
    while rest:
        hit = next((t for t in KNOWN_TAGS if rest.startswith(t)), None)
        if not hit:
            break
        tags.append(hit)
        rest = rest[len(hit):].strip()
    return tags, rest


def read_md(fn):
    p = os.path.join(MD, fn)
    if not os.path.exists(p):
        return None
    with open(p, encoding='utf-8') as f:
        return f.read()


def join_broken(lines):
    """把被截断的序号行接回来。

    抓取时按字符截断，留下 `65. V` 这种「序号 + 标题首字母」，其余掉到下一行。
    判据：有序列表项，且序号后面的内容 ≤ 2 个字符（且不含链接）。
    接回来之后这 10 条才不会被整条丢掉。
    """
    out = []
    i = 0
    n = len(lines)
    fixed = 0
    while i < n:
        l = lines[i]
        m = re.match(r'^(\d+\.)\s+(\S{1,2})\s*$', l)
        if m and i + 1 < n and lines[i + 1].startswith('  ') and '](' in lines[i + 1]:
            # 下一行是「**C** [标题](链接)」这种完整形态，本行残留的那一两个字符
            # 是**标题首字母**（抓取按字符截断留下的），不是等级 —— 必须丢掉。
            # 留着会变成 `65. V **C** [...]`，等级正则匹配不上，整条被丢。
            out.append('%s %s' % (m.group(1), lines[i + 1].strip()))
            i += 2
            fixed += 1
            continue
        out.append(l)
        i += 1
    return out, fixed


def blocks(lines):
    """按「有序列表项 + 其后的缩进续行」切块。

    返回 [(序号, 首行剩余内容, [续行...])]。续行已去掉 2 空格缩进。
    """
    out = []
    i = 0
    n = len(lines)
    while i < n:
        m = re.match(r'^(\d+)\.\s+(.*)$', lines[i])
        if not m:
            i += 1
            continue
        cont = []
        j = i + 1
        while j < n and lines[j].startswith('  ') and lines[j].strip():
            cont.append(lines[j].strip())
            j += 1
        out.append((int(m.group(1)), m.group(2).strip(), cont))
        i = j
    return out


# ------------------------------------------------------------------ 各表解析

def parse_ext():
    text = read_md('ext_index.md')
    if text is None:
        return [], 'ext_index.md 不存在'
    lines, fixed = join_broken(text.split('\n'))
    rows = []
    for rank, head, cont in blocks(lines):
        m = re.match(r'^\*\*([A-Z])\*\*\s+\[(.+?)\]\(([^)]+)\)\s*$', head)
        if not m:
            continue
        grade, name, url = m.group(1), m.group(2), m.group(3)
        why = how = ''
        tagline = ''
        for c in cont:
            if c.startswith('**怎么跟**'):
                how = c[len('**怎么跟**'):].strip()
            elif '·' in c and not tagline:
                tagline = c
            elif not why:
                why = c
        visibility, tags, author = '', [], ''
        users = rating = rating_count = None
        if tagline:
            parts = [p.strip() for p in tagline.split('·')]
            visibility = parts[0] if parts else ''
            # 从右往左剥「N 用户」「评分 X(N)」，剩下的中间段是「标签 + 作者」。
            rest = parts[1:]
            while rest and re.search(r'(用户|评分)', rest[-1]):
                seg = rest.pop()
                mu = re.search(r'([\d,]+)\s*用户', seg)
                if mu:
                    users = int(mu.group(1).replace(',', ''))
                mr = re.search(r'评分\s*([\d.]+)\((\d+)\)', seg)
                if mr:
                    rating, rating_count = float(mr.group(1)), int(mr.group(2))
            tags, author = strip_tags(' '.join(rest))
        slug = url.rstrip('/').rsplit('/', 1)[-1].replace('.md', '')
        rows.append({
            'slug': slug, 'rank': rank, 'grade': grade, 'name': name,
            'visibility': visibility, 'tags': js(tags), 'author': author or None,
            'users': users, 'rating': rating, 'rating_count': rating_count,
            'why': why or None, 'how_to_follow': how or None, 'detail_url': url,
        })
    return rows, ('接回 %d 处截断行' % fixed) if fixed else ''


def parse_web():
    text = read_md('web_index.md')
    if text is None:
        return [], 'web_index.md 不存在'
    lines, fixed = join_broken(text.split('\n'))
    rows = []
    for rank, head, cont in blocks(lines):
        m = re.match(r'^\*\*([A-Z])\*\*\s+\[(.+?)\]\(([^)]+)\)\s*$', head)
        if not m:
            continue
        grade, name, url = m.group(1), m.group(2), m.group(3)
        why = how = ''
        tagline = ''
        for c in cont:
            if c.startswith('**怎么跟**'):
                how = c[len('**怎么跟**'):].strip()
            elif '·' in c and not tagline:
                tagline = c
            elif not why:
                why = c
        visibility, tags, domain = '', [], ''
        rank_now = rank_before = None
        if tagline:
            parts = [p.strip() for p in tagline.split('·')]
            visibility = parts[0] if parts else ''
            rest = parts[1:]
            # 从右往左剥「90 天前 X」「全球排名 X」，剩下的中间段是「标签 + 域名」。
            while rest and re.search(r'(全球排名|90\s*天前)', rest[-1]):
                seg = rest.pop()
                mn = re.search(r'全球排名\s*(.+)$', seg)
                if mn:
                    rank_now = rank_num(mn.group(1))
                mb = re.search(r'90\s*天前\s*(.+)$', seg)
                if mb:
                    rank_before = rank_num(mb.group(1))
            tags, domain = strip_tags(' '.join(rest))
        slug = url.rstrip('/').rsplit('/', 1)[-1].replace('.md', '')
        rows.append({
            'slug': slug, 'rank': rank, 'grade': grade, 'name': name,
            'domain': domain or None, 'visibility': visibility, 'tags': js(tags),
            'rank_now': rank_now, 'rank_before': rank_before,
            'why': why or None, 'how_to_follow': how or None, 'detail_url': url,
        })
    return rows, ('接回 %d 处截断行' % fixed) if fixed else ''


def parse_hot():
    text = read_md('hot_index.md')
    if text is None:
        return [], 'hot_index.md 不存在'
    lines, fixed = join_broken(text.split('\n'))
    # 「## 下过榜的」之后的条目是已经凉了的，off_chart=1。
    off_at = next((i for i, l in enumerate(lines)
                   if l.strip().startswith('##') and '下过榜' in l), len(lines))
    rows = []
    for rank, head, cont in blocks(lines):
        m = re.match(r'^\[(.+?)\]\(([^)]+)\)\s*$', head)
        if not m:
            continue
        name, url = m.group(1), m.group(2)
        # 收入行的判据是「以 $ 开头」，不是「含 /月」：
        # 「盯 iPhone Duo 门店自提库存…,$5 起/月,一个人做」也含 /月，但那是简介里
        # 顺带提了定价，按 /月 判会把它当收入行，简介就空了（实测踩过）。
        summary = ''
        rev_line = ''
        for c in cont:
            if c.lstrip().startswith(('$', '€')) and '/月' in c:
                rev_line = c
            elif not summary:
                summary = c
        rev_text = basis = note = reason = None
        lo = hi = None
        if rev_line:
            mr = re.match(r'^([$€][^/]+?)\s*/月\s*([^(·]+?)(\([^)]*\))?\s*(?:·\s*(.*))?$',
                          rev_line)
            if mr:
                rev_text = mr.group(1).strip()
                basis = mr.group(2).strip()
                note = (mr.group(3) or '').strip('()') or None
                reason = (mr.group(4) or '').strip() or None
                lo, hi = money(rev_text)
            else:
                # 拆不出结构就整行留作简介，不硬拆出一个错金额。
                summary = summary or rev_line
        # 「下过榜的」段里序号会重新从 1 开始，所以不能只看 rank。
        # 按当前条目的首行在全文的位置判断它在不在那一段之后。
        head_line = next((l for l in lines
                          if re.match(r'^%d\.\s' % rank, l) and name in l), '')
        idx = lines.index(head_line) if head_line in lines else 0
        rows.append({
            'slug': url.rstrip('/').rsplit('/', 1)[-1].replace('.md', ''),
            'rank': rank, 'name': name, 'summary': summary or None,
            'rev_text': rev_text, 'rev_usd_low': lo, 'rev_usd_high': hi,
            'rev_basis': basis, 'rev_note': note, 'reason': reason,
            'off_chart': 1 if idx > off_at else 0, 'detail_url': url,
        })
    return rows, ('接回 %d 处截断行' % fixed) if fixed else ''


def parse_directions():
    text = read_md('m_index.md')
    if text is None:
        return [], 'm_index.md 不存在'
    lines = text.split('\n')
    rows = []
    grade = label = ''
    seen = set()
    for l in lines:
        gh = GRADE_HEAD.match(l)
        if gh:
            grade, label = gh.group(1), gh.group(2)
            continue
        m = re.match(r'^(\d+)\.\s+\[(.+?)\]\(([^)]+)\)\s*(.*)$', l)
        if not m:
            continue
        rank, title, url, tail = int(m.group(1)), m.group(2), m.group(3), m.group(4)
        # 标题里的「11-11 更新」前缀是原站的复查标记，拆出来单独存。
        updated = None
        mu = re.match(r'^(\d\d-\d\d)\s+更新\s+(.*)$', title)
        if mu:
            updated, title = mu.group(1), mu.group(2)
        metric_type = metric_text = basis = None
        rev = stars = None
        mt = re.match(r'^\*\*(.+?)\*\*\s*/月\s*(\S+)', tail)
        if mt:
            metric_type, metric_text, basis = 'revenue', mt.group(1), mt.group(2)
            lo, hi = money(metric_text)
            rev = hi
        elif re.match(r'^\*\*([\d.]+\s*万星)\*\*\s*开源', tail):
            metric_type = 'stars'
            metric_text = re.match(r'^\*\*(.+?)\*\*', tail).group(1)
            ms = re.match(r'^([\d.]+)\s*万星', metric_text)
            if ms:
                stars = int(float(ms.group(1)) * 1e4)
        elif tail.strip() == '估不出':
            metric_type, metric_text = 'unknown', '估不出'
        slug = url.rstrip('/').rsplit('/', 1)[-1].replace('.md', '')
        if slug in seen:
            continue
        seen.add(slug)
        rows.append({
            'slug': slug, 'rank': rank, 'grade': grade, 'grade_label': label,
            'title': title, 'updated_on': updated,
            'metric_type': metric_type, 'metric_text': metric_text,
            'rev_usd': rev, 'rev_basis': basis, 'stars': stars,
            'detail_url': url,
        })
    return rows, ''


TABLES = [
    ('ext_products', parse_ext, 'ext_index.md'),
    ('hot_products', parse_hot, 'hot_index.md'),
    ('web_products', parse_web, 'web_index.md'),
    ('directions', parse_directions, 'm_index.md'),
]


def build(check_only=False):
    if not os.path.exists(DB):
        print('找不到数据库：%s' % DB, file=sys.stderr)
        print('先跑 python3 scripts/build_db.py 建基础库。', file=sys.stderr)
        return 2
    missing = [fn for _, _, fn in TABLES if not os.path.exists(os.path.join(MD, fn))]
    if missing:
        print('缺底料：%s（data/raw/md/ 不在版本库里）' % '、'.join(missing),
              file=sys.stderr)
        print('先跑 scripts/fetch_data.py 抓原站，或从别处补一份 md。', file=sys.stderr)
        return 2

    con = sqlite3.connect(DB)
    try:
        cur = con.cursor()
        if check_only:
            print('检查模式：只报告，不写库\n')
        else:
            for t, _, _ in TABLES:
                cur.execute('DROP TABLE IF EXISTS %s' % t)
            cur.executescript(SCHEMA)

        total = 0
        for t, fn, src in TABLES:
            rows, note = fn()
            if not rows:
                print('  %-14s   0 行（%s）' % (t, note or '解析不出条目'))
                continue
            cols = list(rows[0].keys())
            vals = [tuple(r[c] for c in cols) for r in rows]
            if not check_only:
                cur.executemany(
                    'INSERT INTO %s (%s) VALUES (%s)'
                    % (t, ','.join(cols), ','.join('?' * len(cols))), vals)
            total += len(vals)
            print('  %-14s %4d 行%s' % (t, len(vals), '（%s）' % note if note else ''))

        if not check_only:
            con.commit()
            print('\n完成：%d 行写入 %s' % (total, os.path.relpath(DB, ROOT)))
        else:
            print('\n检查完成：共 %d 行可导入（未写库）' % total)
        return 0
    finally:
        con.close()


if __name__ == '__main__':
    sys.exit(build('--check' in sys.argv))
