#!/usr/bin/env node
// Pickstack 自研数据采集管线入口。
//
// 用法：
//   node collector/collect.mjs --source appstore|play|meta|github|all
//   node collector/collect.mjs --source all --limit 30   # 每个源限量（smoke test）
//   node collector/collect.mjs --smoke                   # 等价于 --source all --limit 20
//
// 只抓公开、免登录数据源；不登录、不提交表单、不修改远端状态。
import path from 'node:path';
import fs from 'node:fs';
import { log, RAW_DIR, ROOT, acquireLock } from './lib/common.mjs';

const SOURCES = {
  appstore: () => import('./sources/appstore.mjs'),
  play: () => import('./sources/play.mjs'),
  meta: () => import('./sources/meta.mjs'),
  github: () => import('./sources/github.mjs'),
  flowapps: () => import('./sources/flowapps.mjs'),
};

function parseArgs(argv) {
  const args = { source: null, limit: null, smoke: false };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--source') args.source = argv[++i];
    else if (a === '--limit') args.limit = Number(argv[++i]);
    else if (a === '--smoke') args.smoke = true;
    else if (a === '-h' || a === '--help') args.help = true;
  }
  return args;
}

function usage() {
  console.log(`Pickstack 采集管线

用法:
  node collector/collect.mjs --source <appstore|play|meta|github|all> [--limit N]
  node collector/collect.mjs --smoke        # 所有源各抓少量真实数据并打印

落盘目录: ${path.relative(process.cwd(), RAW_DIR)}/
日志目录: ${path.relative(process.cwd(), RAW_DIR)}/logs/`);
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help || (!args.source && !args.smoke)) {
    usage();
    process.exit(args.help ? 0 : 1);
  }
  const limit = args.smoke ? 20 : args.limit;
  const list = args.smoke || args.source === 'all' ? Object.keys(SOURCES) : [args.source];
  for (const s of list) {
    if (!SOURCES[s]) {
      console.error(`未知数据源: ${s}`);
      usage();
      process.exit(1);
    }
  }

  fs.mkdirSync(RAW_DIR, { recursive: true });

  // 单实例锁：两个进程同时跑会让同一批榜单被抓两遍（rank 互相覆盖、请求配额翻倍）
  const lock = acquireLock('collector');
  if (!lock) process.exit(3);

  const report = { startedAt: new Date().toISOString(), limit, results: {} };
  let failed = 0;

  for (const s of list) {
    console.log(`\n──────── ${s} ────────`);
    const t0 = Date.now();
    try {
      const mod = await SOURCES[s]();
      const { summary } = await mod.run({ limit });
      report.results[s] = { ok: true, seconds: Math.round((Date.now() - t0) / 1000), summary };
    } catch (e) {
      failed++;
      log('error', s, `源级失败: ${e.stack || e.message}`);
      report.results[s] = { ok: false, error: String(e.message || e) };
    }
  }

  report.finishedAt = new Date().toISOString();
  const reportFile = path.join(RAW_DIR, `run_report_${report.startedAt.replace(/[:.]/g, '-')}.json`);
  fs.writeFileSync(reportFile, JSON.stringify(report, null, 1), 'utf8');

  console.log('\n──────── 汇总 ────────');
  for (const [s, r] of Object.entries(report.results)) {
    if (r.ok) {
      const parts = Object.entries(r.summary)
        .filter(([, v]) => v && typeof v === 'object' && 'total' in v)
        .map(([k, v]) => `${k}=${v.total}`);
      console.log(`✅ ${s}  ${r.seconds}s  ${parts.join(' ')}`);
    } else {
      console.log(`❌ ${s}  ${r.error}`);
    }
  }
  console.log(`报告: ${path.relative(ROOT, reportFile)}`);
  process.exit(failed ? 2 : 0);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
