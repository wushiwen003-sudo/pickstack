#!/usr/bin/env python3
"""从库里生成 skill 承诺的逐条详情页（.md）。

为什么需要：skill 的 Step 1/2 全是「curl 一份 <slug>.md」，但 dist 里这些目录
一直是空的 —— 装上 skill 后 agent 拿到 404。库里的正文其实都在（styles.body /
ad_plays.body / ads.report / aso_patterns.body / brands.body），只是从没落成文件。

产出（都写进 dist/，随静态站部署）：
  styles/cards/<slug>.md      361 套 DESIGN.md 原文（= styles.body）
  ads/plays/<play-id>.md       26 条创意打法（= ad_plays.body）
  ads/reports/<ad-id>.md      115 份逐帧拆解（= ads.report）
  aso/patterns/<slug>.md       22 条截图范式（= aso_patterns.body）
  aso/reports/<app-id>.md    1000 款商店页拆解（从 aso_apps 实测字段拼，含 Slide 1-3 URLs）
  brands/md/<slug>.md         300 家品牌规范（= brands.body）
  flows/cards/<slug>.md       166 款 FLOW.md 事实表（从 flows + flow_screens 合成）
  skills/data/index.tsv       735 行（与 tar.gz 里那份同源，方便不下载包直接取）

**刻意不产出**（库里没有源，生成出来就是编造）：
  skills/reports/<slug>/      —— 743 条 report_url 全指向原站，正文我们没有

图片 / 视频（flows/img、media/mv）由 scripts/mirror_assets.py 镜像；
styles/refs、styles/sheets 原站自己就 404，没有可镜像的源，skill 文案已改为不提它们。

用法：python3 scripts/build_pages.py [--check]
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

# 本脚本独占写入的详情页目录。收尾时按 emit 清单清掉这 7 个目录里的孤儿 .md。
PAGE_DIRS = ('styles/cards', 'ads/plays', 'ads/reports', 'aso/patterns',
             'aso/reports', 'brands/md', 'flows/cards')


def _j(s, default):
    try:
        return json.loads(s) if s else default
    except ValueError:
        return default


# ------------------------------------------------------------------ 范式页死链
# aso_patterns 的正文是原站编辑内容，每条范式列了 10 款标杆 App，每款三行：
#   - **App 名** (品类 · 收入 · Title/Sub 字数): 洞察
#     - Teardown: <origin>/aso/reports/<id>.md
#     - Slide #1: https://is1-ssl.mzstatic.com/...
# aso_apps 换成自采后，220 条 Teardown 里有 132 条（60%）指向已不在库内的 id
# （实测：引用 123 个 id，库内只剩 43 个）—— 直接落盘就是 132 个死链。
#
# 这里**不改库**（aso_patterns 本身是待换自采的表），只在渲染期删掉死链那一行，
# 条目本身和 Slide 直链（mzstatic，Apple CDN 长期有效）保留；页尾统一加一句
# 说明，而不是每条都写一遍（132 条重复文案会把页面撑爆）。
TEARDOWN_RE = re.compile(r'^\s*-\s*Teardown:\s*\S*?/aso/reports/(\d+)\.md\s*\n',
                         re.M)


def fix_pattern_links(body, live_ids):
    """删掉指向已不在 aso_apps 里的 Teardown 行，页尾补一句统一说明。

    返回 (新正文, 死链数)。
    """
    n = [0]

    def repl(m):
        if m.group(1) in live_ids:
            return m.group(0)
        n[0] += 1
        return ''

    out = TEARDOWN_RE.sub(repl, body)
    if n[0]:
        out = out.rstrip('\n') + (
            '\n\n> 说明：本条范式的标杆清单来自原站编辑内容。`aso_apps` 已换成自采数据，'
            '其中 %d 款不在自采范围内，对应的 Teardown 拆解页未生成（Slide 截图直链仍有效）。\n'
            % n[0])
    return out, n[0]


# ------------------------------------------------------------------ flows 卡片
# flows.md 承诺的是「客观的 FLOW.md 事实表：逐字 UI 文案 + 全分辨率截图 URL，
# 零主观填充」。所以这里只拼库里的字段，不写一句形容词。
def flow_card(cur, slug):
    f = cur.execute('SELECT * FROM flows WHERE slug=?', (slug,)).fetchone()
    if not f:
        return None
    screens = cur.execute(
        'SELECT * FROM flow_screens WHERE slug=? ORDER BY idx', (slug,)).fetchall()
    flags = _j(f['flags'], {})
    if isinstance(flags, dict):
        flags = [k for k, v in flags.items() if v]
    pw = _j(f['paywall_steps'], [])
    ex = _j(f['exit_steps'], [])

    L = ['# %s — FLOW.md' % (f['name'] or f['short_name'] or slug), '']
    L += [
        '- Slug: `%s`' % slug,
        '- 开发者: %s' % (f['developer'] or '（未记录）'),
        '- 品类: %s（%s）' % (f['category'] or '', f['category_en'] or ''),
        '- 预估月收入: %s（$%s）' % (f['rev_label'] or '', '{:,}'.format(f['rev'] or 0)),
        '- 累计下载: %s' % ('{:,}'.format(f['dl']) if f['dl'] else '（未记录）'),
        '- 评分: %s（%s 条评分）' % (f['rating'] or '—',
                                   '{:,}'.format(f['ratings']) if f['ratings'] else '—'),
        '- 投放广告数: %s' % (f['ads'] or 0),
        '- 上架天数: %s' % (f['age_days'] or '—'),
        '- 屏数: %s' % (f['screen_count'] or len(screens)),
        '- 主付费墙所在屏: %s' % (f['main_paywall'] if f['main_paywall'] else '（未检出）'),
        '- 付费墙屏序号: %s' % (', '.join(str(x) for x in pw) if pw else '（未检出）'),
        '- 退出挽留屏序号: %s' % (', '.join(str(x) for x in ex) if ex else '（未检出）'),
        '- 定价: %s' % (f['pricing'] or '（未记录）'),
        '- 标记: %s' % (', '.join(flags) if flags else '（无）'),
        '',
        '## 付费墙反感度',
        '',
    ]
    if f['backlash_pct'] is not None:
        # reviews_total 是「采到的评论样本数」，reviews_neg 才是差评数。
        # 早期这里把 reviews_total 写成「差评总数」，与下面的 neg/pay 对不上
        # （实测 ladderstrength：total=500 / neg=20 / pay=7，写成「差评总数 500」是错的）。
        # 换成自采后 reviews_total 的口径也变了（原站抽样数 → RSS 最近 500 条），
        # 所以这里必须把样本范围说清楚，否则读的人会当成全量负面率。
        L += ['- `backlash_pct`: **%s%%**（1–2★ 差评中抱怨付费墙 / 强制试用 / '
              '意外扣费的比例）' % f['backlash_pct'],
              '- 差评 %s 条，其中付费相关 %s 条（样本：最近 %s 条评论，'
              'iTunes RSS 上限 500 条，非全量）'
              % (f['reviews_neg'] or 0, f['reviews_pay_neg'] or 0,
                 f['reviews_total'] or 0)]
        if f['backlash_quote']:
            L += ['- 代表性 1★ 原话：', '', '  > %s' % f['backlash_quote'].strip()]
    else:
        L += ['（库里没有这一款的差评结构统计）']
    L += ['', '## 逐屏事实表', '',
          '| 屏 | 阶段 | 标题 | 逐字 UI 文案 | 按钮 | 截图 |',
          '|---|---|---|---|---|---|']
    for s in screens:
        texts = _j(s['texts'], [])
        btns = _j(s['buttons'], [])
        title = (s['title'] or '').replace('|', '\\|')
        txt = ' / '.join(str(x).replace('\n', ' ').replace('|', '\\|') for x in texts[:8])
        btn = ' / '.join(str(x).replace('\n', ' ').replace('|', '\\|') for x in btns[:5])
        L.append('| %s | %s | %s | %s | %s | %s |' % (
            s['idx'], s['stage'] or '', title, txt, btn,
            # 截图 URL 由 mirror_assets.py --rewrite 统一换成本站域名；
            # 没镜像到的行保持原站链接（原站可达，比本站 404 好）
            s['url'] or ''))
    if not screens:
        L.append('| — | （库里没有这一款的逐屏数据） | | | | |')
    L += ['']
    return '\n'.join(L)


# ------------------------------------------------------------------ aso 拆解页
# aso.md 让 agent「读 3 个高收入参考的拆解」，并从 `Slide 1-3 URLs` 表头里取
# 第 1–3 屏图片。之前判定「库里没有正文源」是错的：aso_apps 1000 行带
# title/sub/one/plays/tone + raw.shots（1290×2796 全分辨率 Apple 直链），
# 足够拼出一份不含任何编造的拆解页 —— 只是没有「逐屏文案」，那就只写有的。
def aso_report(r):
    raw = _j(r['raw'], {}) or {}
    shots = raw.get('shots') or _j(r['thumbs'], [])
    plays = _j(r['plays'], [])
    vid = raw.get('vid')

    def money(v):
        return '$%s' % '{:,}'.format(int(v)) if v else '（未记录）'

    # 自采行（downloads_basis='self_collected'）的 rev/dl 一律 0 —— Apple 不公开
    # 这两个数。写「（未记录）」还可能被读成「这 App 没量」，所以把原因写出来。
    self_collected = raw.get('downloads_basis') == 'self_collected'
    rev_note = '（Apple 不公开收入，本库不自采估算值）' if self_collected else '（未记录）'
    dl_note = '（Apple 不公开下载量，本库不自采估算值）' if self_collected else '（未记录）'
    sub_note = '（未采集：iTunes API 无 subtitle 字段）' if self_collected else '（无）'

    L = ['# %s — 商店页拆解' % (r['title'] or r['id']), '']
    L += [
        '- App ID: `%s`' % r['id'],
        '- 开发者: %s' % (r['dev'] or '（未记录）'),
        '- 品类: %s' % (r['cat'] or ''),
        '- 副标题: %s' % (r['sub'] or sub_note),
        '- 标题 / 副标题字符数: %s / %s（Apple 上限各 30）' % (r['tl'], r['sl']),
        '- 预估月收入: %s' % (money(r['rev']) if r['rev'] else rev_note),
        '- 预估累计下载: %s' % ('{:,}'.format(int(r['dl'])) if r['dl'] else dl_note),
        '- 评分: %s（%s 条）' % (r['rat'] if r['rat'] is not None else '—',
                             '{:,}'.format(int(r['ratn'])) if r['ratn'] else '—'),
        '- 上架天数: %s' % (r['age'] or '—'),
        '- 截图数: %s' % (r['scnt'] or len(shots)),
        '- 预览视频: %s' % ('有' if vid else '（未采集）' if self_collected else '无'),
        '- 视觉调性: %s' % (r['tone'] or '（未标注）'),
        '- 命中的截图范式: %s' % (', '.join('`%s`' % p for p in plays) if plays else '（未标注）'),
        '',
    ]
    # 自采独有的公开元数据 —— 这些原站没有，但对做 ASO 很有用
    if raw.get('bundle_id') or raw.get('price') is not None or raw.get('languages'):
        L += ['## 商店元数据', '']
        for key, label in (('bundle_id', 'Bundle ID'), ('version', '当前版本'),
                           ('formatted_price', '价格'),
                           ('content_rating', '年龄分级'),
                           ('minimum_os_version', '最低系统'),
                           ('languages', '支持语言数'),
                           ('release_date', '首次上架'),
                           ('current_version_release_date', '当前版本发布'),
                           ('store_url', '商店链接')):
            v = raw.get(key)
            if v in (None, '', 0):
                continue
            L.append('- %s: %s' % (label, v))
        sz = raw.get('file_size_bytes')
        if sz:
            L.append('- 安装包: %.1f MB' % (sz / 1048576.0))
        L += ['']
    if r['one']:
        L += ['## 一句话洞察', '', r['one'].strip(), '']
    elif self_collected:
        L += ['## 一句话洞察', '', '（未评测：本库的 tone / one / flow / plays 需人工拆解，'
              '自采数据不含这部分）', '']

    # aso.md 明确要「Slide 1-3 URLs」表头 —— 表头必须逐字一致，agent 按它 grep
    L += ['## Slide 1-3 URLs', '',
          '| Slide | URL |', '|---|---|']
    for i, u in enumerate(shots[:3], 1):
        L.append('| %d | %s |' % (i, u))
    if not shots:
        L.append('| — | （库里没有这一款的截图 URL） |')
    L += ['']

    if len(shots) > 3:
        L += ['## 全部截图', '', '| # | URL |', '|---|---|']
        for i, u in enumerate(shots, 1):
            L.append('| %d | %s |' % (i, u))
        L += ['']

    L += ['## 说明', '',
          '- 本页由 `aso_apps` 表的实测字段拼成，不含任何编造内容。',
          '- 库里有逐屏文案拆解的是 `aso/patterns/<slug>.md`（22 条截图范式），'
          '本页只有元数据 + 截图直链。',
          '- 截图是 Apple 官方 CDN 直链（`is*.mzstatic.com`），可直接下载。',
          '']
    return '\n'.join(L)


# ------------------------------------------------------------------ main
def write(rel, content):
    p = os.path.join(DIST, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        f.write(content)
    return len(content.encode('utf-8'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='只统计，不写文件')
    args = ap.parse_args()

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    total = 0
    n_files = 0
    # 记录本次应产出的文件，用来事后清掉孤儿页 —— 数据换源后旧 id 的详情页
    # 会留在 dist 里变成死链（实测 aso/reports 换自采后堆到 1929 个，929 个是孤儿）。
    expected = set()

    def emit(rel, text):
        nonlocal total, n_files
        if text is None:
            return
        n_files += 1
        expected.add(rel)
        if not args.check:
            total += write(rel, text)

    # styles：body 就是完整的 DESIGN.md（含 frontmatter），原样落盘
    for r in cur.execute('SELECT slug, body FROM styles WHERE body IS NOT NULL AND body<>""'):
        emit('styles/cards/%s.md' % r['slug'], r['body'])

    # ads：打法卡 + 逐帧拆解
    for r in cur.execute('SELECT slug, body FROM ad_plays WHERE body IS NOT NULL AND body<>""'):
        emit('ads/plays/%s.md' % r['slug'], r['body'])
    for r in cur.execute('SELECT id, report FROM ads WHERE report IS NOT NULL AND report<>""'):
        emit('ads/reports/%s.md' % r['id'], r['report'])

    # aso：22 条范式有正文；逐款拆解页从 aso_apps 的实测字段拼（见 aso_report）
    # 范式正文里的 Teardown 深链按 aso_apps 的实际 id 过滤（见 fix_pattern_links）
    live_ids = {str(r[0]) for r in cur.execute('SELECT id FROM aso_apps')}
    n_dead = 0
    for r in cur.execute(
            'SELECT slug, body FROM aso_patterns '
            'WHERE body IS NOT NULL AND body<>""').fetchall():
        body, dead = fix_pattern_links(r['body'], live_ids)
        n_dead += dead
        emit('aso/patterns/%s.md' % r['slug'], body)
    if n_dead:
        print('范式页 Teardown 死链已改写：%d 条' % n_dead)

    n_aso = 0
    for r in cur.execute('SELECT * FROM aso_apps').fetchall():
        emit('aso/reports/%s.md' % r['id'], aso_report(r))
        n_aso += 1

    # brands
    for r in cur.execute('SELECT slug, body FROM brands WHERE body IS NOT NULL AND body<>""'):
        emit('brands/md/%s.md' % r['slug'], r['body'])

    # flows：从 flows + flow_screens 合成事实表。
    # 必须先把 slug 全取出来再循环 —— flow_card() 内部还要用同一个 cursor 查
    # flow_screens，嵌套 execute 会把外层的迭代游标重置，166 款只会跑出 1 款。
    n_flow = 0
    for (slug,) in cur.execute('SELECT slug FROM flows ORDER BY slug').fetchall():
        card = flow_card(cur, slug)
        if card:
            emit('flows/cards/%s.md' % slug, card)
            n_flow += 1

    con.close()

    # --- 清孤儿页 -------------------------------------------------------
    # 数据换源后旧 id 的详情页会留在 dist 里变成死链（实测 aso/reports 换自采后
    # 堆到 1929 个，其中 929 个是原站 id 的孤儿）。只在本次 emit 过的目录里扫，
    # 且只删 .md —— 这 7 个目录只有本脚本写（fetch_libs 抓的是 data/，build_pick
    # 只读不写），不会误删别人的产物。
    n_orphan = 0
    for d in PAGE_DIRS:
        p = os.path.join(DIST, *d.split('/'))
        if not os.path.isdir(p):
            continue
        for fn in os.listdir(p):
            rel = '%s/%s' % (d, fn)
            if fn.endswith('.md') and rel not in expected:
                n_orphan += 1
                if not args.check:
                    os.remove(os.path.join(p, fn))
    if n_orphan:
        print('孤儿详情页：%d 个%s'
              % (n_orphan, '（--check，未删）' if args.check else '（已删）'))

    print('逐条详情页：%d 个文件，%s'
          % (n_files, '（--check，未写盘）' if args.check else '%.1f KB' % (total / 1024)))
    print('  styles/cards/     %d' % len(os.listdir(os.path.join(DIST, 'styles', 'cards')))
          if os.path.isdir(os.path.join(DIST, 'styles', 'cards')) else '  styles/cards/     0')
    for d in ('ads/plays', 'ads/reports', 'aso/patterns', 'aso/reports',
              'brands/md', 'flows/cards'):
        p = os.path.join(DIST, *d.split('/'))
        print('  %-18s %d' % (d + '/', len(os.listdir(p)) if os.path.isdir(p) else 0))
    return 0


if __name__ == '__main__':
    sys.exit(main())
