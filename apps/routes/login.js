const { safeEqual } = require('../lib/http-utils');
const { createLoginLimiter } = require('../lib/login-limiter');
const { AUTH_TOKEN, SESSION_COOKIE, SESSION_VALUE, authDisabled } = require('../lib/access-control');

module.exports = function registerLoginRoute(app) {
  // Exchange the access token for a session cookie (used by the dashboard).
  // Failed login attempts are limited per client address (see lib/login-limiter.js).
  const loginLimiter = createLoginLimiter();

  app.post('/auth/login', (req, res) => {
    const ip = req.ip || req.socket.remoteAddress || 'unknown';
    const now = Date.now();
    if (!authDisabled && loginLimiter.blocked(ip, now)) {
      res.set('Retry-After', String(Math.ceil(loginLimiter.windowMs / 1000)));
      return res.status(429).json({ error: 'Too many failed attempts. Try again later.' });
    }
    const supplied = req.body && req.body.token;
    if (authDisabled || (typeof supplied === 'string' && safeEqual(supplied, AUTH_TOKEN))) {
      loginLimiter.reset(ip);
      res.cookie(SESSION_COOKIE, SESSION_VALUE, { httpOnly: true, sameSite: 'lax', path: '/', secure: req.secure });
      return res.json({ success: true });
    }
    loginLimiter.recordFailure(ip, now);
    res.status(401).json({ error: 'Invalid token' });
  });
};
