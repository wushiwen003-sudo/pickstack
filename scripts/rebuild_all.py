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
  2. build_db           apps / categories / stores / presets / mcp_tools / docs / meta
  3. build_libs         垂类库（styles / motions / flows / ads / aso / brands / design_skills）
  4. imp_plays          plays（读 data/raw/lib/plays_*.json）
  5. build_waves        赛道（必须最后跑：要从 apps 全量重算，且会覆盖 build_libs 写的 15 条）
  6. imp_self           自采库 6 张表
  7. imp_md             榜单库 4 张表
  8. build_notebooks    研究员笔记（必须最后：要从上面所有表取证据）
  9. rebrand_data       品牌替换（必须最后：正文里的原站品牌要换成新品牌）
 10. build_stats        真实口径 → data/health/real_stats.json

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
    ('build_db', True, 'App 库（apps / categories / stores / presets / docs / meta）'),
    ('build_libs', True, '垂类库（styles / motions / flows / ads / aso / brands）'),
    ('imp_plays', True, '打法 plays'),
    ('build_waves', True, '赛道 waves（从 apps 全量重算）'),
    ('imp_self', False, '自采库 6 张表（缺 data/raw/self/ 时跳过）'),
    ('imp_md', False, '榜单库 4 张表（缺 data/raw/md/ 时跳过）'),
    ('build_notebooks', True, '研究员笔记 notebooks'),
    ('rebrand_data', True, '品牌替换（--apply）'),
    ('build_stats', True, '真实口径 → real_stats.json'),
]

# 每一步必须存在的底料。缺了就早失败，别跑到一半才炸。
NEEDS = {
    'build_db': ['data/raw/appdb_apps.json', 'data/raw/appdb_by_category.json',
                 'data/raw/appdb_home.json', 'data/raw/appdb_presets.json',
                 'data/raw/appdb_stores.json', 'data/raw/mcp_trial.json'],
    'build_libs': ['data/raw/lib'],
    'imp_plays': ['data/raw/lib/plays_index.json', 'data/raw/lib/plays_detail.json'],
    'imp_self': ['data/raw/self'],
    'imp_md': ['data/raw/md'],
    'fix_md_agent_note': ['data/raw/md/start.md'],
    'fix_md_tool_count': ['data/raw/md'],
}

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
        extra = ('--apply',) if step == 'rebrand_data' else ()
        rc = run(step, extra)
        if rc != 0:
            print('\n[%s] 失败（退出码 %d），后续步骤依赖它，中止。'
                  % (step, rc), file=sys.stderr)
            return rc

    print('\n重建完成：%s (%.1f MB)' % (db, os.path.getsize(db) / 1024 / 1024))
    print('接下来可以跑：python3 scripts/health_check.py --no-snapshot')
    return 0


if __name__ == '__main__':
    sys.exit(main())
