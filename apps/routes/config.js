const { getOAuthCredentials, isDemoModeActive } = require('../lib/credentials');
const { loadTokens } = require('../lib/token-store');
const { configState } = require('../lib/config-state');

module.exports = function registerConfigRoutes(app) {
  // Get configuration state and list of accounts
  app.get('/api/config', (req, res) => {
    const creds = getOAuthCredentials();
    const tokens = loadTokens();
    const accountsList = Object.keys(tokens).map(email => ({
      email,
      expiry_date: tokens[email].expiry_date,
      hasRefreshToken: !!tokens[email].refresh_token
    }));

    const isDemo = isDemoModeActive();

    res.json({
      hasCredentials: !isDemo && !!creds,
      isDemoMode: isDemo,
      clientId: (creds && !isDemo) ? creds.client_id.substring(0, 15) + '...' : 'DEMO_CLIENT_ID',
      driveLoggingEnabled: configState.driveLoggingEnabled,
      connectedAccounts: accountsList
    });
  });

  // Toggle Google Drive logging option
  app.post('/api/config/drive-logging', (req, res) => {
    const { enabled } = req.body;
    configState.driveLoggingEnabled = !!enabled;
    res.json({ success: true, driveLoggingEnabled: configState.driveLoggingEnabled });
  });
};
