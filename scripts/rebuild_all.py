#!/usr/bin/env python3
"""从 data/raw/ 一键重建整个数据库。

为什么需要：data/*.db 与 data/raw/ 都不在版本库里（43MB 的库 + 43MB 的底料），
clone 下来只有一个空的 data/health/。以前重建要按顺序手敲 8 条命令，漏一条就
少一张表，而且没人验证过「按顺序跑完到底能不能得到一样的库」—— 这次补上了。

实测（2026-12-14）：在干净目录里按本脚本的顺序跑完，31 张表 / 12,808 行与
项目库逐行一致，只剩 8 行差异（7 个 App 的 icon，见文末「已知差异」）。

用法：
  python3 scripts/rebuild_all.py              # 重建
  python3 scripts/rebuild_all.py --check      # 只检查底料齐不齐，不动库

⚠️ **会删掉现有库**。build_db.py 第一件事就是 os.remove(DB)，所以没有「保留旧库
增量补跑」这个选项 —— 要留底先自己拷一份。

步骤顺序有硬依赖，不能乱：
  1. fix_md_agent_note  改 data/raw/md/ 里的过时接入话术（open 模式没有 API Key）
  2. fix_md_tool_count  把 raw/md 里写死的工具数改成实际值
  3. fix_md_links       把 raw/md 里指向不存在路径的链接改成实际产出路径
  4. build_db           apps / categories / stores / presets / mcp_tools / docs / meta
  5. build_libs         垂类库（styles / motions / flows / ads / aso / brands / design_skills）
  6. imp_plays          plays（读 data/raw/lib/plays_*.json）
  7. build_waves        赛道（必须最后跑：要从 apps 全量重算，且会覆盖 build_libs 写的 15 条）
  8. imp_self           自采库 6 张表
  9. imp_self_apps      自采元数据并进 apps 主表（必须排在 imp_self 之后：读它建的表）
 10. imp_md             榜单库 4 张表
 11. gen_styles         自研 DESIGN.md 生成器（调 Workers AI；额度耗尽返回 2，不算失败）
 12. build_notebooks    研究员笔记（必须最后：要从上面所有表取证据）
 13. rebrand_data       品牌替换（必须最后：正文里的原站品牌要换成新品牌）
 14. build_stats        真实口径 → data/health/real_stats.json

产物链（加 --site 才跑，产出 dist/ 而不是库）：
  build_site → build_llms → build_indexes → build_pages
  → build_listing_pages → build_pick → mirror_assets
  顺序同样是硬依赖：build_site 会清空 dist/，索引与详情页必须在它之后。

同步线上（加 --d1 才跑）：sync_d1.py --apply
  **必须在 rebrand_data 之后**。D1 里存的是已品牌化的正文，本机若还是原站文案，
  灌进去会把线上品牌退回 STRINGERS（实测 brands.body 300 行有 501 处差异正是这个）。

已知差异（8 行，全部是 icon）：
  * apps 7 行 / categories 1 行 —— raw 里这 7 个 App 的 icon 是 null，项目库的 icon
    来自 data/icon_cache/（抓取缓存，已 gitignore），重建补不回来。
    重建库 icon NULL 169 个 vs 项目库 162 个。影响面：这几个 App 的列表页图标。

  以下差异**已经在本脚本里消掉了**，记在这里是因为它们曾让重建库对不上：
  * waves 2 行 —— 同一条赛道名字的词序（`map / gps` vs `gps / map`）。build_waves
    用 set 迭代，词序不保证；内容逐字相同。项目库已按重建结果对齐。
  * docs 14 行 —— 原库 docs.body 还留着「免费 API Key」话术（fix_md_agent_note
    是在库里改的，没回写 raw）。重建链跑完是修好的版本。
  * mcp_tools 5 行 —— 原库写「全部 32 个工具」，实际 40 个；且尾部带着原站的
    「免登录试查 18/20（今日）· 30 秒免费领 API_KEY」额度话术。open 模式没有额度
    也没有 Key，这段会被 feed 工具拼进输出，等于对外撒谎 —— build_db 现在按
    auth.mode 整段砍掉。
  * notebooks 2 行 —— 原库写「categories 另有 72 个品类、合计 91,885 个 App」，
    那是 build_db 修口径之前的数；重建后是 74 / 2,923。
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (脚本名, 是否必须, 说明)
STEPS = [
    ('fix_md_agent_note', True, '修 raw/md 里的过时接入话术'),
    ('fix_md_tool_count', True, '把 raw/md 里写死的工具数改成实际值'),
    # 必须在 build_site 之前：索引页的链接是 build_md() 从 raw/md 原样落盘的，
    # 这里改了路径（flows/<slug>/ → flows/cards/<slug>.md）、删掉两处 404 路径
    # （brands/refs-zh、motion/catalog.json），dist 才会跟着变。
    ('fix_md_links', True, '把 raw/md 里指向不存在路径的链接改成实际产出路径'),
    ('build_db', True, 'App 库（apps / categories / stores / presets / docs / meta）'),
    ('build_libs', True, '垂类库（styles / motions / flows / ads / aso / brands）'),
    ('imp_plays', True, '打法 plays'),
    ('build_waves', True, '赛道 waves（从 apps 全量重算）'),
    ('imp_self', False, '自采库 6 张表（缺 data/raw/self/ 时跳过）'),
    ('imp_self_apps', False, '自采元数据并进 apps 主表（apps 2923 → 3510）'),
    ('imp_md', False, '榜单库 4 张表（缺 data/raw/md/ 时跳过）'),
    ('gen_styles', False, '自研 DESIGN.md 生成器（需 Workers AI 额度，已落盘的会跳过）'),
    ('build_notebooks', True, '研究员笔记 notebooks'),
    ('rebrand_data', True, '品牌替换（--apply）'),
    ('build_stats', True, '真实口径 → real_stats.json'),
]

# 建完库之后的产物链。**不在 STEPS 里** —— 它们产出的是 dist/（站点），不是库，
# 而且有硬依赖顺序：build_site 会清空 dist/，所以索引与详情页必须在它之后跑。
# 默认不跑（重建库不需要），加 --site 才跑。
SITE_STEPS = [
    ('build_site', '静态站主体（会清空 dist/）'),
    ('build_llms', 'llms.txt / sitemap.xml（依赖 dist 实际内容）'),
    ('build_indexes', '6 类机器索引（skill 承诺的 tsv / json / tar.gz）'),
    ('build_pages', '逐条详情页（styles/ads/aso/brands/flows 990 个 md）'),
    # 必须排在 build_pages 之后（两者都独占目录，顺序无所谓，但 build_site 会清空
    # dist/，所以都得在它后面）。这 907 页是索引页承诺过、但从来没产出过的：
    # m 90 / hot 14 / web 162 / ext 589 / plays 52 —— 之前全部 404。
    ('build_listing_pages', '榜单详情页（m/hot/web/ext/plays 907 个 md）'),
    # 必须排在 build_indexes 之后：看板要从 skills-cards.tar.gz 里抽卡片数据。
    ('build_pick', '?pick= 对比看板（skill 让 agent 交付给用户的深链，4 个库）'),
    # build_site 第 530 行会 shutil.rmtree(DIST) —— 镜像下来的二进制素材
    # （flows/img 1757 张 jpg + media/mv 115 个 mp4 + motion 166 个演示/封面，
    # 共 270 MB）不在任何 build_* 的产出里，不重下就全没了。
    # --fix-motion 顺手把演示页里的原站 og 块换成自家品牌。
    ('mirror_assets', '重下 build_site 清掉的二进制素材（270 MB，已存在则跳过）'),
]

# 每一步必须存在的底料。缺了就早失败，别跑到一半才炸。
NEEDS = {
    'build_db': ['data/raw/appdb_apps.json', 'data/raw/appdb_by_category.json',
                 'data/raw/appdb_home.json', 'data/raw/appdb_presets.json',
                 'data/raw/appdb_stores.json', 'data/raw/mcp_trial.json'],
    'build_libs': ['data/raw/lib'],
    'imp_plays': ['data/raw/lib/plays_index.json', 'data/raw/lib/plays_detail.json'],
    'imp_self': ['data/raw/self'],
    'imp_self_apps': ['data/raw/self'],
    'imp_md': ['data/raw/md'],
    'fix_md_agent_note': ['data/raw/md/start.md'],
    'fix_md_tool_count': ['data/raw/md'],
    'fix_md_links': ['data/raw/md'],
}

# 需要额外命令行参数的步骤。
EXTRA_ARGS = {
    'rebrand_data': ('--apply',),
    # gen_styles 不传 --limit：它会跳过已落盘的 slug，跑到额度耗尽为止。
    # 额度用尽时返回 2，但那不算「重建失败」—— 库已经是对的，只是 styles 少几套。
    'gen_styles': ('--jobs', '3'),
    'mirror_assets': ('--fix-motion',),
}

# 允许非零退出码的步骤（返回码含义见 EXTRA_ARGS 注释）。
SOFT_FAIL = {'gen_styles': 2}

# 可选步骤缺底料时跳过，其余步骤缺底料直接中止。
OPTIONAL = {name for name, must, _ in STEPS if not must}


def db_path():
    import json
    with open(os.path.join(ROOT, 'config', 'brand.json'), encoding='utf-8') as f:
        name = json.load(f)['install']['db_name']
    return os.path.join(ROOT, 'data', name + '.db')


def check_needs(step):
    """返回缺失的底料路径（相对 ROOT）。"""
    miss = []
    for rel in NEEDS.get(step, []):
        if not os.path.exists(os.path.join(ROOT, rel)):
            miss.append(rel)
    return miss


def run(step, extra=()):
    cmd = [sys.executable, os.path.join('scripts', step + '.py')] + list(extra)
    print('\n=== %s ===' % step, flush=True)
    p = subprocess.run(cmd, cwd=ROOT)
    return p.returncode


def main():
    ap = argparse.ArgumentParser(description='从 data/raw/ 重建整个数据库')
    ap.add_argument('--check', action='store_true', help='只检查底料，不重建')
    ap.add_argument('--site', action='store_true',
                    help='建完库后接着跑产物链（dist/ 站点 + 索引 + 详情页）')
    ap.add_argument('--d1', action='store_true',
                    help='建完库后把库同步到 Cloudflare D1（需已授权 cf）')
    args = ap.parse_args()

    missing_any = False
    for step, must, _ in STEPS:
        miss = check_needs(step)
        if miss:
            if step in OPTIONAL:
                print('[跳过] %-20s 缺底料：%s' % (step, '、'.join(miss)))
            else:
                missing_any = True
                print('[缺料] %-20s %s' % (step, '、'.join(miss)))
    if missing_any:
        print('\n底料不全，无法重建。data/raw/ 不在版本库里，'
              '需要自己跑采集 / 抓取脚本补齐：\n'
              '  node collector/collect.mjs --source all        # 自采库\n'
              '  python3 scripts/fetch_data.py                  # App 库\n'
              '  python3 scripts/fetch_libs.py                  # 垂类库\n'
              '  python3 scripts/fetch_plays.py                 # 打法', file=sys.stderr)
        return 2
    if args.check:
        print('\n底料齐全，可以重建。')
        return 0

    db = db_path()
    if os.path.exists(db):
        print('删除现有库：%s' % db)
        for suffix in ('', '-wal', '-shm'):
            p = db + suffix
            if os.path.exists(p):
                os.remove(p)

    for step, must, desc in STEPS:
        if step in OPTIONAL and check_needs(step):
            continue
        rc = run(step, EXTRA_ARGS.get(step, ()))
        if rc != 0 and rc != SOFT_FAIL.get(step):
            print('\n[%s] 失败（退出码 %d），后续步骤依赖它，中止。'
                  % (step, rc), file=sys.stderr)
            return rc
        if rc != 0:
            print('[%s] 返回 %d（非致命）：%s' % (step, rc, desc))

    print('\n重建完成：%s (%.1f MB)' % (db, os.path.getsize(db) / 1024 / 1024))

    if args.site:
        # 硬依赖顺序不能乱：build_site 清空 dist/，索引与详情页必须在它之后。
        for step, desc in SITE_STEPS:
            rc = run(step)
            if rc != 0:
                print('\n[%s] 失败（退出码 %d）：%s' % (step, rc, desc),
                      file=sys.stderr)
                return rc

    if args.d1:
        rc = run('sync_d1', ('--apply',))
        if rc != 0:
            print('\n[sync_d1] 失败（退出码 %d）' % rc, file=sys.stderr)
            return rc

    print('接下来可以跑：python3 scripts/health_check.py --no-snapshot')
    return 0


if __name__ == '__main__':
    sys.exit(main())
