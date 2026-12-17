#!/usr/bin/env python3
"""数据健康巡检：把「站点/Skill 宣称」与「数据库实际」逐项对账。

只读，不改库、不改配置。纯标准库，零依赖。

用法：
    python3 scripts/health_check.py            # 人读表格 + 写快照
    python3 scripts/health_check.py --json     # 机器可读
    python3 scripts/health_check.py --no-snapshot

退出码（方便定时任务告警）：
    0  全部 OK
    1  存在 WARN（偏差 5%–50%，或覆盖率类缺口）
    2  存在 LIE（偏差 >50% / 表不存在）或异常（全零污染、掉数据、必填字段大面积 NULL）

异常检测模仿 2026-09-21「聚光 API 返回全零污染底表」事故的特征：
  1. 某张表行数变 0，或比上次快照掉 >50%
  2. 关键数值字段全零 / 零值占比过高
  3. 必填字段 NULL 比例 >10%
"""
import argparse
import datetime
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, 'config', 'brand.json')
DB = os.path.join(ROOT, 'data', 'pickstack.db')
HEALTH = os.path.join(ROOT, 'data', 'health')

OK, WARN, LIE = 'OK', 'WARN', 'LIE'
EXIT = {OK: 0, WARN: 1, LIE: 2}
RANK = {OK: 0, WARN: 1, LIE: 2}

# ---------------------------------------------------------------- 口径映射

# data_scale 的键 → 实际怎么量。
#   ('table', 表名)            直接 COUNT(*)
#   ('sql', SQL)               自定义计数
#   ('file', 路径, 正则)       从产物/原始文件里数（数据库里没有这张表）
#   ('missing', 说明)          既没有表也没有可核对的源 —— 直接判 LIE
PROBES = {
    'apps': ('table', 'apps'),
    'reviews': ('missing', '库里没有 reviews / comments 表，get_reviews 只能读 flows 的差评结构'),
    'styles': ('table', 'styles'),
    'flows': ('table', 'flows'),
    'flow_screens': ('table', 'flow_screens'),
    'ads': ('table', 'ads'),
    'ad_apps': ('sql', 'SELECT COUNT(DISTINCT app) FROM ads'),
    'ad_plays': ('table', 'ad_plays'),
    'motions': ('table', 'motions'),
    'aso_apps': ('table', 'aso_apps'),
    'aso_patterns': ('table', 'aso_patterns'),
    'preflight_rules': ('file', 'skill/skills/pickstack/scripts/pickstack-preflight',
                        r'IOS-[A-Z]+-\d{3}'),
    'design_skills': ('table', 'design_skills'),
    'brands': ('table', 'brands'),
    'waves': ('table', 'waves'),
    # plays 有表就用表；表不存在时回退到 mcp_tools.text 里的 pNN 条目数
    'plays': ('plays',),
    # reports 只有 docs 里的一页索引，数外链
    'reports': ('sql', "SELECT COUNT(*) FROM docs WHERE path='/reports'"),
    # notebooks：表建好后就是 COUNT(notebooks)；表不存在才如实报「无源」。
    # （原先写死 missing，笔记库建成后这条会一直误报 LIE。）
    'notebooks': ('table', 'notebooks'),
    # notes 是原站另一条产品线，我们没有对应数据源 —— 确实没有，如实报无源
    'notes': ('missing', '原站 notes 是独立产品线，库内与仓库都没有对应数据源'),
}

# 必填字段（契约字段）：NULL 比例 >10% 判异常（退出码 2）
REQUIRED = {
    # 身份 / 核心指标字段：缺失即数据损坏，NULL >10% 判异常（退出码 2）
    'apps': ['key', 'store', 'name', 'developer', 'category', 'rev', 'ratings'],
    'styles': ['slug', 'name', 'body'],
    'flows': ['slug', 'name', 'rev'],
    'flow_screens': ['slug', 'idx', 'texts'],
    'ads': ['id', 'app', 'title', 'rev', 'days'],
    'ad_plays': ['slug', 'title', 'body'],
    'aso_apps': ['id', 'title', 'rev', 'dl'],
    'aso_patterns': ['slug', 'title', 'body'],
    'motions': ['slug', 'title', 'swiftui_code'],
    'brands': ['slug', 'name', 'body'],
    'design_skills': ['slug', 'name', 'repo'],
    'waves': ['name', 'n_apps', 'top_rev'],
    'plays': ['slug', 'title', 'essence', 'body'],
    'categories': ['category', 'n'],
    'ad_anti': ['name', 'why'],
    'presets': ['name', 'filters'],
    'mcp_tools': ['tool', 'text'],
    'docs': ['path', 'title', 'body'],
    'stores': ['key'],
    'meta': ['k', 'v'],
}

# 覆盖度字段（不是契约必填，但大面积缺失说明采集链路有洞）：NULL >10% 判 WARN
COVERAGE = {
    # 采集完整度字段：缺失不是损坏，但大面积缺失说明采集链路有洞，NULL >10% 判 WARN
    'apps': ['rating', 'app_id', 'url', 'release_date', 'age_days', 'icon',
             'growth_pct', 'downloads_month', 'price', 'why', 'page', 'extra'],
    'flows': ['rating', 'reviews_total', 'backlash_quote', 'card_url'],
    'ads': ['report', 'jpg'],
    'design_skills': ['summary', 'cat', 'lic'],
    'waves': ['apps'],
}

# 关键数值字段：全零即「污染底表」特征
NUMERIC = {
    'apps': ['rev', 'rating', 'ratings', 'downloads_month', 'growth_pct'],
    'flows': ['rev', 'dl', 'rating', 'ratings'],
    'ads': ['rev', 'days', 'dur'],
    'aso_apps': ['rev', 'dl', 'rat', 'ratn'],
    'waves': ['n_apps', 'n_earning', 'top_rev'],
    'categories': ['n', 'fresh', 'd90'],
    'presets': ['total'],
    'styles': ['body_len'],
    'motions': ['swiftui_lines', 'expo_lines'],
    'ad_plays': ['hits', 'apps', 'cats'],
}

ZERO_WARN = 0.5      # 零值占比 >50% → WARN
ZERO_ANOMALY = 0.999  # 零值占比 ≥99.9% → 全零污染，异常
NULL_ANOMALY = 0.10   # 必填字段 NULL >10% → 异常
NULL_WARN = 0.10      # 覆盖度字段 NULL >10% → WARN
DROP_ANOMALY = 0.5    # 比上次快照掉 >50% → 异常


# ---------------------------------------------------------------- 工具

def load_config():
    with open(CONFIG, encoding='utf-8') as f:
        return json.load(f)


def connect():
    # 只读打开：任何写操作都会被 SQLite 拒绝
    uri = 'file:%s?mode=ro' % DB.replace('?', '%3f').replace('#', '%23')
    return sqlite3.connect(uri, uri=True)


def tables(con):
    return [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]


def columns(con, table):
    return [r[1] for r in con.execute('PRAGMA table_info(%s)' % table)]


def count(con, table):
    return con.execute('SELECT COUNT(*) FROM %s' % table).fetchone()[0]


def measure(con, key):
    """返回 (实际值 或 None, 来源说明)。None 表示无法核对。"""
    probe = PROBES.get(key)
    if probe is None:
        return None, '未配置口径'
    kind = probe[0]
    if kind == 'plays':
        if 'plays' in tables(con):
            return count(con, 'plays'), 'COUNT(plays)'
        row = con.execute("SELECT text FROM mcp_tools WHERE tool='plays'").fetchone()
        if not row or not row[0]:
            return None, 'plays 表与 mcp_tools.plays 文本都不存在'
        return len(re.findall(r'(?m)^p\d+\s', row[0])), 'mcp_tools.plays 文本里的 pNN 条目数'
    if kind == 'table':
        t = probe[1]
        if t not in tables(con):
            return None, '表 %s 不存在' % t
        return count(con, t), 'COUNT(%s)' % t
    if kind == 'sql':
        sql = probe[1]
        if "'/reports'" in sql:
            # reports 没有表：只有 docs 里一页索引，数正文外链
            row = con.execute("SELECT body FROM docs WHERE path='/reports'").fetchone()
            if not row or not row[0]:
                return None, "docs['/reports'] 不存在"
            links = set(re.findall(
                r'https?://(?!stringers\.io|pickstack\.dev|github\.com/komako)[^\s)）]+',
                row[0]))
            return len(links), "docs['/reports'] 里的外部报告链接数"
        return con.execute(sql).fetchone()[0], sql
    if kind == 'file':
        path = os.path.join(ROOT, probe[1])
        if not os.path.isfile(path):
            return None, '文件不存在：%s' % probe[1]
        with open(path, encoding='utf-8', errors='replace') as f:
            txt = f.read()
        return len(set(re.findall(probe[2], txt))), '%s 里 %s 去重计数' % (probe[1], probe[2])
    if kind == 'missing':
        return None, probe[1]
    return None, '未知口径'


def _coltype(con, table, col):
    for r in con.execute('PRAGMA table_info(%s)' % table):
        if r[1] == col:
            return (r[2] or '').upper()
    return None


def _is_text(con, table, col):
    return _coltype(con, table, col) in ('TEXT', '')


def null_ratio(con, table, col):
    """空值率：NULL 一律算空；文本字段把空串也算空。数值 0 不算空。"""
    if _coltype(con, table, col) is None:
        return None
    n = count(con, table)
    if n == 0:
        return None
    if _is_text(con, table, col):
        cond = "%s IS NULL OR %s = ''" % (col, col)
    else:
        cond = '%s IS NULL' % col
    bad = con.execute('SELECT COUNT(*) FROM %s WHERE %s' % (table, cond)).fetchone()[0]
    return bad / n


# 「诚实的 0」白名单：这些列全零是**已知且有意**的，不算 9-21 那种全零污染。
#
# 为什么必须显式列白名单，不能靠「整表带 self_collected 标记」推断：
# 实测那样做会把 aso_apps.rat / ratn 也吞掉 —— 表级标记只说明「这表是自采的」，
# 不等于「这表每一列都采不到」。rat（评分）与 ratn（评分数）iTunes 直接给，
# 实测 0 个零值；真被清零时必须能报出来。列级白名单才能既消掉假异常、
# 又不削弱污染检测。
#
# 每一项都要写清「为什么采不到」—— 判据可核验，不是为了让它闭嘴。
DECLARED_ZERO = {
    ('aso_apps', 'rev'): '月收入：Apple 不公开，imp_self_aso.py 按约定填 0 并标 '
                         'raw.downloads_basis=self_collected',
    ('aso_apps', 'dl'): '下载量：同上',
}


def zero_ratio(con, table, col):
    """零值率：NULL 或 0 都算（全零污染检测用）。

    白名单里的列（见 DECLARED_ZERO）全零时返回 None，由调用方单独产出一条 OK，
    让人看得见「这列是 0，但它是故意填的」，而不是靠沉默蒙混过去。
    """
    if _coltype(con, table, col) is None:
        return None
    n = count(con, table)
    if n == 0:
        return None
    z = con.execute(
        'SELECT COUNT(*) FROM %s WHERE %s IS NULL OR %s = 0' % (table, col, col)).fetchone()[0]
    if z == n and (table, col) in DECLARED_ZERO:
        return None
    return z / n


def quantiles(vals, ps=(0, .25, .5, .75, .9, .99, 1)):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return {}
    out = {}
    for p in ps:
        i = min(len(vals) - 1, int(round(p * (len(vals) - 1))))
        out['p%d' % round(p * 100)] = vals[i]
    return out


# ---------------------------------------------------------------- 巡检

def inspect(con, cfg, prev):
    rows = []      # 宣称 vs 实际
    anomalies = []  # 异常/风险
    tbl = tables(con)
    counts = {t: count(con, t) for t in tbl}

    scale = {k: v for k, v in (cfg.get('data_scale') or {}).items()
             if not k.startswith('_') and isinstance(v, (int, float))}
    for key in sorted(set(list(scale) + list(PROBES))):
        claimed = scale.get(key)
        actual, src = measure(con, key)
        if claimed is None:
            # 只在 PROBES 里、config 没宣称：只记录实际值
            rows.append({'item': key, 'claimed': None, 'actual': actual,
                         'ratio': None, 'status': OK, 'source': src,
                         'note': 'config 未宣称'})
            continue
        if actual is None:
            # 宣称 0 且确实无源：诚实地宣称「没有」→ OK；宣称 >0 却无源 → LIE
            if claimed == 0:
                rows.append({'item': key, 'claimed': 0, 'actual': None,
                             'ratio': None, 'status': OK, 'source': src,
                             'note': '宣称 0 且确实无源（诚实口径）'})
            else:
                rows.append({'item': key, 'claimed': claimed, 'actual': None,
                             'ratio': None, 'status': LIE, 'source': src,
                             'note': '无法核对（表/源不存在）'})
            continue
        if actual == 0:
            rows.append({'item': key, 'claimed': claimed, 'actual': 0,
                         'ratio': None, 'status': LIE, 'source': src,
                         'note': '实际为 0'})
            continue
        dev = abs(claimed - actual) / claimed
        ratio = claimed / actual
        st = OK if dev < 0.05 else (WARN if dev <= 0.5 else LIE)
        rows.append({'item': key, 'claimed': claimed, 'actual': actual,
                     'ratio': round(ratio, 2), 'status': st, 'source': src,
                     'note': '偏差 %.1f%%' % (dev * 100)})

    # 展示文案（stats 里的字符串）既要和 data_scale 自洽，也要和实际一致
    stats = cfg.get('stats') or {}
    cross = []
    if 'apps_num' in stats and 'apps' in scale and stats['apps_num'] != scale['apps']:
        cross.append({'item': 'stats.apps_num vs data_scale.apps',
                      'detail': '%s != %s' % (stats['apps_num'], scale['apps']),
                      'status': WARN})

    def parse_zh(s):
        """把「52.5 万」「1,241 万」「5,200+」「4 个」解析成整数。"""
        s = str(s)
        m = re.search(r'([\d][\d,]*(?:\.\d+)?)\s*万', s)
        if m:
            return int(round(float(m.group(1).replace(',', '')) * 10000))
        m = re.search(r'([\d][\d,]*(?:\.\d+)?)\s*[kK]', s)
        if m:
            return int(round(float(m.group(1).replace(',', '')) * 1000))
        m = re.search(r'([\d][\d,]*)', s)
        return int(m.group(1).replace(',', '')) if m else None

    for k in ('apps', 'reviews', 'reports'):
        if k not in stats:
            continue
        shown = parse_zh(stats[k])
        actual, src = measure(con, k)
        claimed = scale.get(k)
        internal = '标称 %s' % claimed
        if claimed is not None and shown is not None and abs(shown - claimed) > claimed * 0.05:
            st = WARN
            internal += '（与文案差 %.1f%%）' % (100.0 * abs(shown - claimed) / claimed)
        else:
            st = OK
        if actual is None:
            if shown == 0:
                st, verdict = OK, '宣称 0 且确实无源'
            else:
                st, verdict = LIE, '实际无法核对'
        elif shown and abs(shown - actual) / max(shown, 1) > 0.5:
            st, verdict = LIE, '实际 %s' % fmt(actual)
        elif shown and abs(shown - actual) / max(shown, 1) > 0.05:
            st, verdict = WARN, '实际 %s' % fmt(actual)
        else:
            verdict = '实际 %s' % fmt(actual)
        cross.append({'item': 'stats.%s' % k, 'status': st,
                      'detail': '展示文案「%s」→ %s；%s；%s（%s）'
                                % (stats[k], fmt(shown), internal, verdict, src)})
    if 'ad_libs' in stats:
        # 站点宣称 4 个广告库（Meta / Google / TikTok / Apple）。库里 ads 表的 url
        # 全部指向 facebook.com/ads/library —— 实际只有 Meta 一个来源有数据。
        hosts = {}
        if 'ads' in counts:
            for (u,) in con.execute('SELECT url FROM ads'):
                m = re.match(r'https?://([^/]+)', u or '')
                hosts[m.group(1) if m else '(空)'] = hosts.get(
                    m.group(1) if m else '(空)', 0) + 1
        n_platforms = len([h for h in hosts if h not in ('(空)',)])
        claimed_n = int(re.sub(r'\D', '', str(stats['ad_libs'])) or 0)
        cross.append({
            'item': 'stats.ad_libs',
            'detail': '展示文案「%s」/ 库内 ads.url 实际来源：%s'
                      % (stats['ad_libs'],
                         '、'.join('%s×%d' % (h, c) for h, c in sorted(
                             hosts.items(), key=lambda kv: -kv[1])) or '无'),
            'status': OK if n_platforms >= claimed_n else LIE})

    # --- 异常 1：行数变 0 / 比上次快照掉 >50%
    if prev:
        pc = (prev.get('tables') or {})
        for t, n in sorted(counts.items()):
            old = pc.get(t)
            if old is None:
                anomalies.append({'kind': 'new_table', 'table': t, 'status': WARN,
                                  'detail': '上次快照没有这张表，本次 %d 行' % n})
                continue
            if n == 0 and old > 0:
                anomalies.append({'kind': 'table_emptied', 'table': t, 'status': LIE,
                                  'detail': '行数 %d → 0' % old})
            elif old > 0 and n < old * (1 - DROP_ANOMALY):
                anomalies.append({'kind': 'row_drop', 'table': t, 'status': LIE,
                                  'detail': '行数 %d → %d（掉 %.0f%%）'
                                            % (old, n, 100.0 * (old - n) / old)})
        for t, old in sorted(pc.items()):
            if t not in counts and old > 0:
                anomalies.append({'kind': 'table_gone', 'table': t, 'status': LIE,
                                  'detail': '表消失，上次 %d 行' % old})
    else:
        anomalies.append({'kind': 'no_baseline', 'table': '-', 'status': WARN,
                          'detail': '没有历史快照，本次只做绝对值检查；下次运行才有掉数据对比'})

    # --- 异常 2：关键数值字段全零（污染底表特征）
    for t, cols in sorted(NUMERIC.items()):
        if t not in counts or counts[t] == 0:
            continue
        for c in cols:
            z = zero_ratio(con, t, c)
            if z is None:
                # 白名单里的「诚实的 0」（见 DECLARED_ZERO）在这里被跳过。
                # 单独记一条 OK，让人看得见「这列是 0，但它是故意填的」，
                # 而不是靠沉默蒙混过去。
                why = DECLARED_ZERO.get((t, c))
                if why:
                    anomalies.append({
                        'kind': 'declared_zero', 'table': t, 'column': c,
                        'status': OK,
                        'detail': '%s.%s 全为 0 —— 已声明不可采：%s' % (t, c, why)})
                continue
            if z >= ZERO_ANOMALY:
                anomalies.append({'kind': 'all_zero', 'table': t, 'column': c,
                                  'status': LIE,
                                  'detail': '%s.%s 零/空占比 %.1f%% —— 全零污染特征'
                                            % (t, c, z * 100)})
            elif z > ZERO_WARN:
                anomalies.append({'kind': 'mostly_zero', 'table': t, 'column': c,
                                  'status': WARN,
                                  'detail': '%s.%s 零/空占比 %.1f%%' % (t, c, z * 100)})

    # --- 异常 3：必填字段 NULL >10%
    for t, cols in sorted(REQUIRED.items()):
        if t not in counts or counts[t] == 0:
            continue
        for c in cols:
            r = null_ratio(con, t, c)
            if r is None:
                continue
            if r > NULL_ANOMALY:
                anomalies.append({'kind': 'required_null', 'table': t, 'column': c,
                                  'status': LIE,
                                  'detail': '必填 %s.%s 空值率 %.1f%%（阈值 %.0f%%）'
                                            % (t, c, r * 100, NULL_ANOMALY * 100)})
    for t, cols in sorted(COVERAGE.items()):
        if t not in counts or counts[t] == 0:
            continue
        for c in cols:
            r = null_ratio(con, t, c)
            if r is None:
                continue
            if r > NULL_WARN:
                anomalies.append({'kind': 'coverage_gap', 'table': t, 'column': c,
                                  'status': WARN,
                                  'detail': '覆盖度 %s.%s 空值率 %.1f%%'
                                            % (t, c, r * 100)})

    # --- meta 自称与实际是否自洽（meta.total_apps 是宣称值的另一个藏身处）
    meta = {k: v for k, v in con.execute('SELECT k, v FROM meta')}
    if meta.get('total_apps'):
        try:
            ta = int(meta['total_apps'])
        except ValueError:
            ta = None
        if ta and 'apps' in counts and ta != counts['apps']:
            anomalies.append({'kind': 'meta_mismatch', 'table': 'meta', 'column': 'total_apps',
                              'status': LIE if ta > counts['apps'] * 2 else WARN,
                              'detail': 'meta.total_apps=%s，实际 apps=%d（meta.imported_apps=%s）'
                                        % (ta, counts['apps'], meta.get('imported_apps'))})

    # --- 内部自洽：聚合表与明细表对不上，说明某一边是旧口径
    if 'categories' in counts and 'apps' in counts and counts['categories']:
        s = con.execute('SELECT COALESCE(SUM(n),0) FROM categories').fetchone()[0]
        if s > counts['apps'] * 1.5:
            anomalies.append({'kind': 'aggregate_mismatch', 'table': 'categories',
                              'column': 'n', 'status': WARN,
                              'detail': 'categories.n 合计 %s，但 apps 只有 %d 行 —— '
                                        '品类统计是全量旧口径，与明细表不同源'
                                        % (fmt(s), counts['apps'])})
    if 'presets' in counts and 'apps' in counts:
        for name, total in con.execute('SELECT name, total FROM presets'):
            if total > counts['apps'] * 1.5:
                anomalies.append({'kind': 'aggregate_mismatch', 'table': 'presets',
                                  'column': name, 'status': WARN,
                                  'detail': 'presets.%s.total=%s，但 apps 只有 %d 行'
                                            % (name, fmt(total), counts['apps'])})
    if 'stores' in counts and 'apps' in counts and counts['apps']:
        cov = counts['stores'] / counts['apps']
        if cov < 0.5:
            anomalies.append({'kind': 'coverage_gap', 'table': 'stores', 'column': 'key',
                              'status': WARN,
                              'detail': 'stores 只有 %d 行，apps 有 %d 行 —— '
                                        '%.0f%% 的 App 没有商店详情（截图 / 原始数据）'
                                        % (counts['stores'], counts['apps'], cov * 100)})
    if meta.get('ncat'):
        try:
            nc = int(meta['ncat'])
        except ValueError:
            nc = None
        if nc and 'categories' in counts and nc != counts['categories']:
            anomalies.append({'kind': 'meta_mismatch', 'table': 'meta', 'column': 'ncat',
                              'status': WARN if nc < counts['categories'] * 2 else LIE,
                              'detail': 'meta.ncat=%s，categories 实际 %d 行'
                                        % (nc, counts['categories'])})

    return rows, cross, anomalies, counts, meta


# ---------------------------------------------------------------- 快照

def snapshot_path(day):
    return os.path.join(HEALTH, 'snapshot-%s.json' % day)


def load_prev(today):
    if not os.path.isdir(HEALTH):
        return None
    cands = []
    for fn in os.listdir(HEALTH):
        m = re.match(r'^snapshot-(\d{4}-\d{2}-\d{2})\.json$', fn)
        if m and m.group(1) < today:
            cands.append((m.group(1), os.path.join(HEALTH, fn)))
    if not cands:
        return None
    cands.sort()
    with open(cands[-1][1], encoding='utf-8') as f:
        d = json.load(f)
    d['_path'] = cands[-1][1]
    d['_date'] = cands[-1][0]
    return d


def write_snapshot(today, counts, rows, anomalies, meta):
    os.makedirs(HEALTH, exist_ok=True)
    payload = {
        'date': today,
        'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'db': os.path.relpath(DB, ROOT),
        'db_bytes': os.path.getsize(DB),
        'tables': counts,
        'meta': meta,
        'claims': rows,
        'anomalies': anomalies,
        'worst_status': worst(rows, anomalies),
    }
    p = snapshot_path(today)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, sort_keys=True)
    return p


def worst(rows, anomalies):
    st = OK
    for r in rows:
        st = max(st, r['status'], key=lambda s: RANK[s])
    for a in anomalies:
        st = max(st, a['status'], key=lambda s: RANK[s])
    return st


# ---------------------------------------------------------------- 输出

def fmt(v):
    if v is None:
        return '—'
    if isinstance(v, int):
        return '{:,}'.format(v)
    return str(v)


def render(rows, cross, anomalies, counts, meta, prev, today):
    out = []
    out.append('数据健康巡检  %s  （快照基线：%s）'
               % (today, prev['_date'] if prev else '无'))
    out.append('=' * 96)
    out.append('%-16s %14s %14s %10s  %-6s %s'
               % ('项目', '宣称', '实际', '偏差倍数', '状态', '口径/备注'))
    out.append('-' * 96)
    for r in rows:
        ratio = '—' if r['ratio'] is None else '%.1fx' % r['ratio']
        out.append('%-16s %14s %14s %10s  %-6s %s'
                   % (r['item'], fmt(r['claimed']), fmt(r['actual']), ratio,
                      r['status'], r['note']))
    out.append('-' * 96)
    out.append('展示文案交叉核对：')
    for c in cross:
        out.append('  [%s] %s — %s' % (c['status'], c['item'], c['detail']))
    out.append('')
    out.append('库内全部表实际行数：')
    out.append('  ' + '  '.join('%s=%s' % (t, fmt(n)) for t, n in sorted(counts.items())))
    out.append('')
    out.append('异常 / 风险（%d 项）：' % sum(1 for a in anomalies if a['status'] != OK))
    for a in anomalies:
        if a['status'] == OK:
            continue   # OK 项（已声明的不可采）单独列在下面，不混进风险清单
        col = a.get('column')
        out.append('  [%s] %-15s %s%s — %s'
                   % (a['status'], a['kind'], a.get('table', ''),
                      ('.' + col) if col else '', a['detail']))
    declared = [a for a in anomalies if a['status'] == OK]
    if declared:
        out.append('')
        out.append('已声明的不可采（%d 项，不计入污染）：' % len(declared))
        for a in declared:
            out.append('  [OK]  %-15s %s.%s' % (a['kind'], a['table'], a['column']))
    st = worst(rows, anomalies)
    out.append('')
    out.append('总评：%s（退出码 %d）' % (st, EXIT[st]))
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser(description='数据健康巡检（只读）')
    ap.add_argument('--json', action='store_true', help='输出 JSON')
    ap.add_argument('--no-snapshot', action='store_true', help='不写快照')
    args = ap.parse_args()

    today = datetime.date.today().isoformat()
    cfg = load_config()
    prev = load_prev(today)
    con = connect()
    try:
        rows, cross, anomalies, counts, meta = inspect(con, cfg, prev)
    finally:
        con.close()

    snap = None
    if not args.no_snapshot:
        snap = write_snapshot(today, counts, rows, anomalies, meta)

    st = worst(rows, anomalies)
    if args.json:
        print(json.dumps({'date': today, 'status': st, 'exit': EXIT[st],
                          'claims': rows, 'cross': cross, 'tables': counts,
                          'anomalies': anomalies, 'snapshot': snap},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(render(rows, cross, anomalies, counts, meta, prev, today))
        if snap:
            print('快照已写入 %s' % os.path.relpath(snap, ROOT))
    return EXIT[st]


if __name__ == '__main__':
    sys.exit(main())
