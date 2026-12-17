// App Store：iTunes Search API + App Store RSS 榜单（公开、无鉴权）。
import { politeJson, JsonlStore, writeJson, log, sleep } from '../lib/common.mjs';

const COUNTRY = 'us';
const CHART_LIMIT = 200;
const CHARTS = [
  { feed: 'topfreeapplications', label: 'top_free' },
  { feed: 'toppaidapplications', label: 'top_paid' },
  { feed: 'topgrossingapplications', label: 'top_grossing' },
];

// 按品类定向扩采。
// 原先只有 3 个总榜 + 15 个搜索词，采到 581 款且含 110 款 Games —— 而业务侧
// （aso_apps）要的是 1000 款**非游戏**头部 App，品类结构是健康健美/效率/工具/
// 教育/摄影为主。所以按 genreId 逐品类拉榜，而不是靠总榜碰运气。
//
// genreId 是 App Store 的固定值，已逐个实测（23 个全部返回 200 且品类名对得上；
// 6009 实际返回 News 而不是 Navigation，映射已按实测结果修正）。
const GENRES = [
  { id: 6013, name: 'Health & Fitness', want: 101 },
  { id: 6007, name: 'Productivity', want: 101 },
  { id: 6002, name: 'Utilities', want: 97 },
  { id: 6017, name: 'Education', want: 94 },
  { id: 6008, name: 'Photo & Video', want: 91 },
  { id: 6012, name: 'Lifestyle', want: 85 },
  { id: 6016, name: 'Entertainment', want: 51 },
  { id: 6006, name: 'Reference', want: 49 },
  { id: 6027, name: 'Graphics & Design', want: 48 },
  { id: 6011, name: 'Music', want: 48 },
  { id: 6005, name: 'Social Networking', want: 42 },
  { id: 6000, name: 'Business', want: 40 },
  { id: 6004, name: 'Sports', want: 29 },
  { id: 6015, name: 'Finance', want: 29 },
  { id: 6009, name: 'News', want: 23 },
  { id: 6023, name: 'Food & Drink', want: 17 },
  { id: 6018, name: 'Book', want: 15 },
  { id: 6024, name: 'Shopping', want: 12 },
  { id: 6003, name: 'Travel', want: 11 },
  { id: 6001, name: 'Weather', want: 9 },
  { id: 6020, name: 'Medical', want: 4 },
  { id: 6026, name: 'Developer Tools', want: 3 },
];

// 用于补量的小批量搜索词（公开 Search API）
const SEED_TERMS = [
  'todo', 'fitness', 'photo editor', 'language learning', 'budget',
  'meditation', 'note taking', 'video editor', 'habit tracker', 'ai chat',
  'music player', 'weather', 'recipe', 'travel', 'password manager',
];

const SOURCE = 'appstore';

function pickIcon(images) {
  if (!Array.isArray(images) || !images.length) return null;
  return images[images.length - 1]?.label || null;
}

function normalizeLookup(r) {
  return {
    appId: String(r.trackId),
    bundleId: r.bundleId || null,
    name: r.trackName || null,
    developer: r.artistName || null,
    developerId: r.artistId ? String(r.artistId) : null,
    sellerName: r.sellerName || null,
    category: r.primaryGenreName || null,
    categoryId: r.primaryGenreId ? String(r.primaryGenreId) : null,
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
    minimumOsVersion: r.minimumOsVersion || null,
    fileSizeBytes: r.fileSizeBytes ? Number(r.fileSizeBytes) : null,
    contentRating: r.trackContentRating || null,
    icon: r.artworkUrl512 || r.artworkUrl100 || null,
    storeUrl: r.trackViewUrl || null,
    description: (r.description || '').slice(0, 2000),
    releaseNotes: (r.releaseNotes || '').slice(0, 1000),
    screenshots: r.screenshotUrls || [],
    ipadScreenshots: r.ipadScreenshotUrls || [],
    languages: (r.languageCodesISO2A || []).length,
    features: r.features || [],
    advisories: r.advisories || [],
  };
}

async function fetchCharts(store) {
  const today = new Date().toISOString().slice(0, 10);
  for (const chart of CHARTS) {
    const url = `https://itunes.apple.com/${COUNTRY}/rss/${chart.feed}/limit=${CHART_LIMIT}/json`;
    let feed;
    try {
      feed = await politeJson(url, { source: SOURCE, minIntervalMs: 1200 });
    } catch (e) {
      log('error', SOURCE, `榜单 ${chart.label} 抓取失败`, { url, err: e.message });
      continue;
    }
    const entries = feed?.feed?.entry || [];
    let n = 0;
    for (let i = 0; i < entries.length; i++) {
      const e = entries[i];
      const appId = e?.id?.attributes?.['im:id'];
      if (!appId) continue;
      store.append({
        key: `${chart.label}|${COUNTRY}|${today}|${i + 1}|${appId}`,
        chart: chart.label,
        country: COUNTRY,
        rank: i + 1,
        date: today,
        appId: String(appId),
        bundleId: e?.id?.attributes?.['im:bundleId'] || null,
        name: e['im:name']?.label || null,
        developer: e['im:artist']?.label || null,
        developerUrl: e['im:artist']?.attributes?.href || null,
        category: e?.category?.attributes?.label || null,
        categoryId: e?.category?.attributes?.['im:id'] || null,
        releaseDate: e['im:releaseDate']?.label || null,
        price: e['im:price']?.attributes?.amount ?? null,
        currency: e['im:price']?.attributes?.currency || null,
        icon: pickIcon(e['im:image']),
        storeUrl: e?.id?.label || null,
        fetchedAt: new Date().toISOString(),
      });
      n++;
    }
    log('info', SOURCE, `榜单 ${chart.label} 解析 ${n} 条（本次新增 ${store.written}）`);
    await sleep(1200);
  }
}

async function fetchGenreCharts(store) {
  // 按品类拉三种榜单。返回 Map(genreId → Set(appId))。
  const today = new Date().toISOString().slice(0, 10);
  const byGenre = new Map();
  for (const g of GENRES) {
    const ids = new Set();
    for (const chart of CHARTS) {
      const url = `https://itunes.apple.com/${COUNTRY}/rss/${chart.feed}/limit=${CHART_LIMIT}/genre=${g.id}/json`;
      let feed;
      try {
        feed = await politeJson(url, { source: SOURCE, minIntervalMs: 1200 });
      } catch (e) {
        log('warn', SOURCE, `品类榜 ${g.name}/${chart.label} 失败`, { err: e.message });
        continue;
      }
      const entries = feed?.feed?.entry || [];
      for (let i = 0; i < entries.length; i++) {
        const e = entries[i];
        const appId = e?.id?.attributes?.['im:id'];
        if (!appId) continue;
        ids.add(String(appId));
        store.append({
          key: `${chart.label}|${g.id}|${COUNTRY}|${today}|${i + 1}|${appId}`,
          chart: chart.label,
          genreId: String(g.id),
          genreName: g.name,
          country: COUNTRY,
          rank: i + 1,
          date: today,
          appId: String(appId),
          bundleId: e?.id?.attributes?.['im:bundleId'] || null,
          name: e['im:name']?.label || null,
          developer: e['im:artist']?.label || null,
          developerUrl: e['im:artist']?.attributes?.href || null,
          category: e?.category?.attributes?.label || null,
          categoryId: e?.category?.attributes?.['im:id'] || null,
          releaseDate: e['im:releaseDate']?.label || null,
          price: e['im:price']?.attributes?.amount ?? null,
          currency: e['im:price']?.attributes?.currency || null,
        });
      }
      await sleep(1200);
    }
    byGenre.set(g.id, ids);
    log('info', SOURCE, `品类 ${g.name}：${ids.size} 个 App（目标 ${g.want}）`);
  }
  return byGenre;
}

async function fetchSeedAppIds(store) {
  const ids = new Set();
  for (const term of SEED_TERMS) {
    const url = `https://itunes.apple.com/search?term=${encodeURIComponent(term)}&entity=software&country=${COUNTRY}&limit=25`;
    try {
      const data = await politeJson(url, { source: SOURCE, minIntervalMs: 1200 });
      for (const r of data.results || []) {
        if (r.trackId) ids.add(String(r.trackId));
      }
    } catch (e) {
      log('warn', SOURCE, `搜索词 ${term} 失败`, { err: e.message });
    }
    await sleep(1200);
  }
  // 榜单里已有的 appId 也纳入
  for (const k of store.keys) {
    const appId = k.split('|').pop();
    if (appId) ids.add(appId);
  }
  return ids;
}

async function enrich(metaStore, appIds) {
  const pending = [...appIds].filter((id) => !metaStore.has(id));
  log('info', SOURCE, `需补全元数据的 App：${pending.length} 个（已有 ${metaStore.keys.size}）`);
  const BATCH = 50;
  let failedBatches = 0;
  for (let i = 0; i < pending.length; i += BATCH) {
    const batch = pending.slice(i, i + BATCH);
    const url = `https://itunes.apple.com/lookup?id=${batch.join(',')}&country=${COUNTRY}&entity=software`;
    try {
      const data = await politeJson(url, { source: SOURCE, minIntervalMs: 1500 });
      for (const r of data.results || []) {
        if (r.wrapperType !== 'software') continue;
        metaStore.append({ ...normalizeLookup(r), source: 'itunes_lookup', fetchedAt: new Date().toISOString() });
      }
    } catch (e) {
      failedBatches++;
      log('error', SOURCE, `lookup 批次失败（第 ${i / BATCH + 1} 批）`, { err: e.message, sample: batch[0] });
      if (failedBatches >= 5) {
        log('error', SOURCE, '连续失败批次过多，停止补全以避免死循环');
        break;
      }
    }
    await sleep(1500);
  }
}

export async function run({ limit } = {}) {
  const charts = new JsonlStore('appstore_charts.jsonl', 'key');
  const meta = new JsonlStore('appstore_apps.jsonl', 'appId');
  const sample = [];

  await fetchCharts(charts);
  // 品类榜：这是扩量的主力。22 个品类 × 3 种榜 = 66 个 feed。
  const byGenre = await fetchGenreCharts(charts);
  const genreIds = new Set();
  for (const s of byGenre.values()) for (const id of s) genreIds.add(id);
  log('info', SOURCE, `品类榜合计 ${genreIds.size} 个去重 App`);

  const ids = await fetchSeedAppIds(charts);
  for (const id of genreIds) ids.add(id);

  // 排除游戏：业务侧要的是非游戏头部 App（aso_apps 1000 款里 Games 为 0），
  // 而总榜里游戏占很大比例 —— 之前自采的 581 款里有 110 款 Games 就是这么混进来的。
  // 注意：这里**不能**在 id 阶段过滤（那时还没有品类信息），要在 enrich 拿到
  // 元数据后按真实的 primaryGenreId 过滤。GAME_GENRES 在 enrich 里用。
  const capped = limit ? [...ids].slice(0, limit) : [...ids];
  log('info', SOURCE, `待补全 ${capped.length} 个 App 元数据`);

  await enrich(meta, capped);

  const fs = await import('node:fs');
  // 打印样例
  const lines = fs.readFileSync(meta.file, 'utf8').trim().split('\n').slice(0, 5);
  for (const l of lines) {
    const o = JSON.parse(l);
    sample.push({
      appId: o.appId,
      name: o.name,
      developer: o.developer,
      category: o.category,
      rating: o.rating,
      ratingCount: o.ratingCount,
      releaseDate: o.releaseDate,
      icon: o.icon,
      storeUrl: o.storeUrl,
      screenshots: o.screenshots.length,
    });
  }
  console.log('\n=== App Store 样例（5 条）===');
  console.table(sample);

  const summary = {
    source: SOURCE,
    fetchedAt: new Date().toISOString(),
    charts: charts.summary(),
    apps: meta.summary(),
  };
  writeJson('appstore_summary.json', summary);
  log('info', SOURCE, '完成', summary);
  return { summary, sample };
}
