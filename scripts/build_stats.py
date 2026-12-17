#!/usr/bin/env python3
"""生成「真实口径」：全部数字从数据库实际 COUNT / 聚合出来，不读任何宣称值。

产出 data/health/real_stats.json，供站点和 Skill 引用真实数字。
只读，不改库。纯标准库，零依赖。

用法：python3 scripts/build_stats.py [--out data/health/real_stats.json]
"""
import argparse
import collections
import datetime
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'data', 'pickstack.db')
DEFAULT_OUT = os.path.join(ROOT, 'data', 'health', 'real_stats.json')

# 需要统计非空率的字段（按表）。不存在就跳过。
FIELD_PROBES = {
    'apps': ['key', 'store', 'app_id', 'name', 'developer', 'category', 'what', 'genre',
             'is_game', 'release_date', 'age_days', 'rating', 'ratings', 'ratings_new_30d',
             'downloads_month', 'us_grossing_overall', 'us_grossing_cat', 'rev', 'rev_lo',
             'rev_hi', 'growth_pct', 'on_grossing', 'price', 'url', 'has_iap', 'icon',
             'dev_apps', 'dev_rev', 'ads_checked', 'ads_active', 'researched', 'grade',
             'why', 'page', 'spark', 'extra'],
    'flows': ['slug', 'key', 'name', 'developer', 'category', 'release_date', 'rev', 'dl',
              'wow_pct', 'ads', 'rating', 'ratings', 'wave', 'screen_count', 'pricing',
              'reviews_total', 'reviews_neg', 'reviews_pay_neg', 'backlash_pct',
              'backlash_quote', 'card_url', 'age_days'],
    'flow_screens': ['slug', 'idx', 'file', 'url', 'stage', 'grp', 'title', 'texts', 'buttons'],
    'ads': ['id', 'app', 'title', 'cat', 'days', 'rev', 'dur', 'tier', 'jpg', 'plays',
            'url', 'report'],
    'ad_plays': ['slug', 'title', 'essence', 'psychology', 'execution', 'pitfall',
                 'snippet', 'hits', 'apps', 'cats', 'median_days', 'max_days', 'ad_ids', 'body'],
    'ad_anti': ['name', 'why'],
    'aso_apps': ['id', 'title', 'sub', 'tl', 'sl', 'cat', 'dev', 'rev', 'dl', 'age', 'rat',
                 'ratn', 'vid', 'scnt', 'ico', 'thumbs', 'tone', 'one', 'flow', 'plays'],
    'aso_patterns': ['slug', 'title', 'summary', 'body'],
    'styles': ['slug', 'name', 'description', 'primary_color', 'colors', 'typography',
               'rounded', 'spacing', 'components', 'body'],
    'motions': ['slug', 'mid', 'title', 'en', 'category', 'tier', 'featured', 'crop', 'tone',
                'tags', 'swiftui_code', 'expo_code', 'play_url', 'poster'],
    'brands': ['slug', 'name', 'cat', 'hue', 'mode', 'bg', 'acc', 'soul', 'pal', 'laws',
               'notes', 'shots', 'body'],
    'design_skills': ['slug', 'name', 'repo', 'cat', 'scope', 'lic', 'summary'],
    'waves': ['name', 'n_apps', 'n_earning', 'top_rev', 'top_app', 'median_age', 'apps'],
    'plays': ['slug', 'title', 'essence', 'category', 'n_products', 'last_verified', 'rank',
              'steps', 'verified', 'limits', 'body'],
    'categories': ['category', 'n', 'fresh', 'd90', 'top'],
    'presets': ['name', 'filters', 'total', 'items'],
    'mcp_tools': ['tool', 'args', 'text'],
    'docs': ['path', 'title', 'body'],
    'stores': ['key', 'shots', 'raw'],
    'meta': ['k', 'v'],
}

# apps 的数值分布
DIST_COLS = {
    'rev': '估算月收入（美元）',
    'rev_lo': '估算月收入下界',
    'rev_hi': '估算月收入上界',
    'rating': '评分（0–5）',
    'ratings': '评分数',
    'ratings_new_30d': '近 30 天新增评分数',
    'downloads_month': '月下载量',
    'growth_pct': '近 7 天评分增速 %',
    'age_days': '上架天数',
    'dev_apps': '同开发者 App 数',
    'dev_rev': '同开发者合计月收入',
}


def connect():
    uri = 'file:%s?mode=ro' % DB.replace('?', '%3f').replace('#', '%23')
    return sqlite3.connect(uri, uri=True)


def coltypes(con, table):
    return {r[1]: (r[2] or '').upper() for r in con.execute('PRAGMA table_info(%s)' % table)}


def filled_ratio(con, table, col, ctype, n):
    if not n:
        return None
    if ctype in ('TEXT', ''):
        cond = "%s IS NOT NULL AND %s <> ''" % (col, col)
    else:
        cond = '%s IS NOT NULL' % col
    return con.execute('SELECT COUNT(*) FROM %s WHERE %s' % (table, cond)).fetchone()[0] / n


def quantiles(vals, ps):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    out = {}
    for p in ps:
        i = min(len(vals) - 1, int(round(p * (len(vals) - 1))))
        out['p%d' % round(p * 100)] = vals[i]
    return out


def stats_for(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    n = len(vals)
    return {
        'n': n,
        'min': min(vals),
        'max': max(vals),
        'mean': round(sum(vals) / n, 4),
        'quantiles': quantiles(vals, (0.05, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99)),
    }


def build(con):
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    out = {
        'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'db': os.path.relpath(DB, ROOT),
        'db_bytes': os.path.getsize(DB),
        'generator': 'scripts/build_stats.py',
        'note': '本文件所有数字均由数据库实际聚合得出，不含任何宣称值。',
        'tables': {},
        'apps_distribution': {},
        'apps_breakdown': {},
        'derived': {},
    }

    for t in tables:
        n = con.execute('SELECT COUNT(*) FROM %s' % t).fetchone()[0]
        entry = {'rows': n}
        ct = coltypes(con, t)
        probes = FIELD_PROBES.get(t, [])
        fields = {}
        for c in probes:
            if c not in ct:
                continue
            r = filled_ratio(con, t, c, ct[c], n)
            fields[c] = {'filled': round(r, 4) if r is not None else None,
                         'null_or_empty': round(1 - r, 4) if r is not None else None}
        if fields:
            entry['fields'] = fields
            worst = sorted(fields.items(), key=lambda kv: (kv[1]['filled'] is None, kv[1]['filled']))
            entry['lowest_filled'] = [{'column': c, 'filled': v['filled']}
                                      for c, v in worst[:3] if v['filled'] is not None]
        out['tables'][t] = entry

    # --- apps 数值分布
    if 'apps' in tables:
        for col, label in DIST_COLS.items():
            if col not in coltypes(con, 'apps'):
                continue
            vals = [r[0] for r in con.execute('SELECT %s FROM apps' % col)]
            s = stats_for(vals)
            if s:
                s['label'] = label
                s['zero_or_null'] = sum(1 for v in vals if v is None or v == 0)
                out['apps_distribution'][col] = s

        # --- apps 分面
        bd = {}
        for store, n in con.execute('SELECT store, COUNT(*) FROM apps GROUP BY store ORDER BY 2 DESC'):
            bd.setdefault('by_store', {})[store or '(null)'] = n
        bd['by_category'] = {c or '(null)': n for c, n in con.execute(
            'SELECT category, COUNT(*) FROM apps GROUP BY category ORDER BY 2 DESC LIMIT 30')}
        bd['distinct'] = {
            'store_app_id_pairs': con.execute(
                "SELECT COUNT(DISTINCT store || '|' || COALESCE(app_id,'')) FROM apps").fetchone()[0],
            'app_id': con.execute(
                "SELECT COUNT(DISTINCT app_id) FROM apps WHERE app_id IS NOT NULL AND app_id<>''").fetchone()[0],
            'name': con.execute('SELECT COUNT(DISTINCT name) FROM apps').fetchone()[0],
            'developer': con.execute('SELECT COUNT(DISTINCT developer) FROM apps').fetchone()[0],
        }
        bd['flags'] = {
            'on_grossing': con.execute('SELECT COUNT(*) FROM apps WHERE on_grossing=1').fetchone()[0],
            'researched': con.execute('SELECT COUNT(*) FROM apps WHERE researched=1').fetchone()[0],
            'ads_checked': con.execute('SELECT COUNT(*) FROM apps WHERE ads_checked=1').fetchone()[0],
            'ads_active': con.execute('SELECT COUNT(*) FROM apps WHERE ads_active=1').fetchone()[0],
            'has_iap': con.execute('SELECT COUNT(*) FROM apps WHERE has_iap=1').fetchone()[0],
            'rev_is_floor': con.execute('SELECT COUNT(*) FROM apps WHERE rev_is_floor=1').fetchone()[0],
            'is_game': con.execute('SELECT COUNT(*) FROM apps WHERE is_game=1').fetchone()[0],
        }
        bd['with_app_id'] = con.execute(
            "SELECT COUNT(*) FROM apps WHERE app_id IS NOT NULL AND app_id<>''").fetchone()[0]
        bd['with_url'] = con.execute(
            "SELECT COUNT(*) FROM apps WHERE url IS NOT NULL AND url<>''").fetchone()[0]
        bd['with_release_date'] = con.execute(
            "SELECT COUNT(*) FROM apps WHERE release_date IS NOT NULL AND release_date<>''").fetchone()[0]
        bd['duplicate_store_name_groups'] = con.execute(
            'SELECT COUNT(*) FROM (SELECT store, name FROM apps GROUP BY store, name HAVING COUNT(*)>1)'
        ).fetchone()[0]
        out['apps_breakdown'] = bd

    # --- derived：不能靠单表 COUNT 得到的口径
    d = {}
    if 'ads' in tables:
        d['ads_distinct_apps'] = con.execute('SELECT COUNT(DISTINCT app) FROM ads').fetchone()[0]
        d['ads_with_teardown_report'] = con.execute(
            "SELECT COUNT(*) FROM ads WHERE report IS NOT NULL AND report<>''").fetchone()[0]
    if 'flows' in tables:
        d['flows_reviews_total_sum'] = con.execute(
            'SELECT COALESCE(SUM(reviews_total),0) FROM flows').fetchone()[0]
        d['flows_with_reviews'] = con.execute(
            'SELECT COUNT(*) FROM flows WHERE reviews_total IS NOT NULL AND reviews_total>0').fetchone()[0]
    if 'mcp_tools' in tables:
        d['mcp_tools_with_text'] = [r[0] for r in con.execute('SELECT tool FROM mcp_tools ORDER BY tool')]
    if 'plays' in tables:
        d['plays_count'] = con.execute('SELECT COUNT(*) FROM plays').fetchone()[0]
        d['plays_products_sum'] = con.execute(
            'SELECT COALESCE(SUM(n_products),0) FROM plays').fetchone()[0]
    else:
        row = con.execute("SELECT text FROM mcp_tools WHERE tool='plays'").fetchone()
        d['plays_count'] = len(re.findall(r'(?m)^p\d+\s', row[0])) if row and row[0] else 0
    if 'docs' in tables:
        row = con.execute("SELECT body FROM docs WHERE path='/reports'").fetchone()
        if row and row[0]:
            d['reports_external_links'] = sorted(set(re.findall(
                r'https?://(?!stringers\.io|pickstack\.dev|github\.com/komako)[^\s)）]+', row[0])))
        d['docs_paths'] = [r[0] for r in con.execute('SELECT path FROM docs ORDER BY path')]
    if 'presets' in tables:
        d['presets'] = {name: total for name, total in
                        con.execute('SELECT name, total FROM presets ORDER BY name')}
    if 'waves' in tables:
        d['waves_apps_sum'] = con.execute(
            'SELECT COALESCE(SUM(n_apps),0) FROM waves').fetchone()[0]
    if 'meta' in tables:
        d['meta'] = {k: v for k, v in con.execute('SELECT k, v FROM meta')}
    # 没有表、也没有任何源可核对的口径：显式标 0，禁止任何地方再引用旧数字
    d['reviews'] = 0
    d['reviews_note'] = '库内没有 reviews / comments 表；仅有 flows.reviews_total 的差评结构计数'
    if 'notebooks' in tables:
        # 笔记库已建成（scripts/build_notebooks.py）：按真实行数与 domain 分布统计
        d['notebooks'] = con.execute('SELECT COUNT(*) FROM notebooks').fetchone()[0]
        d['notebooks_domains'] = {
            k: v for k, v in con.execute(
                'SELECT domain, COUNT(*) FROM notebooks GROUP BY domain ORDER BY 2 DESC')}
        d['notebooks_evidence_sum'] = con.execute(
            'SELECT COALESCE(SUM(n_evidence),0) FROM notebooks').fetchone()[0]
        d['notebooks_note'] = ('notebooks 表由 scripts/build_notebooks.py 从库内真实数据生成；'
                               'ask_anything(action=list|grep|read) 可读')
    else:
        d['notebooks'] = 0
        d['notebooks_note'] = ('仓库内没有 experts/ 目录，也没有 notebooks 表；'
                               '先跑 python3 scripts/build_notebooks.py')
    d['notes'] = 0  # 原站的 notes 是另一条产品线，我们没有对应数据源
    if 'design_skills' in tables:
        # design_skills 的 badge 不在列上，而在 raw JSON 里（上游抓取时没拆列）。
        # Skill 文案里写死了「743 条 = 723 卡片 + 20 excluded」，但库里实际
        # 只有 8 条标了「暂不推荐」—— 卡片数必须按 badge 真实分布算，
        # 否则 agent 按文案去 `ls cards | wc -l` 会对不上。
        badges = collections.Counter()
        for (raw,) in con.execute('SELECT raw FROM design_skills'):
            try:
                badges[(json.loads(raw) or {}).get('badge')] += 1
            except Exception:  # noqa: BLE001
                badges['(raw 解析失败)'] += 1
        total = sum(badges.values())
        excl = badges.get('暂不推荐', 0)
        d['design_skills_badges'] = dict(badges)
        d['design_skills_total'] = total
        d['design_skills_excluded'] = excl
        d['design_skills_cards'] = total - excl
        d['design_skills_note'] = ('badge 在 design_skills.raw 里；'
                                   '卡片数 = 总数 - 暂不推荐数（scripts/build_indexes.py 按同一口径产出）')
    out['derived'] = d

    # --- 展示用文案（由真实数字生成，避免手写）
    n_apps = out['tables'].get('apps', {}).get('rows', 0)
    ad_hosts = {}
    if 'ads' in tables:
        for (u,) in con.execute('SELECT url FROM ads'):
            m = re.match(r'https?://([^/]+)', u or '')
            h = m.group(1) if m else '(空)'
            ad_hosts[h] = ad_hosts.get(h, 0) + 1
    n_ad_platforms = len([h for h in ad_hosts if h != '(空)'])
    out['derived']['ads_source_hosts'] = ad_hosts
    out['derived']['ad_libs'] = n_ad_platforms
    out['display'] = {
        'apps': '{:,}'.format(n_apps),
        'apps_zh': ('%.1f 万' % (n_apps / 1e4)) if n_apps >= 1e4 else '{:,}'.format(n_apps),
        'reviews': '0（库内无评论表）',
        'reviews_zh': '0',
        'waves': '{:,}'.format(out['tables'].get('waves', {}).get('rows', 0)),
        'plays': '{:,}'.format(d.get('plays_count', 0)),
        'reports': '{:,}'.format(len(d.get('reports_external_links') or [])),
        'notebooks': '{:,}'.format(d.get('notebooks', 0)),
        'notes': '0',
        'ad_libs': '%d 个' % n_ad_platforms,
    }
    return out


def main():
    ap = argparse.ArgumentParser(description='从数据库实际口径生成 real_stats.json（只读）')
    ap.add_argument('--out', default=DEFAULT_OUT)
    args = ap.parse_args()

    if not os.path.isfile(DB):
        print('找不到数据库：%s' % DB, file=sys.stderr)
        return 2
    con = connect()
    try:
        data = build(con)
    finally:
        con.close()

    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)

    t = data['tables']
    print('真实口径已写入 %s' % os.path.relpath(out, ROOT))
    print('表 %d 张，合计 %s 行'
          % (len(t), '{:,}'.format(sum(v['rows'] for v in t.values()))))
    for name in ('apps', 'waves', 'styles', 'flows', 'ads', 'brands', 'design_skills'):
        if name in t:
            print('  %-14s %s' % (name, '{:,}'.format(t[name]['rows'])))
    print('  plays          %s（plays 表）' % '{:,}'.format(data['derived'].get('plays_count', 0)))
    print('  notebooks      %s（notebooks 表）' % '{:,}'.format(data['derived'].get('notebooks', 0)))
    print('  reviews        0（无表）   notes 0（无源）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
