const { readTokenFromDb, fetchUsageData } = require('./cursorApi');
const { fetchGptPublic } = require('./gptApi');
const { fetchAntigravityPublic } = require('./antigravityApi');

function fetchAndCompute() {
  return (async function () {
    const gptRequest = fetchGptPublic().catch(() => ({
      ok: false, error: 'GPT 用量暂不可用', transient: true, percent: null,
    }));
    const agyRequest = fetchAntigravityPublic().catch(() => ({
      ok: false, error: 'Antigravity 用量暂不可用', transient: true, percent: null,
    }));
    let membershipType = 'unknown';
    let fetchError = null;
    let usageSource = null;
    let apiPercent = null;
    let resetDate = null;
    let summary = null;

    try {
      const tokenResult = readTokenFromDb();
      if (tokenResult.error) {
        fetchError = tokenResult.error;
      } else {
        const usage = await fetchUsageData(
          tokenResult.sessionToken,
          tokenResult.userId,
          tokenResult.accessToken,
        );
        membershipType = usage.membershipType;
        usageSource = usage.usageSource;
        apiPercent = usage.apiUsedPercent;
        resetDate = usage.resetDate;
        summary = usage.summary;

        if (usage.fetchErrors && usage.fetchErrors.length) {
          fetchError = usage.fetchErrors.join('; ');
        }
      }
    } catch (err) {
      fetchError = err.message || String(err);
    }

    const gpt = await gptRequest;
    const agy = await agyRequest;

    if (!resetDate || apiPercent === null) {
      return {
        error: resetDate
          ? '无法获取 Cursor 用量，请确认已登录 Cursor 并重试'
          : '无法获取重置时间，请确认已登录 Cursor 并重试',
        apiPercent,
        summary,
        resetDate,
        membershipType: membershipType,
        fetchError: fetchError,
        usageSource: usageSource,
        gpt: gpt,
        agy: agy,
      };
    }

    return {
      resetDate: resetDate,
      membershipType: membershipType,
      apiPercent: apiPercent,
      summary: summary,
      fetchError: fetchError,
      usageSource: usageSource,
      gpt: gpt,
      agy: agy,
    };
  })();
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
    ok: !data.error,
    error: data.error || null,
    fetchError: data.fetchError || null,
    usageSource: data.usageSource || null,
    apiPercent: numberOrNull(data.apiPercent),
    cycleEnd: s.billingCycleEnd || data.resetDate || null,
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

module.exports = { fetchAndCompute, toPublicSnapshot };
