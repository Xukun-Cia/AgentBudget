#!/usr/bin/env node
const assert = require('assert');

const fs = require('fs');
const path = require('path');
const { parseUsagePayload } = require('../lib/gptApi');
const { parseAntigravityQuota } = require('../lib/antigravityApi');
const { toPublicSnapshot } = require('../lib/compute');
const { redactPrivate } = require('../lib/privacy');

const legacy = parseUsagePayload({
  plan_type: 'pro',
  rate_limit: {
    primary_window: { used_percent: 2, limit_window_seconds: 18000, reset_at: 10 },
    secondary_window: { used_percent: 7, limit_window_seconds: 604800, reset_at: 20 },
  },
  additional_rate_limits: [{
    limit_name: 'GPT-5.3-Codex-Spark',
    rate_limit: {
      primary_window: { used_percent: 3, limit_window_seconds: 18000, reset_at: 30 },
      secondary_window: { used_percent: 4, limit_window_seconds: 604800, reset_at: 40 },
    },
  }],
}, {});
assert.strictEqual(legacy.main.percent, 7);
assert.strictEqual(legacy.main.kind, '周额度');
assert.strictEqual(legacy.windows.length, 4);

const official = parseUsagePayload({
  rateLimitsByLimitId: {
    codex: {
      limitId: 'codex', planType: 'pro',
      primary: { usedPercent: 1, windowDurationMins: 10080, resetsAt: 50 },
    },
    codex_bengalfox: {
      limitId: 'codex_bengalfox', limitName: 'GPT-5.3-Codex-Spark',
      primary: { usedPercent: 6, windowDurationMins: 300, resetsAt: 60 },
      secondary: { usedPercent: 8, windowDurationMins: 10080, resetsAt: 70 },
    },
  },
}, {});
assert.strictEqual(official.main.percent, 1);
assert.strictEqual(official.plan, 'Pro');
assert.strictEqual(official.source, 'codex-app-server');
assert.strictEqual(official.windows.length, 3);

const agy = parseAntigravityQuota({
  groups: [
    {
      displayName: 'Gemini Models',
      buckets: [
        { bucketId: 'gemini-weekly', window: 'weekly', remainingFraction: 0.25, resetTime: '2026-12-08T06:03:44Z' },
        { bucketId: 'gemini-5h', window: '5h', remainingFraction: 0.1, resetTime: '2026-12-04T06:29:16Z' },
        { bucketId: 'gemini-argon-wtu-weekly', window: 'weekly', remainingFraction: 0.5, resetTime: '2026-12-08T06:03:44Z' },
      ],
    },
    {
      displayName: 'Claude and GPT models',
      buckets: [
        { bucketId: '3p-weekly', window: 'weekly', remainingFraction: 0.1 },
      ],
    },
  ],
});
assert.strictEqual(agy.percent, 75);
assert.strictEqual(agy.resetAt, '2026-12-08T06:03:44Z');
const partnerOnly = parseAntigravityQuota({
  groups: [{
    displayName: 'Claude and GPT models',
    buckets: [{ bucketId: '3p-weekly', window: 'weekly', remainingFraction: 0.2, resetTime: '2026-12-09T00:00:00Z' }],
  }],
});
assert.strictEqual(partnerOnly.percent, 80);
assert.strictEqual(parseAntigravityQuota({ groups: [] }), null);
const agySource = fs.readFileSync(path.join(__dirname, '../lib/antigravityApi.js'), 'utf8');
assert.strictEqual(agySource.includes(`${'GOC'}${'SPX'}-`), false);
assert.strictEqual(/[0-9]{6,}-[a-z0-9]{10,}\.apps\.googleusercontent\.com/.test(agySource), false);

const redacted = redactPrivate({
  nested: { email: 'private@example.com', accessToken: 'secret' },
  text: 'Bearer abcdefghijklmnopqrstuvwxyz',
}, '');
assert.strictEqual(redacted.nested.email, '<redacted>');
assert.strictEqual(redacted.nested.accessToken, '<redacted>');
assert.strictEqual(redacted.text, '<redacted>');

const fetchedAt = '2026-09-07T01:00:00.000Z';
const publicJson = JSON.stringify(toPublicSnapshot({
  error: null,
  apiPercent: 12,
  membershipType: 'ultra',
  summary: { autoPercentUsed: 34, billingCycleEnd: '2026-11-03T00:00:00.000Z' },
  agy: {
    ok: true,
    percent: 77.2,
    transient: false,
    stale: false,
    fetchedAt,
    resetAt: '2026-12-08T06:03:44Z',
    project: 'must-not-appear',
    accessToken: 'must-not-appear',
  },
  gpt: {
    ok: true,
    percent: 1,
    transient: false,
    stale: false,
    fetchedAt,
    cycleStart: '2026-09-07T01:31:51+00:00',
    cycleEnd: '2026-10-07T01:31:51+00:00',
    accessToken: 'must-not-appear',
    accountId: 'must-not-appear',
    windows: legacy.windows,
  },
  todayUsage: { api: { usedCents: 200 } },
  gptToday: { percent: 2, partial: false },
}));
assert(!publicJson.includes('must-not-appear'));
assert(!publicJson.includes('accessToken'));
assert(!publicJson.includes('accountId'));
assert(!publicJson.includes('membershipType'));
assert(!publicJson.includes('today'));
assert(!publicJson.includes('cycleStart'));
assert(!publicJson.includes('gptCycle'));
const publicData = JSON.parse(publicJson);
assert.strictEqual(publicData.apiPercent, 12);
assert.strictEqual(Object.prototype.hasOwnProperty.call(publicData, 'autoPercent'), false);
assert.strictEqual(publicData.agyPercent, 77.2);
assert.strictEqual(publicData.agyResetAt, '2026-12-08T06:03:44Z');
assert.strictEqual(publicData.cycleEnd, '2026-11-03T00:00:00.000Z');
assert.strictEqual(publicData.gptFetchedAt, fetchedAt);
assert.strictEqual(publicData.gptPercent, 1);
assert.strictEqual(publicData.gptStale, false);
assert.strictEqual(Object.prototype.hasOwnProperty.call(publicData, 'todayApiCents'), false);
assert.strictEqual(Object.prototype.hasOwnProperty.call(publicData, 'gptTodayPercent'), false);
assert.strictEqual(Object.prototype.hasOwnProperty.call(publicData, 'gptCycleEnd'), false);

console.log('All tests passed.');

// Cycle regressions: epochs, atomic merges, stale fallbacks, and calendar renewal.
const { parseResetInstant } = require('../lib/dayWindow');
const { normalizeCycle, subscriptionCycle } = require('../lib/billingCycle');
const { mergeBillingCycle } = require('../lib/cursorApi');
const now = new Date('2026-10-08T12:00:00Z');
assert.strictEqual(parseResetInstant(1790859600).toISOString(), parseResetInstant('1790859600000').toISOString());
const summary = { billingCycleStart: '2026-10-03T00:00:00Z', billingCycleEnd: '2026-11-03T00:00:00Z' };
mergeBillingCycle(summary, { billingCycleStart: '2026-09-03T00:00:00Z', billingCycleEnd: '2026-10-03T00:00:00Z' }, now);
assert.strictEqual(summary.billingCycleStart, '2026-10-03T00:00:00.000Z');
assert.strictEqual(summary.billingCycleEnd, '2026-11-03T00:00:00.000Z');
mergeBillingCycle(summary, { billingCycleStart: '2026-10-05T00:00:00Z', billingCycleEnd: '2026-11-05T00:00:00Z' }, now);
assert.strictEqual(summary.billingCycleStart, '2026-10-05T00:00:00.000Z', 'replace both dates together');
mergeBillingCycle(summary, { billingCycleEnd: '2026-12-05T00:00:00Z' }, now);
assert.strictEqual(summary.billingCycleEnd, '2026-11-05T00:00:00.000Z', 'ignore incomplete pairs');
assert.strictEqual(normalizeCycle('bad', '2026-11-03'), null);
assert.strictEqual(normalizeCycle('2026-12-03', '2026-11-03'), null);
let cycle = subscriptionCycle('2026-09-07T01:31:51Z', '2026-10-07T01:31:51Z', { now, activePaid: true });
assert.deepStrictEqual(cycle, { start: '2026-10-07T01:31:51.000Z', end: '2026-11-07T01:31:51.000Z', estimated: true });
assert.strictEqual(subscriptionCycle('2026-09-07', '2026-10-07', { now }), null, 'no unconfirmed renewal');
cycle = subscriptionCycle('2026-10-07', '2026-11-07', { now });
assert.strictEqual(cycle.estimated, false);
cycle = subscriptionCycle('2026-01-31T12:00:00Z', '2026-02-28T12:00:00Z', { now: new Date('2026-04-30T12:00:00Z'), activePaid: true });
assert.strictEqual(cycle.start, '2026-04-30T12:00:00.000Z');
assert.strictEqual(cycle.end, '2026-05-31T12:00:00.000Z', 'retain the original month-end anchor');
cycle = subscriptionCycle('2024-02-29T12:00:00Z', '2025-02-28T12:00:00Z', { now: new Date('2028-03-01T12:00:00Z'), activePaid: true });
assert.strictEqual(cycle.start, '2028-02-29T12:00:00.000Z');
assert.strictEqual(cycle.end, '2029-02-28T12:00:00.000Z');
assert.strictEqual(subscriptionCycle('2026-10-01', '2026-10-04', { now, activePaid: true }), null, 'never extrapolate trial dates');
console.log('Billing cycle regressions passed.');
const { mergePlanUsage } = require('../lib/cursorApi');
const currentSummary = { billingCycleStart: '2026-10-03T00:00:00Z', billingCycleEnd: '2026-11-03T00:00:00Z', apiUsedPercent: 5 };
mergePlanUsage(currentSummary, { billingCycleStart: '2026-09-03T00:00:00Z', billingCycleEnd: '2026-10-03T00:00:00Z', planUsage: { apiPercentUsed: 99 } }, now);
assert.strictEqual(currentSummary.apiUsedPercent, 5, 'stale cycle usage must not contaminate current figures');

// Only the listed providers are read, and Cursor failures say what happened.
const { cursorFailure, parseProviders } = require('../lib/compute');
assert.deepStrictEqual(parseProviders([]), ['cursor', 'antigravity', 'gpt']);
assert.deepStrictEqual(parseProviders(['--providers=gpt,cursor,other']), ['cursor', 'gpt']);
assert.deepStrictEqual(parseProviders(['--providers=']), []);
assert.strictEqual(cursorFailure(['usage-summary: HTTP 401']).transient, false);
assert.strictEqual(cursorFailure(['usage-summary: Request timed out']).transient, true);

// Reading the Cursor login must never create or change its database.
const os = require('os');
const { execFileSync } = require('child_process');
const home = fs.mkdtempSync(path.join(os.tmpdir(), 'agentbudget-'));
const stateDir = path.join(home, '.config', 'Cursor', 'User', 'globalStorage');
const db = path.join(stateDir, 'state.vscdb');
const readToken = () => JSON.parse(execFileSync(process.execPath, ['-e',
  `process.stdout.write(JSON.stringify(require(${JSON.stringify(path.join(__dirname, '../lib/cursorApi.js'))}).readTokenFromDb()))`,
], { env: { ...process.env, HOME: home }, encoding: 'utf8' }));
fs.mkdirSync(stateDir, { recursive: true });
assert(readToken().error.includes('未找到 Cursor 登录态'));
assert.strictEqual(fs.existsSync(db), false);
const jwt = ['e30', Buffer.from('{"sub":"auth0|user_1"}').toString('base64').replace(/=+$/, ''), 'x'].join('.');
execFileSync('python3', ['-c', `
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
c.execute("CREATE TABLE ItemTable (key TEXT, value TEXT)")
c.execute("INSERT INTO ItemTable VALUES ('cursorAuth/accessToken', ?)", (sys.argv[2],))
c.commit()`, db, jwt]);
assert.strictEqual(readToken().userId, 'user_1');
console.log('Provider selection checks passed.');
