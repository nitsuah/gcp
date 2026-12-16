const test = require('node:test');
const assert = require('node:assert');
const path = require('path');

// Helper to clear require cache and reload modules
function clearCacheAndReload(modulePath) {
  const resolved = require.resolve(modulePath);
  delete require.cache[resolved];
  return require(modulePath);
}

function setupStubs(credentialsStub, tokenStoreStub) {
  // Clear and stub credentials
  const credsPath = require.resolve('../lib/credentials');
  delete require.cache[credsPath];
  require.cache[credsPath] = { exports: { getOAuthCredentials: credentialsStub } };

  // Clear and stub token-store
  const tokenPath = require.resolve('../lib/token-store');
  delete require.cache[tokenPath];
  require.cache[tokenPath] = { exports: { loadTokens: tokenStoreStub.loadTokens, saveTokens: tokenStoreStub.saveTokens } };

  // Clear and reload google-client
  const clientPath = require.resolve('../lib/google-client');
  delete require.cache[clientPath];
  return require(clientPath);
}

test('getOAuthCredentials returns null -> throws credentials not configured', () => {
  const { getAuthenticatedClient } = setupStubs(
    () => null,
    { loadTokens: () => ({}), saveTokens: () => {} }
  );

  assert.throws(
    () => getAuthenticatedClient('a@x.com'),
    /credentials not configured/i
  );
});

test('creds ok but loadTokens returns {} -> throws no authorization tokens found', () => {
  const { getAuthenticatedClient } = setupStubs(
    () => ({
      client_id: 'test-client-id',
      client_secret: 'test-client-secret',
      redirect_uris: ['http://localhost:3000/oauth2callback']
    }),
    { loadTokens: () => ({}), saveTokens: () => {} }
  );

  assert.throws(
    () => getAuthenticatedClient('a@x.com'),
    /No authorization tokens found for account: a@x.com/i
  );
});

test('happy path: returned client.credentials equals stored tokens', () => {
  const storedTokens = {
    'a@x.com': {
      access_token: 'stored-access',
      refresh_token: 'stored-refresh',
      scope: 'https://www.googleapis.com/auth/drive',
      token_type: 'Bearer',
      expiry_date: 1234567890
    }
  };

  const { getAuthenticatedClient } = setupStubs(
    () => ({
      client_id: 'test-client-id',
      client_secret: 'test-client-secret',
      redirect_uris: ['http://localhost:3000/oauth2callback']
    }),
    { loadTokens: () => storedTokens, saveTokens: () => {} }
  );

  const client = getAuthenticatedClient('a@x.com');
  assert.deepStrictEqual(client.credentials, storedTokens['a@x.com']);
});

test('emitting tokens on the client calls saveTokens once with merged tokens and other accounts preserved', () => {
  let saveTokensCallCount = 0;
  let savedTokens = null;

  const initialTokens = {
    'a@x.com': {
      access_token: 'old-access',
      refresh_token: 'stored-refresh',
      scope: 'https://www.googleapis.com/auth/drive',
      token_type: 'Bearer',
      expiry_date: 1234567890
    },
    'other@x.com': {
      access_token: 'other-access',
      refresh_token: 'other-refresh',
      scope: 'https://www.googleapis.com/auth/drive',
      token_type: 'Bearer',
      expiry_date: 1234567890
    }
  };

  const { getAuthenticatedClient } = setupStubs(
    () => ({
      client_id: 'test-client-id',
      client_secret: 'test-client-secret',
      redirect_uris: ['http://localhost:3000/oauth2callback']
    }),
    {
      loadTokens: () => initialTokens,
      saveTokens: (tokens) => {
        saveTokensCallCount++;
        savedTokens = tokens;
      }
    }
  );

  const client = getAuthenticatedClient('a@x.com');
  client.emit('tokens', { access_token: 'new-access-token' });

  assert.strictEqual(saveTokensCallCount, 1, 'saveTokens should be called exactly once');
  assert.deepStrictEqual(savedTokens['a@x.com'].access_token, 'new-access-token', 'access_token should be updated');
  assert.deepStrictEqual(savedTokens['a@x.com'].refresh_token, 'stored-refresh', 'refresh_token should be preserved');
  assert.deepStrictEqual(savedTokens['other@x.com'], initialTokens['other@x.com'], 'other account should be preserved');
});

test('emitting tokens when saveTokens throws does not throw (silences console)', (t) => {
  let saveTokensCallCount = 0;
  const consoleErrors = [];

  const originalError = console.error;
  t.mock.method(console, 'error', (...args) => {
    consoleErrors.push(args.join(' '));
  });

  const { getAuthenticatedClient } = setupStubs(
    () => ({
      client_id: 'test-client-id',
      client_secret: 'test-client-secret',
      redirect_uris: ['http://localhost:3000/oauth2callback']
    }),
    {
      loadTokens: () => ({
        'a@x.com': {
          access_token: 'old-access',
          refresh_token: 'stored-refresh',
          scope: 'https://www.googleapis.com/auth/drive',
          token_type: 'Bearer',
          expiry_date: 1234567890
        }
      }),
      saveTokens: () => {
        saveTokensCallCount++;
        throw new Error('disk full');
      }
    }
  );

  const client = getAuthenticatedClient('a@x.com');
  assert.doesNotThrow(() => client.emit('tokens', { access_token: 'new-access' }));

  assert.strictEqual(saveTokensCallCount, 1, 'saveTokens should be called once');
  assert.ok(consoleErrors.some(e => e.includes('Failed to persist refreshed token')), 'should log error');
});

test('emitting tokens for account no longer in store does not call saveTokens', () => {
  let saveTokensCallCount = 0;
  let loadTokensCallCount = 0;

  const { getAuthenticatedClient } = setupStubs(
    () => ({
      client_id: 'test-client-id',
      client_secret: 'test-client-secret',
      redirect_uris: ['http://localhost:3000/oauth2callback']
    }),
    {
      loadTokens: () => {
        loadTokensCallCount++;
        // First call (during client creation) returns tokens, second call (during tokens event) returns empty
        return loadTokensCallCount === 1
          ? { 'a@x.com': { access_token: 'old-access', refresh_token: 'stored-refresh', scope: 'https://www.googleapis.com/auth/drive', token_type: 'Bearer', expiry_date: 1234567890 } }
          : {};
      },
      saveTokens: () => {
        saveTokensCallCount++;
      }
    }
  );

  const client = getAuthenticatedClient('a@x.com');
  client.emit('tokens', { access_token: 'new-access' });

  assert.strictEqual(saveTokensCallCount, 0, 'saveTokens should not be called for missing account');
});