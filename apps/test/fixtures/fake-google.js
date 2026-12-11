// Preloaded into the server under test (NODE_OPTIONS=--require) by
// server-characterization.test.js. Replaces googleapis and fetch with fakes so no
// request ever leaves the process, and reports what the server did on stdout.
const Module = require('module');
const fs = require('fs');
const path = require('path');
const { EventEmitter } = require('events');

const APP_DIR = path.join(__dirname, '..', '..');
const report = (kind, value) => process.stdout.write(`[${kind}] ${JSON.stringify(value)}\n`);
const stamp = (text) => String(text).replace(/\d{4}-\d\d-\d\dT[\d:.]+Z/g, 'TIME');

let driveLog = null; // contents of the fake Drive log file, once created

class FakeOAuth2 extends EventEmitter {
  constructor(clientId, clientSecret, redirectUri) {
    super();
    this.args = [clientId, clientSecret, redirectUri];
  }
  setCredentials(credentials) { this.credentials = credentials; }
  async generateCodeVerifierAsync() { return { codeVerifier: 'verifier-1', codeChallenge: 'challenge-1' }; }
  generateAuthUrl(options) {
    report('FAKE', ['generateAuthUrl', { ...options, state: 'STATE' }]);
    return `https://accounts.example.test/auth?state=${options.state}`;
  }
  async getToken(options) {
    report('FAKE', ['getToken', options, this.args]);
    if (options.code === 'bad') throw new Error('invalid_grant');
    const tokens = { access_token: `at-${options.code}`, expiry_date: 1234 };
    if (options.code === 'first') tokens.refresh_token = 'rt-first';
    return { tokens };
  }
  async getAccessToken() {
    return { token: this.credentials.access_token === 'at-notoken' ? null : 'live-token' };
  }
}

const fakeGoogle = {
  auth: { OAuth2: FakeOAuth2 },
  oauth2: ({ auth }) => ({
    userinfo: {
      get: async () => ({ data: auth.credentials.access_token === 'at-noemail' ? {} : { email: 'person@example.com' } })
    }
  }),
  drive: (options) => ({
    files: {
      list: async (args) => {
        report('FAKE', ['drive.list', options.version, args]);
        return { data: { files: driveLog === null ? [] : [{ id: 'log-1' }] } };
      },
      get: async (args) => {
        report('FAKE', ['drive.get', args]);
        return { data: driveLog };
      },
      create: async (args) => {
        driveLog = args.media.body;
        report('FAKE', ['drive.create', args.requestBody, stamp(args.media.body)]);
        return { data: { id: 'log-1' } };
      },
      update: async (args) => {
        driveLog = args.media.body;
        report('FAKE', ['drive.update', args.fileId, stamp(args.media.body)]);
        return { data: {} };
      }
    }
  }),
  gmail: ({ auth }) => ({
    users: {
      messages: {
        list: async (args) => {
          report('FAKE', ['gmail.list', args]);
          auth.emit('tokens', { access_token: 'at-refreshed' });
          return { data: { messages: [{ id: 'm1' }, { id: 'm2' }] } };
        },
        get: async ({ id }) => ({
          data: {
            snippet: `snippet ${id}`,
            payload: { headers: id === 'm1' ? [{ name: 'Subject', value: 'Hi' }, { name: 'FROM', value: 'a@example.com' }] : [] }
          }
        })
      }
    }
  }),
  calendar: () => ({
    events: {
      insert: async (args) => {
        report('FAKE', ['calendar.insert', JSON.parse(stamp(JSON.stringify(args)))]);
        if (args.requestBody.summary === 'fail') throw new Error('calendar down');
        return { data: { htmlLink: 'https://calendar.example.test/e1', status: 'confirmed' } };
      }
    }
  })
};

global.fetch = async (url, options) => {
  report('FAKE', ['fetch', url, options]);
  const text = JSON.parse(options.body).contents[0].parts[0].text;
  if (text === 'fail') return { ok: false, json: async () => ({ error: { message: 'quota' } }) };
  if (text === 'empty') return { ok: true, json: async () => ({}) };
  return { ok: true, json: async () => ({ candidates: [{ content: { parts: [{ text: `echo ${text}` }] } }] }) };
};

// With FAKE_TRACE_PATHS=1, report which credential and token files the server
// looks for (relative to apps/) and pretend none of them exist.
if (process.env.FAKE_TRACE_PATHS === '1') {
  const exists = fs.existsSync;
  fs.existsSync = (p) => {
    if (!/client_secrets\.json|tokens(\.demo)?\.json/.test(String(p))) return exists(p);
    report('PATH', path.relative(APP_DIR, String(p)).split(path.sep).join('/'));
    return false;
  };
}

const load = Module._load;
let wrappedExpress;
Module._load = function (request, parent, isMain) {
  if (request === 'googleapis') return { google: fakeGoogle };
  const loaded = load.call(this, request, parent, isMain);
  if (request !== 'express') return loaded;
  if (!wrappedExpress) {
    // Report the middleware and route table, in registration order, at listen time.
    wrappedExpress = Object.assign((...args) => {
      const app = loaded(...args);
      const listen = app.listen;
      app.listen = function (...listenArgs) {
        report('STACK', app.router.stack.map((layer) => layer.route
          ? `${Object.keys(layer.route.methods).join(',').toUpperCase()} ${layer.route.path}`
          : `use ${layer.name}`));
        return listen.apply(this, listenArgs);
      };
      return app;
    }, loaded);
  }
  return wrappedExpress;
};
