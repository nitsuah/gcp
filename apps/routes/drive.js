const { isDemoAccount } = require('../lib/credentials');
const { logToGoogleDrive } = require('../lib/drive-log');

module.exports = function registerDriveRoutes(app) {
  // Manual Log to Google Drive
  app.post('/api/drive/log', async (req, res) => {
    const { email, logMessage } = req.body;
    try {
      if (isDemoAccount(email)) {
        console.log(`[DEMO MODE] Intercepted Drive logging for: ${email}`);
        console.log(`[DRIVE MOCK LOG] Content: "${logMessage}"`);
        return res.json({ success: true, fileId: 'mock_drive_file_id_571288' });
      }

      const fileId = await logToGoogleDrive(email, logMessage);
      res.json({ success: true, fileId });
    } catch (error) {
      res.status(500).json({ error: error.message });
    }
  });
};
