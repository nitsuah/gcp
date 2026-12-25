const express = require('express');
const path = require('path');
const dotenv = require('dotenv');

// Load environment variables (before the modules below read process.env)
dotenv.config({ quiet: true });

// nosemgrep: javascript.express.security.audit.express-check-csurf-middleware-usage.express-check-csurf-middleware-usage -- the session cookie is SameSite=Lax and every change goes through a POST route, so another site's request arrives without it; hostCheck also refuses unknown hosts
const app = express();
// Behind a TLS-terminating proxy, set TRUST_PROXY (e.g. 1 or loopback) so
// req.secure reflects X-Forwarded-Proto and the session cookie gets Secure.
if (process.env.TRUST_PROXY) {
  const tp = process.env.TRUST_PROXY;
  app.set('trust proxy', /^\d+$/.test(tp) ? Number(tp) : tp);
}
const PORT = process.env.PORT || 3000;

// The order of these requires is the order of the startup checks: access control
// first, then (through the route modules) the token encryption key.
const { HOST, AUTH_TOKEN, generatedAuthToken, hostCheck, requireAuth } = require('./lib/access-control');
const { getOAuthCredentials } = require('./lib/credentials');
const registerLoginRoute = require('./routes/login');
const registerConfigRoutes = require('./routes/config');
const registerOAuthRoutes = require('./routes/oauth');
const registerAccountRoutes = require('./routes/accounts');
const registerGmailRoutes = require('./routes/gmail');
const registerCalendarRoutes = require('./routes/calendar');
const registerGeminiRoutes = require('./routes/gemini');
const registerDriveRoutes = require('./routes/drive');

app.use(hostCheck);
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

registerLoginRoute(app);

app.use(['/api', '/connect-google', '/oauth2callback'], requireAuth);

// ==========================================
//                 API Routes
// ==========================================
registerConfigRoutes(app);
registerOAuthRoutes(app);
registerAccountRoutes(app);
registerGmailRoutes(app);
registerCalendarRoutes(app);
registerGeminiRoutes(app);
registerDriveRoutes(app);

// Start Server
app.listen(PORT, HOST, () => {
  console.log(`[SERVER] Multi-Account Workspace Engine listening on http://${HOST}:${PORT}`);
  if (generatedAuthToken) {
    console.log('[AUTH] APP_AUTH_TOKEN not set. Generated a one-time access token for this run:');
    console.log(`[AUTH]   ${AUTH_TOKEN}`);
    console.log('[AUTH] Set APP_AUTH_TOKEN in apps/.env to use a stable token.');
  }
  const creds = getOAuthCredentials();
  if (!creds) {
    console.log('[WARNING] client_secrets.json not found in search paths.');
    console.log('[WARNING] Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET or place client_secrets.json in code/gcp/');
  } else {
    console.log('[INFO] Loaded OAuth Client credentials successfully.');
  }
});
