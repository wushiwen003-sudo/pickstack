#!/usr/bin/env python3
"""部署到 Cloudflare：Worker（Python + D1）+ 静态站。

为什么要有这个脚本
------------------
Worker 打包只收 cloudflare/ 下的 .py（wrangler.jsonc 的 rules 就这么配的），
所以 server/ 的四个模块得先拷进 cloudflare/server/。手拷会漂移 —— 改了
server/tools.py 忘了同步，线上跑的就是旧代码，而且不报错。

这个脚本把顺序固定下来：
  1. 同步 server/*.py -> cloudflare/server/（有差异才拷）
  2. 重建 brand_const.py（brand.json 不进 bundle，必须转成模块常量）
  3. cf deploy（Worker）
  4. 把 dist/ 拷到临时目录，用独立的 cloudflare.config.ts 部署静态站
     （cf 读的是 cloudflare.config.ts，不是 wrangler.jsonc；两者混在一个
     目录里会报「configures a Worker entrypoint, so this is not an
     assets-only project」）

用法：
    python3 scripts/deploy_cloudflare.py            # 全量
    python3 scripts/deploy_cloudflare.py --worker   # 只部署 Worker
    python3 scripts/deploy_cloudflare.py --web      # 只部署静态站
    python3 scripts/deploy_cloudflare.py --check    # 只报告差异，不部署
"""
import argparse
import filecmp
import os
import pprint
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

# Worker 需要的 server 模块（tools.py 依赖另外三个）
MODULES = ['tools.py', 'libs_layer.py', 'data_layer.py', 'formatters.py']

WORKER_NAME = 'pickstack'
WEB_NAME = 'pickstack-web'


def sync_server(check=False):
    """server/*.py -> cloudflare/server/，返回有差异的模块名。"""
    dst_dir = os.path.join('cloudflare', 'server')
    os.makedirs(dst_dir, exist_ok=True)
    diff = []
    for m in MODULES:
        src = os.path.join('server', m)
        dst = os.path.join(dst_dir, m)
        if not os.path.exists(src):
            raise SystemExit('缺 %s' % src)
        if not os.path.exists(dst) or not filecmp.cmp(src, dst, shallow=False):
            diff.append(m)
            if not check:
                shutil.copy2(src, dst)
    return diff


def build_brand_const(check=False):
    """config/brand.json -> cloudflare/brand_const.py。

    Worker 只打包 .py，brand.json 不进 bundle；entry.py 从 brand_const 读
    BRAND。用 pprint 而不是 json.dumps：后者的 true / null 在 Python 里是
    NameError。
    """
    import json
    with open('config/brand.json', encoding='utf-8') as f:
        b = json.load(f)
    body = ('"""brand.json 的内嵌版 —— 由 scripts/deploy_cloudflare.py 生成，别手改。\n\n'
            'Worker 只打包 .py，config/brand.json 不进 bundle，所以转成模块常量。\n'
            '改品牌：改 config/brand.json，然后重跑本脚本。\n"""\n'
            'BRAND = ' + pprint.pformat(b, width=100, sort_dicts=False) + '\n')
    dst = os.path.join('cloudflare', 'brand_const.py')
    old = open(dst, encoding='utf-8').read() if os.path.exists(dst) else None
    if old == body:
        return False
    if not check:
        with open(dst, 'w', encoding='utf-8') as f:
            f.write(body)
    return True


def run(cmd, **kw):
    print('\n$ %s' % ' '.join(cmd), flush=True)
    r = subprocess.run(cmd, **kw)
    if r.returncode != 0:
        raise SystemExit('失败（exit=%d）：%s' % (r.returncode, ' '.join(cmd)))
    return r


def deploy_worker():
    # cf 会因为残留的 Build Output 报错
    shutil.rmtree(os.path.join('.cloudflare', 'output'), ignore_errors=True)
    run(['npx', 'cf', 'deploy'])


def deploy_web():
    if not os.path.isdir('dist'):
        raise SystemExit('缺 dist/，先跑 python3 scripts/build_site.py')
    # llms.txt / sitemap.xml 依赖 dist 的实际内容，必须在 build_site 之后跑。
    # 没跑就部署，站点里 82 处引用会指向 404。
    for f in ('llms.txt', 'sitemap.xml'):
        if not os.path.exists(os.path.join('dist', f)):
            raise SystemExit('dist/%s 不存在，先跑 python3 scripts/build_llms.py' % f)
    # 静态站必须在自己的目录里部署：项目根有 cloudflare.config.ts 配了
    # Worker entrypoint，cf 会拒绝把它当 assets-only 项目
    tmp = tempfile.mkdtemp(prefix='%s-' % WEB_NAME)
    try:
        shutil.copytree('dist', tmp, dirs_exist_ok=True)
        cfg = os.path.join(tmp, 'cloudflare.config.ts')
        with open(cfg, 'w', encoding='utf-8') as f:
            f.write('import { defineConfig } from "cf/config"\n\n'
                    'export default defineConfig({\n'
                    '\tworker: {\n'
                    '\t\tname: "%s",\n'
                    '\t\tcompatibilityDate: "2026-12-15",\n'
                    '\t},\n'
                    '})\n' % WEB_NAME)
        # node_modules 软链过去，省得在临时目录重装
        nm = os.path.join(ROOT, 'node_modules')
        if os.path.isdir(nm):
            os.symlink(nm, os.path.join(tmp, 'node_modules'))
        run(['npx', 'cf', 'deploy', '.'], cwd=tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--worker', action='store_true', help='只部署 Worker')
    ap.add_argument('--web', action='store_true', help='只部署静态站')
    ap.add_argument('--check', action='store_true', help='只报告差异，不部署')
    args = ap.parse_args()
    both = not (args.worker or args.web)

    diff = sync_server(check=args.check)
    brand_changed = build_brand_const(check=args.check)

    if args.check:
        print('server 副本差异：%s' % ('、'.join(diff) or '无'))
        print('brand_const.py：%s' % ('需重建' if brand_changed else '已最新'))
        return 0 if not diff and not brand_changed else 1

    print('同步 server 副本：%s' % ('、'.join(diff) or '无差异'))
    print('brand_const.py：%s' % ('已重建' if brand_changed else '已最新'))

    if both or args.worker:
        deploy_worker()
    if both or args.web:
        deploy_web()
    return 0


if __name__ == '__main__':
    sys.exit(main())
