// Meta 广告资料库（公开透明库，无需登录）：无头 Chrome 渲染搜索页，只读提取广告卡片。
//
// 关于「口径」—— 这是本文件最重要的一件事：
// Meta 的搜索框是 `search_type=keyword_unordered`，也就是**关键词乱序匹配**：搜
// Duolingo 会把文案里出现过 Duolingo 的竞品广告（Loora、Kodree）一起捞出来。实测
// 旧口径 50 条里只有 24 条的广告主真的等于搜索词（见 docs/DATA_PROVENANCE.md）。
// 试过 `search_type=page` 和 `view_all_page_id` 两种精确过滤，Meta 会把 URL 静默
// 重定向回 keyword_unordered，也拿不到 page_id（见 collector/probe_meta2.mjs）。
//
// 所以这里改用「卡片上的广告主主页链接」做精确判定：
//   - 每张卡片都带一个指向广告主主页的 facebook.com 链接（vanity 名或数字 ID）
//   - 只保留主页/广告主名与搜索词对得上的卡片，其余记进 meta_rejected.json，不入库
// 同时落 pageUrl / matched 两个字段，让「这条为什么在这」可以事后核验，而不是猜。
import { launchBrowser, newPage, JsonlStore, writeJson, log, sleep } from '../lib/common.mjs';

const SOURCE = 'meta';

// 广告主关键词（公开搜索，无需登录）。
const ADVERTISER_QUERIES = [
  'Duolingo', 'Canva', 'Notion', 'Calm', 'Headspace',
  'Shopify', 'Squarespace', 'Grammarly', 'Dropbox', 'Zoom',
];

// 归一化：去空白、标点、大小写，只留字母数字与中日韩，用于比对主页名与搜索词。
function norm(s) {
  return String(s || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
}

// 从广告主主页链接里取出可读的名字。
//   https://www.facebook.com/duolingo/        → duolingo
//   https://www.facebook.com/61584734633032/  → null（纯数字 ID，看不出是谁，不猜）
//   https://www.facebook.com/profile.php?id=… → null
function pageSlug(pageUrl) {
  if (!pageUrl) return null;
  const m = pageUrl.match(/facebook\.com\/([^/?#]+)\/?(?:[?#]|$)/);
  if (!m) return null;
  const seg = m[1];
  if (/^(profile\.php|ads|sharer|pages|groups|watch|events|login|help|about)$/i.test(seg)) return null;
  if (/^\d+$/.test(seg)) return null;
  try {
    return decodeURIComponent(seg);
  } catch {
    return seg;
  }
}

// 这条广告是不是「搜索词那家公司」投的。
// 判定只用可核验的证据：主页 slug 与广告主名。不看文案 —— 竞品的文案里出现
// 搜索词，正是要排除的那种情况。
//
// 分两种情况，证据强度不同，要求也不同：
//
// A) 主页 slug 拿得到（facebook.com/duolingo/ 这种 vanity 名）
//    要求 slug 和广告主名**都**以前缀对上。两个都要，不是任一：
//      只看名 → "Zoomera: Super Camera HD"、"Jesus Canvas" 这类蹭词广告主
//               名字以搜索词开头，实际是另一家公司
//      只看 slug → 认不出「挂着官方主页、但主体不是品牌自己」的合作广告
//
// B) 主页是数字 ID 或 profile.php（看不出是谁）
//    退到广告主名，且要求归一化后**完全相等**，不接受前缀：
//      "HEADSPA'ce" → headspace  == 搜 headspace → 收（品牌写法差异）
//      "Zoomera: Super Camera HD" → zoomerasupercamerahd ≠ zoom → 丢（蹭词）
//    不用前缀是因为此时只有名字一个证据，前缀会把 "Zoom Video..." 这类也放进来。
//
// 注意「Dropbox with lizabanks11」这类**合作广告会入库**（slug=Dropbox、名字以
// Dropbox 开头，两个条件都过）。这是有意的取舍：它的投放主体确实是 Dropbox，
// 落地页也是 Dropbox 的产品。想知道是不是合作广告，看广告主名里有没有 " with "。
//
// 实测（96 条入库 / 177 条剔除）广告主与搜索词不符的为 0 条。
// 代价是漏掉品牌名在中间的真广告主 —— 宁可漏，不可把竞品说成它。
function matchesAdvertiser(advertiser, pageUrl, query) {
  const q = norm(query);
  if (!q) return false;
  const a = norm(advertiser);
  if (!a) return false;
  const slug = pageSlug(pageUrl);
  if (!slug) return a === q;
  return norm(slug).startsWith(q) && a.startsWith(q);
}

// 卡片内提取（纯 DOM 只读）
function extractCards() {
  const out = [];
  const seen = new Set();
  const nodes = [...document.querySelectorAll('div')].filter(
    (d) => d.innerText && /Library ID:\s*\d+/.test(d.innerText) && d.innerText.length < 3000
  );
  for (const n of nodes) {
    const text = n.innerText;
    const idMatch = text.match(/Library ID:\s*(\d+)/);
    if (!idMatch) continue;
    const adId = idMatch[1];
    if (seen.has(adId)) continue;

    // 只保留"最外层"卡片：其父级不应再含同一 Library ID 且文本更短
    const parent = n.parentElement;
    if (parent && parent.innerText && /Library ID:\s*\d+/.test(parent.innerText) && parent.innerText.length < 3000) {
      continue;
    }
    seen.add(adId);

    const started = text.match(/Started running on ([A-Za-z]{3} \d{1,2}, \d{4})/);
    const clean = text.replace(/\u200b/g, '');
    const firstLine = clean.split('\n').map((s) => s.trim()).filter(Boolean)[0] || '';
    const status = /^Active$/i.test(firstLine) ? 'active' : /^Inactive$/i.test(firstLine) ? 'inactive' : 'unknown';
    const days = started
      ? Math.max(0, Math.round((Date.now() - new Date(started[1]).getTime()) / 86400000))
      : null;

    const rawLinks = [...n.querySelectorAll('a[href]')].map((a) => a.getAttribute('href') || '');

    // 广告主主页：facebook.com/<slug>/ 形式，排除广告详情页与站内功能页。
    const pageUrl =
      rawLinks.find(
        (h) =>
          /^https?:\/\/(www\.)?facebook\.com\/[^/?#]+\/?(?:[?#]|$)/.test(h) &&
          !/\/ads\/library\//.test(h) &&
          !/\/(profile\.php|sharer|pages|groups|watch|events|login|help|about)\b/i.test(h)
      ) || null;

    // 落地页：Meta 用 l.facebook.com/l.php?u=<urlencoded> 跳转，解码还原真实落地页
    const landing = [];
    for (const h of rawLinks) {
      if (!/^https?:\/\//.test(h)) continue;
      const m = h.match(/[?&]u=([^&]+)/);
      let target = h;
      if (m) {
        try {
          target = decodeURIComponent(m[1]);
        } catch {
          /* 保留原值 */
        }
      }
      if (/facebook\.com|instagram\.com|meta\.com/.test(target)) continue;
      landing.push(target);
    }

    // 素材类型：图片 / 视频 / 多图
    const imgs = [...n.querySelectorAll('img')].map((i) => i.getAttribute('src')).filter(Boolean);
    const videos = [...n.querySelectorAll('video')].length;
    const mediaType = videos > 0 ? 'video' : imgs.length > 1 ? 'image_multi' : imgs.length === 1 ? 'image' : 'unknown';

    // 广告主：卡片中的"Sponsored"前一行
    let advertiser = null;
    const lines = text.split('\n').map((s) => s.trim()).filter(Boolean);
    const sIdx = lines.findIndex((l) => /^Sponsored$/i.test(l));
    if (sIdx > 0) advertiser = lines[sIdx - 1];

    // 文案：过滤界面噪声
    const NOISE =
      /Library ID|Started running|Platforms|EU transparency|Open Dropdown|See ad details|^Active$|^Inactive$|^Sponsored$|^Learn more$|multiple versions|use this creative and text|^This ad has/;
    const copy = lines
      .filter((l) => l.length > 20 && !NOISE.test(l))
      .slice(0, 3);

    // 广告详情页（公开只读链接）
    const detailHref = rawLinks.find((h) => /ads\/library\/\?id=/.test(h)) || null;

    out.push({
      adId,
      status,
      startedRunningOn: started ? started[1] : null,
      runningDays: days,
      advertiser,
      pageUrl,
      adCopy: copy,
      landingPages: [...new Set(landing)].slice(0, 3),
      detailUrl: detailHref
        ? detailHref
        : `https://www.facebook.com/ads/library/?id=${adId}`,
      mediaType,
      mediaCount: imgs.length + videos,
      mediaSample: imgs[0] || null,
    });
  }
  return out;
}

export async function run({ limit } = {}) {
  const store = new JsonlStore('meta_ads.jsonl', 'adId');
  const browser = await launchBrowser();
  const sample = [];
  const rejected = [];
  let consecutiveFailures = 0;
  const perQuery = limit ? Math.max(5, Math.ceil(limit / ADVERTISER_QUERIES.length)) : 30;

  try {
    const page = await newPage(browser);
    for (const q of ADVERTISER_QUERIES) {
      const url =
        'https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=US' +
        `&q=${encodeURIComponent(q)}&locale=en_US`;
      try {
        const resp = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 90000 });
        // Meta 首次访问会返回 403 challenge，但 DOM 仍会渲染出结果；这里记录但不中断
        const status = resp ? resp.status() : null;
        if (status && status >= 500) {
          consecutiveFailures++;
          log('warn', SOURCE, `${q} HTTP ${status}`);
          if (consecutiveFailures >= 3) {
            log('error', SOURCE, '连续 3 次 5xx，停止');
            break;
          }
          await sleep(5000);
          continue;
        }
        // 轮询等待结果列表渲染（Meta 首屏是 challenge，DOM 稍后才填充）
        let ready = false;
        for (let i = 0; i < 12 && !ready; i++) {
          await sleep(5000);
          ready = await page.evaluate(() => /Library ID:\s*\d+/.test(document.body.innerText));
        }
        if (!ready) throw new Error('60s 内未渲染出广告卡片');

        const totalText = await page.evaluate(() => {
          const m = document.body.innerText.match(/~?([\d,]+)\s+results/i);
          return m ? m[1] : null;
        });

        // 首屏只有一屏，往下滚再采，直到凑够 perQuery 或没有新卡片。
        const collected = new Map();
        for (let round = 0; round < 6 && collected.size < perQuery; round++) {
          const cards = await page.evaluate(extractCards);
          let fresh = 0;
          for (const c of cards) {
            if (!collected.has(c.adId)) {
              collected.set(c.adId, c);
              fresh++;
            }
          }
          if (fresh === 0) break;                 // 这一屏没有新广告了
          await page.evaluate(() => window.scrollBy(0, window.innerHeight * 2));
          await sleep(2500);
        }

        let added = 0;
        let kept = 0;
        let dropped = 0;
        for (const c of collected.values()) {
          const ok = matchesAdvertiser(c.advertiser, c.pageUrl, q);
          if (!ok) {
            // 竞品 / 蹭词广告：不入库，但把「为什么被丢」记下来，
            // 否则下次没人说得清口径，也没法证明不是全靠猜。
            dropped++;
            rejected.push({
              adId: c.adId, query: q, advertiser: c.advertiser, pageUrl: c.pageUrl,
              reason: '广告主与搜索词不符（关键词乱序匹配捞进来的）',
            });
            continue;
          }
          kept++;
          if (store.append({
            ...c,
            query: q,
            matched: true,
            country: 'US',
            source: 'meta_ad_library_public',
            fetchedAt: new Date().toISOString(),
          })) added++;
        }
        consecutiveFailures = 0;
        log('info', SOURCE, `${q}: 页面结果约 ${totalText ?? '?'} 条，提取 ${collected.size} 条，`
          + `匹配广告主 ${kept} 条（新增 ${added}），剔除非目标广告主 ${dropped} 条`, {
          httpStatus: status,
        });
      } catch (e) {
        consecutiveFailures++;
        log('warn', SOURCE, `${q} 失败: ${e.message}`);
        if (consecutiveFailures >= 3) {
          log('error', SOURCE, '连续 3 次失败，停止 Meta 采集');
          break;
        }
      }
      await sleep(4000); // 礼貌间隔
    }

    const fs = await import('node:fs');
    const lines = fs.readFileSync(store.file, 'utf8').trim().split('\n').slice(0, 5);
    for (const l of lines) {
      const o = JSON.parse(l);
      sample.push({
        adId: o.adId,
        query: o.query,
        advertiser: o.advertiser,
        status: o.status,
        started: o.startedRunningOn,
        days: o.runningDays,
        media: o.mediaType,
        landing: (o.landingPages[0] || '').slice(0, 45),
        copy: (o.adCopy[0] || '').slice(0, 45),
      });
    }
    console.log('\n=== Meta 广告库 样例（5 条）===');
    console.table(sample);
    if (rejected.length) {
      console.log(`\n=== 本轮剔除 ${rejected.length} 条（示例 8 条）===`);
      console.table(rejected.slice(0, 8).map((r) => ({
        query: r.query,
        advertiser: (r.advertiser || '').slice(0, 34),
        page: (r.pageUrl || '').replace('https://www.facebook.com/', '').slice(0, 26),
      })));
    }
  } finally {
    await browser.close();
  }

  const summary = {
    source: SOURCE,
    fetchedAt: new Date().toISOString(),
    ads: store.summary(),
    rejectedThisRun: rejected.length,
  };
  writeJson('meta_summary.json', summary);
  writeJson('meta_rejected.json', {
    _comment: '关键词乱序匹配捞进来、但广告主不是搜索词那家的广告。留档是为了让口径可核验：'
      + '入库的每一条都能对上 pageUrl，剔除的每一条都能说清原因。',
    count: rejected.length,
    items: rejected,
  });
  log('info', SOURCE, '完成', summary);
  return { summary, sample };
}
