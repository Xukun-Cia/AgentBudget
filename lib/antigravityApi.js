/**
 * Read the local Antigravity login and fetch the Gemini weekly quota.
 * Never prints tokens, refresh tokens, project ids, or raw API bodies.
 *
 * The installed-app OAuth client lives inside the local Antigravity install.
 * It is read from there at refresh time and is not stored in this repository.
 */
const { execFileSync } = require('child_process');
const fs = require('fs');
const https = require('https');
const os = require('os');
const path = require('path');
const querystring = require('querystring');
const { stateDir } = require('./localState');

const TOKEN_URL = 'https://oauth2.googleapis.com/token';
const API_HOST = 'daily-cloudcode-pa.googleapis.com';
const QUOTA_PATH = '/v1internal:retrieveUserQuotaSummary';
const LOAD_PATH = '/v1internal:loadCodeAssist';
const TOKEN_SKEW_MS = 90 * 1000;
const TRANSIENT_RETRY_DELAY_MS = 350;

const READ_CREDENTIAL = `
import base64, json, os, sys
from pathlib import Path

def emit(obj):
    sys.stdout.write(json.dumps(obj))

def from_doc(doc):
    token = doc.get("token") if isinstance(doc.get("token"), dict) else doc
    if not isinstance(token, dict):
        return None
    access = token.get("access_token") if isinstance(token.get("access_token"), str) else ""
    refresh = token.get("refresh_token") if isinstance(token.get("refresh_token"), str) else ""
    expiry = token.get("expiry") if isinstance(token.get("expiry"), str) else ""
    if not access and not refresh:
        return None
    return {"accessToken": access, "refreshToken": refresh, "expiry": expiry}

def load_text(raw):
    if raw.startswith("go-keyring-base64:"):
        raw = base64.b64decode(raw.split(":", 1)[1]).decode("utf-8")
    return json.loads(raw)

path = os.environ.get("AGENTBUDGET_ANTIGRAVITY_AUTH") or str(Path.home() / ".gemini" / "antigravity-cli" / "antigravity-oauth-token")
if Path(path).is_file():
    try:
        cred = from_doc(load_text(Path(path).read_text(encoding="utf-8")))
        if cred:
            emit(cred)
            sys.exit(0)
    except Exception:
        pass

try:
    import secretstorage
except Exception:
    emit({"error": "无法读取 Antigravity 密钥环（请安装 python3-secretstorage）"})
    sys.exit(0)

try:
    bus = secretstorage.dbus_init()
    col = secretstorage.get_default_collection(bus)
    for item in col.get_all_items():
        attrs = item.get_attributes()
        if attrs.get("service") == "gemini" and attrs.get("username") == "antigravity":
            cred = from_doc(load_text(item.get_secret().decode("utf-8")))
            if cred:
                emit(cred)
                sys.exit(0)
except Exception:
    pass

emit({"error": "未找到 Antigravity 登录态（请先打开并登录 Antigravity）"})
`;

function agyError(message, transient, statusCode, auth) {
  const err = new Error(message);
  err.transient = Boolean(transient);
  err.auth = Boolean(auth);
  if (statusCode != null) err.statusCode = statusCode;
  return err;
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function cliUserAgent() {
  const arch = process.arch === 'x64' ? 'amd64' : process.arch;
  return `antigravity/cli/1.4.5 ${process.platform}/${arch}`;
}

function uniquePaths(list) {
  const seen = {};
  const out = [];
  list.forEach((item) => {
    if (!item || seen[item]) return;
    seen[item] = true;
    out.push(item);
  });
  return out;
}

function installRoots() {
  const found = [];
  const desktops = [
    path.join(os.homedir(), '.local/share/applications/antigravity.desktop'),
    '/usr/share/applications/antigravity.desktop',
  ];
  desktops.forEach((file) => {
    let text = '';
    try { text = fs.readFileSync(file, 'utf8'); } catch (_) { return; }
    const match = text.match(/^Exec=(.+)$/m);
    if (!match) return;
    let dir = path.dirname(match[1].trim().split(/\s+/)[0]);
    for (let i = 0; i < 5; i += 1) {
      found.push(dir);
      const parent = path.dirname(dir);
      if (parent === dir) break;
      dir = parent;
    }
  });
  found.push(
    path.join(os.homedir(), '.local/opt/Antigravity-x64'),
    path.join(os.homedir(), '.local/opt/antigravity'),
    '/opt/Antigravity',
    '/usr/share/antigravity',
  );
  return uniquePaths(found);
}

function firstExisting(relativePaths) {
  const roots = installRoots();
  for (let i = 0; i < roots.length; i += 1) {
    for (let j = 0; j < relativePaths.length; j += 1) {
      const candidate = path.join(roots[i], relativePaths[j]);
      if (fs.existsSync(candidate)) return candidate;
    }
  }
  return null;
}

function clientIdFromAsar(file) {
  const buf = fs.readFileSync(file);
  const marker = Buffer.from('https://www.googleapis.com/auth/aicode');
  const at = buf.indexOf(marker);
  if (at < 0) return null;
  const window = buf.slice(Math.max(0, at - 800), at).toString('utf8');
  const matches = window.match(/[0-9]{6,}-[a-z0-9]{10,}\.apps\.googleusercontent\.com/g);
  return matches && matches.length ? matches[matches.length - 1] : null;
}

function secretsFromServer(file) {
  const text = fs.readFileSync(file).toString('latin1');
  const re = new RegExp(`${'GOC'}${'SPX'}-[A-Za-z0-9_-]{28}`, 'g');
  const found = {};
  let match = re.exec(text);
  while (match) {
    found[match[0]] = true;
    match = re.exec(text);
  }
  return Object.keys(found);
}

function discoverOAuthClient() {
  const asar = firstExisting(['resources/app.asar', 'app.asar']);
  const server = firstExisting(['resources/bin/language_server', 'language_server']);
  if (!asar || !server) {
    return { error: '未找到本机 Antigravity 安装，无法刷新登录' };
  }
  const clientId = clientIdFromAsar(asar);
  const secrets = secretsFromServer(server);
  if (!clientId || !secrets.length) {
    return { error: '本机 Antigravity 安装里没有可用的登录客户端' };
  }
  return { clientId, secrets };
}

function sessionPath() {
  return path.join(stateDir(), 'antigravity-session.json');
}

function finiteNumber(value) {
  const number = typeof value === 'string' && value.trim() ? Number(value) : value;
  return typeof number === 'number' && Number.isFinite(number) ? number : null;
}

function parseExpiry(value) {
  if (!value) return null;
  const text = String(value).trim().replace(/(\.\d{3})\d+/, '$1');
  const ms = Date.parse(text);
  return Number.isFinite(ms) ? ms : null;
}

function emptyAgy(error, transient) {
  return {
    ok: false,
    error: error || '无法读取 Antigravity 用量',
    transient: Boolean(transient),
    stale: false,
    fetchedAt: null,
    percent: null,
    resetAt: null,
  };
}

function quotaGroups(body) {
  if (!body || typeof body !== 'object') return [];
  if (Array.isArray(body.groups)) return body.groups.filter((group) => group && typeof group === 'object');
  const wrappers = ['response', 'summary'];
  for (let i = 0; i < wrappers.length; i += 1) {
    const wrap = body[wrappers[i]];
    if (wrap && Array.isArray(wrap.groups)) {
      return wrap.groups.filter((group) => group && typeof group === 'object');
    }
  }
  return [];
}

function remainingFraction(bucket) {
  if (!bucket || typeof bucket !== 'object') return null;
  const direct = finiteNumber(bucket.remainingFraction != null ? bucket.remainingFraction : bucket.remaining_fraction);
  if (direct != null) return direct;
  const remaining = bucket.remaining;
  if (!remaining || typeof remaining !== 'object') return null;
  const nested = finiteNumber(remaining.remainingFraction != null ? remaining.remainingFraction : remaining.remaining_fraction);
  if (nested != null) return nested;
  if (remaining.case === 'remainingFraction') return finiteNumber(remaining.value);
  return null;
}

function isWeeklyBucket(bucket) {
  const windowName = String(bucket.window || bucket.period || '').toLowerCase();
  const id = String(bucket.bucketId || bucket.id || '').toLowerCase();
  if (windowName === '5h' || windowName.indexOf('hour') >= 0) return false;
  if (windowName === 'weekly' || windowName === 'week' || windowName === '7d') return true;
  return id.endsWith('weekly') || id.endsWith('7d');
}

function isDisabled(bucket) {
  return bucket.disabled === true || bucket.disabled === 1 || bucket.disabled === 'true';
}

function usedPercent(bucket) {
  const fraction = remainingFraction(bucket);
  if (fraction == null) return null;
  const remaining = Math.min(1, Math.max(0, fraction));
  return (1 - remaining) * 100;
}

function resetTime(bucket) {
  const value = bucket.resetTime || bucket.reset_time || bucket.resetAt || bucket.reset_at;
  return typeof value === 'string' && value ? value : null;
}

function groupName(group) {
  return String((group && (group.displayName || group.name)) || '');
}

/**
 * Gemini weekly used-percent. Partner weekly buckets are only a fallback
 * when the response has no Gemini weekly window.
 */
function parseAntigravityQuota(body) {
  const groups = quotaGroups(body);
  const rows = [];
  groups.forEach((group) => {
    const buckets = Array.isArray(group.buckets) ? group.buckets : [];
    const gemini = groupName(group).toLowerCase().indexOf('gemini') >= 0;
    buckets.forEach((bucket) => {
      if (!bucket || typeof bucket !== 'object' || isDisabled(bucket) || !isWeeklyBucket(bucket)) return;
      const percent = usedPercent(bucket);
      if (percent == null) return;
      rows.push({
        percent,
        resetAt: resetTime(bucket),
        gemini,
        primary: String(bucket.bucketId || bucket.id || '') === 'gemini-weekly',
      });
    });
  });
  if (!rows.length) return null;
  const geminiRows = rows.filter((row) => row.gemini);
  const pool = geminiRows.length ? geminiRows : rows;
  const primary = pool.filter((row) => row.primary);
  return (primary.length ? primary : pool)[0];
}

function readCredential() {
  let out = '';
  try {
    out = execFileSync('python3', ['-c', READ_CREDENTIAL], {
      encoding: 'utf8',
      timeout: 10000,
      env: process.env,
    });
  } catch (_) {
    return { error: '无法读取 Antigravity 登录态' };
  }
  const raw = String(out || '').trim();
  if (!raw) return { error: '无法读取 Antigravity 登录态' };
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return { error: '无法读取 Antigravity 登录态' };
    return parsed;
  } catch (_) {
    return { error: '无法读取 Antigravity 登录态' };
  }
}

function readSession() {
  try {
    const data = JSON.parse(fs.readFileSync(sessionPath(), 'utf8'));
    if (!data || typeof data.accessToken !== 'string' || !data.accessToken) return null;
    const expiresAt = Number(data.expiresAt);
    if (!Number.isFinite(expiresAt)) return null;
    return {
      accessToken: data.accessToken,
      expiresAt,
      project: typeof data.project === 'string' ? data.project : '',
    };
  } catch (_) {
    return null;
  }
}

function writeSession(session) {
  const dir = stateDir();
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  try { fs.chmodSync(dir, 0o700); } catch (_) {}
  const file = sessionPath();
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, `${JSON.stringify({
    accessToken: session.accessToken,
    expiresAt: session.expiresAt,
    project: session.project || '',
  })}\n`, { encoding: 'utf8', mode: 0o600 });
  fs.renameSync(tmp, file);
  try { fs.chmodSync(file, 0o600); } catch (_) {}
}

function clearSession() {
  try { fs.unlinkSync(sessionPath()); } catch (_) {}
}

function postForm(url, body) {
  const payload = querystring.stringify(body);
  const urlObj = new URL(url);
  return new Promise((resolve, reject) => {
    const req = https.request({
      hostname: urlObj.hostname,
      path: urlObj.pathname,
      method: 'POST',
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
        'Content-Length': Buffer.byteLength(payload),
        Accept: 'application/json',
      },
    }, (res) => {
      let data = '';
      res.on('data', (chunk) => { data += chunk; });
      res.on('end', () => {
        const status = res.statusCode || 0;
        let parsed = null;
        try { parsed = JSON.parse(data); } catch (_) { parsed = null; }
        if (status >= 200 && status < 300 && parsed) {
          resolve(parsed);
          return;
        }
        const oauthError = parsed && typeof parsed.error === 'string' ? parsed.error : '';
        const invalidClient = oauthError === 'invalid_client';
        const invalidGrant = oauthError === 'invalid_grant';
        const auth = invalidGrant || (!invalidClient && (status === 401 || status === 403));
        const err = agyError(
          auth ? 'Antigravity 登录已过期，请重新登录' : `Antigravity 登录刷新 HTTP ${status}`,
          !auth && !invalidClient,
          status,
          auth,
        );
        err.oauthError = oauthError;
        reject(err);
      });
    });
    req.on('error', (err) => reject(agyError(err.message || String(err), true)));
    req.setTimeout(20000, () => {
      req.destroy();
      reject(agyError('Antigravity 登录刷新超时', true));
    });
    req.write(payload);
    req.end();
  });
}

function postJson(urlPath, accessToken, body) {
  const payload = JSON.stringify(body || {});
  return new Promise((resolve, reject) => {
    const req = https.request({
      hostname: API_HOST,
      path: urlPath,
      method: 'POST',
      headers: {
        Authorization: `Bearer ${accessToken}`,
        'Content-Type': 'application/json',
        Accept: 'application/json',
        'User-Agent': cliUserAgent(),
        'Content-Length': Buffer.byteLength(payload),
      },
    }, (res) => {
      let data = '';
      res.on('data', (chunk) => { data += chunk; });
      res.on('end', () => {
        const status = res.statusCode || 0;
        if (status >= 200 && status < 300) {
          try {
            resolve(JSON.parse(data));
          } catch (_) {
            reject(agyError('Antigravity 用量响应不是 JSON', true, status));
          }
          return;
        }
        const auth = status === 401 || status === 403;
        const transient = status === 408 || status === 429 || status >= 500;
        reject(agyError(
          auth ? 'Antigravity 登录已过期，请重新登录' : `Antigravity 用量 HTTP ${status}`,
          transient,
          status,
          auth,
        ));
      });
    });
    req.on('error', (err) => reject(agyError(err.message || String(err), true)));
    req.setTimeout(20000, () => {
      req.destroy();
      reject(agyError('Antigravity 用量请求超时', true));
    });
    req.write(payload);
    req.end();
  });
}

async function exchangeRefreshToken(refreshToken) {
  const client = discoverOAuthClient();
  if (client.error) {
    throw agyError(client.error, false);
  }
  let lastError = null;
  for (let i = 0; i < client.secrets.length; i += 1) {
    try {
      return await postForm(TOKEN_URL, {
        client_id: client.clientId,
        client_secret: client.secrets[i],
        refresh_token: refreshToken,
        grant_type: 'refresh_token',
      });
    } catch (err) {
      if (err.oauthError === 'invalid_client') {
        lastError = err;
        continue;
      }
      throw err;
    }
  }
  throw agyError('本机 Antigravity 安装里的登录客户端无法刷新', false);
}

async function loadProject(accessToken) {
  try {
    const data = await postJson(LOAD_PATH, accessToken, {
      metadata: {
        ideType: 'ANTIGRAVITY',
        platform: 'PLATFORM_UNSPECIFIED',
        pluginType: 'GEMINI',
      },
    });
    const project = data && data.cloudaicompanionProject;
    return typeof project === 'string' ? project : '';
  } catch (_) {
    return '';
  }
}

async function refreshSession(previous, rejectedToken) {
  const cred = readCredential();
  if (cred.error) return { error: cred.error, transient: false };
  const expiryMs = parseExpiry(cred.expiry);
  let accessToken = cred.accessToken || '';
  let expiresAt = expiryMs;
  // A token the server just refused is useless even if its expiry looks fine.
  const rejected = Boolean(rejectedToken) && accessToken === rejectedToken;
  if (!accessToken || rejected || !expiresAt || expiresAt < Date.now() + TOKEN_SKEW_MS) {
    if (!cred.refreshToken) {
      return { error: 'Antigravity 登录已过期，请重新登录', transient: false };
    }
    let token;
    try {
      token = await exchangeRefreshToken(cred.refreshToken);
    } catch (err) {
      return { error: err.message || 'Antigravity 登录已过期，请重新登录', transient: Boolean(err.transient) };
    }
    if (!token || typeof token.access_token !== 'string' || !Number.isFinite(token.expires_in)) {
      return { error: 'Antigravity 登录已过期，请重新登录', transient: false };
    }
    accessToken = token.access_token;
    expiresAt = Date.now() + Number(token.expires_in) * 1000;
  }
  let project = previous && previous.project ? previous.project : '';
  if (!project) project = await loadProject(accessToken);
  const session = { accessToken, expiresAt, project };
  try { writeSession(session); } catch (_) {}
  return session;
}

function quotaBody(session) {
  return session.project ? { project: session.project } : {};
}

async function readQuota(session) {
  const body = await postJson(QUOTA_PATH, session.accessToken, quotaBody(session));
  const main = parseAntigravityQuota(body);
  if (!main || !Number.isFinite(main.percent)) {
    throw agyError('Antigravity 用量响应缺少周额度', true);
  }
  return {
    ok: true,
    error: null,
    transient: false,
    stale: false,
    fetchedAt: new Date().toISOString(),
    percent: main.percent,
    resetAt: main.resetAt || null,
  };
}

async function fetchAntigravityPublic() {
  let session = readSession();
  if (!session || session.expiresAt < Date.now() + TOKEN_SKEW_MS) {
    const next = await refreshSession(session);
    if (next.error) return emptyAgy(next.error, next.transient);
    session = next;
  }

  try {
    return await readQuota(session);
  } catch (err) {
    if (err.auth) {
      clearSession();
      const next = await refreshSession(null, session.accessToken);
      if (next.error) return emptyAgy(next.error, next.transient);
      try {
        return await readQuota(next);
      } catch (err2) {
        return emptyAgy(err2.message || String(err2), Boolean(err2.transient));
      }
    }
    if (err.transient) {
      await delay(TRANSIENT_RETRY_DELAY_MS);
      try {
        return await readQuota(session);
      } catch (err2) {
        return emptyAgy(err2.message || String(err2), Boolean(err2.transient));
      }
    }
    return emptyAgy(err.message || String(err), Boolean(err.transient));
  }
}

module.exports = { fetchAntigravityPublic, parseAntigravityQuota, cliUserAgent };
