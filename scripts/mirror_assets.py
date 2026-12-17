#!/usr/bin/env python3
"""把库里引用的原站二进制素材镜像到 dist/，让 skill 能从自家域名 curl 到。

为什么需要
----------
flows.md / ads.md 明确让 agent 从**我们自己的域名**下载截图与原片：
    curl -s https://<origin>/flows/img/<slug>/<NN>.jpg
    curl -s https://<origin>/media/mv/<ad-id>.mp4
但库里 1,757 条 flow_screens.url 与 115 条 ads.report 里的 MP4 注释
都还指向 stringers.io —— 对外发一个「全栈可运行」的 skill，却让 agent 去
拉别人的域名，链接一挂整条流程就断。

为什么之前一直没镜像
--------------------
rebrand_data.py 的策略是「URL 内的品牌原样保留」：dist/ 下每个目录只有 1 个
索引页，换掉域名等于造出几千条死链，比留原站链接更糟。这个脚本把那个前提
补上 —— 素材真落到 dist/ 了，URL 才可以换。

体量（实测抽样）
---------------
flows/img  1,757 张 jpg，单张 9–368 KB，估约 150 MB
media/mv     115 个 mp4（只有 115 条 ads.report 带 MP4 注释，不是 814 条），
             单个 0.3–1.3 MB，估约 70 MB
合计约 220 MB / 1,872 个文件。Cloudflare 静态站带宽与请求数不限、单站 20,000
文件上限 —— 装得下。

不镜像的
--------
styles/refs/*.jpg 与 styles/sheets/*.jpg —— **原站自己就是 404**，没得镜像。
这两个是 design.md 承诺但上游就没产出的资源，只能改 skill 文案（见 #37）。

用法
----
    python3 scripts/mirror_assets.py --check      # 只统计要下什么
    python3 scripts/mirror_assets.py --limit 20   # 先试 20 个
    python3 scripts/mirror_assets.py              # 全量（断点续传：已存在的跳过）
    python3 scripts/mirror_assets.py --rewrite    # 镜像完把库里的 URL 换成自家域名
"""
import argparse
import concurrent.futures as cf
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from brand import INSTALL, ORIGIN, NAME as BRAND_NAME  # noqa: E402

DB = os.path.join(ROOT, 'data', INSTALL['db_name'] + '.db')
DIST = os.path.join(ROOT, 'dist')

UPSTREAM = 'https://stringers.io'
UA = 'Mozilla/5.0 (pickstack-mirror)'
# 单个文件超时。mp4 有 1.3 MB 的，给够。
TIMEOUT = 60
# Cloudflare 静态站单文件上限（cf deploy 超了会 "Asset too large" 整批失败）
CF_MAX_ASSET = 25 * 1024 * 1024

# 两种域名都要认：`--rewrite` 跑完之后库里已经是自家域名，只匹配原站的话
# collect() 会返回空清单（实测「清单：0 个」），脚本就没法复跑校验了。
_HOSTS = r'(?:https://stringers\.io|%s)' % re.escape(ORIGIN.rstrip('/'))
IMG_RE = re.compile(_HOSTS + r'(/flows/img/[\w\-./]+\.jpg)')
MV_RE = re.compile(_HOSTS + r'/media/mv/(\d+)\.mp4')
# 详情页正文里的任意原站深链（mp4 / ads/reports / aso/reports …）
ANY_URL_RE = re.compile(r'https://stringers\.io(/[\w\-./]+)')


def collect(con):
    """返回 [(上游 URL, dist 相对路径, 类型)]。

    上游 URL 一律回落到原站 —— 库里已经改写成自家域名的行，素材仍然从原站取
    （自家站是 dist/，还没部署上去）。
    """
    items = []
    seen = set()

    for (url,) in con.execute(
            'SELECT url FROM flow_screens WHERE url IS NOT NULL AND url <> ""'):
        m = IMG_RE.fullmatch(url.strip())
        if not m:
            continue
        rel = m.group(1).lstrip('/')
        if rel in seen:
            continue
        seen.add(rel)
        items.append(('%s/%s' % (UPSTREAM, rel), rel, 'jpg'))

    # MP4 的 URL 只存在于 ads.report 的 HTML 注释里，没有独立列
    for (rep,) in con.execute(
            'SELECT report FROM ads WHERE report IS NOT NULL AND report <> ""'):
        for ad_id in MV_RE.findall(rep):
            rel = 'media/mv/%s.mp4' % ad_id
            if rel in seen:
                continue
            seen.add(rel)
            items.append(('%s/media/mv/%s.mp4' % (UPSTREAM, ad_id), rel, 'mp4'))

    # motions 的可交互演示页与封面（play_url / poster 列，站内相对路径）。
    # 实测原站 200、自家 404 —— 之前从没镜像过，motion 库的「看演示」一直是死链。
    try:
        rows = con.execute(
            'SELECT play_url, poster FROM motions').fetchall()
    except sqlite3.OperationalError:
        rows = []
    for play_url, poster in rows:
        for url in (play_url, poster):
            url = (url or '').strip()
            if not url.startswith('/motion/'):
                continue
            rel = url.lstrip('/')
            if rel in seen:
                continue
            seen.add(rel)
            items.append((UPSTREAM + url, rel,
                          'webp' if rel.endswith('.webp') else 'html'))

    return items


def shrink_mp4(dst):
    """把超上限的 mp4 压到 Cloudflare 能收的体积。返回 (原字节, 新字节) 或 None。

    为什么要在脚本里做，而不是手工压一次：cf deploy 遇到 >25 MiB 的单个文件会
    报 "Asset too large" **整批失败**（实测 33.7 MB 的 mp4 让部署 exit 1）。
    手工压好的文件放在 dist/ 里，下次 `rebuild_all --site` 重跑 mirror_assets
    时 `fetch()` 看到文件已存在就 skip —— 看起来没问题，但只要 dist/ 被
    build_site 清空过一次（它每次都 rmtree），重下的就是原版 35 MB，部署又炸。
    实测本轮就是这样：线上跑的是压缩版（19.8 MB），重下后本地变回 35 MB。

    参数按实测取：原片 360×640 / 25fps / 252 kbps，crf 34 + aac 32k 压到
    20.7 MB（时长不变 1121.5s）；crf 30 是 27.6 MB 仍超限。目标留 2 MiB 余量，
    压完还超就再降一档 crf。
    """
    if not shutil.which('ffmpeg'):
        print('  ✗ 没有 ffmpeg，无法压缩 %s' % dst, file=sys.stderr)
        return None
    before = os.path.getsize(dst)
    out = dst + '.min.mp4'
    for crf in (34, 38, 42):
        try:
            subprocess.run(
                ['ffmpeg', '-v', 'error', '-y', '-i', dst,
                 '-c:v', 'libx264', '-crf', str(crf), '-preset', 'slow',
                 '-c:a', 'aac', '-b:a', '32k', '-movflags', '+faststart', out],
                check=True, timeout=900)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            print('  ✗ ffmpeg crf=%d 失败：%s' % (crf, e), file=sys.stderr)
            continue
        if os.path.getsize(out) <= CF_MAX_ASSET - 2 * 1048576:
            os.replace(out, dst)
            return before, os.path.getsize(dst)
        print('  · crf=%d 压到 %.1f MB，仍超限，降一档'
              % (crf, os.path.getsize(out) / 1048576))
    if os.path.exists(out):
        os.remove(out)
    return None


def fetch(item, retries=2):
    """下载一个文件到 dist/。返回 (rel, 状态, 字节数)。"""
    url, rel, _kind = item
    dst = os.path.join(DIST, rel)
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return rel, 'skip', os.path.getsize(dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)

    last = ''
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = r.read()
            # 先写临时文件再改名：中断时不会留下半个文件被当成「已下载」
            tmp = dst + '.part'
            with open(tmp, 'wb') as f:
                f.write(data)
            os.replace(tmp, dst)
            return rel, 'ok', len(data)
        except urllib.error.HTTPError as e:
            last = 'HTTP %d' % e.code
            if e.code in (404, 403, 410):
                break  # 永久性失败，重试没意义
        except Exception as e:  # noqa: BLE001
            last = type(e).__name__
        time.sleep(1.5 * (attempt + 1))
    return rel, 'fail:%s' % last, 0


def rewrite(con, apply):
    """把库里的原站素材 URL 换成自家域名。

    只动「我们已经镜像 / 已经产出到 dist/」的路径；没镜像成功的保持原样，
    免得换过去变成 404（比重回原站更糟）。
    """
    n_img = n_mv = n_other = 0
    rows = con.execute(
        'SELECT slug, idx, url FROM flow_screens WHERE url IS NOT NULL').fetchall()
    for slug, idx, url in rows:
        m = IMG_RE.fullmatch((url or '').strip())
        if not m:
            continue
        rel = m.group(1).lstrip('/')
        if not os.path.exists(os.path.join(DIST, rel)):
            continue
        if apply:
            con.execute('UPDATE flow_screens SET url = ? WHERE slug = ? AND idx = ?',
                        (ORIGIN.rstrip('/') + '/' + rel, slug, idx))
        n_img += 1

    # 详情页正文（ads.report / ad_plays.body / aso_patterns.body）里嵌着大量
    # 原站深链：mp4、ads/reports/<id>.md、aso/reports/<app-id>.md。
    # 这些我们都已经产出到 dist/，换域名才不会让 agent 去拉别人的站。
    # 判据统一是「dist 里真有这个相对路径」—— 没有就原样保留。
    def sub_any(m):
        rel = m.group(1).lstrip('/')
        if rel and os.path.exists(os.path.join(DIST, rel)):
            return ORIGIN.rstrip('/') + '/' + rel
        return m.group(0)

    for table, pk, col in (('ads', 'id', 'report'),
                           ('ad_plays', 'slug', 'body'),
                           ('aso_patterns', 'slug', 'body')):
        try:
            recs = con.execute('SELECT %s, %s FROM %s WHERE %s IS NOT NULL'
                               % (pk, col, table, col)).fetchall()
        except sqlite3.OperationalError:
            continue
        for key, text in recs:
            new = ANY_URL_RE.sub(sub_any, text or '')
            if new != text:
                if apply:
                    con.execute('UPDATE %s SET %s = ? WHERE %s = ?'
                                % (table, col, pk), (new, key))
                n_other += 1

    if apply:
        con.commit()
    return n_img, n_mv, n_other


def fix_motion_pages(apply):
    """把镜像下来的 motion 演示页里的原站 og 块换成自家品牌。

    演示页头部有一整段 `<!--og-->…<!--/og-->`，里面全是原站品牌：
    og:site_name「什么值得做」、twitter:site `@stringers_cn`、一段营销 description，
    以及 og:url / og:image 指向原站。实测 66 个页面共 198 处 stringers.io。

    og:image 指向的 `og/site-f61dc00b63.png` **原站自己也是 404**，所以整块重写而不是
    换域名 —— 留一个指向死链的 og:image 不如不写。
    """
    d = os.path.join(DIST, 'motion', 'play')
    if not os.path.isdir(d):
        return 0, 0
    n_file = n_sub = 0
    for fn in sorted(os.listdir(d)):
        if not fn.endswith('.html'):
            continue
        p = os.path.join(d, fn)
        with open(p, encoding='utf-8') as f:
            t = f.read()
        if 'stringers.io' not in t and '@stringers_cn' not in t:
            continue
        title = ''
        m = re.search(r'<meta property="og:title" content="([^"]*)"', t)
        if m:
            title = m.group(1)
        block = (
            '<!--og--><meta property="og:type" content="article">'
            '<meta property="og:site_name" content="%s">'
            '<meta property="og:title" content="%s">'
            # Cloudflare 会把 .html 规范化成无后缀路径（实测 307 → 200），
            # og:url 要写最终地址，否则分享抓取要多跳一次。
            '<meta property="og:url" content="%s/motion/play/%s">'
            '<meta name="twitter:card" content="summary">'
            '<meta name="twitter:title" content="%s"><!--/og-->'
            % (BRAND_NAME, title, ORIGIN.rstrip('/'), fn[:-5], title)
        )
        new = re.sub(r'<!--og-->.*?<!--/og-->', lambda _: block, t, flags=re.S)
        # 演示页还带着原站的 Cloudflare RUM 探针（token 6b255db2…）—— 留着会把
        # 访客数据上报给原站的 Cloudflare 账号。整段删掉。
        new = re.sub(r'<script[^>]*cloudflareinsights[^>]*></script>',
                     '', new, flags=re.S)
        if new == t:
            continue
        n_sub += len(re.findall(r'stringers\.io', t))
        if apply:
            with open(p, 'w', encoding='utf-8') as f:
                f.write(new)
        n_file += 1
    return n_file, n_sub


def shrink_over(items, apply):
    """扫出 dist/ 里超 Cloudflare 单文件上限的素材并压掉。

    返回仍超限的 rel 列表（压失败或没 ffmpeg）。
    为什么抽成函数：扫描要在**下载前**（抓历史遗留）和**下载后**（抓本轮新下回来的
    大文件）各跑一次 —— 只跑前者的话，重下回来的原版 35 MB mp4 会漏过去。
    """
    over = []
    for _, rel, _ in items:
        p = os.path.join(DIST, rel)
        if os.path.exists(p) and os.path.getsize(p) > CF_MAX_ASSET:
            over.append((rel, os.path.getsize(p)))
    if not over:
        return []
    print('\n⚠️  %d 个文件超 Cloudflare 单文件上限（%.0f MiB），部署会失败：'
          % (len(over), CF_MAX_ASSET / 1048576))
    for rel, sz in over:
        print('  ✗ %-44s %.1f MB' % (rel, sz / 1048576))
    if not apply:
        print('  （--check，未压）跑完整脚本会自动压到上限内。')
        return [rel for rel, _ in over]
    bad = []
    for rel, _sz in over:
        p = os.path.join(DIST, rel)
        print('  · 压缩 %s …' % rel, flush=True)
        r = shrink_mp4(p)
        if r:
            print('    %.1f MB → %.1f MB' % (r[0] / 1048576, r[1] / 1048576))
        else:
            print('    ✗ 压缩失败，该文件仍超限，部署会失败', file=sys.stderr)
            bad.append(rel)
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='只统计，不下载')
    ap.add_argument('--limit', type=int, help='只下前 N 个（试跑）')
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--rewrite', action='store_true',
                    help='镜像后把库里的 URL 换成自家域名')
    ap.add_argument('--fix-motion', action='store_true',
                    help='把 motion 演示页里的原站 og 块换成自家品牌')
    a = ap.parse_args()

    if not os.path.exists(DB):
        raise SystemExit('找不到库：%s' % DB)
    con = sqlite3.connect(DB)
    items = collect(con)
    todo = [i for i in items
            if not os.path.exists(os.path.join(DIST, i[1]))]

    by = {}
    for _, _, k in items:
        by[k] = by.get(k, 0) + 1
    print('清单：%d 个（%s）' % (len(items), '、'.join('%s %d' % kv for kv in sorted(by.items()))))
    print('已存在：%d，待下载：%d' % (len(items) - len(todo), len(todo)))

    shrink_over(items, apply=not a.check)

    if a.check:
        # --check 只统计不下载，但 --fix-motion 是纯本地改写，可以一起跑
        if a.fix_motion:
            n_file, n_sub = fix_motion_pages(True)
            print('\nmotion 演示页品牌化：%d 个文件，替换 %d 处原站引用'
                  % (n_file, n_sub))
        return 0
    if a.limit:
        todo = todo[:a.limit]
    if not todo:
        print('全部已就绪，跳过下载。')
    else:
        t0 = time.time()
        ok = skip = fail = 0
        total = 0
        fails = []
        with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
            for i, (rel, st, n) in enumerate(ex.map(fetch, todo), 1):
                if st == 'ok':
                    ok += 1
                    total += n
                elif st == 'skip':
                    skip += 1
                else:
                    fail += 1
                    fails.append((rel, st))
                if i % 100 == 0:
                    print('  %d/%d  ok=%d fail=%d  %.1f MB'
                          % (i, len(todo), ok, fail, total / 1048576), flush=True)
        print('\n下载完成：ok %d / skip %d / fail %d，%.1f MB，%.1fs'
              % (ok, skip, fail, total / 1048576, time.time() - t0))
        if fails:
            print('失败样例（前 10）：')
            for rel, st in fails[:10]:
                print('  ✗ %-46s %s' % (rel, st))
        # 再扫一遍：这一轮新下回来的大文件（比如 build_site 清空 dist 之后
        # 重新镜像的原版 35 MB mp4）也必须压，否则部署照样炸。
        shrink_over(items, apply=True)

    if a.rewrite:
        n_img, n_mv, n_other = rewrite(con, a.rewrite)
        print('\nURL 改写：flow_screens %d 条、详情页正文 %d 条 → %s'
              % (n_img, n_other, ORIGIN))
    con.close()
    if a.fix_motion:
        n_file, n_sub = fix_motion_pages(True)
        print('\nmotion 演示页品牌化：%d 个文件，替换 %d 处原站引用' % (n_file, n_sub))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
