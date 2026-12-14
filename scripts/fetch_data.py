#!/usr/bin/env python3
"""数据抓取器：从原站公开接口抓取底料，落盘到 data/raw/。

只抓公开、免登录、无鉴权的数据接口：
  /api/appdb2/home      品类概览
  /api/appdb2/list      App 列表（32 字段）
  /api/appdb2/app       App 全景档案
  /api/appdb2/store     商店截图
  /api/appdb2/suggest   搜索建议
  /mcp/trial/call       免登录试查（19 个工具）

用法：
  python3 scripts/fetch_data.py apps      # App 库（品类概览 + 各品类 Top + 重点 App 详情）
  python3 scripts/fetch_data.py mcp       # MCP 试查工具结果
  python3 scripts/fetch_data.py all
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw')
ORIGIN = os.environ.get('STRINGERS_ORIGIN', 'https://stringers.io').rstrip('/')
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126.0 Safari/537.36'
DEVICE = 'stringers-clone-fetcher'

# 试查每日 20 次额度，抓取时每次调用间隔并在超额时自动停
TRIAL_GUARD = {'used': 0, 'limit': 20, 'stopped': False}


def save(name, obj):
    os.makedirs(RAW, exist_ok=True)
    p = os.path.join(RAW, name)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    return p


def load(name, default=None):
    p = os.path.join(RAW, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def get(path, timeout=60):
    req = urllib.request.Request(
        ORIGIN + path,
        headers={'User-Agent': UA, 'X-Device': DEVICE, 'Accept': 'application/json'},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def post(path, payload, timeout=90):
    body = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        ORIGIN + path,
        data=body,
        headers={
            'User-Agent': UA,
            'X-Device': DEVICE,
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        },
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


def qs(params):
    p = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, '', False)})
    return p


# ---------------------------------------------------------------- App 库

def fetch_home():
    print('[home] 品类概览')
    h = get('/api/appdb2/home')
    save('appdb_home.json', h)
    print('  total=%s cats=%s' % (h.get('total'), len(h.get('cats') or [])))
    return h


def fetch_categories(home, per_cat=40):
    """按品类各抓一批，覆盖全站主要类目。"""
    cats = [c['category'] for c in home.get('cats') or []]
    out = load('appdb_by_category.json', {}) or {}
    for i, c in enumerate(cats):
        if c in out and len(out[c]) >= per_cat:
            continue
        try:
            r = get('/api/appdb2/list?' + qs({'category': c, 'limit': per_cat}))
            out[c] = r.get('items') or []
            print('  [%d/%d] %-14s %d 条 (total=%s)' % (i + 1, len(cats), c, len(out[c]), r.get('total')))
        except Exception as e:  # noqa: BLE001
            print('  [%d/%d] %-14s 失败 %s' % (i + 1, len(cats), c, e))
        time.sleep(0.35)
    save('appdb_by_category.json', out)
    return out


def fetch_presets():
    """抓取首页预设筛选视图（早鸟 / 热门赛道 / 高收入新品等）。"""
    presets = {
        'early_birds': {'age_max_days': 90, 'rev_min': 1000},
        'fresh_10k': {'age_max_days': 90, 'rev_min': 10000},
        'fresh_100k': {'age_max_days': 365, 'rev_min': 100000},
        'ads_active': {'ads': 'active'},
        'play_top': {'store': 'play'},
        'top_all': {},
        'top_ios': {'store': 'ios'},
    }
    out = {}
    for name, f in presets.items():
        try:
            r = get('/api/appdb2/list?' + qs(dict(f, limit=60)))
            out[name] = {'filters': f, 'total': r.get('total'), 'items': r.get('items') or []}
            print('  preset %-14s %d 条 / total=%s' % (name, len(out[name]['items']), r.get('total')))
        except Exception as e:  # noqa: BLE001
            print('  preset %-14s 失败 %s' % (name, e))
        time.sleep(0.35)
    save('appdb_presets.json', out)
    return out


def fetch_app_details(keys):
    out = load('appdb_apps.json', {}) or {}
    keys = [k for k in keys if k not in out]
    for i, k in enumerate(keys):
        try:
            out[k] = get('/api/appdb2/app?' + qs({'key': k}))
        except Exception as e:  # noqa: BLE001
            out[k] = {'key': k, 'error': str(e)}
        if (i + 1) % 20 == 0:
            print('  详情 %d/%d' % (i + 1, len(keys)))
        time.sleep(0.3)
    save('appdb_apps.json', out)
    return out


def fetch_stores(keys):
    out = load('appdb_stores.json', {}) or {}
    keys = [k for k in keys if k not in out]
    for i, k in enumerate(keys):
        try:
            out[k] = get('/api/appdb2/store?' + qs({'key': k}))
        except Exception as e:  # noqa: BLE001
            out[k] = {'error': str(e)}
        if (i + 1) % 20 == 0:
            print('  截图 %d/%d' % (i + 1, len(keys)))
        time.sleep(0.3)
    save('appdb_stores.json', out)
    return out


def collect_keys(home, by_cat, presets, limit=400):
    keys = []

    def add(items):
        for it in items or []:
            k = it.get('key')
            if k and k not in keys:
                keys.append(k)

    for c in home.get('cats') or []:
        add(c.get('top'))
    for items in by_cat.values():
        add(items[:6])
    for p in presets.values():
        add(p.get('items', [])[:40])
    return keys[:limit]


def fetch_apps():
    home = fetch_home()
    by_cat = fetch_categories(home)
    presets = fetch_presets()
    keys = collect_keys(home, by_cat, presets)
    print('[app] 抓取 %d 个 App 详情' % len(keys))
    fetch_app_details(keys)
    print('[store] 抓取商店截图')
    fetch_stores(keys[:200])
    print('[done] App 库底料就绪 → data/raw/')


# ---------------------------------------------------------------- MCP 试查

TRIAL_CALLS = [
    ('list_waves', {}),
    ('list_early_apps', {}),
    ('list_apps', {}),
    ('feed', {}),
    ('plays', {}),
    ('search_flows', {}),
    ('search_styles', {}),
    ('search_motions', {}),
    ('search_ad_plays', {}),
    ('search_aso_patterns', {}),
    ('search_preflight', {}),
    ('ask_anything', {}),
]


def trial(tool, args):
    if TRIAL_GUARD['stopped']:
        return None
    if TRIAL_GUARD['used'] >= TRIAL_GUARD['limit']:
        TRIAL_GUARD['stopped'] = True
        return None
    try:
        txt = post('/mcp/trial/call', {'tool': tool, 'args': args})
        TRIAL_GUARD['used'] += 1
        return txt
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'replace')[:400]
        if e.code in (429, 403):
            TRIAL_GUARD['stopped'] = True
        print('  %-22s HTTP %s %s' % (tool, e.code, body[:120]))
        return None
    except Exception as e:  # noqa: BLE001
        print('  %-22s 失败 %s' % (tool, e))
        return None


def fetch_mcp():
    out = load('mcp_trial.json', {}) or {}
    for tool, args in TRIAL_CALLS:
        if tool in out:
            continue
        print('[mcp] %s' % tool)
        txt = trial(tool, args)
        if txt is None:
            if TRIAL_GUARD['stopped']:
                print('  试查额度用尽，停止（已抓 %d 个工具）' % len(out))
                break
            continue
        out[tool] = {'args': args, 'text': txt}
        time.sleep(1.2)
    save('mcp_trial.json', out)
    print('[done] MCP 底料 %d 个工具 → data/raw/mcp_trial.json' % len(out))
    return out


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if what in ('apps', 'all'):
        fetch_apps()
    if what in ('mcp', 'all'):
        fetch_mcp()


if __name__ == '__main__':
    main()
