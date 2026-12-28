const { readTokenFromDb, fetchUsageData } = require('./cursorApi');
const { fetchGptPublic } = require('./gptApi');
const { fetchAntigravityPublic } = require('./antigravityApi');

const PROVIDERS = ['cursor', 'antigravity', 'gpt'];

/**
 * Read `--providers=cursor,gpt`. Without the flag every provider is read.
 * An empty list is valid and reads nothing.
 */
function parseProviders(argv) {
  const flag = (argv || []).find((arg) => String(arg).indexOf('--providers=') === 0);
  if (flag === undefined) return PROVIDERS.slice();
  const wanted = String(flag).slice('--providers='.length).split(',').map((name) => name.trim());
  return PROVIDERS.filter((name) => wanted.indexOf(name) >= 0);
}

/** Say why the Cursor figure is missing, and whether a retry could help. */
function cursorFailure(fetchErrors) {
  const errors = fetchErrors || [];
  if (errors.some((text) => /HTTP (401|403)\b/.test(text))) {
    return { error: 'Cursor 登录已过期，请重新登录', transient: false };
  }
  if (errors.length) return { error: 'Cursor 用量暂时读取失败', transient: true };
  return { error: 'Cursor 用量响应缺少 API 额度', transient: true };
}

async function fetchCursor() {
  try {
    const token = readTokenFromDb();
    if (token.error) return { error: token.error, transient: false, apiPercent: null };
    const usage = await fetchUsageData(token.sessionToken, token.userId, token.accessToken);
    const fetchErrors = usage.fetchErrors || [];
    const result = {
      error: null,
      transient: false,
      apiPercent: usage.apiUsedPercent,
      summary: usage.summary,
      resetDate: usage.resetDate,
      usageSource: usage.usageSource,
      fetchError: fetchErrors.length ? fetchErrors.join('; ') : null,
    };
    // A missing reset time does not invalidate the percent.
    if (!Number.isFinite(usage.apiUsedPercent)) return Object.assign(result, cursorFailure(fetchErrors));
    result.cursorFetchedAt = new Date().toISOString();
    return result;
  } catch (err) {
    return { error: 'Cursor 用量暂时读取失败', transient: true, apiPercent: null };
  }
}

/** Providers left out here are never contacted, and their login is never read. */
async function fetchAndCompute(providers) {
  const wanted = providers || PROVIDERS;
  const has = (name) => wanted.indexOf(name) >= 0;
  const gptRequest = has('gpt') ? fetchGptPublic().catch(() => ({
    ok: false, error: 'GPT 用量暂不可用', transient: true, percent: null,
  })) : null;
  const agyRequest = has('antigravity') ? fetchAntigravityPublic().catch(() => ({
    ok: false, error: 'Antigravity 用量暂不可用', transient: true, percent: null,
  })) : null;
  const cursor = has('cursor') ? await fetchCursor() : {};
  return Object.assign({}, cursor, {
    providers: wanted,
    gpt: await gptRequest,
    agy: await agyRequest,
  });
}

function numberOrNull(value) {
  return Number.isFinite(value) ? value : null;
}

/**
 * Public snapshot for the desktop app / stdout CLI.
 * First principle: never include token, userId, email, raw API bodies, or events.
 */
function toPublicSnapshot(data) {
  const s = data.summary || {};
  const g = data.gpt || {};
  const a = data.agy || {};

  return {
    providers: data.providers || PROVIDERS,
    ok: !data.error,
    error: data.error || null,
    fetchError: data.fetchError || null,
    usageSource: data.usageSource || null,
    apiPercent: numberOrNull(data.apiPercent),
    cycleEnd: s.billingCycleEnd || data.resetDate || null,
    cursorTransient: Boolean(data.transient),
    cursorFetchedAt: data.cursorFetchedAt || null,
    agyOk: Boolean(a.ok),
    agyError: a.error || null,
    agyTransient: Boolean(a.transient),
    agyStale: Boolean(a.stale),
    agyFetchedAt: a.fetchedAt || null,
    agyPercent: numberOrNull(a.percent),
    agyResetAt: a.resetAt || null,
    gptOk: Boolean(g.ok),
    gptError: g.error || null,
    gptTransient: Boolean(g.transient),
    gptStale: Boolean(g.stale),
    gptFetchedAt: g.fetchedAt || null,
    gptPercent: numberOrNull(g.percent),
    gptResetAt: g.resetAt || null,
  };
}

module.exports = {
  PROVIDERS, parseProviders, cursorFailure, fetchAndCompute, toPublicSnapshot,
};
