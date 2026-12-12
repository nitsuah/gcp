// Characterization tests for the dashboard server, recorded before server.js was
// split into lib/ and routes/ (nitsuah/gcp#124). The expected values in
// fixtures/server-golden.json came from the unsplit server; RECORD_GOLDEN=1
// rewrites them, which is only right for an intentional behaviour change.
// Google and fetch are replaced by fixtures/fake-google.js.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { startServer, runUntilExit, request } = require('./helpers');

const GOLDEN = path.join(__dirname, 'fixtures', 'server-golden.json');
const FAKE = `--require ${JSON.stringify(path.join(__dirname, 'fixtures', 'fake-google.js').split(path.sep).join('/'))}`;
const TOKEN = 'test-access-token-0123456789';
const BASE_ENV = { APP_AUTH_TOKEN: TOKEN, NODE_OPTIONS: FAKE };
const REAL = { ...BASE_ENV, GOOGLE_CLIENT_ID: 'test-client.apps.example', GOOGLE_CLIENT_SECRET: 'test-secret' };

function checkGolden(key, actual) {
  const data = fs.existsSync(GOLDEN) ? JSON.parse(fs.readFileSync(GOLDEN, 'utf8')) : {};
  const value = JSON.parse(JSON.stringify(actual));
  if (process.env.RECORD_GOLDEN) {
    data[key] = value;
    fs.writeFileSync(GOLDEN, JSON.stringify(data, null, 1) + '\n');
  }
  assert.deepStrictEqual(value, data[key]);
}

/** Replaces values that differ from run to run. */
function normalize(text) {
  return String(text)
    .replace(/demo-workspace-\d{3}/g, 'demo-workspace-NNN')
    .replace(/"expiry_date":\d{10,}/g, '"expiry_date":"SOON"')
    .replace(/state=[0-9a-f]{64}/g, 'state=STATE')
    .replace(/oauth_state=[0-9a-f]{64}/g, 'oauth_state=STATE')
    .replace(/Expires=[^;]+/g, 'Expires=DATE')
    .replace(/\d{4}-\d\d-\d\dT[\d:.]+Z/g, 'TIME')
    .replace(/(\[AUTH\] {3})[0-9a-f]{48}/g, '$1GENERATED')
    .replace(/localhost:\d+|127\.0\.0\.1:\d+|0\.0\.0\.0:\d+/g, 'HOST:PORT');
}

/** Server output without stack traces (file names and line numbers move with the code). */
function logLines(output) {
  return normalize(output)
    .split('\n')
    .filter((l) => l && !/^\s+at /.test(l))
    .map((l) => l.replace(/ \{$/, ''))
    .filter((l) => !/Node\.js v|^\s*\}$/.test(l));
}

const KEPT_HEADERS = ['content-type', 'location', 'set-cookie', 'retry-after'];

async function session(env, fn) {
  const s = await startServer(env);
  const transcript = [];
  const call = async (method, urlPath, { body, headers = {}, auth = true, record = true } = {}) => {
    const sent = { ...headers };
    if (auth) sent.Authorization = `Bearer ${TOKEN}`;
    let payload;
    if (body !== undefined) {
      payload = JSON.stringify(body);
      sent['Content-Type'] = 'application/json';
      sent['Content-Length'] = Buffer.byteLength(payload);
    }
    const res = await request(s.base, urlPath, { method, headers: sent, body: payload });
    if (record) {
      const kept = {};
      for (const h of KEPT_HEADERS) if (res.headers[h]) kept[h] = normalize([].concat(res.headers[h]).join(' | '));
      transcript.push({ request: `${method} ${normalize(urlPath)}`, status: res.status, headers: kept, body: normalize(res.body) });
    }
    return res;
  };
  try {
    await fn(call, s);
  } finally {
    await s.stop();
  }
  return { transcript, output: logLines(s.getOutput()) };
}

test('demo mode: every route, the access control and the middleware order', async () => {
  const result = await session(BASE_ENV, async (call) => {
    await call('GET', '/api/config');
    await call('GET', '/connect-google');
    await call('GET', '/oauth2callback?code=mock_demo_auth_code');
    const cfg = await call('GET', '/api/config');
    const { email } = JSON.parse(cfg.body).connectedAccounts[0];
    await call('GET', `/api/gmail/list?email=${email}`);
    await call('POST', '/api/calendar/create', { body: { email, summary: 'Stand up', description: 'd' } });
    await call('POST', '/api/calendar/create', { body: { email } });
    await call('POST', '/api/gemini/query', { body: { email, prompt: 'Where is the Moon?' } });
    await call('POST', '/api/gemini/query', { body: { email, prompt: 'hello' } });
    await call('POST', '/api/drive/log', { body: { email, logMessage: 'note' } });
    await call('GET', '/api/gmail/list?email=someone@example.com');
    await call('POST', '/api/config/drive-logging', { body: { enabled: 0 } });
    await call('POST', '/api/accounts/disconnect', { body: { email: 'nobody@example.com' } });
    const gone = await call('POST', '/api/accounts/disconnect', { body: { email }, record: false });
    assert.strictEqual(gone.status, 200);
    await call('GET', '/api/config', { auth: false });
    await call('GET', '/connect-google', { auth: false });
    await call('GET', '/oauth2callback', { auth: false });
    await call('GET', '/api/config', { headers: { Host: 'evil.example' } });
    await call('GET', '/nope', { auth: false });
    await call('GET', '/api/nope');
    await call('OPTIONS', '/api/config');
    for (const asset of ['/', '/app.js', '/escape.js', '/styles.css']) {
      assert.strictEqual((await call('GET', asset, { auth: false, record: false })).status, 200);
    }
    await call('POST', '/auth/login', { auth: false, body: { token: TOKEN } });
    for (let i = 0; i < 10; i += 1) await call('POST', '/auth/login', { auth: false, body: { token: 'no' }, record: false });
    await call('POST', '/auth/login', { auth: false, body: { token: TOKEN } });
  });
  checkGolden('demo', result);
});

test('real mode: OAuth flow and Google-backed routes against fakes', async () => {
  const result = await session(REAL, async (call) => {
    await call('GET', '/api/config');
    const connect = async (code) => {
      const start = await call('GET', '/connect-google');
      const state = new URL(start.headers.location).searchParams.get('state');
      const cookie = [].concat(start.headers['set-cookie'])[0].split(';')[0];
      return call('GET', `/oauth2callback?state=${state}${code ? `&code=${code}` : ''}`, { headers: { Cookie: cookie } });
    };
    await connect('first');
    await connect('second'); // keeps the stored refresh token
    await call('GET', '/api/config');
    await connect('bad');
    await connect('noemail');
    await connect('');
    await call('GET', '/oauth2callback?code=x&state=nope');
    const email = 'person@example.com';
    await call('GET', `/api/gmail/list?email=${email}`);
    await call('POST', '/api/calendar/create', { body: { email, summary: 'S', description: 'D', startDateTime: 'a', endDateTime: 'b' } });
    await call('POST', '/api/calendar/create', { body: { email, summary: 'fail' } });
    await call('POST', '/api/gemini/query', { body: { email, prompt: 'a prompt that is longer than thirty characters' } });
    await call('POST', '/api/gemini/query', { body: { email, prompt: 'fail' } });
    await call('POST', '/api/gemini/query', { body: { email, prompt: 'empty' } });
    await call('POST', '/api/gemini/query', { body: { email } });
    await call('POST', '/api/drive/log', { body: { email, logMessage: 'manual' } });
    await call('POST', '/api/drive/log', { body: { email: 'nobody@example.com', logMessage: 'x' } });
    await call('POST', '/api/config/drive-logging', { body: { enabled: false } });
    await call('GET', `/api/gmail/list?email=${email}`);
    await connect('notoken');
    await call('POST', '/api/gemini/query', { body: { email, prompt: 'x' } });
    await call('GET', '/api/gmail/list?email=nobody@example.com');
    await call('POST', '/api/accounts/disconnect', { body: { email } });
    await call('GET', '/api/config');
  });
  checkGolden('real', result);
});

test('credentials file: web client, placeholder and unreadable JSON', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gcp-char-'));
  const results = {};
  const cases = {
    web: JSON.stringify({ web: { client_id: 'file-client-id-0123456789', client_secret: 's', redirect_uris: ['http://localhost:3000/oauth2callback'] } }),
    placeholder: JSON.stringify({ web: { client_id: 'YOUR_CLIENT_ID', client_secret: 's', redirect_uris: [] } }),
    broken: '{not json'
  };
  for (const [name, content] of Object.entries(cases)) {
    const file = path.join(dir, `${name}.json`);
    fs.writeFileSync(file, content);
    const result = await session({ ...BASE_ENV, GOOGLE_CLIENT_SECRETS_PATH: file }, async (call) => {
      await call('GET', '/api/config');
    });
    result.output = result.output
      .filter((l) => !l.startsWith('[STACK]'))
      .map((l) => l.split(dir).join('DIR'));
    results[name] = result;
  }
  checkGolden('credentialsFile', results);
});

test('default credential search paths and token store location', async () => {
  const env = { ...BASE_ENV, GOOGLE_CLIENT_SECRETS_PATH: undefined, DATA_DIR: undefined, FAKE_TRACE_PATHS: '1' };
  const { output } = await session(env, async (call) => {
    await call('GET', '/api/config');
  });
  checkGolden('paths', [...new Set(output.filter((l) => l.startsWith('[PATH]')))]);
});

test('startup banners', async () => {
  const results = {};
  const cases = {
    generatedToken: { NODE_OPTIONS: FAKE },
    authDisabled: { NODE_OPTIONS: FAKE, APP_AUTH_DISABLED: '1' },
    noEncryptionKeyDemo: { ...BASE_ENV, ENCRYPTION_KEY: undefined },
    realMode: REAL
  };
  for (const [name, env] of Object.entries(cases)) {
    results[name] = (await session(env, async () => {})).output;
  }
  checkGolden('banners', results);
});

test('trust proxy marks the session cookie Secure', async () => {
  const result = await session({ ...BASE_ENV, TRUST_PROXY: '1' }, async (call) => {
    await call('POST', '/auth/login', { auth: false, body: { token: TOKEN }, headers: { 'X-Forwarded-Proto': 'https' } });
  });
  checkGolden('trustProxy', result.transcript);
});

test('fatal startup configurations exit with the same messages, in the same order', async () => {
  const results = {};
  const cases = {
    shortToken: { APP_AUTH_TOKEN: 'short' },
    shortTokenAndNoKey: { ...REAL, APP_AUTH_TOKEN: 'short', ENCRYPTION_KEY: undefined },
    authDisabledNotLoopback: { APP_AUTH_DISABLED: '1', HOST: '0.0.0.0' },
    noTokenNotLoopback: { HOST: '0.0.0.0' },
    noKeyRealMode: { ...REAL, ENCRYPTION_KEY: undefined }
  };
  for (const [name, env] of Object.entries(cases)) {
    const { code, output } = await runUntilExit({ NODE_OPTIONS: FAKE, ...env });
    results[name] = { code, output: logLines(output) };
  }
  checkGolden('fatal', results);
});
