#!/usr/bin/env python3
"""{BRAND} CLI —— 零依赖（仅 Python 3 标准库）。

子命令：
  tools                 列出全部工具与权限
  call TOOL [JSON]      调一个工具（有 Key 走全量，无 Key 走免登录试查）
  query SQL             对全部库跑只读 SQL
  login                 手机号验证码登录（当前版本不支持）
  key                   查看 / 设置 / 清除本地 Key
  whoami                看当前 Key 状态与剩余额度
  install               打印装 Skill 的一句话提示词
  serve                 本地起一个服务（静态站 + API）
  doctor                自检：网络 / Key / 服务端 / 依赖

品牌全部来自 config/brand.json —— 换品牌只需改那一个文件。
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
sys.path.insert(0, os.path.join(ROOT, 'server'))

try:
    from brand import (B, BRAND, SITE, INSTALL, STATS, SLUG, TOOL, ORIGIN,
                       API_ORIGIN, KEY_ENV, KEY_FILE, REPO)
except ImportError:  # 独立分发时没有 brand.py，退回内置默认
    B = {}
    BRAND = {'name': 'Pickstack', 'name_zh': '值得做'}
    SITE = {'origin': 'https://pickstack-web.hh7516428.workers.dev',
            'domain': 'pickstack-web.hh7516428.workers.dev'}
    INSTALL = {'key_env': 'PICKSTACK_API_KEY', 'key_file': '~/.config/pickstack/key',
               'key_prefix': 'wt_', 'skill_repo': 'wushiwen003-sudo/pickstack',
               'db_name': 'pickstack', 'tool_name': 'pickstack'}
    STATS = {'apps': '52.5 万', 'reviews': '1,241 万'}
    SLUG = 'pickstack'
    TOOL = 'pickstack'
    ORIGIN = 'https://pickstack-web.hh7516428.workers.dev'
    # API 与静态站分域部署：/api/* 只在 Worker 上，静态站没有。
    # 独立分发时没有 brand.py，这两个地址必须在这里跟上部署拓扑，
    # 否则 `pickstack call` 会打到静态站并 404。
    API_ORIGIN = 'https://pickstack.hh7516428.workers.dev'
    KEY_ENV = 'PICKSTACK_API_KEY'
    KEY_FILE = '~/.config/pickstack/key'
    REPO = 'wushiwen003-sudo/pickstack'

NAME = BRAND['name']
KEY_PREFIX = INSTALL.get('key_prefix', 'wt_')
INSTALL_CMD = INSTALL.get('install_cmd') or 'npx skills add %s' % REPO
UA = '%s-cli/1.0' % SLUG
# 鉴权模式：open 时不需要 Key，login/key/whoami 三个子命令不注册
AUTH = (B.get('auth') or {}).get('mode', 'open') if isinstance(B, dict) else 'open'

# 站点地址可覆盖：环境变量 <SLUG>_ORIGIN（如 PICKSTACK_ORIGIN=http://127.0.0.1:8787）
# 或全局参数 --origin。serve 起本地服务后用它自检 / 调工具。
ORIGIN_ENV = '%s_ORIGIN' % SLUG.upper()
API_ORIGIN_ENV = '%s_API_ORIGIN' % SLUG.upper()


def set_origin(o, api=None):
    """覆盖站点 / API 地址（去掉末尾斜杠）。

    分域部署时两者不同：站点给静态页，API 给 /api/*。只给一个（--origin 或
    PICKSTACK_ORIGIN）时 API 也跟着走同一个地址 —— 那是同域部署或本机
    serve 的场景。PICKSTACK_API_ORIGIN 可以单独把 API 指到别处。
    """
    global ORIGIN, API_ORIGIN
    if o:
        ORIGIN = o.rstrip('/')
        API_ORIGIN = ORIGIN
    if api:
        API_ORIGIN = api.rstrip('/')
    return ORIGIN


def api_base():
    return API_ORIGIN


# ------------------------------------------------------------------ Key 管理

def key_path():
    return os.path.expanduser(KEY_FILE)


def read_key():
    """按优先级取 Key：环境变量 > 本地文件。"""
    k = os.environ.get(KEY_ENV)
    if k:
        return k.strip(), 'env'
    p = key_path()
    if os.path.exists(p):
        try:
            with open(p, encoding='utf-8') as f:
                return f.read().strip(), 'file'
        except OSError:
            return None, None
    return None, None


def write_key(k):
    p = key_path()
    d = os.path.dirname(p)
    os.makedirs(d, mode=0o700, exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        f.write(k.strip() + '\n')
    os.chmod(p, 0o600)
    return p


def clear_key():
    p = key_path()
    if os.path.exists(p):
        os.remove(p)
        return True
    return False


def mask(k):
    if not k or len(k) < 12:
        return '***'
    return k[:6] + '…' + k[-4:]


def effective_key(explicit=None):
    """本次调用实际要用的 Key。

    open 模式下服务端不校验鉴权，本地残留的 Key（调试遗留 / 从 key 模式切过来）
    一律不发：多带一个无意义的 Bearer 头，还会让 doctor 显示「已配置 Key」，
    与「无鉴权」自相矛盾。只有显式 `--key` 才照发，方便调试服务端 key 模式。
    """
    if explicit:
        return explicit, 'flag'
    if AUTH == 'open':
        return None, None
    return read_key()


# ------------------------------------------------------------------ HTTP

def http(path, payload=None, key=None, timeout=90):
    # /api/* 只在 API 服务上；分域部署时静态站没有这些路径
    if path.startswith('http'):
        url = path
    elif path.startswith('/api/'):
        url = API_ORIGIN + path
    else:
        url = ORIGIN + path
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    headers = {'User-Agent': UA, 'Accept': 'application/json'}
    if data:
        headers['Content-Type'] = 'application/json'
    if key:
        headers['Authorization'] = 'Bearer ' + key
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method='POST' if data else 'GET')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')
    except Exception as e:  # noqa: BLE001
        return 0, str(e)


def post_tool(tool, args, key=None):
    """工具调用统一走 REST：POST /api/call，响应是 text/plain 纯文本。"""
    return http('/api/call', {'tool': tool, 'args': args}, key=key)


def tool_text(code, body):
    """把一次工具调用的响应统一成 (状态码, 文本)。

    /api/call 直接回纯文本，没有信封；非 200 也原样回给调用方自己判断。
    """
    return code, body


# ------------------------------------------------------------------ 子命令

def cmd_tools(a):
    try:
        from mcp_tools import TOOLS, KEY_ONLY, public_tools
    except ImportError:
        try:
            from tools import TOOLS, KEY_ONLY, public_tools
        except ImportError:
            return _remote_tools()
    shown = public_tools(AUTH)
    if AUTH == 'open':
        print('%s · %d 个工具（全部无鉴权开放）' % (NAME, len(shown)))
        print()
        for t in shown:
            print('  %-22s %s' % (t['name'], t['description'][:70]))
    else:
        print('%s · %d 个工具（试查开放 %d，需 Key %d）'
              % (NAME, len(shown), len(shown) - len(KEY_ONLY), len(KEY_ONLY)))
        print()
        for t in shown:
            perm = '需 Key ' if t['name'] in KEY_ONLY else '试查   '
            print('%s %-22s %s' % (perm, t['name'], t['description'][:70]))
    print('\n用法：%s call <工具名> \'{"参数":"值"}\'' % TOOL)
    return 0


def _remote_tools():
    """本地没有工具定义时，拉 GET /api/tools。"""
    code, body = http('/api/tools')
    if code != 200:
        print('取工具列表失败（HTTP %s）：%s' % (code, body[:200]))
        return 1
    try:
        tools = json.loads(body)['tools']
    except (ValueError, KeyError):
        print('响应解析失败：%s' % body[:200])
        return 1
    for t in tools:
        print('%-22s %s' % (t['name'], t.get('description', '')[:70]))
    return 0


def cmd_call(a):
    try:
        args = json.loads(a.args) if a.args else {}
    except ValueError as e:
        print('参数不是合法 JSON：%s' % e, file=sys.stderr)
        return 2
    k, src = effective_key(a.key)
    code, body = post_tool(a.tool, args, k)
    if code == 0:
        print('连不上 %s：%s' % (API_ORIGIN, body), file=sys.stderr)
        return 1
    code, body = tool_text(code, body)
    sys.stdout.write(body if body.endswith('\n') else body + '\n')
    if code == 401:
        print('\n（Key 无效或已过期。用 `%s key --set` 重新配置。）' % TOOL, file=sys.stderr)
    elif code == 403 and not k:
        print('\n（这个工具需要 Key。用 `%s key --set` 配置。）' % TOOL, file=sys.stderr)
    elif code == 429:
        print('\n（今日免登录额度用完了。配置 Key 可解锁全量。）' % TOOL, file=sys.stderr)
    return 0 if code == 200 else 1


def cmd_query(a):
    k, _ = effective_key()
    if not k and AUTH != 'open':
        print('query 需要 Key。用 `%s key --set` 配置。' % TOOL, file=sys.stderr)
        return 2
    code, body = post_tool('query_sql', {'sql': a.sql}, k)
    if code == 0:
        print('连不上 %s：%s' % (API_ORIGIN, body), file=sys.stderr)
        return 1
    code, body = tool_text(code, body)
    sys.stdout.write(body if body.endswith('\n') else body + '\n')
    if code == 401:
        print('\n（Key 无效或已过期。用 `%s key --set` 重新配置。）' % TOOL, file=sys.stderr)
    return 0 if code == 200 else 1


def cmd_login(a):
    """当前版本不提供手机号登录（服务端已去掉签发 Key 的接口）。"""
    print('当前版本不支持手机号登录。', file=sys.stderr)
    print('如果你已经有 Key，用下面任一方式配置即可：', file=sys.stderr)
    print('  %s key --set %s你的key' % (TOOL, KEY_PREFIX), file=sys.stderr)
    print('  export %s=%s你的key' % (KEY_ENV, KEY_PREFIX), file=sys.stderr)
    return 2


def cmd_key(a):
    if a.clear:
        print('已清除本地 Key。' if clear_key() else '本地没有 Key。')
        return 0
    if a.set:
        p = write_key(a.set)
        print('Key 已写入 %s（%s）' % (p, mask(a.set)))
        return 0
    k, src = read_key()
    if not k:
        print('未配置 Key。')
        print('  方式一：%s key --set %s你的key' % (TOOL, KEY_PREFIX))
        print('  方式二：export %s=%s你的key' % (KEY_ENV, KEY_PREFIX))
        return 1
    print('Key：%s（来源 %s）' % (mask(k), '环境变量 ' + KEY_ENV if src == 'env'
                                  else key_path()))
    return 0


def cmd_whoami(a):
    k, src = read_key()
    if not k:
        print('未登录。免登录试查每天 %s 次。' % B.get('trial', {}).get('daily_free', 20))
        print('当前版本不支持手机号登录；已有 Key 请用 `%s key --set` 配置。' % TOOL)
        return 1
    code, body = http('/api/tools', key=k, timeout=30)
    if code == 0:
        print('连不上 %s：%s' % (API_ORIGIN, body))
        return 1
    if code != 200:
        print('Key 无效或服务端不可达（HTTP %s）：%s' % (code, body[:160]))
        return 1
    print('Key：%s（来源 %s）' % (mask(k), src))
    try:
        j = json.loads(body)
    except ValueError:
        j = {}
    tools = j.get('tools') or []
    print('服务端：%s' % API_ORIGIN)
    print('工具：%d 个（鉴权模式 %s）' % (len(tools), j.get('auth') or AUTH))
    return 0


def cmd_install(a):
    print('把下面这句发给你的 AI（Claude Code / Cursor / Codex / Trae）：')
    print()
    print('  请帮我运行 %s 安装 %s，装好后告诉我现在能帮我做哪些事。' % (INSTALL_CMD, NAME))
    print()
    print('或直接用 CLI：')
    print('  %s tools              # 看有哪些工具' % TOOL)
    if AUTH != 'open':
        print('  %s key --set %s你的key   # 已有 Key 时配置，解锁全量数据'
              % (TOOL, KEY_PREFIX))
    print('  %s call search_flows \'{"flag":"free_trial"}\'' % TOOL)
    return 0


def cmd_serve(a):
    app = os.path.join(ROOT, 'server', 'app.py')
    if not os.path.exists(app):
        print('找不到 server/app.py，CLI 是独立分发的。', file=sys.stderr)
        return 2
    cmd = [sys.executable, app, '--port', str(a.port), '--host', a.host]
    if a.db:
        cmd += ['--db', a.db]
    # 不在这里预打印「启动 …」或环境变量提示：库缺失时 server/app.py 会先做
    # check_db 并给出重建指引，先说「启动」再报错会互相矛盾。成功横幅由 app.py 自己打。
    try:
        return subprocess.call(cmd, cwd=ROOT)
    except KeyboardInterrupt:
        return 0


def cmd_doctor(a):
    ok = True
    print('%s CLI 自检\n' % NAME)
    print('  Python      %s' % sys.version.split()[0])
    print('  站点        %s' % ORIGIN)
    print('  API         %s' % API_ORIGIN)

    k, src = effective_key()
    if AUTH == 'open':
        print('  Key         不需要（无鉴权模式）')
    else:
        print('  Key         %s' % (('%s（%s）' % (mask(k), src)) if k
                                     else '未配置（只能用免登录试查）'))

    t0 = time.time()
    code, body = http('/api/appdb2/home', timeout=20)
    ms = int((time.time() - t0) * 1000)
    if code == 200:
        print('  数据接口    ✓ %d ms' % ms)
    else:
        print('  数据接口    ✗ HTTP %s %s' % (code, body[:80]))
        ok = False

    code, body = http('/api/tools', timeout=20)
    if code == 200:
        try:
            n = len(json.loads(body).get('tools') or [])
            print('  工具列表    ✓ %d 个工具' % n)
        except ValueError:
            print('  工具列表    ✓')
    else:
        print('  工具列表    ✗ HTTP %s %s' % (code, body[:80]))
        ok = False

    code, body = post_tool('list_waves', {}, k)
    if code == 200:
        print('  工具调用    ✓（%s）' % ('无鉴权' if AUTH == 'open' else ('带 Key' if k else '免登录试查')))
    else:
        print('  工具调用    ✗ HTTP %s %s' % (code, body[:80]))
        ok = False
    db = os.path.join(ROOT, 'data', INSTALL.get('db_name', SLUG) + '.db')
    if os.path.exists(db):
        print('  本地库      ✓ %s（%.1f MB）' % (db, os.path.getsize(db) / 1024 / 1024))
    else:
        print('  本地库      – 无（serve 需要它，远程调用不需要）')

    print('\n%s' % ('全部正常。' if ok else '有问题，见上。'))
    return 0 if ok else 1


# ------------------------------------------------------------------ 入口

def main(argv=None):
    ap = argparse.ArgumentParser(prog=TOOL, description='%s（%s）CLI' % (NAME, BRAND['name_zh']))
    ap.add_argument('--api-origin', help='API 地址（默认同 --origin，可用 %s 环境变量）' % API_ORIGIN_ENV)
    ap.add_argument('--origin', help='站点地址（默认 https://%s，可用 %s 环境变量）'
                    % (SITE.get('domain', ''), ORIGIN_ENV))
    sub = ap.add_subparsers(dest='cmd')

    p = sub.add_parser('tools', help='列出全部工具与权限')
    p.set_defaults(fn=cmd_tools)

    p = sub.add_parser('call', help='调一个工具')
    p.add_argument('tool')
    p.add_argument('args', nargs='?', default='{}', help='JSON 参数')
    p.add_argument('--key', help='临时用这个 Key')
    p.set_defaults(fn=cmd_call)

    p = sub.add_parser('query', help='对全部库跑只读 SQL')
    p.add_argument('sql')
    p.set_defaults(fn=cmd_query)

    # 鉴权相关子命令只在 key / phone 模式下注册
    if AUTH != 'open':
        p = sub.add_parser('login', help='手机号验证码登录（当前版本不支持）')
        p.add_argument('phone', nargs='?')
        p.add_argument('--code', help='验证码（不传则交互输入）')
        p.add_argument('--demo', action='store_true',
                       help='演示环境：服务端直接返回验证码时自动用它')
        p.set_defaults(fn=cmd_login)

        p = sub.add_parser('key', help='查看 / 设置 / 清除本地 Key')
        p.add_argument('--set')
        p.add_argument('--clear', action='store_true')
        p.set_defaults(fn=cmd_key)

        p = sub.add_parser('whoami', help='看当前 Key 状态')
        p.set_defaults(fn=cmd_whoami)

    p = sub.add_parser('install', help='打印装 Skill 的提示词')
    p.set_defaults(fn=cmd_install)

    p = sub.add_parser('serve', help='本地起服务')
    p.add_argument('--port', type=int, default=8787)
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--db')
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser('doctor', help='自检')
    p.set_defaults(fn=cmd_doctor)

    a = ap.parse_args(argv)
    set_origin(a.origin or os.environ.get(ORIGIN_ENV),
               a.api_origin or os.environ.get(API_ORIGIN_ENV))
    if not getattr(a, 'fn', None):
        ap.print_help()
        return 0
    try:
        return a.fn(a)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0


if __name__ == '__main__':
    sys.exit(main())
