#!/usr/bin/env python3
"""把 config/brand.json 的 stats / data_scale 从「宣称值」改成数据库实际口径。

背景：审计发现 config 里是原站全量口径（apps 551,277 / reviews 1,241 万 / waves 449 …），
而库内实际只有 2,923 个 App。站点已通过 truthify() 显示真实数字，但 config 作为
real_stats.json 缺失时的兜底值，本身是假的 —— 巡检对比它会一直判 LIE。

真实值来源：data/health/real_stats.json（由 scripts/build_stats.py 从库内聚合）。
历史宣称值写进 _audit 注释，不丢信息。
"""
import collections
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.path.join(ROOT, 'config', 'brand.json')
REAL = os.path.join(ROOT, 'data', 'health', 'real_stats.json')


def main():
    with open(CFG, encoding='utf-8') as f:
        d = json.load(f, object_pairs_hook=collections.OrderedDict)
    with open(REAL, encoding='utf-8') as f:
        real = json.load(f)

    disp = real['display']
    der = real['derived']
    tbl = real['tables']

    st = d['stats']
    sc = d['data_scale']
    old_st = dict(st)
    old_sc = dict(sc)

    # ---- stats：展示文案改成真实值
    st['apps'] = disp['apps']
    st['apps_num'] = tbl['apps']['rows']
    st['reviews'] = disp['reviews']
    st['reports'] = disp['reports']
    st['ad_libs'] = disp['ad_libs']
    st['_audit'] = (
        '本节已改为数据库实际口径（2026-12-14，来源 data/health/real_stats.json）。'
        '历史宣称值：apps 52.5 万 / 551277、reviews 1,241 万、reports 5,200+、ad_libs 4 个。'
        '改品牌或补数据后跑：python3 scripts/build_stats.py && build_site.py && build_skill.py。')

    # ---- data_scale：只改失真项，与实际一致的不动
    fix = {
        'apps': tbl['apps']['rows'],
        'reviews': 0,
        'waves': tbl['waves']['rows'],
        'reports': len(der.get('reports_external_links') or []),
        'notebooks': der.get('notebooks', 0),
        'notes': 0,
        'brands': tbl['brands']['rows'],
    }
    for k, v in fix.items():
        if k in sc:
            sc[k] = v
    sc['_audit'] = (
        '本节已改为数据库实际行数（2026-12-14，来源 data/health/real_stats.json）。'
        '历史宣称值：apps 551277、reviews 12410000、waves 449、reports 5200、'
        'notebooks 35、notes 145、brands 280。')

    with open(CFG, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)

    print('=== stats 改动 ===')
    for k in ('apps', 'apps_num', 'reviews', 'reports', 'ad_libs'):
        print('  %-10s %-14s -> %s' % (k, old_st.get(k), st.get(k)))
    print('=== data_scale 改动 ===')
    for k in fix:
        print('  %-10s %-14s -> %s' % (k, old_sc.get(k), sc.get(k)))


if __name__ == '__main__':
    main()
