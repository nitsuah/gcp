const crypto = require('crypto');
const { isDemoModeActive } = require('./credentials');

// Dev-only key for demo mode (no OAuth credentials). Demo mode stores mock tokens only.
// Never used when real OAuth credentials are configured.
const DEMO_ENCRYPTION_SECRET = 'DEV-ONLY-demo-mode-key-do-not-use-for-real-tokens';
let usingDemoKey = false;
const ENCRYPTION_SECRET = resolveEncryptionSecret();

// Current format: "v2:<salt>:<iv>:<tag>:<ciphertext>" (hex) using AES-256-GCM with a per-write
// salt and a scrypt-derived key. Files written by earlier versions (AES-256-CBC, unsalted SHA-256 key) are
// still readable and are re-written in the current format on first load. Once a store has been
// written in the current format a marker file is created next to it and legacy data is refused,
// so removing the "v2:" prefix cannot downgrade the store.
const FORMAT_PREFIX = 'v2:';
const SALT_LENGTH = 16;
const GCM_IV_LENGTH = 12;
const GCM_TAG_LENGTH = 16;
const LEGACY_KEY = crypto.createHash('sha256').update(ENCRYPTION_SECRET).digest();
// Pinned so the v2 format does not depend on Node's defaults. Changing these
// needs a new format prefix, since existing stores were derived with them.
const SCRYPT_PARAMS = { N: 16384, r: 8, p: 1 };
const derivedKeys = new Map();

function deriveKey(salt) {
  const id = salt.toString('hex');
  if (!derivedKeys.has(id)) {
    // Small bounded cache: evict the oldest salt (Map keeps insertion order).
    if (derivedKeys.size >= 8) derivedKeys.delete(derivedKeys.keys().next().value);
    derivedKeys.set(id, crypto.scryptSync(ENCRYPTION_SECRET, salt, 32, SCRYPT_PARAMS));
  }
  return derivedKeys.get(id);
}

/**
 * Returns the secret used to encrypt stored OAuth tokens.
 * ENCRYPTION_KEY is required; the only exception is demo mode, which uses the dev-only key above.
 * Exits the process with a clear message if the key is missing outside demo mode.
 */
function resolveEncryptionSecret() {
  if (process.env.ENCRYPTION_KEY) return process.env.ENCRYPTION_KEY;
  if (isDemoModeActive()) {
    console.warn('[WARNING] ENCRYPTION_KEY not set. Using the DEV-ONLY demo key (demo mode, mock tokens only).');
    usingDemoKey = true;
    return DEMO_ENCRYPTION_SECRET;
  }
  console.error('[FATAL] ENCRYPTION_KEY is required to encrypt stored OAuth refresh tokens.');
  console.error('[FATAL] Set it in apps/.env. Generate one with:');
  console.error(`[FATAL]   node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"`);
  process.exit(1);
}

/**
 * Encrypt data using AES-256-GCM (authenticated) with a salted scrypt-derived key
 */
function encrypt(text) {
  const salt = crypto.randomBytes(SALT_LENGTH);
  const iv = crypto.randomBytes(GCM_IV_LENGTH);
  const cipher = crypto.createCipheriv('aes-256-gcm', deriveKey(salt), iv, { authTagLength: GCM_TAG_LENGTH });
  const encrypted = Buffer.concat([cipher.update(text, 'utf8'), cipher.final()]);
  const tag = cipher.getAuthTag();
  return ['v2', salt.toString('hex'), iv.toString('hex'), tag.toString('hex'), encrypted.toString('hex')].join(':');
}

/**
 * Decrypt data. Returns { text, legacy } or null when the data cannot be authenticated/decrypted.
 */
function decrypt(text) {
  try {
    if (text.startsWith(FORMAT_PREFIX)) {
      const [, saltHex, ivHex, tagHex, dataHex] = text.trim().split(':');
      const salt = Buffer.from(saltHex || '', 'hex');
      const iv = Buffer.from(ivHex || '', 'hex');
      const tag = Buffer.from(tagHex || '', 'hex');
      if (salt.length !== SALT_LENGTH || iv.length !== GCM_IV_LENGTH || tag.length !== GCM_TAG_LENGTH) {
        throw new Error('malformed encrypted data');
      }
      const decipher = crypto.createDecipheriv('aes-256-gcm', deriveKey(salt), iv, { authTagLength: GCM_TAG_LENGTH });
      decipher.setAuthTag(tag);
      const plain = Buffer.concat([decipher.update(Buffer.from(dataHex, 'hex')), decipher.final()]);
      return { text: plain.toString('utf8'), legacy: false };
    }
    // Legacy AES-256-CBC format: "<iv>:<ciphertext>"
    const textParts = text.split(':');
    const iv = Buffer.from(textParts.shift(), 'hex');
    const encryptedText = Buffer.from(textParts.join(':'), 'hex');
    const decipher = crypto.createDecipheriv('aes-256-cbc', LEGACY_KEY, iv);
    const plain = Buffer.concat([decipher.update(encryptedText), decipher.final()]);
    return { text: plain.toString('utf8'), legacy: true };
  } catch (e) {
    console.error('[ERROR] Decryption of tokens failed:', e.message);
    return null;
  }
}

module.exports = { FORMAT_PREFIX, encrypt, decrypt };
