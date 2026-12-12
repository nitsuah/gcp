const { google } = require('googleapis');
const { isDemoAccount } = require('../lib/credentials');
const { getAuthenticatedClient } = require('../lib/google-client');
const { configState } = require('../lib/config-state');
const { logToGoogleDrive } = require('../lib/drive-log');

module.exports = function registerGmailRoutes(app) {
  // Fetch Recent Emails (Dynamic Routing Example)
  app.get('/api/gmail/list', async (req, res) => {
    const { email } = req.query;
    try {
      if (isDemoAccount(email)) {
        await new Promise(r => setTimeout(r, 600)); // Simulate API latency
        const mockMessages = [
          { id: 'msg-001', from: 'Google Cloud Billing <billing-alerts@google.com>', subject: 'Budget Alert: 50% Threshold Reached', snippet: 'Project ws-auth-5712 has exceeded 50% of the allocated budget ($25.00 of $50.00)...' },
          { id: 'msg-002', from: 'Overseer Agent <agent@overseer.internal>', subject: 'Job execution report: Succeeded', snippet: 'Auto-apply automation finished at 22:38 UTC. Applied 14 rule triggers successfully...' },
          { id: 'msg-003', from: 'Centralized OAuth Hub <no-reply@gcp-oauth.central>', subject: 'New Connection Verified', snippet: 'Security notification: A new Workspace API client context was authorized for this profile...' }
        ];
        console.log(`[DEMO MODE] Intercepted Gmail list query for: ${email}`);
        return res.json({ success: true, messages: mockMessages });
      }

      const authClient = getAuthenticatedClient(email);
      const gmail = google.gmail({ version: 'v1', auth: authClient });

      // Call Gmail API
      const listRes = await gmail.users.messages.list({
        userId: 'me',
        maxResults: 5
      });

      const messages = listRes.data.messages || [];
      const detailedMessages = [];

      for (const msg of messages) {
        const detail = await gmail.users.messages.get({
          userId: 'me',
          id: msg.id
        });
        const headers = detail.data.payload.headers;
        const subject = (headers.find(h => h.name.toLowerCase() === 'subject') || {}).value || '(No Subject)';
        const from = (headers.find(h => h.name.toLowerCase() === 'from') || {}).value || 'Unknown';
        detailedMessages.push({
          id: msg.id,
          snippet: detail.data.snippet,
          subject,
          from
        });
      }

      if (configState.driveLoggingEnabled) {
        await logToGoogleDrive(email, `Fetched recent emails list.`);
      }

      res.json({ success: true, messages: detailedMessages });
    } catch (error) {
      console.error('[API] Gmail access error for %s:', String(email), error);
      res.status(500).json({ error: error.message });
    }
  });
};
