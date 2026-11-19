const { test } = require('node:test');
const assert = require('node:assert/strict');
const { screen } = require('../engine/lib/screen.cjs');
test('the owner counts as away when the screen is locked or idle two minutes, and windows can be turned off', async () => {
  const fake = (locked, idleSeconds, button = 'Allow') => async (cmd, args) => ({ stdout:
    cmd === 'osascript' ? button + '\n' : args.includes('Root') ? (locked ? '"CGSSessionScreenIsLocked"=Yes' : '"IOConsoleUsers" = ()') : `"HIDIdleTime" = ${idleSeconds * 1e9}` });
  assert.equal(await screen({ platform: 'darwin', env: {}, execute: fake(false, 5) }).present(), true);
  assert.equal(await screen({ platform: 'darwin', env: {}, execute: fake(true, 5) }).present(), false);
  assert.equal(await screen({ platform: 'darwin', env: {}, execute: fake(false, 300) }).present(), false);
  assert.equal(await screen({ platform: 'darwin', env: {}, execute: fake(false, 5, '') }).ask('t', 'm', ['No', 'Allow']), null);
  assert.equal(await screen({ platform: 'darwin', env: {}, execute: fake(false, 5) }).ask('t', 'm', ['No', 'Allow']), 'Allow');
  assert.equal(screen({ platform: 'darwin', env: { TEXT_NO_WINDOW: '1' } }), null);
  assert.equal(screen({ platform: 'linux', env: {} }), null);
});
