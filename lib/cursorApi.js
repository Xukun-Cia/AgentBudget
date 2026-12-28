const { execFileSync } = require('child_process');
const https = require('https');
const path = require('path');
const os = require('os');
const { secureWriteJson } = require('./privacy');
const { debugDir } = require('./localState');
const { normalizeCycle, selectCycle, currentCycle } = require('./billingCycle');
const { formatDate } = require('./dayWindow');
const { parseUsageSummaryRich, applyPoolLimits } = require('./usageDetails');

function getStateDbPath() {
  const platform = process.platform;
  if (platform === 'win32') {
    return path.join(os.homedir(), 'AppData', 'Roaming', 'Cursor', 'User', 'globalStorage', 'state.vscdb');
  }
  if (platform === 'darwin') {
    return path.join(os.homedir(), 'Library', 'Application Support', 'Cursor', 'User', 'globalStorage', 'state.vscdb');
  }
  return path.join(os.homedir(), '.config', 'Cursor', 'User', 'globalStorage', 'state.vscdb');
}

function getDebugLogPath() {
  return path.join(debugDir(), 'api-response.json');
}

function logApiResponse(payload) {
  if (process.env.AGENTBUDGET_DEBUG !== '1') return;
  try {
    secureWriteJson(getDebugLogPath(), {
      timestamp: new Date().toISOString(),
      ...payload,
    });
  } catch (_) {
    // best effort; never throw from logging
  }
}

function readTokenFromDb() {
  const dbPath = getStateDbPath();
  const script = `
import sqlite3, json, base64, hashlib, os, sys
from urllib.parse import quote
SAFE = "cursor-safe-storage:v1:"

def fail(message):
    print(json.dumps({"error": message}))
    sys.exit(0)

def cursor_password():
    import secretstorage
    bus = secretstorage.dbus_init()
    for col in secretstorage.get_all_collections(bus):
        for item in col.get_all_items():
            attrs = item.get_attributes()
            schema = str(attrs.get("xdg:schema") or "")
            if attrs.get("application") == "Cursor" and "chrome_libsecret" in schema:
                return item.get_secret()
    return None

def decrypt_safe(payload_b64, password):
    key = hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", 1, dklen=16)
    blob = base64.b64decode(payload_b64)
    if blob[:3] not in (b"v10", b"v11"):
        raise ValueError("prefix")
    ct = blob[3:]
    data = None
    try:
        from Crypto.Cipher import AES
        data = AES.new(key, AES.MODE_CBC, b" " * 16).decrypt(ct)
    except Exception:
        import subprocess
        proc = subprocess.run(
            ["openssl", "enc", "-d", "-aes-128-cbc", "-K", key.hex(), "-iv", (b" " * 16).hex(), "-nopad"],
            input=ct, capture_output=True, check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            data = proc.stdout
    if not data:
        raise ValueError("decrypt")
    pad = data[-1]
    if isinstance(pad, int) and 1 <= pad <= 16 and data.endswith(bytes([pad]) * pad):
        data = data[:-pad]
    return data.decode("utf-8")

def user_from_jwt(token):
    parts = token.split(".")
    if len(parts) < 3:
        return None
    payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=="))
    sub = payload.get("sub") or ""
    if not isinstance(sub, str) or not sub:
        return None
    return sub.split("|")[-1]

def user_from_profile(cur):
    cur.execute("SELECT value FROM ItemTable WHERE key='cursorAuth/cachedScopedProfile'")
    row = cur.fetchone()
    if not row or not isinstance(row[0], str):
        return None
    try:
        auth_id = json.loads(row[0]).get("authId") or ""
    except Exception:
        return None
    if not isinstance(auth_id, str) or not auth_id:
        return None
    return auth_id.split("|")[-1]

db_path = sys.argv[1]
if not os.path.isfile(db_path):
    fail("未找到 Cursor 登录态（请先打开并登录 Cursor）")

try:
    # Read only: a plain connect would create an empty database for Cursor.
    conn = sqlite3.connect("file:" + quote(db_path.replace(os.sep, "/")) + "?mode=ro", uri=True)
    cur = conn.cursor()
    cur.execute("SELECT value FROM ItemTable WHERE key='cursorAuth/accessToken'")
    row = cur.fetchone()
    if not row or not isinstance(row[0], str) or not row[0]:
        fail("未找到 Cursor 登录态（请先打开并登录 Cursor）")
    raw = row[0]
    if raw.startswith(SAFE):
        try:
            password = cursor_password()
        except Exception:
            password = None
        if not password:
            fail("Cursor 登录态已加密，请安装 python3-secretstorage 后重试")
        try:
            raw = decrypt_safe(raw[len(SAFE):], password)
        except Exception:
            fail("无法解密 Cursor 登录态")
    user_id = user_from_jwt(raw) or user_from_profile(cur)
    if not user_id:
        fail("Cursor 登录态里没有可用的账号标识")
    session = user_id + "%3A%3A" + raw
    print(json.dumps({"userId": user_id, "sessionToken": session, "accessToken": raw}))
    conn.close()
except SystemExit:
    raise
except Exception as e:
    fail("读取 Cursor 登录态失败")
`.trim();

  try {
    const result = execFileSync('python3', ['-c', script, dbPath], {
      encoding: 'utf-8',
      timeout: 10000,
      stdio: ['ignore', 'pipe', 'ignore'],
    });
    return JSON.parse(result.trim());
  } catch (_) {
    // err.message would repeat the whole script on the card.
    return { error: '读取 Cursor 登录态失败' };
  }
}

function httpsRequest(url, options = {}) {
  return new Promise((resolve, reject) => {
    const urlObj = new URL(url);
    const reqOptions = {
      hostname: urlObj.hostname,
      path: urlObj.pathname + urlObj.search,
      method: options.method || 'GET',
      headers: options.headers || {},
    };

    const req = https.request(reqOptions, (res) => {
      let data = '';
      res.on('data', (chunk) => (data += chunk));
      res.on('end', () => {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          try {
            resolve(JSON.parse(data));
          } catch {
            resolve(data);
          }
        } else {
          // Response bodies may contain account metadata. Never surface them in
          // stdout, tooltips, crash reports, or screenshots.
          reject(new Error(`HTTP ${res.statusCode}`));
        }
      });
    });

    req.on('error', reject);
    req.setTimeout(20000, () => {
      req.destroy();
      reject(new Error('Request timed out'));
    });

    if (options.body) {
      req.write(options.body);
    }
    req.end();
  });
}

function buildCookieHeaders(sessionToken) {
  return {
    Cookie: `WorkosCursorSessionToken=${sessionToken}`,
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36',
    Origin: 'https://cursor.com',
    Referer: 'https://cursor.com/dashboard/usage',
    Accept: 'application/json',
  };
}

function buildBearerHeaders(accessToken) {
  return {
    Authorization: `Bearer ${accessToken}`,
    'Content-Type': 'application/json',
    'Connect-Protocol-Version': '1',
    Accept: 'application/json',
  };
}

async function fetchUsageSummary(sessionToken) {
  return httpsRequest('https://cursor.com/api/usage-summary', {
    headers: buildCookieHeaders(sessionToken),
  });
}

async function fetchStripe(sessionToken) {
  return httpsRequest('https://cursor.com/api/auth/stripe', {
    headers: buildCookieHeaders(sessionToken),
  });
}

async function fetchDashboardPeriodUsage(sessionToken) {
  return httpsRequest('https://cursor.com/api/dashboard/get-current-period-usage', {
    method: 'POST',
    headers: {
      ...buildCookieHeaders(sessionToken),
      'Content-Type': 'application/json',
    },
    body: '{}',
  });
}

function mergePlanUsage(summary, period, now = new Date()) {
  if (!summary || !period) return summary;
  const existing = normalizeCycle(summary.billingCycleStart, summary.billingCycleEnd);
  const incoming = normalizeCycle(period.billingCycleStart, period.billingCycleEnd);
  if (currentCycle(existing, now) && incoming && !currentCycle(incoming, now)) return summary;
  const plan = period.planUsage || {};
  if (typeof plan.totalSpend === 'number') summary.totalSpendCents = plan.totalSpend;
  if (typeof plan.apiPercentUsed === 'number') summary.apiUsedPercent = plan.apiPercentUsed;
  if (typeof plan.autoPercentUsed === 'number') summary.autoPercentUsed = plan.autoPercentUsed;
  if (typeof plan.totalPercentUsed === 'number') summary.totalPercentUsed = plan.totalPercentUsed;
  if (typeof plan.includedSpend === 'number' && summary.includedUsedCents == null) {
    summary.includedUsedCents = plan.includedSpend;
  }
  if (typeof plan.bonusSpend === 'number') summary.includedBonusCents = plan.bonusSpend;
  if (typeof plan.limit === 'number' && summary.includedLimitCents == null) {
    summary.includedLimitCents = plan.limit;
  }
  mergeBillingCycle(summary, period, now);
  return summary;
}

function mergeBillingCycle(summary, period, now = new Date()) {
  if (!summary || !period) return;
  const cycle = selectCycle([
    normalizeCycle(summary.billingCycleStart, summary.billingCycleEnd),
    normalizeCycle(period.billingCycleStart, period.billingCycleEnd),
  ], now);
  if (cycle) {
    summary.billingCycleStart = cycle.start;
    summary.billingCycleEnd = cycle.end;
    summary.resetDate = formatDate(new Date(cycle.end));
  }
}

async function fetchConnectPeriodUsage(accessToken) {
  return httpsRequest(
    'https://api2.cursor.sh/aiserver.v1.DashboardService/GetCurrentPeriodUsage',
    {
      method: 'POST',
      headers: buildBearerHeaders(accessToken),
      body: '{}',
    },
  );
}

/**
 * Fetch the usage summary and the billing period used for reset time.
 */
async function fetchUsageData(sessionToken, userId, accessToken) {
  const errors = [];
  let summaryRaw = null;
  let summary = null;
  let usageSource = null;
  let period = null;

  // Two small reads: the API percent, and the billing cycle used as its reset.
  // The connect fallback runs only when both miss the percent.
  const summaryTask = fetchUsageSummary(sessionToken)
    .then((raw) => ({ ok: true, raw }))
    .catch((err) => ({ ok: false, error: err.message || String(err) }));
  const periodTask = fetchDashboardPeriodUsage(sessionToken)
    .then((raw) => ({ ok: true, raw }))
    .catch((err) => ({ ok: false, error: err.message || String(err) }));
  const settled = await Promise.all([summaryTask, periodTask]);
  const summaryResult = settled[0];
  const periodResult = settled[1];

  if (summaryResult.ok) {
    summaryRaw = summaryResult.raw;
    summary = parseUsageSummaryRich(summaryRaw);
    if (summary && summary.apiUsedPercent !== null) {
      usageSource = 'usage-summary';
    }
  } else {
    errors.push(`usage-summary: ${summaryResult.error}`);
  }

  if (periodResult.ok) {
    period = periodResult.raw;
    if (period && period.planUsage) {
      summary = summary || {};
      mergePlanUsage(summary, period);
      if (!usageSource && typeof period.planUsage.apiPercentUsed === 'number') {
        usageSource = 'period-usage';
      }
    }
  } else {
    errors.push(`period-usage: ${periodResult.error}`);
  }

  if ((!summary || summary.apiUsedPercent == null) && accessToken) {
    try {
      const connect = await fetchConnectPeriodUsage(accessToken);
      if (connect.planUsage) {
        summary = summary || {};
        mergePlanUsage(summary, connect);
        if (!usageSource && typeof connect.planUsage.apiPercentUsed === 'number') {
          usageSource = 'connect-rpc';
        }
      }
    } catch (err) {
      errors.push(`connect-rpc: ${err.message}`);
    }
  }

  const membershipType = (summary && summary.membershipType) || 'unknown';

  if (summary) {
    mergeBillingCycle(summary, period);
    summary.membershipType = membershipType;
    applyPoolLimits(summary, membershipType);
  }

  logApiResponse({
    source: usageSource,
    summary: summaryRaw,
    stripe: null,
    period: period,
    result: summary,
  });

  return {
    membershipType: membershipType,
    apiUsedPercent: summary && summary.apiUsedPercent != null ? summary.apiUsedPercent : null,
    resetDate: summary && summary.resetDate != null ? summary.resetDate : null,
    summary: summary,
    usageSource: usageSource,
    fetchErrors: errors,
  };
}

module.exports = {
  readTokenFromDb,
  fetchUsageData,
  parseUsageSummaryRich,
  mergePlanUsage,
  mergeBillingCycle,
};
