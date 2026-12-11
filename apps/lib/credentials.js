const fs = require('fs');
const path = require('path');
const { APP_DIR } = require('./paths');

/**
 * Find and load client secrets
 */
function getOAuthCredentials() {
  // An explicit path is an exclusive override, allowing tests and deployments
  // to select a credential source without probing developer-local secret files.
  const configuredPath = process.env.GOOGLE_CLIENT_SECRETS_PATH;
  const paths = configuredPath ? [configuredPath] : [
    path.join(APP_DIR, 'client_secrets.json'),
    path.join(APP_DIR, '..', 'gcp', 'client_secrets.json'),
    path.join(APP_DIR, '..', '..', 'code', 'gcp', 'client_secrets.json'),
    path.join(APP_DIR, '..', 'gcp', 'client_secrets.json') // backup
  ];

  for (const p of paths) {
    if (fs.existsSync(p)) {
      try {
        const data = JSON.parse(fs.readFileSync(p, 'utf8'));
        if (data.web) {
          return data.web;
        }
      } catch (e) {
        console.error('[ERROR] Parsing secrets file at %s:', String(p), e.message);
      }
    }
  }

  // Fallback to environment variables
  if (process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET) {
    return {
      client_id: process.env.GOOGLE_CLIENT_ID,
      client_secret: process.env.GOOGLE_CLIENT_SECRET,
      redirect_uris: [process.env.GOOGLE_REDIRECT_URI || 'http://localhost:3000/oauth2callback']
    };
  }

  return null;
}

/**
 * Checks if the server is running in Demo Mode (credentials missing or default placeholder)
 */
function isDemoModeActive() {
  const creds = getOAuthCredentials();
  if (!creds) return true;
  if (creds.client_id && creds.client_id.includes('YOUR_CLIENT_ID')) return true;
  return false;
}

/**
 * Mock/demo data is only served in demo mode; with real credentials every account goes through Google.
 */
function isDemoAccount(email) {
  return isDemoModeActive() && typeof email === 'string' && email.startsWith('demo-');
}

module.exports = { getOAuthCredentials, isDemoModeActive, isDemoAccount };
