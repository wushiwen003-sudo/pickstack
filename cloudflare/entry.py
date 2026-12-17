"""Cloudflare Worker 入口：把 40 个工具搬到 D1 上跑。

架构
----
tools.py（2031 行）全靠 `libs.q()` / `data.q()` 同步访问数据。Worker 里
D1 只能 await，所以走 JSPI：把异步 D1 调用包成 Python 侧可同步调用的函数
（见 d1_sync.make_sync_query），40 个工具的代码一行都不用改。

为什么不用 JS 重写
------------------
1. tools.py 是 2031 行、40 个工具、两套 layer，改写成 JS 等于重写一遍业务。
2. CPU 预算比想象的宽：官方文档明确「Waiting on network requests — such as
   fetch() calls, KV reads, or database queries — does not count toward CPU
   time」，所以 D1 往返完全不占 10 ms。

关于 CPU 上限的实测结论（推翻早先判断）
--------------------------------------
本机量到 ask_anything 103 ms / research_app 42 ms / query_sql 15 ms，于是
早先把它们放进 HEAVY 集合、直接返 503 让调用方回落到本机。线上实测证明
这是过度保守 —— 就算按最坏参数跑（ask_anything 全库正则 scope=all、
query_sql 拉 2923 行全表 273 KB），三个都正常返回，没有触发 1102：

    ask_anything  2.7 s  24 KB
    research_app  2.4 s   2 KB
    query_sql     2.9 s 273 KB

原因有两个：本机量的是墙钟时间（含 sqlite 读盘），而 Worker 的 CPU 计时
不含 D1 等待；纯 Python 计算在 Pyodide 里比本机 CPython 慢，但没到 10 ms
量级。所以 HEAVY 集合已清空，40 个工具全部可用。

遗留的调试端点
--------------
`/api/_debug` 逐项自检、`/api/_heavy?tool=...` 绕过门禁量重工具。都是排查
1101 时加的，保留着比删掉好 —— 下次改 d1_sync 再踩坑时能省一轮部署。
"""
import json
import sys
import os
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'server'))

from workers import WorkerEntrypoint, Response  # noqa: E402

from d1_layer import D1Layer  # noqa: E402
from d1_sync import make_sync_query  # noqa: E402
from libs_layer import LibsLayer  # noqa: E402
from data_layer import DataLayer  # noqa: E402
from tools import call_tool, public_tools, TOOL_NAMES  # noqa: E402
from brand_const import BRAND  # noqa: E402

# 保留常量名（_heavy 端点和外部脚本还在引用），但已清空：实测三个都能跑
HEAVY = set()

AUTH = (BRAND.get('auth') or {}).get('mode', 'open')


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        # 整个请求体都包在 try 里：早先 backend 构造写在 try 外，任何异常都
        # 直接逃逸成 1101（Worker threw an exception），看不到 traceback。
        try:
            url = request.url
            path = url.split('//', 1)[-1].split('/', 1)[-1].split('?')[0]
            path = '/' + path if not path.startswith('/') else path

            # ?debug 用来定位 1101：把完整 traceback 回给调用方
            if path == '/api/_debug':
                return await self._debug()

            # 绕过 HEAVY 门禁实测重工具：能跑通说明 10 ms CPU 够用，
            # 超限会由运行时抛 1102 而不是我们自己的 503
            if path == '/api/_heavy':
                return await self._heavy(request)

            # D1 绑定 + JSPI 同步查询函数（d1_sync.make_sync_query）
            backend = D1Layer(self.env.DB, make_sync_query(self.env.DB))
            data = DataLayer(backend=backend)
            libs = LibsLayer(backend=backend)

            if path in ('/api/tools', '/api/tools/'):
                return self._json({'tools': public_tools(AUTH), 'auth': AUTH})

            if path in ('/api/call', '/api/call/') and request.method == 'POST':
                return await self._call(request, data, libs)

            if path.startswith('/api/appdb2/'):
                return self._appdb(path[len('/api/appdb2/'):], url, data)

            return Response('Pickstack Worker. See /api/tools', status=200)
        except Exception as e:  # noqa: BLE001
            return self._json({'error': str(e), 'trace': traceback.format_exc()}, 500)

    async def _debug(self):
        """逐项自检，返回每一步的真实结果。"""
        import pyodide
        out = {
            'pyodide': getattr(pyodide, '__version__', '?'),
            'python': sys.version,
            'has_db': bool(self.env.DB),
            'modules': sorted(k for k in sys.modules
                              if k in ('tools', 'libs_layer', 'data_layer',
                                       'd1_layer', 'd1_sync', 'brand_const', 'workers')),
        }
        steps = {}

        def step(name, fn):
            try:
                steps[name] = {'ok': True, 'value': fn()}
            except Exception as e:  # noqa: BLE001
                steps[name] = {'ok': False, 'error': repr(e),
                               'trace': traceback.format_exc()[-1200:]}

        step('d1_ping', lambda: D1Layer(self.env.DB, make_sync_query(self.env.DB))
             .q('SELECT 1 AS x'))
        step('d1_tables', lambda: D1Layer(self.env.DB, make_sync_query(self.env.DB))
             .q("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"))
        step('apps_count', lambda: DataLayer(backend=D1Layer(
             self.env.DB, make_sync_query(self.env.DB))).q1('SELECT COUNT(*) FROM apps'))
        step('tools', lambda: len(public_tools(AUTH)))
        out['steps'] = steps
        return self._json(out)

    async def _heavy(self, request):
        """按最坏参数实跑一个工具，量 Python 侧真实耗时（不含 D1 等待）。

        HEAVY 门禁已清空，这个端点留着当回归探针：改完 d1_sync / d1_layer
        后跑一遍，能立刻看出是不是又把 10 ms CPU 打爆了（超限是 1102，
        不是这里的 200）。
        """
        from urllib.parse import unquote_plus
        tool = ''
        if '?' in request.url:
            for kv in request.url.split('?', 1)[1].split('&'):
                if kv.startswith('tool='):
                    tool = unquote_plus(kv.split('=', 1)[1])
        if tool not in TOOL_NAMES:
            return self._json({'error': 'unknown tool', 'tool': tool}, 400)

        backend = D1Layer(self.env.DB, make_sync_query(self.env.DB))
        data = DataLayer(backend=backend)
        libs = LibsLayer(backend=backend)
        # 最坏情况参数：ask_anything 全库正则、query_sql 拉全表
        args = {
            'ask_anything': {'action': 'grep', 'pattern': 'a', 'scope': 'all'},
            'query_sql': {'sql': 'SELECT * FROM apps'},
            'research_app': {'key': 'ios_544007664'},
        }.get(tool, {})
        try:
            t0 = time.perf_counter()
            txt = call_tool(tool, args, data, BRAND, libs)
            dt = time.perf_counter() - t0
        except Exception as e:  # noqa: BLE001
            return self._json({'tool': tool, 'ok': False,
                               'trace': traceback.format_exc()}, 500)
        return self._json({'tool': tool, 'ok': True, 'sec': round(dt, 3),
                           'len': len(txt), 'head': txt[:300]})

    # ---- 工具调用
    async def _call(self, request, data, libs):
        try:
            body = json.loads(await request.text() or '{}')
        except Exception:  # noqa: BLE001
            return self._json({'error': 'bad json'}, 400)
        tool = body.get('tool') or ''
        args = body.get('args') or {}
        if tool not in TOOL_NAMES:
            return Response('未知工具：%s' % tool, status=404,
                            headers={'Content-Type': 'text/plain; charset=utf-8'})
        if tool in HEAVY:
            return Response(
                '%s 是重查询（本机实测超 10 ms CPU），免费版 Worker 跑不动。'
                '请用本机服务，或升 Workers Paid 后调高 cpu_ms。' % tool,
                status=503, headers={'Content-Type': 'text/plain; charset=utf-8'})
        try:
            txt = call_tool(tool, args, data, BRAND, libs)
        except Exception as e:  # noqa: BLE001
            return Response('调用失败：%s' % e, status=500,
                            headers={'Content-Type': 'text/plain; charset=utf-8'})
        return Response(txt, headers={'Content-Type': 'text/plain; charset=utf-8'})

    # ---- App 库接口（appdb2.js 用）
    def _appdb(self, sub, url, data):
        qs = {}
        if '?' in url:
            for kv in url.split('?', 1)[1].split('&'):
                if '=' in kv:
                    k, v = kv.split('=', 1)
                    from urllib.parse import unquote_plus
                    qs[k] = unquote_plus(v)

        def one(k, d=None):
            return qs.get(k, d)

        if sub == 'home':
            return self._json(data.home())
        if sub == 'list':
            return self._json(data.list_apps({
                'limit': int(one('limit', 30) or 30),
                'offset': int(one('offset', 0) or 0),
                'category': one('category'), 'store': one('store'), 'q': one('q'),
                'rev_min': one('rev_min'), 'rev_max': one('rev_max'),
                'age_max_days': one('age_max_days'), 'ads': one('ads'),
                'small_team': one('small_team'), 'sort': one('sort'),
            }))
        if sub == 'app':
            d = data.app(one('key') or '')
            return self._json(d or {'error': 'not found'}, 200 if d else 404)
        if sub == 'store':
            return self._json(data.store(one('key') or '') or {'shots': []})
        if sub == 'suggest':
            return self._json({'items': data.suggest(one('q') or '')})
        if sub == 'board':
            return self._json(data.board(one('id') or ''))
        if sub == 'ev':
            return self._json({'ok': True})
        return self._json({'error': 'unknown endpoint'}, 404)

    def _json(self, obj, code=200):
        return Response(json.dumps(obj, ensure_ascii=False, default=str), status=code,
                        headers={'Content-Type': 'application/json; charset=utf-8',
                                 'Access-Control-Allow-Origin': '*'})
