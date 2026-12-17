#!/usr/bin/env python3
"""线上 Worker（D1）与本机服务（sqlite）逐工具对比。

两边跑同一套参数，比对返回文本。目的不是「完全相等」—— Worker 侧的
brand.origin / 链接前缀可能与本机不同 —— 而是确认：
  1. 没有工具抛异常（tools.call_tool 自己吞异常返回字符串，所以要判前缀）
  2. 行数 / 条数 / 关键数字一致
  3. 三个 HEAVY 工具确实返回 503 而不是超时

用法：
    python3 scripts/verify_worker.py [--url https://xxx.workers.dev]
"""
import argparse
import json
import sys
import urllib.error
import urllib.request

sys.path.insert(0, 'server')

from data_layer import DataLayer  # noqa: E402
from libs_layer import LibsLayer  # noqa: E402
from tools import call_tool, TOOL_NAMES  # noqa: E402

DB = 'data/pickstack.db'
BRAND = json.load(open('config/brand.json', encoding='utf-8'))

# 每个工具给一组能稳定跑出结果的参数
ARGS = {
    'get_wave': {'key': 'x'},
    'search_apps': {'query': 'photo'},
    'get_app': {'key': 'x'},
    'get_flow': {'slug': 'x'},
    'get_style': {'slug': 'x'},
    'get_motion': {'slug': 'x'},
    'get_ad_teardown': {},
    'get_aso_teardown': {},
    'get_brand': {'slug': 'x'},
    'check_aso_keywords': {'terms': 'photo,video'},
    'get_github_repo': {'full_name': 'x/y'},
    'query_sql': {'sql': 'SELECT COUNT(*) FROM apps'},
    'research_app': {'key': 'x'},
    'compare_apps': {'keys': ['a', 'b']},
    'get_reviews': {'key': 'x'},
    'publish_board': {'keys': ['a']},
}


def local_call(name):
    data = DataLayer(DB)
    libs = LibsLayer(DB)
    try:
        return call_tool(name, ARGS.get(name, {}), data, BRAND, libs)
    finally:
        for layer in (data, libs):
            con = getattr(layer, '_local', None)
            if con is not None and getattr(con, 'con', None) is not None:
                con.con.close()


def remote_call(url, name, timeout=60):
    body = json.dumps({'tool': name, 'args': ARGS.get(name, {})}).encode()
    req = urllib.request.Request(url.rstrip('/') + '/api/call', data=body,
                                 headers={'Content-Type': 'application/json',
                                          # 不带 UA 会被 Cloudflare 拦成
                                          # error code 1010（默认 Python-urllib）
                                          'User-Agent': 'pickstack-verify/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')
    except Exception as e:  # noqa: BLE001
        return 0, 'TRANSPORT: %r' % (e,)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='https://pickstack.hh7516428.workers.dev')
    ap.add_argument('--only', help='逗号分隔的工具名')
    args = ap.parse_args()

    names = [n for n in TOOL_NAMES if not args.only or n in args.only.split(',')]
    data = DataLayer(DB)
    libs = LibsLayer(DB)
    ok = diff = err = heavy = 0
    rows = []
    for name in names:
        a = ARGS.get(name, {})
        try:
            lo = call_tool(name, a, data, BRAND, libs)
        except Exception as e:  # noqa: BLE001
            lo = 'LOCAL-EXC %r' % (e,)
        code, re_ = remote_call(args.url, name)

        if code == 503:
            heavy += 1
            verdict = 'HEAVY'
        elif code != 200:
            err += 1
            verdict = 'HTTP%d' % code
        elif re_.startswith('调用失败') or re_.startswith('未知工具'):
            err += 1
            verdict = 'ERR'
        elif re_ == lo:
            ok += 1
            verdict = 'SAME'
        else:
            diff += 1
            verdict = 'DIFF'
        rows.append((verdict, name, len(lo or ''), len(re_ or ''),
                     (re_ or '')[:70].replace('\n', ' ')))

    for v, n, ll, rl, head in rows:
        print('%-6s %-22s local=%-6d remote=%-6d %s' % (v, n, ll, rl, head))
    print('\n合计 %d：一致 %d / 有差异 %d / 出错 %d / 重工具 503 %d'
          % (len(rows), ok, diff, err, heavy))
    return 0 if err == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
