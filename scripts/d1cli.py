#!/usr/bin/env python3
"""cf d1 query 的薄封装 —— 供 sync_d1.py / 校验脚本复用。

为什么不直接 subprocess + json.loads
------------------------------------
`cf d1 query` 的输出是「一个 JSON 数组，数组里一个对象」，stdout 和 stderr
都可能带这份 JSON（实测 2>&1 重定向时两边都有），而且命令行参数里的 `[` / `{`
会出现在提示文本里。所以解析必须：

1. 从第一个 `[` 开始，用 raw_decode 只解**第一个** JSON 值（后面可能还跟着
   进度条 / 提示行，json.loads 会报 Extra data）。
2. 失败时把原文头尾一起吐出来 —— 只报「parse fail」定位不到是 SQL 错了还是
   输出格式变了。

写操作一律走 `--dry-run` 先验，正式执行才去掉。
"""
import json
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CF = os.path.join(ROOT, 'node_modules', '.bin', 'cf')
DB_ID = 'ca0a06e5-7d1b-4c1a-8cf0-f9ce4db7882e'


def _run(args):
    p = subprocess.run([CF] + args, capture_output=True, text=True, cwd=ROOT)
    return p


def parse(t):
    """从 cf 的混合输出里抠出第一个 JSON 值。"""
    i = t.find('[')
    if i < 0:
        raise RuntimeError('cf 输出里没有 JSON：%r' % t[:600])
    try:
        return json.JSONDecoder().raw_decode(t[i:])[0]
    except Exception as e:  # noqa: BLE001
        raise RuntimeError('JSON 解析失败（%s），原文：%r' % (e, t[:600]))


def rows(sql, db=DB_ID, quiet=True):
    """跑一条查询，返回 results 数组。"""
    args = ['d1', 'query', db, '--sql', sql]
    if quiet:
        args.append('--quiet')
    p = _run(args)
    t = (p.stdout or '') + '\n' + (p.stderr or '')
    if p.returncode != 0:
        raise RuntimeError('cf d1 query 失败（exit=%d）：%s\n%s'
                           % (p.returncode, sql[:200], t[-800:]))
    d = parse(t)
    if isinstance(d, list):
        d = d[0] if d else {}
    if not d.get('success', True):
        raise RuntimeError('D1 报失败：%s' % json.dumps(d, ensure_ascii=False)[:800])
    return d.get('results', [])


def batch(stmts, db=DB_ID, dry_run=False, quiet=True):
    """跑一批语句（每个元素是 sql 字符串或 {'sql':..,'params':[..]}）。

    走 `--body` 传原始 JSON：--batch 参数在命令行上拼接大 JSON 会撞 ARG_MAX，
    而我们一批可能有几十条 INSERT。
    """
    if not stmts:
        return []
    norm = [s if isinstance(s, dict) else {'sql': s} for s in stmts]
    body = json.dumps({'batch': norm}, ensure_ascii=False)
    args = ['d1', 'query', db, '--body', body]
    if quiet:
        args.append('--quiet')
    if dry_run:
        args.append('--dry-run')
    p = _run(args)
    t = (p.stdout or '') + '\n' + (p.stderr or '')
    if p.returncode != 0:
        raise RuntimeError('cf d1 batch 失败（exit=%d）：%s' % (p.returncode, t[-1200:]))
    try:
        return parse(t)
    except Exception:  # noqa: BLE001
        return [{'raw': t[-1200:]}]


def tables(db=DB_ID):
    """D1 里的业务表名（排除 _cf_KV / _t 这类 Cloudflare 内部表）。"""
    rs = rows("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name", db)
    return [r['name'] for r in rs if not r['name'].startswith('_')]


def schema(db=DB_ID):
    """{表名: 建表语句}。"""
    rs = rows("SELECT name, sql FROM sqlite_master WHERE type='table'", db)
    return {r['name']: r['sql'] for r in rs if r.get('sql')}


if __name__ == '__main__':
    print('D1 表：', tables())
