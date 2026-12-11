const { google } = require('googleapis');
const { getOAuthCredentials } = require('./credentials');
const { loadTokens, saveTokens } = require('./token-store');

/**
 * Create separate OAuth client for a specific account email
 */
function getAuthenticatedClient(email) {
  const creds = getOAuthCredentials();
  if (!creds) {
    throw new Error('OAuth 2.0 Client credentials not configured. Please run setup first.');
  }

  const tokens = loadTokens();
  const accountTokens = tokens[email];
  if (!accountTokens) {
    throw new Error(`No authorization tokens found for account: ${email}`);
  }

  const redirectUri = creds.redirect_uris[0];
  const oauth2Client = new google.auth.OAuth2(
    creds.client_id,
    creds.client_secret,
    redirectUri
  );

  oauth2Client.setCredentials(accountTokens);

  // Auto token-refresh saving hook
  oauth2Client.on('tokens', (newTokens) => {
    const currentTokens = loadTokens();
    if (currentTokens[email]) {
      currentTokens[email] = {
        ...currentTokens[email],
        ...newTokens
      };
      try {
        saveTokens(currentTokens);
      } catch (e) {
        console.error('[ERROR] Failed to persist refreshed token for %s:', String(email), e.message);
        return;
      }
      console.log(`[INFO] Access token refreshed and saved automatically for ${email}`);
    }
  });

  return oauth2Client;
}

module.exports = { getAuthenticatedClient };
