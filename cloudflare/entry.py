"""Cloudflare Worker 入口：把 40 个工具搬到 D1 上跑。

架构
----
tools.py（2031 行）全靠 `libs.q()` / `data.q()` 同步访问数据。Worker 里
D1 只能 await，所以走 JSPI：JS 侧把异步查询包成一个可在 Python 里同步
调用的函数（见 d1_layer.D1Layer 的 sync_query 参数），40 个工具的代码
一行都不用改。

为什么不用 JS 重写
------------------
实测本机耗时：37/40 个工具 1-8 ms，但 ask_anything 103 ms、
research_app 42 ms、query_sql 15 ms —— 后三个超免费版 10 ms CPU 上限。
另外 CPU 时间**不含 D1 等待**（官方文档明确），所以 DB 查询本身不占
预算，真正的风险是 Pyodide 解释器开销。HEAVY 集合里的工具在 Worker 上
直接返回提示，让调用方回落到本机服务（具名隧道）。
"""
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))

from workers import WorkerEntrypoint, Response  # noqa: E402

from d1_layer import D1Layer  # noqa: E402
from libs_layer import LibsLayer  # noqa: E402
from data_layer import DataLayer  # noqa: E402
from tools import call_tool, public_tools, TOOL_NAMES  # noqa: E402

# 这三个本机实测超 10 ms CPU，免费版跑不动（Workers Paid 才能调高上限）
HEAVY = {'ask_anything', 'research_app', 'query_sql'}

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..',
                       'config', 'brand.json'), encoding='utf-8') as _f:
    BRAND = json.load(_f)
AUTH = (BRAND.get('auth') or {}).get('mode', 'open')


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        url = request.url
        path = url.split('//', 1)[-1].split('/', 1)[-1].split('?')[0]
        path = '/' + path if not path.startswith('/') else path

        # D1 绑定 + JSPI 同步查询函数（由 JS 侧注入，见 wrangler.jsonc 的 js_glue）
        backend = D1Layer(self.env.DB, self.env.d1Sync)
        data = DataLayer(backend=backend)
        libs = LibsLayer(backend=backend)

        try:
            if path in ('/api/tools', '/api/tools/'):
                return self._json({'tools': public_tools(AUTH), 'auth': AUTH})

            if path in ('/api/call', '/api/call/') and request.method == 'POST':
                return await self._call(request, data, libs)

            if path.startswith('/api/appdb2/'):
                return self._appdb(path[len('/api/appdb2/'):], url, data)

            return Response('Pickstack Worker. See /api/tools', status=200)
        except Exception as e:  # noqa: BLE001
            return self._json({'error': str(e)}, 500)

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
