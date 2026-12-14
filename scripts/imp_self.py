#!/usr/bin/env python3
"""把 collector 自采的 data/raw/self/*.jsonl 导入 SQLite。

与 build_db.py / build_libs.py（抓 stringers.io）完全独立：这里只读
`data/raw/self/`，那是 `collector/`（无头 Chrome + 公开 API）自己采的公开数据。

建 6 张表：
  github_repos     228  GitHub 仓库（star / fork / 语言 / topics / 创建时间）
  appstore_apps    581  App Store App 全量元数据（iTunes Search API）
  appstore_charts  299  App Store 榜单快照（chart + 日期 + 名次）
  play_apps        250  Google Play App 详情（无头 Chrome 渲染）
  play_charts     1063  Google Play 榜单快照
  meta_ads          97  Meta 广告资料库公开搜索结果（已按广告主主页过滤蹭词广告）

幂等：先 DROP 再重建，重跑结果一致。

为什么不直接 ALTER 现有表：`apps` 表里的 `rev` / `downloads_month` 是估算模型值
（`downloads_basis='model'`），而自采的 appstore_apps / play_apps 是平台公开的真实
评分与评论数 —— 两者口径不同，混进同一张表会让「估算」和「实测」无法区分。
分表存放，查询时按 appId / 包名关联。

用法：python3 scripts/imp_self.py [--check]
"""
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from brand import INSTALL  # noqa: E402

SELF = os.path.join(ROOT, 'data', 'raw', 'self')
DB = os.path.join(ROOT, 'data', INSTALL['db_name'] + '.db')

# (表名, jsonl 文件, 主键列)
TABLES = [
    ('github_repos', 'github_repos.jsonl', 'repo_id'),
    ('appstore_apps', 'appstore_apps.jsonl', 'app_id'),
    ('appstore_charts', 'appstore_charts.jsonl', 'key'),
    ('play_apps', 'play_apps.jsonl', 'app_id'),
    ('play_charts', 'play_charts.jsonl', 'key'),
    ('meta_ads', 'meta_ads.jsonl', 'ad_id'),
]

SCHEMA = """
-- GitHub 仓库。stars 是采集当时的快照值，不是实时值（用 fetched_at 标注）。
CREATE TABLE github_repos (
  repo_id TEXT PRIMARY KEY, full_name TEXT, name TEXT, owner TEXT, owner_type TEXT,
  description TEXT, stars INTEGER, forks INTEGER, watchers INTEGER, open_issues INTEGER,
  language TEXT, topics TEXT, license TEXT, homepage TEXT,
  is_fork INTEGER, is_archived INTEGER,
  created_at TEXT, updated_at TEXT, pushed_at TEXT, size INTEGER,
  html_url TEXT, query TEXT, query_text TEXT, fetched_at TEXT
);
CREATE INDEX idx_gh_stars ON github_repos(stars DESC);
CREATE INDEX idx_gh_lang ON github_repos(language);
CREATE INDEX idx_gh_created ON github_repos(created_at);

-- App Store App 元数据（iTunes Search API，公开）。
CREATE TABLE appstore_apps (
  app_id TEXT PRIMARY KEY, bundle_id TEXT, name TEXT, developer TEXT, developer_id TEXT,
  seller_name TEXT, category TEXT, category_id TEXT, genres TEXT,
  description TEXT, release_date TEXT, current_version_release_date TEXT,
  version TEXT, price REAL, currency TEXT, formatted_price TEXT,
  rating REAL, rating_count INTEGER, rating_current_version REAL,
  rating_count_current_version INTEGER, content_rating TEXT, minimum_os_version TEXT,
  file_size_bytes INTEGER, languages TEXT, features TEXT, advisories TEXT,
  release_notes TEXT, icon TEXT, screenshots TEXT, ipad_screenshots TEXT,
  store_url TEXT, source TEXT, fetched_at TEXT
);
CREATE INDEX idx_as_rating ON appstore_apps(rating_count DESC);
CREATE INDEX idx_as_cat ON appstore_apps(category);

-- App Store 榜单快照：同一天同一 chart 的名次。
CREATE TABLE appstore_charts (
  key TEXT PRIMARY KEY, chart TEXT, country TEXT, rank INTEGER, date TEXT,
  app_id TEXT, bundle_id TEXT, name TEXT, developer TEXT, developer_url TEXT,
  category TEXT, category_id TEXT, release_date TEXT, price REAL, currency TEXT,
  icon TEXT, store_url TEXT, fetched_at TEXT
);
CREATE INDEX idx_asc_chart ON appstore_charts(chart, date, rank);
CREATE INDEX idx_asc_app ON appstore_charts(app_id);

-- Google Play App 详情（无头 Chrome 渲染公开页）。
CREATE TABLE play_apps (
  app_id TEXT PRIMARY KEY, name TEXT, developer TEXT, developer_url TEXT,
  category TEXT, category_slug TEXT, description TEXT, description_full TEXT,
  rating REAL, rating_count_text TEXT, rating_label TEXT, installs_text TEXT,
  content_rating TEXT, updated_on TEXT, icon TEXT, screenshots TEXT,
  store_url TEXT, source TEXT, fetched_at TEXT
);
CREATE INDEX idx_pa_rating ON play_apps(rating DESC);

-- Google Play 榜单快照。
CREATE TABLE play_charts (
  key TEXT PRIMARY KEY, chart TEXT, country TEXT, rank INTEGER, date TEXT,
  app_id TEXT, name TEXT, store_url TEXT, fetched_at TEXT
);
CREATE INDEX idx_pc_chart ON play_charts(chart, date, rank);
CREATE INDEX idx_pc_app ON play_charts(app_id);

-- Meta 广告资料库（公开搜索页，不登录）。running_days 是采集当时的连投天数。
-- page_url 是广告主主页链接：入库的每一条都能靠它核验「确实是这家公司投的」，
-- 见 collector/sources/meta.mjs 的口径说明（Meta 搜索是关键词乱序匹配，
-- 不做判定的话一半以上是蹭词竞品广告）。
CREATE TABLE meta_ads (
  ad_id TEXT PRIMARY KEY, advertiser TEXT, page_url TEXT, status TEXT,
  started_running_on TEXT, running_days INTEGER, country TEXT,
  ad_copy TEXT, landing_pages TEXT, detail_url TEXT,
  media_type TEXT, media_count INTEGER, media_sample TEXT,
  query TEXT, matched INTEGER, source TEXT, fetched_at TEXT
);
CREATE INDEX idx_ma_days ON meta_ads(running_days DESC);
CREATE INDEX idx_ma_adv ON meta_ads(advertiser);
"""


def js(v):
    """把 list / dict 存成 JSON 字符串；None 原样。"""
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return v


def num(v, cast=int):
    """数字列：jsonl 里可能是字符串（'92'）也可能是数字，统一转。转不动返回 None。"""
    if v is None or v == '':
        return None
    try:
        return cast(v)
    except (TypeError, ValueError):
        return None


def flag(v):
    """bool → 0/1；None 保持 None（不能默认 0，那会把「未知」说成「否」）。"""
    return None if v is None else (1 if v else 0)


# 字段映射：jsonl 里的 camelCase → 表里的 snake_case。
# 只收 SCHEMA 里真实存在的列，多余的字段（如 raw / 内部标记）不进库。
MAP = {
    'github_repos': {
        'repo_id': ('repoId', None), 'full_name': ('fullName', None),
        'name': ('name', None), 'owner': ('owner', None),
        'owner_type': ('ownerType', None), 'description': ('description', None),
        'stars': ('stars', int), 'forks': ('forks', int),
        'watchers': ('watchers', int), 'open_issues': ('openIssues', int),
        'language': ('language', None), 'topics': ('topics', js),
        'license': ('license', None), 'homepage': ('homepage', None),
        'is_fork': ('isFork', flag), 'is_archived': ('isArchived', flag),
        'created_at': ('createdAt', None), 'updated_at': ('updatedAt', None),
        'pushed_at': ('pushedAt', None), 'size': ('size', int),
        'html_url': ('htmlUrl', None), 'query': ('query', None),
        'query_text': ('queryText', None), 'fetched_at': ('fetchedAt', None),
    },
    'appstore_apps': {
        'app_id': ('appId', None), 'bundle_id': ('bundleId', None),
        'name': ('name', None), 'developer': ('developer', None),
        'developer_id': ('developerId', None), 'seller_name': ('sellerName', None),
        'category': ('category', None), 'category_id': ('categoryId', None),
        'genres': ('genres', js), 'description': ('description', None),
        'release_date': ('releaseDate', None),
        'current_version_release_date': ('currentVersionReleaseDate', None),
        'version': ('version', None), 'price': ('price', float),
        'currency': ('currency', None), 'formatted_price': ('formattedPrice', None),
        'rating': ('rating', float), 'rating_count': ('ratingCount', int),
        'rating_current_version': ('ratingCurrentVersion', float),
        'rating_count_current_version': ('ratingCountCurrentVersion', int),
        'content_rating': ('contentRating', None),
        'minimum_os_version': ('minimumOsVersion', None),
        'file_size_bytes': ('fileSizeBytes', int), 'languages': ('languages', js),
        'features': ('features', js), 'advisories': ('advisories', js),
        'release_notes': ('releaseNotes', None), 'icon': ('icon', None),
        'screenshots': ('screenshots', js), 'ipad_screenshots': ('ipadScreenshots', js),
        'store_url': ('storeUrl', None), 'source': ('source', None),
        'fetched_at': ('fetchedAt', None),
    },
    'appstore_charts': {
        'key': ('key', None), 'chart': ('chart', None), 'country': ('country', None),
        'rank': ('rank', int), 'date': ('date', None), 'app_id': ('appId', None),
        'bundle_id': ('bundleId', None), 'name': ('name', None),
        'developer': ('developer', None), 'developer_url': ('developerUrl', None),
        'category': ('category', None), 'category_id': ('categoryId', None),
        'release_date': ('releaseDate', None), 'price': ('price', float),
        'currency': ('currency', None), 'icon': ('icon', None),
        'store_url': ('storeUrl', None), 'fetched_at': ('fetchedAt', None),
    },
    'play_apps': {
        'app_id': ('appId', None), 'name': ('name', None),
        'developer': ('developer', None), 'developer_url': ('developerUrl', None),
        'category': ('category', None), 'category_slug': ('categorySlug', None),
        'description': ('description', None),
        'description_full': ('descriptionFull', None),
        'rating': ('rating', float), 'rating_count_text': ('ratingCountText', None),
        'rating_label': ('ratingLabel', None), 'installs_text': ('installsText', None),
        'content_rating': ('contentRating', None), 'updated_on': ('updatedOn', None),
        'icon': ('icon', None), 'screenshots': ('screenshots', js),
        'store_url': ('storeUrl', None), 'source': ('source', None),
        'fetched_at': ('fetchedAt', None),
    },
    'play_charts': {
        'key': ('key', None), 'chart': ('chart', None), 'country': ('country', None),
        'rank': ('rank', int), 'date': ('date', None), 'app_id': ('appId', None),
        'name': ('name', None), 'store_url': ('storeUrl', None),
        'fetched_at': ('fetchedAt', None),
    },
    'meta_ads': {
        'ad_id': ('adId', None), 'advertiser': ('advertiser', None),
        'page_url': ('pageUrl', None),
        'status': ('status', None), 'started_running_on': ('startedRunningOn', None),
        'running_days': ('runningDays', int), 'country': ('country', None),
        'ad_copy': ('adCopy', js), 'landing_pages': ('landingPages', js),
        'detail_url': ('detailUrl', None), 'media_type': ('mediaType', None),
        'media_count': ('mediaCount', int), 'media_sample': ('mediaSample', None),
        'query': ('query', None), 'matched': ('matched', flag),
        'source': ('source', None), 'fetched_at': ('fetchedAt', None),
    },
}


def load(fn):
    p = os.path.join(SELF, fn)
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def build(check_only=False):
    if not os.path.exists(DB):
        print('找不到数据库：%s' % DB, file=sys.stderr)
        print('先跑 python3 scripts/build_db.py 建基础库。', file=sys.stderr)
        return 2

    con = sqlite3.connect(DB)
    try:
        cur = con.cursor()
        if check_only:
            print('检查模式：只报告，不写库\n')
        else:
            for t, _, _ in TABLES:
                cur.execute('DROP TABLE IF EXISTS %s' % t)
            cur.executescript(SCHEMA)

        total = 0
        for t, fn, pk in TABLES:
            rows = load(fn)
            cols = list(MAP[t].keys())
            if not rows:
                print('  %-18s   0 行（%s 不存在或为空）' % (t, fn))
                continue
            vals = []
            bad_pk = 0
            seen = set()
            dup = 0
            for r in rows:
                rec = {}
                for col, (src, cast) in MAP[t].items():
                    v = r.get(src)
                    rec[col] = cast(v) if cast else v
                k = rec[pk]
                if not k:
                    bad_pk += 1
                    continue
                if k in seen:
                    dup += 1
                    continue
                seen.add(k)
                vals.append(tuple(rec[c] for c in cols))

            if not check_only:
                cur.executemany(
                    'INSERT INTO %s (%s) VALUES (%s)'
                    % (t, ','.join(cols), ','.join('?' * len(cols))), vals)
            total += len(vals)
            note = []
            if bad_pk:
                note.append('空主键跳过 %d' % bad_pk)
            if dup:
                note.append('重复主键跳过 %d' % dup)
            print('  %-18s %4d 行%s' % (t, len(vals), '（%s）' % '，'.join(note) if note else ''))

        if not check_only:
            con.commit()
            print('\n完成：%d 行写入 %s' % (total, os.path.relpath(DB, ROOT)))
        else:
            print('\n检查完成：共 %d 行可导入（未写库）' % total)
        return 0
    finally:
        con.close()


if __name__ == '__main__':
    sys.exit(build('--check' in sys.argv))
