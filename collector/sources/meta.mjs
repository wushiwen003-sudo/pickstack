// Meta 广告资料库（公开透明库，无需登录）：无头 Chrome 渲染搜索页，只读提取广告卡片。
import { launchBrowser, newPage, JsonlStore, writeJson, log, sleep } from '../lib/common.mjs';

const SOURCE = 'meta';

// 广告主关键词（公开搜索，无需登录）
const ADVERTISER_QUERIES = [
  'Duolingo', 'Canva', 'Notion', 'Calm', 'Headspace',
  'Shopify', 'Squarespace', 'Grammarly', 'Dropbox', 'Zoom',
];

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

    // 落地页：Meta 用 l.facebook.com/l.php?u=<urlencoded> 跳转，解码还原真实落地页
    const rawLinks = [...n.querySelectorAll('a[href]')].map((a) => a.getAttribute('href') || '');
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

        let cards = await page.evaluate(extractCards);
        cards = cards.slice(0, perQuery);
        let added = 0;
        for (const c of cards) {
          if (store.append({ ...c, query: q, country: 'US', source: 'meta_ad_library_public', fetchedAt: new Date().toISOString() })) {
            added++;
          }
        }
        consecutiveFailures = 0;
        log('info', SOURCE, `${q}: 页面结果约 ${totalText ?? '?'} 条，提取 ${cards.length} 条，新增 ${added}`, {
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
  } finally {
    await browser.close();
  }

  const summary = { source: SOURCE, fetchedAt: new Date().toISOString(), ads: store.summary() };
  writeJson('meta_summary.json', summary);
  log('info', SOURCE, '完成', summary);
  return { summary, sample };
}
