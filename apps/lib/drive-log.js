const { google } = require('googleapis');
const { getAuthenticatedClient } = require('./google-client');

/**
 * Google Drive logging utility
 */
async function logToGoogleDrive(email, message) {
  try {
    const authClient = getAuthenticatedClient(email);
    const drive = google.drive({ version: 'v3', auth: authClient });

    const logFileName = 'Workspace_Automation_Logs.txt';
    const listRes = await drive.files.list({
      q: `name = '${logFileName}' and mimeType = 'text/plain' and trashed = false`,
      fields: 'files(id, name)',
      spaces: 'drive'
    });

    const files = listRes.data.files;
    let fileId;
    let existingContent = '';

    const logEntry = `[${new Date().toISOString()}] ${message}\n`;

    if (files && files.length > 0) {
      fileId = files[0].id;
      // Get file content
      const contentRes = await drive.files.get({
        fileId: fileId,
        alt: 'media'
      });
      existingContent = typeof contentRes.data === 'string' ? contentRes.data : JSON.stringify(contentRes.data) || '';
    }

    const newContent = existingContent + logEntry;

    if (fileId) {
      await drive.files.update({
        fileId: fileId,
        media: {
          mimeType: 'text/plain',
          body: newContent
        }
      });
      console.log(`[DRIVE LOG] Appended entry to file ID: ${fileId} for ${email}`);
    } else {
      const createRes = await drive.files.create({
        requestBody: {
          name: logFileName,
          mimeType: 'text/plain'
        },
        media: {
          mimeType: 'text/plain',
          body: newContent
        }
      });
      fileId = createRes.data.id;
      console.log(`[DRIVE LOG] Created log file ID: ${fileId} for ${email}`);
    }
    return fileId;
  } catch (error) {
    console.error('[ERROR] Drive Logging failed for %s:', String(email), error.message);
    throw error;
  }
}

module.exports = { logToGoogleDrive };
