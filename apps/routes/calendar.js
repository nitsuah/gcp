const { google } = require('googleapis');
const { isDemoAccount } = require('../lib/credentials');
const { getAuthenticatedClient } = require('../lib/google-client');
const { configState } = require('../lib/config-state');
const { logToGoogleDrive } = require('../lib/drive-log');

module.exports = function registerCalendarRoutes(app) {
  // Create Calendar Event (Dynamic Routing Example)
  app.post('/api/calendar/create', async (req, res) => {
    const { email, summary, description, startDateTime, endDateTime } = req.body;
    try {
      if (isDemoAccount(email)) {
        await new Promise(r => setTimeout(r, 600));
        console.log(`[DEMO MODE] Intercepted Calendar event insert for: ${email}`);
        return res.json({
          success: true,
          event: {
            summary: summary || 'Mock Demo Workspace Event',
            description: description || 'Created in local demo sandbox.',
            htmlLink: 'https://calendar.google.com/calendar/r/eventedit?text=' + encodeURIComponent(summary || 'Demo Event'),
            status: 'confirmed'
          }
        });
      }

      const authClient = getAuthenticatedClient(email);
      const calendar = google.calendar({ version: 'v3', auth: authClient });

      const event = {
        summary,
        description,
        start: {
          dateTime: startDateTime || new Date().toISOString(),
          timeZone: 'UTC'
        },
        end: {
          dateTime: endDateTime || new Date(Date.now() + 3600000).toISOString(),
          timeZone: 'UTC'
        }
      };

      const insertRes = await calendar.events.insert({
        calendarId: 'primary',
        requestBody: event
      });

      if (configState.driveLoggingEnabled) {
        await logToGoogleDrive(email, `Created calendar event: "${summary}" (${insertRes.data.htmlLink})`);
      }

      res.json({ success: true, event: insertRes.data });
    } catch (error) {
      console.error('[API] Calendar create error for %s:', String(email), error);
      res.status(500).json({ error: error.message });
    }
  });
};
