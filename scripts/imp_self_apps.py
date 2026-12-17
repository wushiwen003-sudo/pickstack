#!/usr/bin/env python3
"""把 collector 自采的 App 元数据归并进 apps 主表（补全 + 换源）。

为什么需要：`imp_self.py` 只把自采数据建成独立表（appstore_apps / play_apps），
自采的 581 + 250 条与 apps 主表只有 56 条重叠 —— 采完了但没进主表，等于白采。
本脚本负责两件事：
  1. 补全：对已在主表的 App，用自采的真实评分数 / 评分数 / 版本 / 截图覆盖原站估算值
  2. 新增：把自采独有的 App 插进主表（525 + 241 条）

**收入字段（rev / rev_lo / rev_hi / downloads_month）不填。**
这是刻意的：自采只能拿到平台公开的评分、评论数、榜单名次、商店页，
Apple 和 Google 都不公开下载量与收入。原站那两个字段是估算模型值
（`downloads_basis='model'`）。把估算值抄进自采行会制造「看起来是实测」的假数据，
所以自采行一律 `rev=0`、`downloads_basis='self_collected'`，工具层按 basis 区分。

榜单名次是唯一能自采的收入代理：`us_grossing_overall` 从
`appstore_charts` 的 `top_grossing` 名次回填（真实名次，不是估算）。

新增行的品类映射：自采拿到的是英文原生品类（Productivity / Games …），
主表用的是 74 个中文品类。这里建一张显式映射表，落不到的中文品类的一律进
`未分类`，绝不用英文原值污染中文品类列。

用法：
  python3 scripts/imp_self_apps.py            # 写入
  python3 scripts/imp_self_apps.py --check    # 只报告将要发生的改动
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

# ------------------------------------------------------------------ 品类映射
# 自采的英文原生品类 → 主表的 74 个中文品类。左边是 Apple App Store 的
# category 名与 Google Play 的 category 名（两套不完全一样，分开写）。
IOS_CAT = {
    'Book': '网文阅读',
    'Books': '网文阅读',
    'Business': '商务办公',
    'Education': '学习辅导',
    'Entertainment': '影视流媒体',
    'Finance': '记账预算',
    'Food & Drink': '菜谱',
    'Games': '游戏辅助',
    'Graphics & Design': '设计海报',
    'Health & Fitness': '健身',
    'Lifestyle': '其它',
    'Medical': '医疗健康',
    'Music': '音乐播客',
    'Navigation': '地图导航',
    'News': '新闻',
    'Photo & Video': '相机拍照',
    'Productivity': '效率待办',
    'Shopping': '购物电商',
    'Social Networking': '社交通讯',
    'Sports': '体育赛事',
    'Travel': '旅行出行',
    'Utilities': '文件工具',
    'Weather': '天气',
}
PLAY_CAT = {
    'Art & Design': '设计海报',
    'Books & Reference': '网文阅读',
    'Business': '商务办公',
    'Communication': '社交通讯',
    'Dating': '约会交友',
    'Education': '学习辅导',
    'Entertainment': '影视流媒体',
    'Food & Drink': '菜谱',
    'Health & Fitness': '健身',
    'Lifestyle': '其它',
    'Music & Audio': '音乐播客',
    'News & Magazines': '新闻',
    'Parenting': '育儿母婴',
    'Photography': '相机拍照',
    'Productivity': '效率待办',
    'Shopping': '购物电商',
    'Social': '社交通讯',
    'Sports': '体育赛事',
    'Tools': '文件工具',
    'Video Players & Editors': '视频剪辑',
    'Weather': '天气',
}
UNMAPPED = '未分类'

# 主表列（顺序即 INSERT 的顺序）。自采行里没有的列一律给 None / 0。
COLS = ['key', 'store', 'app_id', 'name', 'developer', 'category', 'what', 'genre',
        'is_game', 'release_date', 'age_days', 'rating', 'ratings', 'ratings_new_30d',
        'downloads_basis', 'downloads_month', 'us_grossing_overall', 'us_grossing_cat',
        'best_grossing_cat', 'grossing_countries', 'rev', 'rev_lo', 'rev_hi',
        'growth_pct', 'on_grossing', 'price', 'url', 'has_iap', 'rev_is_floor',
        'icon', 'dev_apps', 'dev_rev', 'ads_checked', 'ads_active', 'ads_new_7d',
        'ads_longest_days', 'researched', 'grade', 'why', 'page', 'spark', 'extra']

SNAP = '2026-12-14'


def age_days(release_date):
    if not release_date:
        return None
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', str(release_date))
    if not m:
        return None
    import datetime
    try:
        d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return (datetime.date.fromisoformat(SNAP) - d).days
    except ValueError:
        return None


def first_sentence(desc, limit=60):
    """从商店描述里取第一句当 what（主表的 what 是一句中文/英文功能概述）。"""
    if not desc:
        return ''
    s = re.sub(r'\s+', ' ', str(desc)).strip()
    m = re.search(r'^(.{8,}?[.!?。！？])(\s|$)', s)
    out = (m.group(1) if m else s[:limit]).strip()
    return out[:limit]


def load_charts(cur):
    """app_id → top_grossing 最好名次（真实榜单位置，不是估算）。"""
    best = {}
    for app_id, rank in cur.execute(
            "SELECT app_id, MIN(rank) FROM appstore_charts "
            "WHERE chart='top_grossing' GROUP BY app_id"):
        best[str(app_id)] = rank
    return best


def build_ios(cur, charts):
    rows = {}
    for r in cur.execute('SELECT * FROM appstore_apps'):
        app_id = str(r['app_id'])
        cat = r['category'] or ''
        is_game = 1 if cat == 'Games' else 0
        g = r['genres']
        genre = ''
        if g:
            try:
                gl = json.loads(g)
                genre = gl[0] if gl else ''
            except (ValueError, TypeError):
                genre = str(g).strip('[]"')
        rows['ios_' + app_id] = {
            'key': 'ios_' + app_id, 'store': 'ios', 'app_id': app_id,
            'name': r['name'], 'developer': r['developer'],
            'category': IOS_CAT.get(cat, UNMAPPED),
            'what': first_sentence(r['description']),
            'genre': genre, 'is_game': is_game,
            'release_date': (r['release_date'] or '')[:10] or None,
            'age_days': age_days(r['release_date']),
            'rating': r['rating'], 'ratings': r['rating_count'],
            'ratings_new_30d': None,
            'downloads_basis': 'self_collected', 'downloads_month': 0,
            'us_grossing_overall': charts.get(app_id),
            'us_grossing_cat': None, 'best_grossing_cat': None,
            'grossing_countries': None,
            'rev': 0, 'rev_lo': 0, 'rev_hi': 0, 'growth_pct': None,
            'on_grossing': 1 if app_id in charts else 0,
            'price': r['price'], 'url': r['store_url'],
            'has_iap': None, 'rev_is_floor': 0, 'icon': r['icon'],
            'dev_apps': None, 'dev_rev': None, 'ads_checked': 0,
            'ads_active': None, 'ads_new_7d': None, 'ads_longest_days': None,
            'researched': 0, 'grade': None, 'why': None, 'page': None,
            'spark': None,
            'extra': json.dumps({
                'self': True, 'source': 'itunes_search_api',
                'fetched_at': r['fetched_at'], 'version': r['version'],
                'bundle_id': r['bundle_id'], 'seller': r['seller_name'],
                'screenshots': json.loads(r['screenshots'] or '[]'),
                'content_rating': r['content_rating'],
                'size_bytes': r['file_size_bytes'],
                'languages': json.loads(r['languages'] or '[]'),
            }, ensure_ascii=False),
        }
    return rows


def build_play(cur):
    rows = {}
    for r in cur.execute('SELECT * FROM play_apps'):
        app_id = str(r['app_id'])
        cat = r['category'] or ''
        cnt = r['rating_count_text'] or ''
        n = re.sub(r'[^\d]', '', cnt)
        rows['play_' + app_id] = {
            'key': 'play_' + app_id, 'store': 'play', 'app_id': app_id,
            'name': r['name'], 'developer': r['developer'],
            'category': PLAY_CAT.get(cat, UNMAPPED),
            'what': first_sentence(r['description_full'] or r['description']),
            'genre': r['category_slug'] or '', 'is_game': 0,
            'release_date': None, 'age_days': None,
            'rating': r['rating'], 'ratings': int(n) if n else None,
            'ratings_new_30d': None,
            'downloads_basis': 'self_collected', 'downloads_month': 0,
            'us_grossing_overall': None, 'us_grossing_cat': None,
            'best_grossing_cat': None, 'grossing_countries': None,
            'rev': 0, 'rev_lo': 0, 'rev_hi': 0, 'growth_pct': None,
            'on_grossing': 0, 'price': None, 'url': r['store_url'],
            'has_iap': None, 'rev_is_floor': 0, 'icon': r['icon'],
            'dev_apps': None, 'dev_rev': None, 'ads_checked': 0,
            'ads_active': None, 'ads_new_7d': None, 'ads_longest_days': None,
            'researched': 0, 'grade': None, 'why': None, 'page': None,
            'spark': None,
            'extra': json.dumps({
                'self': True, 'source': 'play_store_headless',
                'fetched_at': r['fetched_at'],
                'installs_text': r['installs_text'],
                'rating_count_text': r['rating_count_text'],
                'updated_on': r['updated_on'],
                'screenshots': json.loads(r['screenshots'] or '[]'),
                'content_rating': r['content_rating'],
            }, ensure_ascii=False),
        }
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='只报告，不写入')
    args = ap.parse_args()

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    charts = load_charts(cur)
    self_rows = {}
    self_rows.update(build_ios(cur, charts))
    self_rows.update(build_play(cur))

    # 主表 2,599 条的 app_id 列是 NULL —— 真实 id 只在 key 里（`ios_<id>` / `play_<包名>`）。
    # 所以匹配一律走 key，不能用 app_id 列比。
    have = {r[0]: r for r in cur.execute('SELECT key, rating, ratings, icon, url FROM apps')}

    # ---- 补全：已在主表的，用自采的真实值覆盖
    upd_rating = upd_ratings = upd_icon = 0
    for key, row in self_rows.items():
        old = have.get(key)
        if not old:
            continue
        if row['rating'] is not None and old['rating'] != row['rating']:
            upd_rating += 1
        if row['ratings'] is not None and old['ratings'] != row['ratings']:
            upd_ratings += 1
        if row['icon'] and not old['icon']:
            upd_icon += 1

    new_keys = [k for k in self_rows if k not in have]

    print('自采 App %d 条（iOS %d + Play %d）'
          % (len(self_rows), sum(1 for v in self_rows.values() if v['store'] == 'ios'),
             sum(1 for v in self_rows.values() if v['store'] == 'play')))
    print('主表已有 %d 条' % len(have))
    print('  可补全 rating  %d 条' % upd_rating)
    print('  可补全 ratings %d 条（评分数，自采是美区当前值，主表是估算）' % upd_ratings)
    print('  可补 icon      %d 条' % upd_icon)
    print('  新增           %d 条' % len(new_keys))
    unmapped = {}
    for k in new_keys:
        c = self_rows[k]['category']
        if c == UNMAPPED:
            unmapped[self_rows[k]['genre'] or '?'] = unmapped.get(self_rows[k]['genre'] or '?', 0) + 1
    if unmapped:
        print('  新增里落到「%s」的：%s' % (UNMAPPED, json.dumps(unmapped, ensure_ascii=False)))
    gross = sum(1 for k in new_keys if self_rows[k]['us_grossing_overall'])
    print('  新增里带 top_grossing 真实名次：%d 条' % gross)

    if args.check:
        con.close()
        return 0

    # ---- 补全
    n = 0
    for key, row in self_rows.items():
        if key not in have:
            continue
        sets, vals = [], []
        for col in ('rating', 'ratings', 'icon', 'url'):
            v = row[col]
            if v in (None, ''):
                continue
            sets.append('%s=?' % col)
            vals.append(v)
        # us_grossing_overall 只在自采拿到真实榜单位次时才覆盖
        if row['us_grossing_overall']:
            sets.append('us_grossing_overall=?')
            vals.append(row['us_grossing_overall'])
            sets.append('on_grossing=1')
        if not sets:
            continue
        vals.append(key)
        cur.execute('UPDATE apps SET %s WHERE key=?' % ','.join(sets), vals)
        n += 1
    print('补全 %d 条' % n)

    # ---- 新增
    ins = 0
    for key in new_keys:
        row = self_rows[key]
        cur.execute('INSERT OR REPLACE INTO apps (%s) VALUES (%s)'
                    % (','.join(COLS), ','.join('?' * len(COLS))),
                    [row[c] for c in COLS])
        ins += 1
    print('新增 %d 条' % ins)

    con.commit()
    total = cur.execute('SELECT COUNT(*) FROM apps').fetchone()[0]
    by_basis = dict(cur.execute(
        'SELECT downloads_basis, COUNT(*) FROM apps GROUP BY downloads_basis'))
    print('apps 表现有 %d 条，downloads_basis 分布：%s'
          % (total, json.dumps(by_basis, ensure_ascii=False)))
    con.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
