const crypto = require('crypto');
const { safeEqual, parseCookies } = require('./http-utils');
const { createHostCheck, machineHostNames } = require('./host-allowlist');

// Bind to loopback by default; set HOST explicitly to expose the service on another interface.
const HOST = process.env.HOST || '127.0.0.1';

// ==========================================
//          Access control configuration
// ==========================================
const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '::1', '[::1]']);
const isLoopbackBind = LOOPBACK_HOSTS.has(HOST);
// APP_AUTH_DISABLED=1 is a local-dev opt-out and is only honoured on a loopback bind.
const authDisabled = process.env.APP_AUTH_DISABLED === '1';
let generatedAuthToken = false;
const AUTH_TOKEN = resolveAuthToken();
const SESSION_COOKIE = 'ws_session';
const SESSION_VALUE = AUTH_TOKEN
  ? crypto.createHmac('sha256', AUTH_TOKEN).update('workspace-engine-session').digest('hex')
  : '';

function resolveAuthToken() {
  if (authDisabled) {
    if (!isLoopbackBind) {
      console.error('[FATAL] APP_AUTH_DISABLED=1 is only allowed when HOST is a loopback address.');
      process.exit(1);
    }
    console.warn('[WARNING] APP_AUTH_DISABLED=1: access control is off (loopback only).');
    return '';
  }
  const configured = process.env.APP_AUTH_TOKEN;
  if (configured) {
    if (configured.length < 16) {
      console.error('[FATAL] APP_AUTH_TOKEN must be at least 16 characters.');
      process.exit(1);
    }
    return configured;
  }
  if (!isLoopbackBind) {
    console.error('[FATAL] APP_AUTH_TOKEN is required when HOST is not a loopback address.');
    process.exit(1);
  }
  generatedAuthToken = true;
  return crypto.randomBytes(24).toString('hex');
}

function isAuthenticated(req) {
  if (authDisabled) return true;
  const bearer = /^Bearer (.+)$/.exec(req.get('authorization') || '');
  if (bearer && safeEqual(bearer[1], AUTH_TOKEN)) return true;
  const cookie = parseCookies(req.get('cookie'))[SESSION_COOKIE];
  return !!cookie && safeEqual(cookie, SESSION_VALUE);
}

function requireAuth(req, res, next) {
  if (isAuthenticated(req)) return next();
  res.status(401).json({ error: 'Authentication required' });
}

// Only answer requests addressed to a host name we expect (guards against DNS
// rebinding). ALLOWED_HOSTS adds names; without it, a non-loopback bind accepts
// this machine's own host name and interface addresses besides loopback.
const { hostCheck } = createHostCheck({
  loopbackHosts: LOOPBACK_HOSTS,
  isLoopbackBind,
  allowedHostsEnv: process.env.ALLOWED_HOSTS,
  machineNames: machineHostNames,
});

module.exports = { HOST, AUTH_TOKEN, SESSION_COOKIE, SESSION_VALUE, authDisabled, generatedAuthToken, hostCheck, requireAuth };
