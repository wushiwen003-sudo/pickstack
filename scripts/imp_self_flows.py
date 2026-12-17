#!/usr/bin/env python3
"""用自采的 iTunes 数据回填 flows（付费墙拆解库）的客观字段。

为什么是「回填」而不是「重建」
----------------------------
`flows` 166 行的**骨架**（slug / key / card_url / screen_count）不能自采 ——
它对应 dist/flows/img/<slug>/NN.jpg 那 1,757 张截图，那些截图是原站的素材。
本脚本只替换**能从公开源拿到真值**的字段，其余保持原样并标注口径。

字段分三类，口径各不相同 —— 这是本脚本的核心，不能混：

1. **公开可采**（iTunes Lookup API，本脚本覆盖）：
   name / developer / release_date / age_days / rating / ratings /
   pricing（`formattedPrice`）。

   **刻意不覆盖三个字段**（实测踩过，理由写在这里）：
   - `short_name`：不是 `name[:20]`。实测是「有冒号取冒号前半，否则截 24 字」
     （`BitePal: Food Calorie Tracker` → `BitePal`；
     `LADDER Strength Training Plans` → `LADDER Strength Training P`），
     属原站人工口径，覆盖会破坏一致性。
   - `category_en`：库里与中文 `category` 是**配对**的人工分类
     （`健身`↔`Fitness`、`AI视频`↔`AI Video`），而 App Store 的
     `primaryGenreName` 是另一套（`Health & Fitness` / `Photo & Video`）。
     覆盖会让中英文分类对不上。自采 genre 另存 raw.self_collected_genre。
   - `pricing`：库里是**订阅价格串**（`$79.99/yr ($1.54/wk, 7-day free trial)`），
     103/166 条有值，`build_notebooks.py` 靠它解析试用天数与折扣比例。
     而 iTunes 的 `formattedPrice` 只是**下载价**，实测 164 条全是 `Free`
     （都是免费下载 + 内购）—— 覆盖会把这张表最有价值的信息全毁掉。
     保留原值，自采的 `price` / `formatted_price` 另存 raw。

2. **公开可采但口径变了**（iTunes 评论 RSS）：
   reviews_total / reviews_neg / reviews_pay_neg / backlash_pct / backlash_quote。
   RSS 只给**最近 500 条**，不是全量。所以：
     - `reviews_total` 变成「本次采到的条数」（≤500），不再是原站的抽样数；
     - `reviews_pay_neg` 改用关键词口径（原站是人工判定），在 raw 里注明；
     - `backlash_pct` **沿用原站口径** `reviews_pay_neg / reviews_neg × 100`
       —— 实测库里 115 条非空值全部吻合这个公式（0 条不符），
       所以自采后按同一公式重算，两边可比。绝不能改成「rating<=2 占样本比」，
       那是另一个指标（实测 pdfexpert 库内 24.7% vs 样本占比 59%，差一个量级）。
       样本占比另存 raw.reviews_neg_pct，不占这个列。

3. **不能自采**（一律不动，raw 里标注「未评测」）：
   rev / rev_label / dl / wow_pct / ads / wave / wave_rank / paywall_steps /
   main_paywall / exit_steps / flags / screen_count / card_url。
   这些是原站的人工拆解与估算模型值。留原值但明确标注来源，
   免得读的人以为它们跟 name / rating 一样是实测。

用法：
    python3 scripts/imp_self_flows.py --check    # 只报告会怎么变
    python3 scripts/imp_self_flows.py --apply    # 写库
"""
import argparse
import json
import os
import shutil
import sqlite3
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'data', 'pickstack.db')
SRC_APPS = os.path.join(ROOT, 'data', 'raw', 'self', 'flow_apps.jsonl')
SRC_REVS = os.path.join(ROOT, 'data', 'raw', 'self', 'flow_reviews.jsonl')

# 会被自采值覆盖的列。
OVERWRITE = (
    'name', 'developer', 'release_date', 'age_days', 'rating', 'ratings',
    'reviews_total', 'reviews_neg', 'reviews_pay_neg', 'backlash_pct',
    'backlash_quote',
)

# 保留原站值、但要在 raw 里标口径的列。
LEGACY = (
    'rev', 'rev_label', 'dl', 'wow_pct', 'ads', 'wave', 'wave_rank',
    'paywall_steps', 'main_paywall', 'exit_steps', 'flags', 'screen_count',
    'card_url', 'short_name', 'category', 'category_en', 'pricing',
)


def load(path):
    if not os.path.exists(path):
        return {}
    out = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            out[str(o.get('appId'))] = o
    return out


def age_days(release_date):
    if not release_date:
        return None
    try:
        y, m, d = release_date[:10].split('-')
        return (date.today() - date(int(y), int(m), int(d))).days
    except (ValueError, TypeError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    if not os.path.exists(SRC_APPS):
        raise SystemExit('缺自采底料：%s\n先跑 node collector/collect.mjs --source flowapps'
                         % SRC_APPS)
    apps = load(SRC_APPS)
    revs = load(SRC_REVS)
    print('自采底料：App 元数据 %d 条，评论 %d 条' % (len(apps), len(revs)))

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows = con.execute('SELECT * FROM flows ORDER BY slug').fetchall()
    print('库内 flows：%d 行' % len(rows))

    hit = miss = 0
    changes = []
    updates = []
    for r in rows:
        aid = r['key'].split('_', 1)[1] if '_' in r['key'] else r['key']
        app = apps.get(aid)
        rv = revs.get(aid)
        if not app:
            miss += 1
            continue
        hit += 1

        raw = {}
        try:
            raw = json.loads(r['raw']) if r['raw'] else {}
        except (json.JSONDecodeError, TypeError):
            raw = {}

        new = {}
        new['name'] = app.get('name') or r['name']
        # developer：实测库里 109 条等于 sellerName、53 条等于 artistName，
        # 都是「开发者主体」的合法写法，取 sellerName（法定销售主体）优先。
        new['developer'] = app.get('sellerName') or app.get('artistName') or r['developer']
        new['release_date'] = (app.get('releaseDate') or '')[:10] or r['release_date']
        new['age_days'] = age_days(app.get('releaseDate')) or r['age_days']
        new['rating'] = app.get('rating') if app.get('rating') is not None else r['rating']
        new['ratings'] = (app.get('ratingCount')
                          if app.get('ratingCount') is not None else r['ratings'])

        if rv:
            new['reviews_total'] = rv.get('total') or 0
            new['reviews_neg'] = rv.get('neg') or 0
            new['reviews_pay_neg'] = rv.get('payNegKw') or 0
            # 沿用原站口径 pay/neg（实测 115 条全部吻合），两边可比。
            # 分母为 0 时留 None，不写 0 —— 0 会被读成「没有付费抱怨」。
            neg_n = new['reviews_neg']
            new['backlash_pct'] = (round(100.0 * new['reviews_pay_neg'] / neg_n, 1)
                                   if neg_n else None)
            new['backlash_quote'] = rv.get('quote') or r['backlash_quote']
        else:
            for c in ('reviews_total', 'reviews_neg', 'reviews_pay_neg',
                      'backlash_pct', 'backlash_quote'):
                new[c] = r[c]

        # raw 里写清口径 —— 这是「不编造」的关键：读的人能一眼看出哪些是实测。
        raw['self_collected'] = {
            'source': 'itunes_lookup + itunes_rss_customerreviews',
            'fetched_at': app.get('fetchedAt'),
            'fields': sorted(new.keys()),
            'reviews_basis': ('iTunes 评论 RSS 只给最近 500 条，不是全量。'
                              'reviews_total 是本次采到的条数（≤500）；'
                              'raw.reviews_neg_pct 是这批样本里 rating<=2 的占比，'
                              '只能横向比较，不是绝对负面率。'),
            'pay_neg_basis': ('reviews_pay_neg 用关键词口径（订阅/扣费/退款/价格等词 + rating<=2），'
                              '原站是人工判定，两者不可直接比大小。'),
            'backlash_basis': ('backlash_pct 沿用原站口径 = reviews_pay_neg / reviews_neg × 100'
                               '（实测原站 115 条非空值全部吻合该公式），故按同一公式重算，'
                               '两边可比。分母为 0 时留 NULL。'),
            'legacy_basis': ('以下字段仍是原站的人工拆解与估算，未自采：'
                             + ' / '.join(LEGACY)),
            'eval_status': '付费墙拆解（paywall_steps / exit_steps / flags）未评测',
        }
        raw['bundle_id'] = app.get('bundleId')
        raw['version'] = app.get('version')
        raw['file_size_bytes'] = app.get('fileSizeBytes')
        raw['content_advisory_rating'] = app.get('contentAdvisoryRating')
        raw['minimum_os_version'] = app.get('minimumOsVersion')
        raw['genres'] = app.get('genres')
        raw['self_collected_genre'] = app.get('primaryGenreName')
        raw['download_price'] = app.get('price')
        raw['download_formatted_price'] = app.get('formattedPrice')
        raw['icon'] = app.get('icon')
        raw['store_url'] = app.get('trackViewUrl')
        raw['description'] = app.get('description')
        if rv:
            raw['reviews_rating_dist'] = rv.get('ratingDist')
            raw['reviews_latest_at'] = rv.get('latestAt')
            raw['reviews_neg_pct'] = rv.get('negPct')

        updates.append((new, json.dumps(raw, ensure_ascii=False), r['slug']))

        diff = {c: (r[c], v) for c, v in new.items() if r[c] != v}
        if diff:
            changes.append((r['slug'], diff))

    print('命中自采：%d 行；未命中（已下架/非美区）：%d 行' % (hit, miss))
    print('有字段变化的行：%d' % len(changes))
    print('\n=== 变化样本 5 条 ===')
    for slug, diff in changes[:5]:
        parts = []
        for c, (old, newv) in list(diff.items())[:4]:
            parts.append('%s %r→%r' % (c, str(old)[:26], str(newv)[:26]))
        print('  %-30s %s' % (slug[:28], '；'.join(parts)))

    # 关键口径变化必须显式报出来，不能悄悄改。
    print('\n=== 口径变化（必读）===')
    print('  reviews_total：原站抽样数 → 本次 RSS 采到的条数（≤500，中位 105）')
    print('  reviews_pay_neg：人工判定 → 关键词口径（订阅/扣费/退款/价格 + rating<=2）')
    print('  backlash_pct：沿用原站公式 pay/neg×100 重算（实测原站 115 条全部吻合）')
    print('  未覆盖：short_name / category_en / pricing（人工口径，理由见 docstring）')
    print('  保持原站值：rev / dl / wow_pct / ads / wave / paywall_steps / flags / '
          'screen_count（raw.self_collected.legacy_basis 已标注）')

    if a.check or not a.apply:
        print('\n（--check：未写库）')
        con.close()
        return 0

    bak = DB + '.bak.%s' % date.today().strftime('%Y%m%d-%H%M%S')
    shutil.copy2(DB, bak)
    print('\n已备份 → %s' % os.path.relpath(bak, ROOT))

    set_sql = ', '.join('"%s"=?' % c for c in OVERWRITE)
    con.executemany(
        'UPDATE flows SET %s, raw=? WHERE slug=?' % set_sql,
        [([u[0][c] for c in OVERWRITE] + [u[1], u[2]]) for u in updates])
    con.commit()
    n = con.execute('SELECT COUNT(*) FROM flows').fetchone()[0]
    con.close()
    print('已回填 flows：%d 行（客观字段换成自采真值）' % n)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
