const test = require('node:test');
const assert = require('node:assert');

const googleapisPath = require.resolve('googleapis');
const googleClientPath = require.resolve('../lib/google-client');
const driveLogPath = require.resolve('../lib/drive-log');

function makeFakeDrive() {
  const calls = { list: [], get: [], update: [], create: [] };
  return {
    files: {
      list: async (opts) => {
        calls.list.push(opts);
        return { data: { files: [] } };
      },
      get: async (opts) => {
        calls.get.push(opts);
        return { data: '' };
      },
      update: async (opts) => {
        calls.update.push(opts);
        return { data: { id: opts.fileId } };
      },
      create: async (opts) => {
        calls.create.push(opts);
        return { data: { id: 'created-file-id' } };
      },
    },
    _calls: calls,
  };
}

function setupStubs(fakeDrive) {
  require.cache[googleapisPath] = {
    exports: {
      google: {
        drive: () => fakeDrive,
      },
    },
  };
  require.cache[googleClientPath] = {
    exports: {
      getAuthenticatedClient: () => ({}),
    },
  };
}

function clearDriveLogCache() {
  delete require.cache[driveLogPath];
}

test('drive-log: no existing file -> creates file with message', async () => {
  const fakeDrive = makeFakeDrive();
  setupStubs(fakeDrive);
  clearDriveLogCache();
  const { logToGoogleDrive } = require('../lib/drive-log');

  const fileId = await logToGoogleDrive('test@example.com', 'hello world');

  assert.strictEqual(fileId, 'created-file-id');
  assert.strictEqual(fakeDrive._calls.list.length, 1);
  assert.strictEqual(fakeDrive._calls.create.length, 1);
  assert.strictEqual(fakeDrive._calls.update.length, 0);
  assert.strictEqual(fakeDrive._calls.get.length, 0);

  const createCall = fakeDrive._calls.create[0];
  assert.strictEqual(createCall.requestBody.name, 'Workspace_Automation_Logs.txt');
  assert.strictEqual(createCall.requestBody.mimeType, 'text/plain');
  assert.ok(createCall.media.body.includes('hello world'));
  assert.ok(createCall.media.body.endsWith('hello world\n'));
});

test('drive-log: existing file -> gets content, updates with appended entry', async () => {
  const fakeDrive = makeFakeDrive();
  fakeDrive.files.list = async (opts) => {
    fakeDrive._calls.list.push(opts);
    return { data: { files: [{ id: 'existing-file-id', name: 'Workspace_Automation_Logs.txt' }] } };
  };
  fakeDrive.files.get = async (opts) => {
    fakeDrive._calls.get.push(opts);
    return { data: 'existing content\n' };
  };
  setupStubs(fakeDrive);
  clearDriveLogCache();
  const { logToGoogleDrive } = require('../lib/drive-log');

  const fileId = await logToGoogleDrive('test@example.com', 'new message');

  assert.strictEqual(fileId, 'existing-file-id');
  assert.strictEqual(fakeDrive._calls.list.length, 1);
  assert.strictEqual(fakeDrive._calls.get.length, 1);
  assert.strictEqual(fakeDrive._calls.update.length, 1);
  assert.strictEqual(fakeDrive._calls.create.length, 0);

  const getCall = fakeDrive._calls.get[0];
  assert.strictEqual(getCall.fileId, 'existing-file-id');
  assert.strictEqual(getCall.alt, 'media');

  const updateCall = fakeDrive._calls.update[0];
  assert.strictEqual(updateCall.fileId, 'existing-file-id');
  assert.ok(updateCall.media.body.includes('existing content'));
  assert.ok(updateCall.media.body.includes('new message'));
  assert.ok(updateCall.media.body.endsWith('new message\n'));
});

test('drive-log: list throws -> rejects with error', async () => {
  const fakeDrive = makeFakeDrive();
  const listError = new Error('list failed');
  fakeDrive.files.list = async () => {
    fakeDrive._calls.list.push({});
    throw listError;
  };
  setupStubs(fakeDrive);
  clearDriveLogCache();
  const { logToGoogleDrive } = require('../lib/drive-log');

  await assert.rejects(
    logToGoogleDrive('test@example.com', 'msg'),
    (err) => err === listError
  );
});

test('drive-log: list throws -> silences console.error', async (t) => {
  const fakeDrive = makeFakeDrive();
  const listError = new Error('list failed');
  fakeDrive.files.list = async () => {
    fakeDrive._calls.list.push({});
    throw listError;
  };
  setupStubs(fakeDrive);
  clearDriveLogCache();

  t.mock.method(console, 'error', () => {});

  const { logToGoogleDrive } = require('../lib/drive-log');

  await assert.rejects(
    logToGoogleDrive('test@example.com', 'msg'),
    (err) => err === listError
  );
});