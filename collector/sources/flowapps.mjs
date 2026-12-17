// flows 背后的 App 元数据与评论：iTunes Lookup API + 客户评论 RSS（都是公开免登录）。
//
// 为什么单独一个源
// ----------------
// `flows` 表 166 行是从原站抓的付费墙拆解。用户要求「全部换自采」。这张表的字段分三类：
//
// 1. **公开可采**（本文件负责）：name / developer / category_en / release_date /
//    rating / ratings / pricing / age_days，以及评论侧的 reviews_* 与 backlash_*。
//    走 iTunes Lookup（一次最多 200 个 id，实测 166 个一次返回 164 个）与
//    `rss/customerreviews`（每页 50 条，最多 10 页 = 最近 500 条）。
//
// 2. **公开但本环境采不到**：副标题。Lookup 的 44 个字段里没有 subtitle；
//    `apps.apple.com` 在本机出口 IP 下 302 到中国区；`amp-api` 要 Bearer（401）。
//    与 imp_self_aso.py 同一结论 —— 留空，绝不拿 title 冒充。
//
// 3. **不能自采**：rev（月收入）/ dl（下载量）/ wow_pct / ads / wave /
//    paywall_steps / main_paywall / exit_steps / flags / screen_count / card_url
//    —— 全是原站的人工拆解与估算。留空，由 imp_self_flows.py 标注「未评测」。
//
// 关于评论口径 —— 必须说清，否则数据会被误读
// ------------------------------------------
// RSS 只给**最近 500 条**评论，不是全量。库里 `reviews_total`（如 StepsApp 是
// 3,725）也不是全量评分数（它的 `ratings` 是 1,781,621）—— 原站自己也是抽样。
// 所以这里的 `reviews_total` 是「本次采到的条数」，`backlash_pct` 是
// 「这批样本里 rating<=2 的占比」，两者都只能横向比较，不能当成绝对负面率。
//
// RSS 的两个坑（实测）：
//   - 第 11 页起返回空 body（不是 404，是空），所以最多翻 10 页。
//   - 响应是 gzip 但有时不带 Content-Encoding，urllib 直接读会炸
//     （`utf-8 codec can't decode byte 0x8b`）。这里用 fetch 自动解压。
import { politeJson, politeFetch, JsonlStore, writeJson, log, sleep } from '../lib/common.mjs';

const SOURCE = 'flowapps';
const COUNTRY = 'us';
const MAX_REVIEW_PAGES = 10;

// 从 SQLite 读 flows 的 appId。命令行传 --ids 也可以，但默认从库里读，
// 免得两处各维护一份清单导致漂移。
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { ROOT } from '../lib/common.mjs';

function flowIdsFromDb() {
  const db = path.join(ROOT, 'data', 'pickstack.db');
  if (!fs.existsSync(db)) return [];
  const out = execFileSync(
    'python3',
    ['-c', 'import sqlite3,sys;print("\\n".join(r[0].split("_",1)[1] for r in sqlite3.connect(sys.argv[1]).execute("SELECT key FROM flows ORDER BY slug")))', db],
    { encoding: 'utf8' }
  );
  return out.split('\n').map((s) => s.trim()).filter(Boolean);
}

// 归一化 Lookup 的一个 result。
function normalizeApp(r) {
  return {
    appId: String(r.trackId),
    name: r.trackName || null,
    sellerName: r.sellerName || null,
    artistName: r.artistName || null,
    bundleId: r.bundleId || null,
    primaryGenreName: r.primaryGenreName || null,
    genres: r.genres || [],
    rating: r.averageUserRating ?? null,
    ratingCount: r.userRatingCount ?? null,
    ratingCurrentVersion: r.averageUserRatingForCurrentVersion ?? null,
    ratingCountCurrentVersion: r.userRatingCountForCurrentVersion ?? null,
    price: r.price ?? null,
    currency: r.currency || null,
    formattedPrice: r.formattedPrice || null,
    releaseDate: r.releaseDate || null,
    currentVersionReleaseDate: r.currentVersionReleaseDate || null,
    version: r.version || null,
    fileSizeBytes: r.fileSizeBytes ?? null,
    minimumOsVersion: r.minimumOsVersion || null,
    contentAdvisoryRating: r.contentAdvisoryRating || null,
    trackContentRating: r.trackContentRating || null,
    icon: r.artworkUrl512 || r.artworkUrl100 || null,
    screenshotUrls: r.screenshotUrls || [],
    ipadScreenshotUrls: r.ipadScreenshotUrls || [],
    description: (r.description || '').slice(0, 4000),
    releaseNotes: (r.releaseNotes || '').slice(0, 2000),
    languageCodesISO2A: r.languageCodesISO2A || [],
    trackViewUrl: r.trackViewUrl || null,
    sellerUrl: r.sellerUrl || null,
  };
}

// 抓一个 App 的最近评论。返回 { total, neg, payNeg, negPct, quote, sample }。
//
// 「付费相关负面」的口径：标题或正文里命中订阅 / 扣费 / 退款 / 价格这类词，
// 且 rating <= 2。库里的 `reviews_pay_neg` 是原站人工判的，我们只能给一个
// 可复现的关键词口径 —— 所以字段名带 `kw` 后缀，避免与原站口径混淆。
const PAY_KW = /(subscri|billing|billed|charge|refund|money back|price|pricing|expensive|cost|paywall|trial|cancel|renew|purchase|付款|扣费|退款|订阅|价格|贵)/i;

async function fetchReviews(appId) {
  const all = [];
  for (let page = 1; page <= MAX_REVIEW_PAGES; page++) {
    const url =
      `https://itunes.apple.com/${COUNTRY}/rss/customerreviews/page=${page}` +
      `/id=${appId}/sortBy=mostRecent/json`;
    let data;
    try {
      data = await politeJson(url, { source: SOURCE, minIntervalMs: 300, retries: 2 });
    } catch (e) {
      // 第 11 页起是空 body，politeJson 会抛解析失败 —— 正常停止，不是错误。
      break;
    }
    const entries = data?.feed?.entry;
    if (!Array.isArray(entries) || entries.length === 0) break;
    for (const e of entries) {
      const rating = Number(e['im:rating']?.label);
      if (!Number.isFinite(rating)) continue;
      all.push({
        id: e.id?.label || null,
        rating,
        title: e.title?.label || '',
        body: e.content?.label || '',
        version: e['im:version']?.label || null,
        updated: e.updated?.label || null,
      });
    }
    if (entries.length < 50) break; // 最后一页不满 50 条
    await sleep(300);
  }

  const neg = all.filter((r) => r.rating <= 2);
  const payNeg = neg.filter((r) => PAY_KW.test(`${r.title} ${r.body}`));
  // 引用：取最新一条负面评论的「标题 — 正文前 120 字」，与库里 backlash_quote
  // 的形态一致（库里是 `标题 — 正文…`）。
  const first = neg[0];
  const quote = first
    ? `${first.title} — ${first.body.replace(/\s+/g, ' ').slice(0, 120)}${first.body.length > 120 ? '…' : ''}`
    : null;

  return {
    total: all.length,
    neg: neg.length,
    payNegKw: payNeg.length,
    negPct: all.length ? Math.round((neg.length / all.length) * 1000) / 10 : null,
    quote,
    ratingDist: all.reduce((m, r) => {
      m[r.rating] = (m[r.rating] || 0) + 1;
      return m;
    }, {}),
    latestAt: all[0]?.updated || null,
  };
}

export async function run({ limit } = {}) {
  const store = new JsonlStore('flow_apps.jsonl', 'appId');
  let ids = flowIdsFromDb();
  if (!ids.length) {
    log('error', SOURCE, '库里读不到 flows.key，无法确定要采哪些 App');
    return { summary: { source: SOURCE, apps: store.summary() } };
  }
  if (limit) ids = ids.slice(0, limit);
  log('info', SOURCE, `待采 ${ids.length} 个 App（来自 flows.key）`);

  // Lookup 一次最多 200 个 id。分批，每批之间留间隔。
  const BATCH = 180;
  let ok = 0;
  const missing = [];
  for (let i = 0; i < ids.length; i += BATCH) {
    const chunk = ids.slice(i, i + BATCH);
    const url =
      `https://itunes.apple.com/lookup?id=${chunk.join(',')}&country=${COUNTRY}`;
    let data;
    try {
      data = await politeJson(url, { source: SOURCE, minIntervalMs: 1200, retries: 3 });
    } catch (e) {
      log('error', SOURCE, `Lookup 批次 ${i}–${i + chunk.length} 失败`, { err: e.message });
      continue;
    }
    const got = new Set();
    for (const r of data.results || []) {
      const app = normalizeApp(r);
      got.add(app.appId);
      if (store.append({ ...app, source: 'itunes_lookup', fetchedAt: new Date().toISOString() })) ok++;
    }
    for (const id of chunk) if (!got.has(id)) missing.push(id);
    log('info', SOURCE, `Lookup ${i + chunk.length}/${ids.length}：本批返回 ${got.size}/${chunk.length}，累计新增 ${ok}`);
    await sleep(1200);
  }

  if (missing.length) {
    log('warn', SOURCE, `${missing.length} 个 id Lookup 无结果（已下架或非美区）：${missing.join(', ')}`);
  }

  // 评论：逐个 App 翻 RSS。500 条/个 × 166 个 ≈ 1600 次请求，按 300ms 间隔约 8 分钟。
  // 已有评论的跳过（store 的 keyField 是 appId，评论单独一个文件）。
  const rstore = new JsonlStore('flow_reviews.jsonl', 'appId');
  let rOk = 0;
  const targets = ids.filter((id) => !rstore.has(id) && !missing.includes(id));
  log('info', SOURCE, `待采评论 ${targets.length} 个 App（已有 ${ids.length - targets.length - missing.length}）`);
  for (let i = 0; i < targets.length; i++) {
    const id = targets[i];
    try {
      const rv = await fetchReviews(id);
      rstore.append({ appId: id, ...rv, source: 'itunes_rss_reviews', fetchedAt: new Date().toISOString() });
      rOk++;
    } catch (e) {
      log('warn', SOURCE, `评论 ${id} 失败: ${e.message}`);
    }
    if ((i + 1) % 20 === 0) {
      log('info', SOURCE, `评论 ${i + 1}/${targets.length}，累计 ${rOk}`);
    }
  }

  const summary = {
    source: SOURCE,
    fetchedAt: new Date().toISOString(),
    requested: ids.length,
    missing,
    apps: store.summary(),
    reviews: rstore.summary(),
  };
  writeJson('flowapps_summary.json', summary);
  log('info', SOURCE, '完成', summary);
  return { summary };
}
