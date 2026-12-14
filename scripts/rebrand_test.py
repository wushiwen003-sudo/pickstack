#!/usr/bin/env python3
"""换品牌验收：改 config/brand.json → 重建 → 校验无原品牌残留 → 还原。

用来证明「改个名字就能对外发布」这条要求真的成立：
  1. 备份 config/brand.json
  2. 写入一套全新品牌（名字 / 中文名 / 域名 / 仓库 / 环境变量 / Key 路径 / 数据口径）
  3. 重跑 build_site.py 与 build_skill.py
  4. 扫描 dist/ 与 skill/ 里所有文本产物，列出残留的原站品牌标识
  5. 还原 brand.json 并按原品牌重建

用法：
  python3 scripts/rebrand_test.py              # 用内置的示例品牌验收
  python3 scripts/rebrand_test.py --keep       # 验收后保留新品牌产物（不还原）
  python3 scripts/rebrand_test.py --name Foo --zh 某某 --domain foo.dev --repo me/foo
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import brand as brand_mod  # noqa: E402

CFG = os.path.join(ROOT, 'config', 'brand.json')
BACKUP = os.path.join(ROOT, 'config', 'brand.json.bak')
TEXT_EXT = {'.html', '.js', '.css', '.md', '.json', '.txt', '.svg', '.xml', '.py', '.mcp.json'}


def run(*cmd):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr, file=sys.stderr)
        raise SystemExit('命令失败：%s' % ' '.join(cmd))
    return r.stdout.strip()


def apply_new_brand(name, zh, domain, repo, key_env, key_file, apps, reviews):
    with open(CFG, encoding='utf-8') as f:
        b = json.load(f)
    b['brand']['name'] = name
    b['brand']['name_zh'] = zh
    b['brand']['legal'] = name
    b['brand']['twitter'] = '@%s_cn' % name.lower()
    b['brand']['twitter_en'] = '@%shq' % name.lower()
    b['site']['domain'] = domain
    b['site']['origin'] = 'https://' + domain
    b['site']['title'] = '接入你的 AI · {{brand}} {{brand_zh}}'
    b['install']['db_name'] = name.lower().replace(' ', '-')
    b['install']['skill_repo'] = repo
    b['install'].pop('install_cmd', None)
    b['install'].pop('_install_cmd', None)
    b['install']['key_env'] = key_env
    b['install']['key_file'] = key_file
    # 工具名默认取新品牌 slug（去尾 s）；也可在 brand.json 里用 install.tool_name 显式指定
    slug = name.lower().replace(' ', '-')
    b['install']['tool_name'] = slug[:-1] if slug.endswith('s') and len(slug) > 3 else slug
    # 工具名默认取新品牌 slug（去尾 s）；也可在 brand.json 里用 install.tool_name 显式指定
    slug = name.lower().replace(' ', '-')
    b['install']['tool_name'] = slug[:-1] if slug.endswith('s') and len(slug) > 3 else slug
    b['stats']['apps'] = apps
    b['stats']['reviews'] = reviews
    with open(CFG, 'w', encoding='utf-8') as f:
        json.dump(b, f, ensure_ascii=False, indent=2)


def scan(dirs, new_tokens):
    """扫描产物，返回 [(相对路径, 问题, 次数)]。

    两类问题：
      1. 残留的原站品牌标识
      2. 替换叠字（新品牌名末尾被重复替换，如 Stringerss）——串行 replace 的典型 bug
    """
    import re
    hits = []
    for d in dirs:
        for dp, _, fns in os.walk(d):
            for fn in fns:
                ext = os.path.splitext(fn)[1] or fn
                if ext not in TEXT_EXT:
                    continue
                p = os.path.join(dp, fn)
                try:
                    with open(p, encoding='utf-8') as f:
                        t = f.read()
                except (UnicodeDecodeError, OSError):
                    continue
                rel = os.path.relpath(p, ROOT)
                is_md = rel.endswith('.md')
                for tok, n in brand_mod.residual(t, new_tokens, md=is_md):
                    hits.append((rel, '残留 ' + tok, n))
                for tok in new_tokens:
                    if len(tok) < 3 or not tok.isascii():
                        continue
                    n = len(re.findall(re.escape(tok) + r'([A-Za-z])\1', t))
                    if n:
                        hits.append((rel, '叠字 ' + tok, n))
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--name', default='AppRadar')
    ap.add_argument('--zh', default='选品雷达')
    ap.add_argument('--domain', default='appradar.dev')
    ap.add_argument('--repo', default='acme/appradar')
    ap.add_argument('--key-env', default='APPRADAR_API_KEY')
    ap.add_argument('--key-file', default='~/.config/appradar/key')
    ap.add_argument('--apps', default='38 万')
    ap.add_argument('--reviews', default='860 万')
    ap.add_argument('--keep', action='store_true', help='验收后不还原 brand.json')
    args = ap.parse_args()

    shutil.copy2(CFG, BACKUP)
    try:
        apply_new_brand(args.name, args.zh, args.domain, args.repo,
                        args.key_env, args.key_file, args.apps, args.reviews)
        print('== 已切换品牌：%s（%s）· %s · %s' % (args.name, args.zh, args.domain, args.repo))
        print(run('python3', 'scripts/build_site.py'))
        print(run('python3', 'scripts/build_skill.py'))

        new_tokens = [args.name, args.zh, args.domain, args.repo,
                      args.key_env, args.key_file, args.apps, args.reviews]
        # 换品牌后不应再出现任何 stringer* 串（包括旧工具名）
        stale = [t for t in brand_mod.LEGACY_TOKENS]
        # 换品牌后不应再出现任何 stringer* 串（包括旧工具名）
        stale = [t for t in brand_mod.LEGACY_TOKENS]
        hits = scan([os.path.join(ROOT, 'dist'), os.path.join(ROOT, 'skill')], new_tokens)
        print('\n== 残留扫描（dist/ + skill/）==')
        if hits:
            for rel, tok, n in hits:
                print('  ✗ %-50s %-22s ×%d' % (rel, tok, n))
            print('\n共 %d 处残留' % len(hits))
        else:
            print('  ✓ 无原品牌残留')
        # 反向确认：新品牌确实注入了
        with open(os.path.join(ROOT, 'dist', 'start.html'), encoding='utf-8') as f:
            html = f.read()
        checks = {
            '品牌名': args.name, '中文名': args.zh, '域名': args.domain,
            '仓库': args.repo, '环境变量': args.key_env, 'Key 路径': args.key_file,
            'App 数': args.apps,
        }
        print('\n== 新品牌注入确认（dist/start.html）==')
        ok = True
        for label, tok in checks.items():
            hit = tok in html
            ok = ok and hit
            print('  %s %-8s %s' % ('✓' if hit else '✗', label, tok))
        print('\n== Skill 包确认（skill/ 全文）==')
        sk = ''
        for dp, _, fns in os.walk(os.path.join(ROOT, 'skill')):
            for fn in fns:
                try:
                    with open(os.path.join(dp, fn), encoding='utf-8') as f:
                        sk += f.read()
                except (UnicodeDecodeError, OSError):
                    pass
        for label, tok in [('品牌名', args.name), ('中文名', args.zh), ('仓库', args.repo),
                           ('环境变量', args.key_env), ('域名', args.domain)]:
            hit = tok in sk
            ok = ok and hit
            print('  %s %-8s %s' % ('✓' if hit else '✗', label, tok))
        print('\n结论：%s' % ('换品牌验收通过' if ok and not hits else '存在未通过项，见上'))
    finally:
        if not args.keep:
            shutil.move(BACKUP, CFG)
            print('\n== 已还原 config/brand.json，按原品牌重建 ==')
            print(run('python3', 'scripts/build_site.py'))
            print(run('python3', 'scripts/build_skill.py'))
        else:
            os.remove(BACKUP)
            print('\n== 已保留新品牌配置（brand.json 未还原）==')


if __name__ == '__main__':
    main()
