// Google Play：无头 Chrome 渲染公开页面（榜单 + App 详情），只读、不登录。
import { launchBrowser, newPage, JsonlStore, writeJson, log, sleep, UA } from '../lib/common.mjs';

const SOURCE = 'play';
const CHART_URLS = [
  { url: 'https://play.google.com/store/apps/top?hl=en&gl=us', label: 'top_overall' },
  { url: 'https://play.google.com/store/apps/category/EDUCATION?hl=en&gl=us', label: 'education' },
  { url: 'https://play.google.com/store/apps/category/PRODUCTIVITY?hl=en&gl=us', label: 'productivity' },
  { url: 'https://play.google.com/store/apps/category/GAME?hl=en&gl=us', label: 'games' },
  { url: 'https://play.google.com/store/apps/category/FINANCE?hl=en&gl=us', label: 'finance' },
];

// 详情页内执行的提取函数（纯只读 DOM 读取）
function extractDetail() {
  const t = (sel, root = document) => {
    const el = root.querySelector(sel);
    return el ? el.textContent.trim() : null;
  };
  const out = {};
  out.name = t('h1 span[itemprop="name"]') || t('h1');
  const dev = document.querySelector('a[href^="/store/apps/dev"] span');
  out.developer = dev ? dev.textContent.trim() : null;
  const devLink = document.querySelector('a[href^="/store/apps/dev"]');
  out.developerUrl = devLink ? 'https://play.google.com' + devLink.getAttribute('href') : null;

  const genre = document.querySelector('[itemprop="genre"] a[href^="/store/apps/category"]');
  out.category = genre ? genre.getAttribute('aria-label') : null;
  out.categorySlug = genre ? (genre.getAttribute('href') || '').split('/').pop() : null;

  const star = document.querySelector('[itemprop="starRating"] [role="img"]');
  out.ratingLabel = star ? star.getAttribute('aria-label') : null;
  out.rating = star ? parseFloat(t('span[aria-hidden="true"]', star)) : null;

  // 信息徽章：值在 .ClM7O，标签在 .g1rdde；
  // 但评分数是整段文本放在 .g1rdde 里（如 "52.7M reviews"）
  const labels = [...document.querySelectorAll('div.g1rdde')];
  for (const lab of labels) {
    const label = lab.textContent.trim();
    const valBox = lab.parentElement && lab.parentElement.querySelector('div.ClM7O');
    const value = valBox ? valBox.textContent.trim() : '';
    const reviewText = label.match(/^([\d.,]+\s*[KMB]?)\s*reviews?$/i);
    if (reviewText) out.ratingCountText = reviewText[1].replace(/\s+/g, '');
    else if (/downloads/i.test(label)) out.installsText = value;
  }
  const cr = document.querySelector('[itemprop="contentRating"]');
  out.contentRating = cr ? cr.textContent.trim() : null;

  // Updated on
  const lbls = [...document.querySelectorAll('div.lXlx5')];
  for (const l of lbls) {
    const label = l.textContent.trim();
    const val = l.nextElementSibling ? l.nextElementSibling.textContent.trim() : null;
    if (/updated on/i.test(label)) out.updatedOn = val;
    if (/released on/i.test(label)) out.releasedOn = val;
  }

  const icon = document.querySelector('img[itemprop="image"]');
  out.icon = icon ? icon.getAttribute('src') : null;

  // 简介：短版在 meta[itemprop=description] 的 content 里；展开后的全文在 [data-g-id="description"]
  const descMeta = document.querySelector('meta[itemprop="description"]');
  const descFull = document.querySelector('[data-g-id="description"]');
  out.description = (descMeta ? descMeta.getAttribute('content') : null) || null;
  out.descriptionFull = descFull ? descFull.textContent.trim().slice(0, 4000) : null;

  // 截图：alt 形如 "Screenshot 3 of 24"
  out.screenshots = [...document.querySelectorAll('img')]
    .filter((i) => /^Screenshot \d+ of \d+/i.test(i.getAttribute('alt') || ''))
    .map((i) => i.getAttribute('src'))
    .filter(Boolean)
    .slice(0, 12);

  out.storeUrl = location.href;
  return out;
}

async function collectChartIds(page, chart, chartStore) {
  const today = new Date().toISOString().slice(0, 10);
  try {
    const resp = await page.goto(chart.url, { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (!resp || resp.status() >= 400) {
      log('warn', SOURCE, `榜单页 ${chart.label} HTTP ${resp ? resp.status() : 'null'}`);
      return [];
    }
    await sleep(2500);

    // 榜单是懒加载的：固定 sleep 2.5s 抓到的条数在多次运行间波动很大
    // （实测 top_overall 248~288、education 79~105、games 145~163）。
    // 这里滚动到底并等「anchor 数连续两次不变」再抓，maxScrolls 兜底防死循环。
    const countAnchors = () =>
      page.evaluate(() => document.querySelectorAll('a[href*="/store/apps/details?id="]').length);
    let prev = await countAnchors();
    let stable = 0;
    for (let i = 0; i < 12 && stable < 2; i++) {
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      await sleep(1200);
      const cur = await countAnchors();
      if (cur === prev) stable++;
      else {
        stable = 0;
        prev = cur;
      }
    }

    const items = await page.evaluate(() => {
      // 榜单页有两种版式，名称所在的元素不同：
      //   卡片式（top / 部分 category）→ div.Epkrse
      //   列表式（category 下的次级榜）→ span.sT93pb.OnEJge
      // 类名是 Google 混淆过的，会随改版失效，所以再兜一层「第一个非纯数字的叶子文本」。
      // 早期版本用 a.querySelector('div, span')，取到的是第一个 div（纯图标容器，
      // 文本为空），导致 name 字段 74.9% 为空。
      const pickName = (a) => {
        const el =
          a.querySelector('div.Epkrse') ||
          a.querySelector('span.sT93pb.OnEJge') ||
          a.querySelector('span.DdYX5');
        if (el) {
          const t = el.textContent.trim();
          if (t) return t.slice(0, 120);
        }
        // 兜底：叶子节点里第一个不是纯数字 / 不是评分 / 不是分类名的文本
        const leaves = [...a.querySelectorAll('*')].filter(
          (e) => e.children.length === 0 && e.textContent.trim()
        );
        for (const e of leaves) {
          const t = e.textContent.trim();
          if (/^\d+(\.\d+)?$/.test(t)) continue;        // 排名 / 评分
          if (/^star$/i.test(t)) continue;              // 星标图标
          if (/^(everyone|teen|mature|rated)/i.test(t)) continue;
          return t.slice(0, 120);
        }
        return null;
      };
      const seen = new Map();
      const anchors = [...document.querySelectorAll('a[href*="/store/apps/details?id="]')];
      for (const a of anchors) {
        const m = a.getAttribute('href').match(/id=([A-Za-z0-9._]+)/);
        if (!m) continue;
        const id = m[1];
        if (seen.has(id)) continue;
        seen.set(id, { appId: id, name: pickName(a) });
      }
      return [...seen.values()];
    });
    const ids = [];
    items.forEach((it, i) => {
      chartStore.append({
        key: `${chart.label}|${today}|${it.appId}`,
        chart: chart.label,
        country: 'us',
        rank: i + 1,
        date: today,
        appId: it.appId,
        name: it.name,
        storeUrl: `https://play.google.com/store/apps/details?id=${it.appId}&hl=en&gl=us`,
        fetchedAt: new Date().toISOString(),
      });
      ids.push(it.appId);
    });
    log('info', SOURCE, `榜单 ${chart.label} 发现 ${ids.length} 个 App`);
    return ids;
  } catch (e) {
    log('error', SOURCE, `榜单 ${chart.label} 失败`, { err: e.message });
    return [];
  }
}

async function fetchDetail(page, appId) {
  const url = `https://play.google.com/store/apps/details?id=${encodeURIComponent(appId)}&hl=en&gl=us`;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const resp = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
      if (resp && resp.status() === 404) return null;
      if (resp && (resp.status() === 429 || resp.status() === 503)) {
        const backoff = 5000 * 2 ** attempt;
        log('warn', SOURCE, `详情页 HTTP ${resp.status()}，退避 ${backoff}ms`, { appId });
        await sleep(backoff);
        continue;
      }
      await sleep(1500);
      const data = await page.evaluate(extractDetail);
      if (!data.name) return null;
      return { appId, ...data };
    } catch (e) {
      log('warn', SOURCE, `详情 ${appId} 第 ${attempt + 1} 次失败：${e.message}`);
      await sleep(3000 * (attempt + 1));
    }
  }
  return null;
}

export async function run({ limit } = {}) {
  const chartStore = new JsonlStore('play_charts.jsonl', 'key');
  const appStore = new JsonlStore('play_apps.jsonl', 'appId');
  const browser = await launchBrowser();
  const sample = [];
  let consecutiveFailures = 0;
  try {
    const page = await newPage(browser);
    const allIds = [];
    for (const chart of CHART_URLS) {
      const ids = await collectChartIds(page, chart, chartStore);
      for (const id of ids) if (!allIds.includes(id)) allIds.push(id);
      await sleep(1500);
    }
    // 详情去重：本次已写过的 appId 不再重抓（跨批次增量由 JsonlStore 保证）
    const pending = [...new Set(allIds)].filter((id) => !appStore.has(id));
    // limit 用 != null 判断：limit=0 是「只跑榜单、不抓详情」的有效取值，
    // 写成 `limit ? ... : ...` 会把 0 当成「不限量」，一口气把几百个详情全抓了。
    const target = limit != null ? pending.slice(0, limit) : pending;
    log('info', SOURCE, `待抓详情 ${target.length} 个（已有 ${appStore.keys.size}）`);

    for (const id of target) {
      const d = await fetchDetail(page, id);
      if (!d) {
        consecutiveFailures++;
        log('warn', SOURCE, `详情缺失/失败 ${id}`);
        if (consecutiveFailures >= 8) {
          log('error', SOURCE, '连续失败达 8 次，停止以避免死循环');
          break;
        }
        await sleep(2500);
        continue;
      }
      consecutiveFailures = 0;
      appStore.append({ ...d, source: 'play_details_page', fetchedAt: new Date().toISOString() });
      await sleep(2500); // 礼貌间隔
    }

    const fs = await import('node:fs');
    const lines = fs.readFileSync(appStore.file, 'utf8').trim().split('\n').slice(0, 5);
    for (const l of lines) {
      const o = JSON.parse(l);
      sample.push({
        appId: o.appId,
        name: o.name,
        developer: o.developer,
        category: o.category,
        rating: o.rating,
        ratingCount: o.ratingCountText,
        installs: o.installsText,
        updatedOn: o.updatedOn,
        icon: o.icon ? o.icon.slice(0, 60) + '…' : null,
      });
    }
    console.log('\n=== Google Play 样例（5 条）===');
    console.table(sample);
  } finally {
    await browser.close();
  }
  const summary = { source: SOURCE, fetchedAt: new Date().toISOString(), charts: chartStore.summary(), apps: appStore.summary() };
  writeJson('play_summary.json', summary);
  log('info', SOURCE, '完成', summary);
  return { summary, sample };
}
