#!/usr/bin/env python3
"""用自采的 App Store 数据重建 aso_apps（商店页与 ASO 库）。

为什么需要
----------
aso_apps 原本 1000 行全部抓自原站。用户要求「全部换自采」。

字段分三类，口径各不相同 —— 这是本脚本的核心，不能混：

1. **公开可采**（iTunes Lookup API 直接给）：id / title / cat / dev / rat / ratn /
   ico / thumbs / scnt / age / tl。这些填自采值。

2. **公开但本环境采不到**：`sub`（副标题）与 `sl`（副标题长度）。
   实测 iTunes Lookup 与 Search API 的 44 个字段里**没有 subtitle**；
   `apps.apple.com` 的应用页在本机出口 IP 下会 302 到中国区首页
   （`/cn/iphone/today`），拿不到美区页面；`amp-api.apps.apple.com` 要 Bearer
   token（401）。所以这两个字段留 NULL，**绝不拿 title 或 description 冒充**。

3. **不能自采**：
   - `rev`（月收入）/ `dl`（下载量）—— Apple 不公开。沿用 imp_self_apps.py
     已确立的约定：一律 0，且 `raw.downloads_basis='self_collected'`，
     工具层按 basis 区分。把第三方估算抄进自采行会制造「看起来是实测」的假数据。
   - `tone` / `one` / `flow` / `plays` / `vid` —— 原站的人工拆解与洞察。
     留空，并在 `raw.eval_status` 里写明「未评测」，不编造。

`raw` 里额外带上自采独有的富字段（description / release_notes / bundle_id /
price / languages / ipad_screenshots 等），详情页与工具层可以按需取用。

用法：
    python3 scripts/imp_self_aso.py --check    # 只报告会怎么变
    python3 scripts/imp_self_aso.py --apply    # 重建表
"""
import argparse
import json
import os
import sqlite3
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'data', 'pickstack.db')
SRC = os.path.join(ROOT, 'data', 'raw', 'self', 'appstore_apps.jsonl')

# 只收非游戏：业务侧要的是非游戏头部 App（原站 1000 款里 Games 为 0）。
GAME_CATS = {'Games'}

# 目标规模。
TARGET = 1000

# 选品区间（按 ratingCount，即评分数）。
#
# 直接取 ratn 最高的 1000 款会全是 YouTube / Spotify / Instagram 这类巨头 ——
# 实测头部 1000 的 p0 是 5033 万评分数，而原站 1000 款的区间是 375 万 → 516、
# 中位数 2.9 万。巨头靠品牌自然量，ASO 对它们没有参考价值；原站选的正是
# 「有量但需要靠 ASO 拿量」的那一段。
#
# 所以卡上界把巨头排除，卡下界保证「确实有量」。
RATN_MAX = 4_000_000
RATN_MIN = 500

DDL = """
CREATE TABLE aso_apps (
  id TEXT PRIMARY KEY, title TEXT, sub TEXT, tl INTEGER, sl INTEGER, cat TEXT,
  dev TEXT, rev INTEGER, dl INTEGER, age INTEGER, rat REAL, ratn INTEGER,
  vid INTEGER, scnt INTEGER, ico TEXT, thumbs TEXT, tone TEXT, one TEXT,
  flow TEXT, plays TEXT, raw TEXT
)
"""


def load():
    if not os.path.exists(SRC):
        raise SystemExit('缺自采底料：%s\n先跑 node collector/collect.mjs --source appstore' % SRC)
    rows = []
    with open(SRC, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def age_days(release_date):
    """上架天数。原站 age 是采集当天的值；这里按 release_date 现算。"""
    if not release_date:
        return None
    try:
        y, m, d = release_date[:10].split('-')
        return (date.today() - date(int(y), int(m), int(d))).days
    except (ValueError, TypeError):
        return None


def build(rows):
    """挑出 TARGET 款非游戏 App：卡评分数区间（排除巨头与无量长尾），按 ratn 降序。"""
    pool = []
    for r in rows:
        if r.get('category') in GAME_CATS or not r.get('screenshots'):
            continue
        n = r.get('ratingCount') or 0
        if not (RATN_MIN <= n <= RATN_MAX):
            continue
        pool.append(r)
    pool.sort(key=lambda r: (r.get('ratingCount') or 0), reverse=True)
    return pool[:TARGET], len(pool)


def to_row(r):
    shots = r.get('screenshots') or []
    title = r.get('name') or ''
    raw = {
        'id': r['appId'],
        'title': title,
        # 副标题采不到，明确留空而不是拿别的字段冒充
        'sub': None,
        'cat': r.get('category'),
        'dev': r.get('developer'),
        'ico': r.get('icon'),
        'shots': shots,
        # —— 自采独有的富字段 ——
        'bundle_id': r.get('bundleId'),
        'description': r.get('description'),
        'release_notes': r.get('releaseNotes'),
        'version': r.get('version'),
        'price': r.get('price'),
        'formatted_price': r.get('formattedPrice'),
        'languages': r.get('languages'),
        'content_rating': r.get('contentRating'),
        'minimum_os_version': r.get('minimumOsVersion'),
        'file_size_bytes': r.get('fileSizeBytes'),
        'genres': r.get('genres'),
        'ipad_screenshots': r.get('ipadScreenshots'),
        'release_date': r.get('releaseDate'),
        'current_version_release_date': r.get('currentVersionReleaseDate'),
        'store_url': r.get('storeUrl'),
        'seller_name': r.get('sellerName'),
        'developer_id': r.get('developerId'),
        'rating_current_version': r.get('ratingCurrentVersion'),
        'rating_count_current_version': r.get('ratingCountCurrentVersion'),
        # —— 口径标注：让下游一眼看出哪些字段不是实测 ——
        'downloads_basis': 'self_collected',
        'eval_status': '未评测（tone/one/flow/plays 需人工拆解，本库未做）',
        'sub_status': '未采集（iTunes API 无 subtitle 字段；App Store 网页在本机出口 IP 下 302 到中国区）',
        'fetched_at': r.get('fetchedAt'),
        'source': 'itunes_lookup',
    }
    return (
        str(r['appId']), title, None, len(title), None,
        r.get('category'), r.get('developer'),
        0,                      # rev：Apple 不公开，按约定填 0
        0,                      # dl：同上
        age_days(r.get('releaseDate')),
        r.get('rating'), r.get('ratingCount'),
        None,                   # vid：lookup 不返回预览视频
        len(shots),
        r.get('icon'),
        json.dumps(shots, ensure_ascii=False),
        None, None, None,       # tone / one / flow：人工拆解，未做
        json.dumps([], ensure_ascii=False),   # plays：未标注
        json.dumps(raw, ensure_ascii=False),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    rows = load()
    picked, pool_n = build(rows)
    print('自采底料：%d 款；非游戏且有截图：%d 款；按评分数取头部 %d 款'
          % (len(rows), pool_n, len(picked)))
    if not picked:
        raise SystemExit('没有可用数据')

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    old_n = con.execute('SELECT COUNT(*) FROM aso_apps').fetchone()[0]
    old_ids = {r[0] for r in con.execute('SELECT id FROM aso_apps')}
    new_ids = {str(r['appId']) for r in picked}
    print('现有 aso_apps：%d 行（全部来自原站）' % old_n)
    print('  会被替换掉：%d 行' % len(old_ids - new_ids))
    print('  全新：%d 行' % len(new_ids - old_ids))
    print('  与现有重叠：%d 行（会更新为自采值）' % len(old_ids & new_ids))

    # 抽样看关键字段
    print('\n=== 自采样本 3 条 ===')
    for r in picked[:3]:
        print('  %-12s %-34s %-22s ratn=%-9s shots=%d'
              % (r['appId'], (r.get('name') or '')[:32],
                 (r.get('category') or '')[:20], r.get('ratingCount'),
                 len(r.get('screenshots') or [])))

    if a.check or not a.apply:
        print('\n（--check：未写库）')
        con.close()
        return 0

    bak = DB + '.bak.%s' % date.today().strftime('%Y%m%d-%H%M%S')
    import shutil
    shutil.copy2(DB, bak)
    print('\n已备份 → %s' % os.path.relpath(bak, ROOT))

    con.execute('DROP TABLE aso_apps')
    con.execute(DDL)
    con.executemany(
        'INSERT INTO aso_apps VALUES (%s)' % ', '.join(['?'] * 21),
        [to_row(r) for r in picked])
    con.commit()
    n = con.execute('SELECT COUNT(*) FROM aso_apps').fetchone()[0]
    con.close()
    print('已重建 aso_apps：%d 行（全部自采）' % n)
    print('注意：rev / dl 一律 0（Apple 不公开）；sub / tone / one / flow / plays 为空（未采集 / 未评测）')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
