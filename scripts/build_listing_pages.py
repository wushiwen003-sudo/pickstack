#!/usr/bin/env python3
"""从库里生成 5 类榜单详情页：/m/ /hot/ /web/ /ext/ /plays/。

为什么需要
----------
`data/raw/md/*_index.md` 这 5 个索引页各自列了 N 条条目，每条都链到
`<origin>/<lib>/<slug>.md`。但这 907 个详情页**从来没被任何 build_* 产出过**
（实测：索引里 907 个链接，dist 里 0 个文件）—— agent 按 skill 文档去 curl
就是 404。`md_page.py` 只在人看的 HTML 里把它们降级成不可点文本，.md 里的
链接还是死链，agent 拿到的是「点进去什么都没有」。

这 5 张表在库里 100% 覆盖（实测：索引引用的 slug 与库内 slug 完全对齐，
m 90 / web 162 / ext 589 / hot 14 / plays 52 = 907），所以可以全部产出。

刻意不做的
----------
  * `/apps/<key>.md`（3904 条）、`/github/gh_*.md`（1411 条）—— 索引引用的 id
    与库内主键基本不重叠（实测 apps 3904 条里只有 60 条在库里，github 1411 条
    里只有 40 条）。这是 `data/raw/md` 与 SQLite 两套数据源的历史矛盾，
    不是漏产出；补齐要先把索引重建成库内 id，范围更大，单独立项。
  * `/tools/<slug>.md`（20 条）—— 库里没有对应表（`docs` 表只有 23 个目录页），
    正文只在索引页的链接后两行里。生成出来也只是把那两行搬一遍。
  * `/news/<slug>.md`（279 条，被 plays 正文引用）—— 库里没有 news 表。

不编造：只写库里的字段，缺什么写「（未记录）」，不给数字加口径。

用法：python3 scripts/build_listing_pages.py [--check]
"""
import argparse
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from brand import INSTALL  # noqa: E402

DB = os.path.join(ROOT, 'data', INSTALL['db_name'] + '.db')
DIST = os.path.join(ROOT, 'dist')
ORIGIN = 'https://pickstack-web.hh7516428.workers.dev'

# 本脚本独占写入的目录。收尾时清掉不在本次清单里的 .md（数据换源后旧页会变死链）。
PAGE_DIRS = ('m', 'hot', 'web', 'ext', 'plays')

# plays 正文里指向原站的整行链接（实测 280 条，全部独立成行、都是 `[文案](url)`
# 形式）：279 条指向 `/news/`，1 条指向 `/github/gh_J3n5en__voicekey.md`。
# 库里没有 news 表，那 1 个 repo 也不在自采的 228 条里 —— 这些页面我们产不出来，
# 删掉整行比留死链好。
LEGACY_LINE_RE = re.compile(
    r'^\[[^\]]*\]\(https?://stringers\.io/[^)]+\)\s*$\n?', re.M)


def _j(s, default):
    try:
        return json.loads(s) if s else default
    except ValueError:
        return default


def _dash(v):
    """库里没有就写「（未记录）」，不留空白。"""
    if v is None or v == '':
        return '（未记录）'
    return str(v)


def _money(v):
    if v is None or v == 0:
        return '（未记录）'
    return '$%s' % '{:,}'.format(int(v))


def _num(v):
    if v is None or v == 0:
        return '（未记录）'
    return '{:,}'.format(int(v))


# ------------------------------------------------------------------ m 方向
def page_m(r):
    """directions：库里的 title 就是索引页的完整链接文字（实测逐字一致），
    里面「方向名 + 依据」两段只用空格隔开、没有换行 —— 不能按空格切，
    切了 H1 就只剩半句。整条当 H1。"""
    L = ['# %s' % _dash(r['title']), '']
    L += [
        '- Slug: `%s`' % r['slug'],
        '- 等级: **%s**（%s）' % (_dash(r['grade']), _dash(r['grade_label'])),
        '- 指标: %s %s' % (_dash(r['metric_text']),
                          ('（%s）' % r['rev_basis']) if r['rev_basis'] else ''),
        '- 月收入: %s' % _money(r['rev_usd']),
        '- 口径: %s' % _dash(r['rev_basis']),
        '- Star 数: %s' % _num(r['stars']),
        '- 最近复查: %s' % _dash(r['updated_on']),
        '- 榜单序号: %s' % _dash(r['rank']),
        '',
        '## 说明',
        '',
        '- 本页由 `directions` 表的字段拼成，不含任何编造内容。',
        '- 这批方向已停止更新（2026-11-12 起不再复查），评级与数字停在那一天。',
        '',
    ]
    return '\n'.join(L)


# ------------------------------------------------------------------ hot 爆款
def page_hot(r):
    L = ['# %s' % _dash(r['name']), '']
    lo, hi = r['rev_usd_low'], r['rev_usd_high']
    rng = _money(lo) if lo == hi else '%s – %s' % (_money(lo), _money(hi))
    L += [
        '- Slug: `%s`' % r['slug'],
        '- 一句话: %s' % _dash(r['summary']),
        '- 月收入: %s（%s）' % (rng, _dash(r['rev_basis'])),
        '- 收入口径说明: %s' % _dash(r['rev_note']),
        '- 为什么在爆: %s' % _dash(r['reason']),
        '- 是否下过榜: %s' % ('是' if r['off_chart'] else '否'),
        '- 榜单序号: %s' % _dash(r['rank']),
        '',
        '## 说明',
        '',
        '- 本页由 `hot_products` 表的字段拼成，不含任何编造内容。',
        '',
    ]
    return '\n'.join(L)


# ------------------------------------------------------------------ web 网站
def page_web(r):
    tags = _j(r['tags'], [])
    L = ['# %s' % _dash(r['name']), '']
    L += [
        '- Slug: `%s`' % r['slug'],
        '- 域名: %s' % _dash(r['domain']),
        '- 等级: **%s**' % _dash(r['grade']),
        '- 可见度: %s' % _dash(r['visibility']),
        '- 打法标签: %s' % ('、'.join(tags) if tags else '（未记录）'),
        '- 全球排名: %s' % _num(r['rank_now']),
        '- 90 天前排名: %s' % _num(r['rank_before']),
        '- 榜单序号: %s' % _dash(r['rank']),
        '',
        '## 为什么能跑出来',
        '',
        _dash(r['why']),
        '',
        '## 怎么跟',
        '',
        _dash(r['how_to_follow']),
        '',
        '## 说明',
        '',
        '- 本页由 `web_products` 表的字段拼成，不含任何编造内容。',
        '',
    ]
    return '\n'.join(L)


# ------------------------------------------------------------------ ext 插件
def page_ext(r):
    tags = _j(r['tags'], [])
    L = ['# %s' % _dash(r['name']), '']
    L += [
        '- Slug: `%s`' % r['slug'],
        '- 等级: **%s**' % _dash(r['grade']),
        '- 可见度: %s' % _dash(r['visibility']),
        '- 打法标签: %s' % ('、'.join(tags) if tags else '（未记录）'),
        '- 作者: %s' % _dash(r['author']),
        '- 用户数: %s' % _num(r['users']),
        '- 评分: %s（%s 条）' % (
            ('%.2f' % r['rating']) if r['rating'] is not None else '（未记录）',
            _num(r['rating_count'])),
        '- 榜单序号: %s' % _dash(r['rank']),
        '',
        '## 为什么能跑出来',
        '',
        _dash(r['why']),
        '',
        '## 怎么跟',
        '',
        _dash(r['how_to_follow']),
        '',
        '## 说明',
        '',
        '- 本页由 `ext_products` 表的字段拼成，不含任何编造内容。',
        '',
    ]
    return '\n'.join(L)


# ------------------------------------------------------------------ plays 打法
def page_play(r):
    """plays.body 已经是完整 Markdown（含 H1 / 怎么做 / 谁验证过 / 局限…）。

    只做两件事：① 删掉指向原站详情页的整行链接（库里没有 news 表，自采 GitHub
    库也不含那 1 个仓库，共 280 条）；② 追加一段说明，交代数据来源与缺口。
    body 本身不动。
    """
    body = r['body'] or ''
    body, n_legacy = LEGACY_LINE_RE.subn('', body)
    L = [body.rstrip('\n'), '']
    L += [
        '## 说明',
        '',
        '- 本页正文来自 `plays` 表的 `body` 字段（%d 款产品验证）。'
        % (r['n_products'] or 0),
        '- 分类: %s · 最近验证: %s'
        % (_dash(r['category']), _dash(r['last_verified'])),
    ]
    if n_legacy:
        L.append('- 正文里有 %d 条链接指向原站的 `/news/` 或 `/github/` 详情页；'
                 '本库没有 news 表，自采的 GitHub 库也不含这些仓库，'
                 '这些页面未产出，已从本页移除。' % n_legacy)
    L += ['']
    return '\n'.join(L)


LIBS = (
    ('m', 'directions', 'slug', page_m),
    ('hot', 'hot_products', 'slug', page_hot),
    ('web', 'web_products', 'slug', page_web),
    ('ext', 'ext_products', 'slug', page_ext),
    ('plays', 'plays', 'slug', page_play),
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='只统计，不写文件')
    args = ap.parse_args()

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    expected = set()
    n_files = 0
    total = 0

    def emit(rel, text):
        nonlocal n_files, total
        n_files += 1
        expected.add(rel)
        if not args.check:
            p = os.path.join(DIST, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'w', encoding='utf-8') as f:
                f.write(text)
            total += len(text.encode('utf-8'))

    for lib, table, key, fn in LIBS:
        n = 0
        for r in con.execute('SELECT * FROM "%s"' % table).fetchall():
            emit('%s/%s.md' % (lib, r[key]), fn(r))
            n += 1
        print('  %-6s %-14s %d' % (lib + '/', table, n))
    con.close()

    # --- 清孤儿页（数据换源后旧 slug 的详情页会变死链） ---
    # index.md 归 build_site.py 管（build_md() 产出），本脚本不碰。
    n_orphan = 0
    for d in PAGE_DIRS:
        p = os.path.join(DIST, d)
        if not os.path.isdir(p):
            continue
        for f in os.listdir(p):
            rel = '%s/%s' % (d, f)
            if f == 'index.md' or not f.endswith('.md'):
                continue
            if rel not in expected:
                n_orphan += 1
                if not args.check:
                    os.remove(os.path.join(p, f))
    if n_orphan:
        print('孤儿详情页：%d 个%s'
              % (n_orphan, '（--check，未删）' if args.check else '（已删）'))

    print('榜单详情页：%d 个文件，%s'
          % (n_files, '（--check，未写盘）' if args.check else '%.1f KB' % (total / 1024)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
