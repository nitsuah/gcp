const crypto = require('crypto');
const { google } = require('googleapis');
const { safeEqual, readCookie } = require('../lib/http-utils');
const { getOAuthCredentials, isDemoModeActive } = require('../lib/credentials');
const { loadTokens, saveTokens } = require('../lib/token-store');
const { configState } = require('../lib/config-state');
const { logToGoogleDrive } = require('../lib/drive-log');

// Pending authorization requests: state -> { codeVerifier, expires }. Single use, short lived.
const OAUTH_STATE_COOKIE = 'oauth_state';
const OAUTH_STATE_TTL_MS = 10 * 60 * 1000;
const pendingAuth = new Map();
const MAX_PENDING_AUTH = 100;

// Drops expired flows; called when a flow starts and when one completes.
function prunePendingAuth(now = Date.now()) {
  for (const [key, entry] of pendingAuth) {
    if (entry.expires <= now) pendingAuth.delete(key);
  }
}

/** Validates and consumes the state for a callback; returns the stored entry or null. */
function consumeAuthState(req) {
  prunePendingAuth();
  const state = req.query.state;
  const bound = readCookie(req, OAUTH_STATE_COOKIE);
  if (typeof state !== 'string' || !state || !bound || !safeEqual(state, bound)) return null;
  const entry = pendingAuth.get(state);
  if (!entry) return null;
  pendingAuth.delete(state);
  return entry;
}

module.exports = function registerOAuthRoutes(app) {
  // OAuth connection initialization route
  app.get('/connect-google', async (req, res) => {
    const isDemo = isDemoModeActive();
    if (isDemo) {
      // In demo mode, bypass Google and redirect to callback with a demo code
      console.log('[DEMO MODE] Redirecting directly to mock auth callback...');
      return res.redirect('/oauth2callback?code=mock_demo_auth_code');
    }

    const creds = getOAuthCredentials();
    if (!creds) {
      return res.status(500).send('OAuth credentials not found. Run the setup script first.');
    }

    const oauth2Client = new google.auth.OAuth2(
      creds.client_id,
      creds.client_secret,
      creds.redirect_uris[0]
    );

    const scopes = [
      'openid',
      'email',
      'https://www.googleapis.com/auth/gmail.modify',
      'https://www.googleapis.com/auth/calendar',
      'https://www.googleapis.com/auth/drive.file'
    ];

    // Bind the flow to this browser (state + cookie) and to this server (PKCE).
    const state = crypto.randomBytes(32).toString('hex');
    const { codeVerifier, codeChallenge } = await oauth2Client.generateCodeVerifierAsync();
    prunePendingAuth();
    // Bounded: abandoned flows cannot grow the map; the oldest one is dropped.
    if (pendingAuth.size >= MAX_PENDING_AUTH) pendingAuth.delete(pendingAuth.keys().next().value);
    pendingAuth.set(state, { codeVerifier, expires: Date.now() + OAUTH_STATE_TTL_MS });
    res.cookie(OAUTH_STATE_COOKIE, state, {
      httpOnly: true,
      sameSite: 'lax',
      secure: req.secure,
      maxAge: OAUTH_STATE_TTL_MS,
      path: '/oauth2callback'
    });

    const url = oauth2Client.generateAuthUrl({
      access_type: 'offline', // crucial for receiving the refresh token
      prompt: 'consent',     // forces consent to guarantee refresh token is returned
      scope: scopes,
      state,
      code_challenge: codeChallenge,
      code_challenge_method: 'S256'
    });

    res.redirect(url);
  });

  // OAuth 2.0 Redirect Callback URL
  app.get('/oauth2callback', async (req, res) => {
    const { code } = req.query;
    // Only demo mode may take the mock path; a magic code alone must not skip
    // the state check below.
    const isDemo = isDemoModeActive();

    if (isDemo) {
      const randomId = Math.floor(Math.random() * 900) + 100;
      const mockEmail = `demo-workspace-${randomId}@gmail.com`;
    
      // Store mock tokens
      const currentTokens = loadTokens();
      currentTokens[mockEmail] = {
        access_token: 'mock_access_token_' + Math.random().toString(36).substring(7),
        refresh_token: 'mock_refresh_token_' + Math.random().toString(36).substring(7),
        expiry_date: Date.now() + 3600000
      };
      saveTokens(currentTokens);

      console.log(`[DEMO MODE] Linkage successful for mock account: ${mockEmail}`);

      return res.send(`
      <html>
        <head>
          <title>Authentication Successful (Demo Mode)</title>
          <style>
            body { font-family: 'Outfit', sans-serif; background: #0a0e17; color: #e2e8f0; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
            .card { background: rgba(25, 34, 56, 0.45); padding: 40px; border-radius: 16px; border: 1px solid rgba(255, 255, 255, 0.1); text-align: center; backdrop-filter: blur(14px); }
            h2 { color: #66fcf1; }
            button { background: #66fcf1; color: #0a0e17; border: none; padding: 12px 24px; font-weight: bold; border-radius: 8px; cursor: pointer; margin-top: 20px; transition: transform 0.2s; font-family: 'Inter', sans-serif; }
            button:hover { transform: scale(1.05); }
          </style>
        </head>
        <body>
          <div class="card">
            <h2>Connection Successful! (Demo Mode)</h2>
            <p>Mock Account <strong>${mockEmail}</strong> has been linked.</p>
            <button onclick="window.location.href='/'">Go back to Dashboard</button>
          </div>
        </body>
      </html>
    `);
    }

    const creds = getOAuthCredentials();
    if (!creds) {
      return res.status(500).send('Client credentials not configured.');
    }

    const pending = consumeAuthState(req);
    res.clearCookie(OAUTH_STATE_COOKIE, { path: '/oauth2callback' });
    if (!pending) {
      return res.status(400).send('Invalid or expired authorization state. Start the connection again from the dashboard.');
    }
    if (typeof code !== 'string' || !code) {
      return res.status(400).send('Authorization was not completed.');
    }

    try {
      const oauth2Client = new google.auth.OAuth2(
        creds.client_id,
        creds.client_secret,
        creds.redirect_uris[0]
      );

      // Exchange auth code for tokens
      const { tokens } = await oauth2Client.getToken({ code, codeVerifier: pending.codeVerifier });
      oauth2Client.setCredentials(tokens);

      // Call userinfo endpoint to identify which account just logged in
      const oauth2 = google.oauth2({ version: 'v2', auth: oauth2Client });
      const userInfo = await oauth2.userinfo.get();
      const email = userInfo.data.email;

      if (!email) {
        throw new Error('Failed to retrieve user email.');
      }

      // Save tokens in secure store
      const currentTokens = loadTokens();
    
      // Ensure we keep the refresh token if Google didn't return one this time
      const existingTokens = currentTokens[email] || {};
      const finalTokens = {
        ...existingTokens,
        ...tokens
      };

      currentTokens[email] = finalTokens;
      saveTokens(currentTokens);

      console.log(`[AUTH] Connected Google account successfully: ${email}`);

      // If logging is enabled, record initialization event to Drive
      if (configState.driveLoggingEnabled) {
        await logToGoogleDrive(email, `Initialized multi-account connection for ${email}`);
      }

      // Redirect user back to dashboard homepage
      res.send(`
      <html>
        <head>
          <title>Authentication Successful</title>
          <style>
            body { font-family: 'Outfit', sans-serif; background: #0b0c10; color: #c5c6c7; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
            .card { background: rgba(255, 255, 255, 0.05); padding: 40px; border-radius: 16px; border: 1px solid rgba(255, 255, 255, 0.1); text-align: center; }
            h2 { color: #66fcf1; }
            button { background: #66fcf1; color: #0b0c10; border: none; padding: 12px 24px; font-weight: bold; border-radius: 8px; cursor: pointer; margin-top: 20px; transition: transform 0.2s; }
            button:hover { transform: scale(1.05); }
          </style>
        </head>
        <body>
          <div class="card">
            <h2>Connection Successful!</h2>
            <p>Account <strong>${email}</strong> has been linked.</p>
            <button onclick="window.location.href='/'">Go back to Dashboard</button>
          </div>
        </body>
      </html>
    `);
    } catch (error) {
      console.error('[ERROR] OAuth Callback failed:', error);
      res.status(500).send(`Authentication failed: ${error.message}`);
    }
  });
};
