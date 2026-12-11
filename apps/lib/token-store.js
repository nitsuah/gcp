const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { APP_DIR } = require('./paths');
const { isDemoModeActive } = require('./credentials');
const { FORMAT_PREFIX, encrypt, decrypt } = require('./token-crypto');

// Secure Local Token Storage Configuration
const DATA_DIR = process.env.DATA_DIR || path.join(APP_DIR, 'data');
// Demo mode gets its own store so mock tokens never mix with (or overwrite) real tokens,
// whichever encryption key is in use. Intentionally resolved on every call (not cached at startup):
// demo mode follows the credentials currently found, so a store is never picked from stale state.
function tokensFile() {
  return path.join(DATA_DIR, isDemoModeActive() ? 'tokens.demo.json' : 'tokens.json');
}

/**
 * Marker written next to the store once it is in the current format (disables legacy reads)
 */
function markerFile() {
  return tokensFile() + '.v2';
}

/**
 * Load tokens from encrypted file
 */
// Stores that exist but could not be read. saveTokens refuses to overwrite
// them, so a refused or damaged store is never replaced by a near-empty one.
const unreadableStores = new Set();

function loadTokens() {
  const file = tokensFile();
  if (!fs.existsSync(file)) {
    unreadableStores.delete(file);
    return {};
  }
  let tokens;
  let legacy;
  try {
    const encryptedData = fs.readFileSync(file, 'utf8');
    if (!encryptedData.trim()) {
      unreadableStores.delete(file);
      return {};
    }
    if (!encryptedData.startsWith(FORMAT_PREFIX) && fs.existsSync(markerFile())) {
      console.error('[ERROR] Token store is not in the current format but was already migrated; refusing to read it.');
      unreadableStores.add(file);
      return {};
    }
    const decrypted = decrypt(encryptedData);
    if (!decrypted) {
      unreadableStores.add(file);
      return {};
    }
    tokens = JSON.parse(decrypted.text);
    legacy = decrypted.legacy;
  } catch (e) {
    console.error('[WARNING] Failed to parse tokens file:', e.message);
    unreadableStores.add(file);
    return {};
  }
  unreadableStores.delete(file);
  if (!legacy && !fs.existsSync(markerFile())) {
    // A v2 store without its marker (e.g. the marker write failed after a
    // migration): restore the marker so legacy data stays refused.
    try {
      fs.writeFileSync(markerFile(), 'v2\n', { encoding: 'utf8', mode: 0o600 });
    } catch (e) {
      console.error('[WARNING] Could not write the token store marker:', e.message);
    }
  }
  if (legacy) {
    try {
      saveTokens(tokens); // migrate to the authenticated format
      console.log('[INFO] Migrated the token store to the current encryption format.');
    } catch (e) {
      console.error('[WARNING] Could not migrate the token store to the current format:', e.message);
    }
  }
  return tokens;
}

/**
 * Save tokens to encrypted file. The write is atomic (temp file + rename); errors are thrown.
 */
function saveTokens(tokens) {
  const file = tokensFile();
  if (unreadableStores.has(file)) {
    throw new Error('The token store exists but could not be read; not overwriting it. Move it aside to start over.');
  }
  const dir = path.dirname(file);
  fs.mkdirSync(dir, { recursive: true });
  const encrypted = encrypt(JSON.stringify(tokens));
  const tmp = `${file}.${process.pid}.${crypto.randomBytes(4).toString('hex')}.tmp`;
  try {
    fs.writeFileSync(tmp, encrypted, { encoding: 'utf8', mode: 0o600 });
    fs.renameSync(tmp, file);
  } catch (e) {
    try { fs.unlinkSync(tmp); } catch (_) { /* nothing to clean up */ }
    throw e;
  }
  fs.writeFileSync(markerFile(), 'v2\n', { encoding: 'utf8', mode: 0o600 });
}

module.exports = { loadTokens, saveTokens };
