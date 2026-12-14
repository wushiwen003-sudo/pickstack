// 公共工具：HTTP 礼貌抓取、日志、增量落盘。
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
export const RAW_DIR = path.join(ROOT, 'data', 'raw', 'self');
export const LOG_DIR = path.join(RAW_DIR, 'logs');
export const CHROME =
  process.env.CHROME_PATH ||
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

export const UA =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36';

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- 日志 ----------
let logStream = null;
function ensureLog() {
  if (logStream) return logStream;
  fs.mkdirSync(LOG_DIR, { recursive: true });
  const day = new Date().toISOString().slice(0, 10);
  logStream = fs.createWriteStream(path.join(LOG_DIR, `collect-${day}.log`), { flags: 'a' });
  return logStream;
}

export function log(level, source, msg, extra) {
  const line = JSON.stringify({
    ts: new Date().toISOString(),
    level,
    source,
    msg,
    ...(extra ? { extra } : {}),
  });
  ensureLog().write(line + '\n');
  const tag = level === 'error' ? 'ERR ' : level === 'warn' ? 'WARN' : 'INFO';
  const tail = extra ? ' ' + JSON.stringify(extra) : '';
  console.log(`[${tag}] ${source} ${msg}${tail}`);
}

// ---------- 礼貌抓取 ----------
export class FetchError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

/**
 * 带超时、指数退避重试的 fetch。
 * opts: { source, timeoutMs, retries, minIntervalMs, headers, accept, logEveryRetry }
 */
export async function politeFetch(url, opts = {}) {
  const {
    source = 'http',
    timeoutMs = 30000,
    retries = 4,
    minIntervalMs = 1100,
    headers = {},
    accept = 'application/json',
  } = opts;

  let lastErr;
  for (let attempt = 0; attempt <= retries; attempt++) {
    const started = Date.now();
    const ac = new AbortController();
    const timer = setTimeout(() => ac.abort(), timeoutMs);
    try {
      const res = await fetch(url, {
        signal: ac.signal,
        redirect: 'follow',
        headers: {
          'User-Agent': UA,
          Accept: accept,
          'Accept-Language': 'en-US,en;q=0.9',
          ...headers,
        },
      });
      clearTimeout(timer);

      if (res.status === 429 || res.status === 403 || res.status === 503) {
        const retryAfter = Number(res.headers.get('retry-after'));
        const backoff =
          Number.isFinite(retryAfter) && retryAfter > 0
            ? retryAfter * 1000
            : Math.min(60000, 2000 * 2 ** attempt);
        log('warn', source, `HTTP ${res.status}，退避 ${backoff}ms 后重试`, {
          url,
          attempt: attempt + 1,
        });
        if (attempt === retries) {
          throw new FetchError(`HTTP ${res.status} 重试耗尽`, res.status);
        }
        await sleep(backoff);
        continue;
      }
      if (!res.ok) {
        throw new FetchError(`HTTP ${res.status}`, res.status);
      }
      const text = await res.text();
      // 请求间隔：保证同一源两次请求间隔 ≥ minIntervalMs
      const elapsed = Date.now() - started;
      if (elapsed < minIntervalMs) await sleep(minIntervalMs - elapsed);
      return text;
    } catch (err) {
      clearTimeout(timer);
      lastErr = err;
      if (err instanceof FetchError && err.status && err.status < 500 && ![429, 403, 503].includes(err.status)) {
        throw err; // 4xx（除限流外）不重试
      }
      if (attempt === retries) break;
      const backoff = Math.min(60000, 2000 * 2 ** attempt);
      log('warn', source, `请求失败 ${err.message}，${backoff}ms 后重试`, {
        url,
        attempt: attempt + 1,
      });
      await sleep(backoff);
    }
  }
  throw lastErr;
}

export async function politeJson(url, opts = {}) {
  const text = await politeFetch(url, opts);
  try {
    return JSON.parse(text);
  } catch (e) {
    throw new FetchError(`JSON 解析失败: ${e.message}`, 0);
  }
}

// ---------- 增量落盘 ----------
/**
 * JSON Lines 增量写入器。已存在的 key 跳过，实现断点续跑。
 */
export class JsonlStore {
  constructor(fileName, keyField) {
    this.file = path.join(RAW_DIR, fileName);
    this.keyField = keyField;
    this.keys = new Set();
    this.written = 0;
    this.skipped = 0;
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    if (fs.existsSync(this.file)) {
      for (const line of fs.readFileSync(this.file, 'utf8').split('\n')) {
        if (!line.trim()) continue;
        try {
          const obj = JSON.parse(line);
          const k = obj[this.keyField];
          if (k !== undefined) this.keys.add(String(k));
        } catch {
          /* 跳过损坏行 */
        }
      }
    }
  }

  has(key) {
    return this.keys.has(String(key));
  }

  append(obj) {
    const k = String(obj[this.keyField]);
    if (this.keys.has(k)) {
      this.skipped++;
      return false;
    }
    fs.appendFileSync(this.file, JSON.stringify(obj) + '\n', 'utf8');
    this.keys.add(k);
    this.written++;
    return true;
  }

  summary() {
    return { file: path.relative(ROOT, this.file), written: this.written, skipped: this.skipped, total: this.keys.size };
  }
}

export function writeJson(fileName, obj) {
  const file = path.join(RAW_DIR, fileName);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(obj, null, 1), 'utf8');
  return file;
}

// ---------- 单实例锁 ----------
/**
 * 防止两个采集进程同时跑同一批页面。
 * 早期日志里出现过 top_overall 榜单被两个进程各抓一遍（各写一份、互相 skip），
 * 既浪费请求配额，也让 rank 对不上。launchd 定时任务 + 手动执行也可能撞车。
 *
 * 用法：
 *   const lock = acquireLock('collector');
 *   if (!lock) process.exit(1);
 *   try { ... } finally { lock.release(); }
 */
export function acquireLock(name = 'collector') {
  const lockFile = path.join(LOG_DIR, `${name}.lock`);
  fs.mkdirSync(LOG_DIR, { recursive: true });
  const isAlive = (pid) => {
    try {
      process.kill(pid, 0);
      return true;
    } catch (e) {
      return e.code === 'EPERM'; // 进程存在但无权限
    }
  };
  try {
    // wx：文件已存在就抛 EEXIST，原子操作，避免竞态
    const fd = fs.openSync(lockFile, 'wx');
    fs.writeSync(fd, String(process.pid));
    fs.closeSync(fd);
  } catch (e) {
    if (e.code !== 'EEXIST') throw e;
    const pid = Number(fs.readFileSync(lockFile, 'utf8').trim());
    if (pid && isAlive(pid)) {
      log('error', name, `已有采集进程在跑（PID ${pid}），本次退出`, { lockFile });
      return null;
    }
    // 持锁进程已死（上次被 kill / 断电）→ 视为陈旧锁，覆盖后重试一次
    log('warn', name, `发现陈旧锁（PID ${pid} 已不存在），覆盖`);
    fs.writeFileSync(lockFile, String(process.pid), 'utf8');
  }
  const cleanup = () => {
    try {
      const cur = Number(fs.readFileSync(lockFile, 'utf8').trim());
      if (cur === process.pid) fs.unlinkSync(lockFile);
    } catch {
      /* 锁已被别人清掉，忽略 */
    }
  };
  process.on('exit', cleanup);
  process.on('SIGINT', () => { cleanup(); process.exit(130); });
  process.on('SIGTERM', () => { cleanup(); process.exit(143); });
  return { file: lockFile, release: cleanup };
}

// ---------- 无头浏览器 ----------
export async function launchBrowser() {
  const { default: puppeteer } = await import('puppeteer-core');
  if (!fs.existsSync(CHROME)) {
    throw new Error(`未找到 Chrome：${CHROME}（可用 CHROME_PATH 覆盖）`);
  }
  return puppeteer.launch({
    executablePath: CHROME,
    headless: true,
    args: [
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      '--disable-blink-features=AutomationControlled',
      '--lang=en-US',
    ],
    defaultViewport: { width: 1440, height: 2400 },
  });
}

export async function newPage(browser) {
  const page = await browser.newPage();
  await page.setUserAgent(UA);
  await page.setExtraHTTPHeaders({ 'Accept-Language': 'en-US,en;q=0.9' });
  await page.evaluateOnNewDocument(() => {
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
  });
  return page;
}
