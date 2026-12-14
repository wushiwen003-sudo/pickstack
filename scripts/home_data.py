#!/usr/bin/env python3
"""首页数据区入口与工具清单：数字全部实时从数据库 / tools.py 取，不写死。

为什么不读 data/health/real_stats.json：那是 build_stats.py 生成的快照，
改库后不重跑就会过期（实测踩过：categories 快照停在 72、库实际 74）。
首页是给人看的入口，数字必须当场查库。
"""
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'data', 'pickstack.db')

# (slug, 入口文案, 计数 SQL, 页面是否存在)。只收有对应页面的库。
SECTIONS = [
    ('appdb', 'App 库', 'SELECT COUNT(*) FROM apps', True),
    ('styles', 'UI 风格', 'SELECT COUNT(*) FROM styles', True),
    ('motion', '动效', 'SELECT COUNT(*) FROM motions', True),
    ('flows', '引导与付费墙', 'SELECT COUNT(*) FROM flows', True),
    ('ads', '广告', 'SELECT COUNT(*) FROM ads', True),
    ('aso', '商店页 ASO', 'SELECT COUNT(*) FROM aso_apps', True),
    ('brands', '品牌', 'SELECT COUNT(*) FROM brands', True),
    ('skills', '设计 Skill', 'SELECT COUNT(*) FROM design_skills', True),
    ('plays', '打法', 'SELECT COUNT(*) FROM plays', True),
]


def counts():
    """返回 {slug: 行数}。库不可用时返回空 dict（调用方自己降级）。"""
    if not os.path.exists(DB):
        return {}
    try:
        con = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)
        try:
            out = {}
            for slug, _, sql, _ in SECTIONS:
                try:
                    out[slug] = con.execute(sql).fetchone()[0]
                except sqlite3.Error:
                    pass
            return out
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def tool_rows():
    """[(工具名, 描述)]，按 tools.py 的顺序。"""
    import sys
    sys.path.insert(0, os.path.join(ROOT, 'server'))
    from tools import public_tools
    auth = 'open'
    try:
        import json
        with open(os.path.join(ROOT, 'config', 'brand.json'), encoding='utf-8') as f:
            auth = (json.load(f).get('auth') or {}).get('mode', 'open')
    except Exception:  # noqa: BLE001
        pass
    return [(t['name'], t.get('description', '')) for t in public_tools(auth)]
