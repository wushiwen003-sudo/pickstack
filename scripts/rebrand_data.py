#!/usr/bin/env python3
"""数据层品牌化：把库里残留的原站品牌换成新品牌。

为什么需要：站点 / Skill 构建都会过 brand.apply()，但 SQLite 里的正文
（ads.report / ad_plays.body / brands.body / docs.body …）是抓取后直接入库的，
从没走过品牌替换。agent 一调 get_ad_teardown / get_brand 就会吐出原站名。

关键约束 —— **不能无脑换域名**：
  库里引用了 10,969 个原站 URL，其中约 2,400 个是我们完全没有的媒体
  （989 个 mp4、1,348 个 jpg、100 份 swift、97 份 tsx …），dist/ 下每个目录
  只有 1 个索引页。换掉域名 = 造出几千条死链，比留原站链接更糟。
  所以策略是：
    * URL 内的品牌原样保留（媒体与深链我们提供不了）
    * 非 URL 的品牌提及（文案、标题、落款）替换成新品牌
    * design_skills 里 name=Stringers / repo=komako-workshop/stringers
      那一条是**被测评的第三方仓库**（743 个之一），属数据行，原样保留。

用法：
  python3 scripts/rebrand_data.py            # 干跑，打印将要替换的量
  python3 scripts/rebrand_data.py --apply    # 真正写入（会先备份）
  python3 scripts/rebrand_data.py --apply --db data/other.db
"""
import argparse
import os
import re
import shutil
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from brand import B, BRAND, NAME, TOOL, KEY_ENV  # noqa: E402

# 工具总数从服务端代码推导，别手写
sys.path.insert(0, os.path.join(ROOT, 'server'))
from mcp_tools import TOOL_NAMES  # noqa: E402

TOOL_TOTAL = len(TOOL_NAMES)

# 文本列：这些列里的品牌提及要换
TEXT_TABLES = {
    'ads': ['report'],
    'ad_plays': ['body'],
    'aso_patterns': ['body'],
    'brands': ['body'],
    'flows': ['raw'],
    'apps': ['page', 'extra', 'why'],
    'docs': ['body', 'title'],
    'styles': ['body'],
    'motions': ['body'],
    'aso_apps': ['raw'],
    'design_skills': ['raw'],
    # 回放缓存：feed / plays 等工具会把这段原文拼进输出，必须一起换
    'mcp_tools': ['text'],
}

# 第三方对象：这些行的品牌字段是「被测评的对象」，不是自家文案，原样保留
PROTECTED_ROWS = {
    'design_skills': ("slug = 'stringers'"),
}

# 非 URL 的品牌提及 → 新品牌。顺序即优先级（长串优先）。
# 形态实测分布：什么值得做 333 / Stringers 133 / STRINGERS 82 / stringers 39 / stringer 3
NAME_RULES = [
    ('STRINGERS_API_KEY', KEY_ENV),
    ('STRINGER_KEY', KEY_ENV),
    # 兜底：其它 STRINGER* 变量（如 STRINGER_PREFLIGHT_OK）跟着工具名走
    ('STRINGERS_', NAME.upper() + '_'),
    ('STRINGER_', TOOL.upper() + '_'),
    ('什么值得做 Stringers', '%s %s' % (BRAND['name_zh'], NAME)),
    ('Stringers（什么值得做）', '%s（%s）' % (NAME, BRAND['name_zh'])),
    ('Stringers(什么值得做)', '%s(%s)' % (NAME, BRAND['name_zh'])),
    ('什么值得做 / Stringers', '%s / %s' % (BRAND['name_zh'], NAME)),
    ('STRINGERS', NAME.upper()),
    ('Stringers', NAME),
    ('stringers', NAME.lower()),
    ('stringer', NAME.lower().rstrip('s') or NAME.lower()),
    ('什么值得做', BRAND['name_zh']),
]

# 抓取来的文案里写死了原站的工具数，按实际改写。
# 句式是从库里实测扫出来的 5 种（docs.body 合计 29 处），不是泛化的 `\d+ 个工具` ——
# plays.body 里有「8 KB 对 207 个工具」这种**第三方案例正文**，改了就是篡改数据。
COUNT_RULES = [
    (re.compile(r'(解锁全部 )\d+( 个工具)'), r'\g<1>%d\g<2>' % TOOL_TOTAL),
    (re.compile(r'(全部 )\d+( 个工具开放)'), r'\g<1>%d\g<2>' % TOOL_TOTAL),
    (re.compile(r'(全部 )\d+( 个工具无需登录)'), r'\g<1>%d\g<2>' % TOOL_TOTAL),
    (re.compile(r'(\d+)( 个工具全部开放)'), r'%d\g<2>' % TOOL_TOTAL),
    (re.compile(r'(查全部 )\d+( 个工具)'), r'\g<1>%d\g<2>' % TOOL_TOTAL),
]

# URL 片段不参与替换。注意结尾不能吞掉中文括号/书名号等非 ASCII 标点：
# 原站文案常写成 `https://stringers.io/preflight/(什么值得做 / Stringers,2026-12-11 更新)`，
# 用 \S+ 会把「(什么值得做」一起吃进 URL，导致紧跟的品牌名漏替换。
_URL_RE = re.compile(r'https?://[A-Za-z0-9\-._~:/?#\[\]@!$&\'*+,;=%()]+')


def split_urls(text):
    """把文本切成 [(是否 URL 片段, 内容)]，URL 片段不参与替换。"""
    out = []
    last = 0
    for m in _URL_RE.finditer(text):
        if m.start() > last:
            out.append((False, text[last:m.start()]))
        out.append((True, m.group(0)))
        last = m.end()
    if last < len(text):
        out.append((False, text[last:]))
    return out


def apply_text(text):
    """替换非 URL 片段里的品牌。返回 (新文本, 命中次数)。"""
    if not text:
        return text, 0
    s = str(text)
    if not any(t in s for t in ('tringer', 'STRINGER', '什么值得做', '解锁全部')):
        return text, 0
    hits = 0
    parts = []
    for is_url, seg in split_urls(text):
        if is_url:
            parts.append(seg)
            continue
        new = seg
        for a, b in NAME_RULES:
            n = new.count(a)
            if n:
                hits += n
                new = new.replace(a, b)
        parts.append(new)
    out = ''.join(parts)
    for rx, rep in COUNT_RULES:
        out, n = rx.subn(rep, out)
        hits += n
    return out, hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.path.join(ROOT, 'data', B['install']['db_name'] + '.db'))
    ap.add_argument('--apply', action='store_true', help='真正写入（默认只统计）')
    a = ap.parse_args()

    if not os.path.exists(a.db):
        raise SystemExit('找不到库：%s' % a.db)

    db = sqlite3.connect(a.db)
    db.row_factory = sqlite3.Row

    plan = []
    for t, cols in TEXT_TABLES.items():
        real = {r[1] for r in db.execute('pragma table_info(%s)' % t)}
        cols = [c for c in cols if c in real]
        if not cols:
            continue
        # 该表的主键列（用来定位要 UPDATE 哪一行）
        pk = [r[1] for r in db.execute('pragma table_info(%s)' % t) if r[5]]
        if not pk:
            pk = ['rowid']
        prot = PROTECTED_ROWS.get(t)
        for c in cols:
            # 注意括号：AND 优先于 OR，不加括号保护条件会失效
            pk_sel = ', '.join('"%s"' % k if k != 'rowid' else 'rowid' for k in pk)
            sql = ('select %s, "%s" as _v from %s where ("%s" like "%%tringer%%" '
                   'or "%s" like "%%STRINGER%%" or "%s" like "%%什么值得做%%" '
                   'or "%s" like "%%解锁全部%%")') % (
                pk_sel, c, t, c, c, c, c)
            if prot:
                sql += ' and not (%s)' % prot
            for r in db.execute(sql):
                new, n = apply_text(r['_v'])
                if n:
                    key = tuple(r[k] for k in pk)
                    plan.append((t, c, key, pk, new, n))

    total = sum(p[5] for p in plan)
    print('命中 %d 处，分布在 %d 个字段值里' % (total, len(plan)))
    by = {}
    for t, c, _, _, _, n in plan:
        by[(t, c)] = by.get((t, c), 0) + n
    for (t, c), n in sorted(by.items(), key=lambda x: -x[1]):
        print('  %-14s %-10s %d' % (t, c, n))

    if not a.apply:
        print('\n干跑结束。加 --apply 真正写入。')
        return

    bak = a.db + '.bak.' + time.strftime('%Y%m%d-%H%M%S')
    shutil.copy2(a.db, bak)
    print('\n已备份 → %s' % bak)

    cur = db.cursor()
    for t, c, key, pk, new, n in plan:
        where = ' and '.join('"%s" = ?' % k if k != 'rowid' else 'rowid = ?' for k in pk)
        cur.execute('update %s set "%s" = ? where %s' % (t, c, where), (new,) + tuple(key))
    db.commit()

    # 复核
    left = 0
    for t, cols in TEXT_TABLES.items():
        real = {r[1] for r in db.execute('pragma table_info(%s)' % t)}
        for c in [x for x in cols if x in real]:
            sql = ('select "%s" as v from %s where ("%s" like "%%tringer%%" '
                   'or "%s" like "%%STRINGER%%" or "%s" like "%%什么值得做%%")') % (c, t, c, c, c)
            prot = PROTECTED_ROWS.get(t)
            if prot:
                sql += ' and not (%s)' % prot
            for r in db.execute(sql):
                for is_url, seg in split_urls(r['v'] or ''):
                    if not is_url and ('tringer' in seg or 'STRINGER' in seg or '什么值得做' in seg):
                        left += 1
    print('写入完成。剩余非 URL 品牌提及：%d' % left)
    db.close()


if __name__ == '__main__':
    main()
