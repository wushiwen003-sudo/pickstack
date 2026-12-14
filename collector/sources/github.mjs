// GitHub：公开 Search API（无鉴权，search 限速 10 次/分钟），遵守 rate limit。
import { politeJson, JsonlStore, writeJson, log, sleep } from '../lib/common.mjs';

const SOURCE = 'github';

// 用 created:>since + stars 排序近似 trending
const QUERIES = [
  { q: 'created:>2026-11-14 stars:>50', label: 'new_trending_30d' },
  { q: 'created:>2026-12-07 stars:>10', label: 'new_hot_7d' },
  { q: 'topic:ai stars:>20000', label: 'topic_ai' },
  { q: 'topic:llm stars:>5000', label: 'topic_llm' },
  { q: 'topic:mobile stars:>10000', label: 'topic_mobile' },
  { q: 'topic:ios stars:>5000', label: 'topic_ios' },
  { q: 'topic:android stars:>5000', label: 'topic_android' },
  { q: 'topic:saas stars:>3000', label: 'topic_saas' },
  { q: 'topic:open-source stars:>50000', label: 'topic_opensource' },
  { q: 'language:Swift stars:>3000', label: 'lang_swift' },
  { q: 'language:Kotlin stars:>3000', label: 'lang_kotlin' },
  { q: 'language:Python stars:>20000', label: 'lang_python' },
];

function normalize(r) {
  return {
    repoId: String(r.id),
    fullName: r.full_name,
    name: r.name,
    owner: r.owner?.login || null,
    ownerType: r.owner?.type || null,
    description: (r.description || '').slice(0, 1000),
    stars: r.stargazers_count ?? null,
    forks: r.forks_count ?? null,
    watchers: r.watchers_count ?? null,
    openIssues: r.open_issues_count ?? null,
    language: r.language || null,
    topics: r.topics || [],
    license: r.license?.spdx_id || null,
    homepage: r.homepage || null,
    isFork: !!r.fork,
    isArchived: !!r.archived,
    createdAt: r.created_at || null,
    updatedAt: r.updated_at || null,
    pushedAt: r.pushed_at || null,
    size: r.size ?? null,
    htmlUrl: r.html_url || null,
  };
}

async function rateLimit() {
  try {
    const d = await politeJson('https://api.github.com/rate_limit', { source: SOURCE, minIntervalMs: 0, retries: 1 });
    return { core: d.resources.core, search: d.resources.search };
  } catch {
    return null;
  }
}

export async function run({ limit } = {}) {
  const store = new JsonlStore('github_repos.jsonl', 'repoId');
  const sample = [];
  const perPage = limit ? Math.max(10, Math.min(100, limit)) : 100;
  let consecutiveFailures = 0;

  const rl = await rateLimit();
  if (rl) log('info', SOURCE, 'rate limit', rl);

  for (const item of QUERIES) {
    const url =
      'https://api.github.com/search/repositories?sort=stars&order=desc&per_page=' +
      perPage +
      '&q=' +
      encodeURIComponent(item.q);
    try {
      const data = await politeJson(url, {
        source: SOURCE,
        minIntervalMs: 0,
        retries: 3,
        headers: { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' },
      });
      const items = data.items || [];
      let added = 0;
      for (const r of items) {
        if (store.append({ ...normalize(r), query: item.label, queryText: item.q, fetchedAt: new Date().toISOString() })) {
          added++;
        }
      }
      consecutiveFailures = 0;
      log('info', SOURCE, `${item.label}: total_count=${data.total_count}，本页 ${items.length}，新增 ${added}`);
    } catch (e) {
      consecutiveFailures++;
      log('error', SOURCE, `${item.label} 失败`, { err: e.message });
      if (consecutiveFailures >= 3) {
        log('error', SOURCE, '连续 3 次失败，停止（可能触发限流）');
        break;
      }
    }
    // search API 限速 10 次/分钟 → 每次间隔 ≥ 6.5s
    await sleep(6500);
  }

  const fs = await import('node:fs');
  const lines = fs.readFileSync(store.file, 'utf8').trim().split('\n').slice(0, 5);
  for (const l of lines) {
    const o = JSON.parse(l);
    sample.push({
      fullName: o.fullName,
      stars: o.stars,
      forks: o.forks,
      language: o.language,
      createdAt: (o.createdAt || '').slice(0, 10),
      query: o.query,
      description: (o.description || '').slice(0, 50),
    });
  }
  console.log('\n=== GitHub 样例（5 条）===');
  console.table(sample);

  const after = await rateLimit();
  const summary = {
    source: SOURCE,
    fetchedAt: new Date().toISOString(),
    repos: store.summary(),
    rateLimit: after,
  };
  writeJson('github_summary.json', summary);
  log('info', SOURCE, '完成', summary);
  return { summary, sample };
}
