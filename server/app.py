#!/usr/bin/env python3
"""品牌化站点后端（由 config/brand.json 驱动）：静态站 + 数据 API + 工具 REST API。

零依赖（仅标准库）。一个进程同时提供：
  /                       静态站点（dist/：首页 + App 展示）
  /api/appdb2/*           App 库数据接口（home / list / app / store / suggest / board / icon）
  /api/tools              工具清单（JSON）
  /api/call               调工具（POST {"tool": "...", "args": {...}}，回纯文本）

鉴权模式由 config/brand.json 的 auth.mode 决定：
  "open"     全部 32 个工具无鉴权开放，无登录、无配额（默认）
  "key"      保留 Key 机制（需自行签发 data/keys.json）
  "phone"    手机号验证码登录签发 Key（原站模式）

启动：python3 server/app.py --port 8787
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'server'))

from data_layer import DataLayer  # noqa: E402
from libs_layer import LibsLayer  # noqa: E402
from tools import TOOLS, TOOL_NAMES, KEY_ONLY, call_tool, public_tools  # noqa: E402

with open(os.path.join(ROOT, 'config', 'brand.json'), encoding='utf-8') as f:
    BRAND = json.load(f)

DIST = os.path.join(ROOT, 'dist')
DB_PATH = os.path.join(ROOT, 'data', '%s.db' % BRAND['install']['db_name'])
KEY_FILE = os.path.join(ROOT, 'data', 'keys.json')

# 鉴权模式：open（默认）/ key / phone
AUTH = (BRAND.get('auth') or {}).get('mode', 'open')
KEY_PREFIX = BRAND['install']['key_prefix']
KEY_ENV = BRAND['install']['key_env']
TRIAL_DAILY = BRAND['trial']['daily_free']
KEY_DAILY = BRAND['trial'].get('key_daily', 200)
# open 模式下所有工具都开放；否则以代码里的 KEY_ONLY 为准
OPEN_TOOLS = set(TOOL_NAMES) if AUTH == 'open' else {t for t in TOOL_NAMES if t not in KEY_ONLY}

MIME = {
    '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8', '.json': 'application/json; charset=utf-8',
    '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.ico': 'image/x-icon',
    '.md': 'text/markdown; charset=utf-8', '.txt': 'text/plain; charset=utf-8',
    '.mp4': 'video/mp4', '.woff2': 'font/woff2',
}

_lock = threading.Lock()


# ------------------------------------------------------------------ Key 存储（仅 key / phone 模式用）

def load_keys():
    if not os.path.exists(KEY_FILE):
        return {}
    try:
        with open(KEY_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def save_keys(keys):
    os.makedirs(os.path.dirname(KEY_FILE), exist_ok=True)
    with open(KEY_FILE, 'w', encoding='utf-8') as f:
        json.dump(keys, f, ensure_ascii=False, indent=1)


def new_key():
    import secrets
    body = secrets.token_urlsafe(18).replace('-', '').replace('_', '')[:24]
    return KEY_PREFIX + body


# ------------------------------------------------------------------ 配额

class Quota:
    """按 IP（试查）与 Key（正式）计日配额。"""

    def __init__(self):
        self.store = {}

    def hit(self, bucket, limit):
        day = time.strftime('%Y-%m-%d')
        with _lock:
            d = self.store.setdefault(bucket, {})
            if d.get('day') != day:
                d.clear()
                d['day'] = day
                d['n'] = 0
            if d['n'] >= limit:
                return False, limit - d['n']
            d['n'] += 1
            return True, limit - d['n']


QUOTA = Quota()


# ------------------------------------------------------------------ Handler

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = '%s-web' % BRAND['install']['db_name']

    data = None  # DataLayer
    libs = None  # LibsLayer

    # ---- 基础工具
    def log_message(self, fmt, *args):
        if os.environ.get('QUIET'):
            return
        sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))

    def send_json(self, obj, code=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_text(self, txt, code=200, ctype='text/plain; charset=utf-8'):
        body = txt.encode('utf-8') if isinstance(txt, str) else txt
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return self.rfile.read(n) if n else b''

    def client_ip(self):
        return (self.headers.get('X-Forwarded-For') or '').split(',')[0].strip() \
            or self.client_address[0]

    def bearer(self):
        a = self.headers.get('Authorization') or ''
        if a.lower().startswith('bearer '):
            return a[7:].strip()
        return ''

    # ---- 路由
    def do_OPTIONS(self):  # noqa: N802
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):  # noqa: N802
        self.route('GET')

    def do_POST(self):  # noqa: N802
        self.route('POST')

    def route(self, method):
        u = urllib.parse.urlparse(self.path)
        p = u.path
        q = urllib.parse.parse_qs(u.query)

        try:
            if p.startswith('/api/appdb2/'):
                return self.api_appdb(p[len('/api/appdb2/'):], q)
            # 工具清单（给 agent / 前端看）
            if p in ('/api/tools', '/api/tools/'):
                return self.send_json({'tools': public_tools(AUTH), 'auth': AUTH})
            if p in ('/api/call', '/api/call/') and method == 'POST':
                return self.api_call()
            # 免登录试查（非 open 模式下按 IP 计日配额）
            if p in ('/api/trial', '/api/trial/') and method == 'POST':
                return self.api_trial()
            # 手机号验证码登录签发 Key（仅 phone 模式）
            if p.startswith('/api/key/'):
                if AUTH != 'phone' or method != 'POST':
                    return self.send_json(
                        {'error': 'phone login disabled',
                         'error_description': '当前鉴权模式为 %s，不提供手机号登录。' % AUTH}, 404)
                return self.api_key(p.rsplit('/', 1)[1])
            return self.static(p)
        except BrokenPipeError:
            return
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            return self.send_json({'error': str(e)}, 500)

    # ---- 静态资源
    def static(self, p):
        if p.endswith('/'):
            p += 'index.html'
        rel = urllib.parse.unquote(p.lstrip('/'))
        if '..' in rel.split('/'):
            return self.send_text('forbidden', 403)
        fp = os.path.join(DIST, rel)
        if os.path.isdir(fp):
            fp = os.path.join(fp, 'index.html')
        if not os.path.isfile(fp):
            # 目录页无 index.html 时回落到单页
            alt = os.path.join(DIST, rel.rstrip('/') + '.html')
            if os.path.isfile(alt):
                fp = alt
            else:
                return self.send_text('404 Not Found: %s' % p, 404)
        ext = os.path.splitext(fp)[1].lower()
        with open(fp, 'rb') as f:
            body = f.read()
        self.send_response(200)
        self.send_header('Content-Type', MIME.get(ext, 'application/octet-stream'))
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'public, max-age=300')
        self.end_headers()
        self.wfile.write(body)

    # ---- App 库数据接口
    def api_appdb(self, sub, q):
        def one(k, d=None):
            v = q.get(k)
            return v[0] if v else d

        if sub == 'home':
            return self.send_json(self.data.home())
        if sub == 'list':
            f = {
                'limit': int(one('limit', 30) or 30),
                'offset': int(one('offset', 0) or 0),
                'category': one('category'),
                'store': one('store'),
                'q': one('q'),
                'rev_min': one('rev_min'),
                'rev_max': one('rev_max'),
                'age_max_days': one('age_max_days'),
                'ads': one('ads'),
                'small_team': one('small_team'),
                'sort': one('sort'),
            }
            return self.send_json(self.data.list_apps(f))
        if sub == 'app':
            key = one('key')
            if not key:
                return self.send_json({'error': 'missing key'}, 400)
            d = self.data.app(key)
            if not d:
                return self.send_json({'error': 'not found'}, 404)
            return self.send_json(d)
        if sub == 'store':
            key = one('key')
            return self.send_json(self.data.store(key) or {'shots': []})
        if sub == 'suggest':
            return self.send_json({'items': self.data.suggest(one('q') or '')})
        if sub == 'board':
            return self.send_json(self.data.board(one('id') or ''))
        if sub.startswith('icon'):
            return self.icon(one('key'))
        if sub == 'ev':
            return self.send_json({'ok': True})
        return self.send_json({'error': 'unknown endpoint'}, 404)

    def icon(self, key):
        """图标代理：与原站一致，直接回图片字节（上游是 Apple / Google 的 CDN）。"""
        if not key:
            return self.send_text('', 404)
        a = self.data.app(key)
        url = (a or {}).get('icon')
        if not url:
            return self.send_text('', 404)
        cache = os.path.join(ROOT, 'data', 'icon_cache')
        os.makedirs(cache, exist_ok=True)
        h = hashlib.sha1(url.encode()).hexdigest()[:16]
        fp = os.path.join(cache, h)
        if not os.path.exists(fp):
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req, timeout=15) as r:
                    data = r.read()
                    ctype = r.headers.get('Content-Type') or 'image/jpeg'
                with open(fp + '.meta', 'w') as f:
                    f.write(ctype)
                with open(fp, 'wb') as f:
                    f.write(data)
            except Exception:  # noqa: BLE001
                return self.send_text('', 404)
        try:
            with open(fp, 'rb') as f:
                body = f.read()
            ctype = 'image/jpeg'
            if os.path.exists(fp + '.meta'):
                with open(fp + '.meta') as f:
                    ctype = f.read().strip()
        except OSError:
            return self.send_text('', 404)
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'public, max-age=86400')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(body)

    # ---- 工具调用（open 模式无鉴权、无配额、无营销文案）
    def _dispatch(self, allow):
        """解析 {tool, args} 并执行。allow 是允许的工具集合。"""
        try:
            body = json.loads(self.read_body() or b'{}')
        except Exception:  # noqa: BLE001
            return self.send_json({'error': 'bad json'}, 400)
        tool = body.get('tool') or ''
        args = body.get('args') or {}
        if tool not in TOOL_NAMES:
            return self.send_text('未知工具：%s。可用工具：%s'
                                  % (tool, '、'.join(TOOL_NAMES)), 404)
        if tool not in allow:
            return self.send_text('工具 %s 需要 %s。' % (tool, KEY_ENV), 403)
        try:
            return self.send_text(call_tool(tool, args, self.data, BRAND, self.libs))
        except Exception as e:  # noqa: BLE001
            return self.send_text('调用失败：%s' % e)

    def api_trial(self):
        # 免登录试查；open 模式下与 /api/call 等价
        if AUTH != 'open':
            ok, _ = QUOTA.hit('trial:' + self.client_ip(), TRIAL_DAILY)
            if not ok:
                return self.send_text('今日额度已用完（每 IP 每天 %d 次）。' % TRIAL_DAILY, 429)
        return self._dispatch(OPEN_TOOLS)

    def api_call(self):
        if AUTH == 'open':
            return self._dispatch(OPEN_TOOLS)
        key = self.bearer()
        if not key or key not in load_keys():
            return self.send_json(
                {'error': 'unauthorized',
                 'error_description': '需要有效的 %s。' % KEY_ENV},
                401,
                {'WWW-Authenticate': 'Bearer realm="%s"' % BRAND['install']['db_name']},
            )
        ok, _ = QUOTA.hit('key:' + key, KEY_DAILY)
        if not ok:
            return self.send_text('今日额度已用完（每个 Key 每天 %d 次）。' % KEY_DAILY, 429)
        return self._dispatch(set(TOOL_NAMES))

    # ---- 登录签发 Key（仅 phone 模式）
    def api_key(self, action):
        import random
        try:
            body = json.loads(self.read_body() or b'{}')
        except Exception:  # noqa: BLE001
            return self.send_json({'error': 'bad json'}, 400)
        phone = re.sub(r'\D', '', str(body.get('phone') or ''))
        if len(phone) < 6:
            return self.send_json({'error': '请输入手机号'}, 400)

        codes_path = os.path.join(ROOT, 'data', 'codes.json')
        codes = {}
        if os.path.exists(codes_path):
            try:
                with open(codes_path, encoding='utf-8') as f:
                    codes = json.load(f)
            except Exception:  # noqa: BLE001
                codes = {}

        if action == 'send':
            code = '%06d' % random.randint(0, 999999)
            codes[phone] = {'code': code, 't': int(time.time())}
            with open(codes_path, 'w', encoding='utf-8') as f:
                json.dump(codes, f)
            # 演示环境：直接回显验证码。生产接入短信网关后去掉 demo_code。
            return self.send_json({'ok': True, 'demo_code': code})

        code = str(body.get('code') or '').strip()
        rec = codes.get(phone)
        if not rec or rec['code'] != code:
            return self.send_json({'error': '验证码不对'}, 401)
        keys = load_keys()
        k = new_key()
        keys[k] = {'phone': phone, 'created': int(time.time()),
                   'url': '%s/api/call' % BRAND['site']['origin']}
        save_keys(keys)
        return self.send_json({'ok': True, 'url': keys[k]['url'], 'key': k})


def check_db(db_path):
    """起服务前先确认库可用，缺库时给可操作的指引而不是抛 traceback。

    sqlite3.connect 对不存在的路径会自动建一个空库，所以必须先查文件存在性；
    建出空库再报「no such table」会让人以为库坏了，实际是压根没拿到数据。
    """
    if not os.path.exists(db_path):
        print('找不到数据库：%s\n' % db_path, file=sys.stderr)
        print('data/*.db 不在版本库里（40MB 量级二进制，见 .gitignore）。三选一：', file=sys.stderr)
        print('  1. 自备 data/%s.db' % BRAND['install']['db_name'], file=sys.stderr)
        print('  2. 从底料重建。底料（data/raw/）同样不在版本库里，要分两路补：', file=sys.stderr)
        print('     a) 自采部分：node collector/collect.mjs --source all'
              '（采公开源到 data/raw/self/）', file=sys.stderr)
        print('        然后 python3 scripts/imp_self.py 导入 6 张自采表', file=sys.stderr)
        print('     b) 其余垂类库：python3 scripts/build_db.py && build_libs.py'
              ' && imp_plays.py && build_waves.py && build_notebooks.py', file=sys.stderr)
        print('        （b 的底料来源与版权见 docs/DATA_PROVENANCE.md；抓取脚本 scripts/fetch_*.py 在仓库里）',
              file=sys.stderr)
        print('  3. 只用线上服务：%s tools / call ...（不起 serve）'
              % BRAND['install']['tool_name'], file=sys.stderr)
        return False
    try:
        con = sqlite3.connect('file:%s?mode=ro' % db_path, uri=True)
        try:
            tables = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.Error as e:
        print('数据库打不开：%s（%s）' % (db_path, e), file=sys.stderr)
        return False
    missing = [t for t in ('apps', 'categories', 'meta') if t not in tables]
    if missing:
        print('数据库 %s 缺表：%s' % (db_path, '、'.join(missing)), file=sys.stderr)
        print('这份库不完整，按上面第 2 条重建。', file=sys.stderr)
        return False
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8787)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--db', default=DB_PATH)
    args = ap.parse_args()

    if not check_db(args.db):
        return 2

    Handler.data = DataLayer(args.db)
    Handler.libs = LibsLayer(args.db)
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print('%s 已启动 → http://%s:%d' % (BRAND['brand']['name'], args.host, args.port))
    print('  数据：%d 个 App / %d 个品类' % (Handler.data.count_apps(), Handler.data.count_cats()))
    ov = Handler.libs.overview()
    print('  垂类库：' + ' · '.join('%s %d' % (k, v) for k, v in ov.items() if v))
    print('  工具：%d 个（鉴权模式 %s，开放 %d）'
          % (len(TOOL_NAMES), AUTH, len(OPEN_TOOLS)))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止')


if __name__ == '__main__':
    sys.exit(main() or 0)
