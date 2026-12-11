const { loadTokens, saveTokens } = require('../lib/token-store');

module.exports = function registerAccountRoutes(app) {
  // Disconnect Google Account
  app.post('/api/accounts/disconnect', (req, res) => {
    const { email } = req.body;
    const tokens = loadTokens();
    if (tokens[email]) {
      delete tokens[email];
      saveTokens(tokens);
      console.log(`[AUTH] Disconnected Google account: ${email}`);
      return res.json({ success: true });
    }
    res.status(404).json({ error: 'Account not found' });
  });
};
