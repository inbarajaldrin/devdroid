require('../../../test-support/home.cjs');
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
test('Linux uses the session lock hint before idle probes, with bounded calls', async () => {
  for (const session of ['desktop', undefined]) {
    const calls = [];
    const s = screen({ platform: 'linux', env: { WAYLAND_DISPLAY: 'wayland-0', XDG_SESSION_ID: session }, execute: async (cmd, args, options) => {
      calls.push([cmd, args, options.timeout]);
      return { stdout: 'LockedHint=yes\n' };
    } });
    assert.equal(await s.present(), false);
    assert.deepEqual(calls, [['loginctl', ['show-session', session || 'self', '-p', 'LockedHint'], 2000]]);
  }
});
test('Linux reads GNOME idle milliseconds on Wayland and X11 at the two-minute boundary', async () => {
  for (const env of [{ WAYLAND_DISPLAY: 'wayland-0' }, { DISPLAY: ':0' }]) for (const milliseconds of [0, 119999, 120000, 300000]) {
    const s = screen({ platform: 'linux', env, execute: async (cmd, args, options) => {
      assert.equal(options.timeout, 2000);
      if (cmd === 'loginctl') return { stdout: 'LockedHint=no\n' };
      assert.equal(cmd, 'gdbus');
      assert.deepEqual(args, ['call', '--session', '--dest', 'org.gnome.Mutter.IdleMonitor', '--object-path', '/org/gnome/Mutter/IdleMonitor/Core', '--method', 'org.gnome.Mutter.IdleMonitor.GetIdletime']);
      return { stdout: `(uint64 ${milliseconds},)\n` };
    } });
    assert.equal(await s.present(), milliseconds < 120000);
  }
});
test('Linux falls back to X11 idle when logind or GNOME cannot be read', async () => {
  for (const gnome of ['missing', 'malformed']) for (const milliseconds of [119999, 120000]) {
    const s = screen({ platform: 'linux', env: { DISPLAY: ':0' }, execute: async (cmd, _args, options) => {
      assert.equal(options.timeout, 2000);
      if (cmd === 'xprintidle') return { stdout: `${milliseconds}\n` };
      if (cmd === 'gdbus' && gnome === 'malformed') return { stdout: '()\n' };
      throw Object.assign(new Error('probe unavailable'), { code: 'ETIMEDOUT' });
    } });
    assert.equal(await s.present(), milliseconds < 120000);
  }
});
test('unreadable Linux presence keeps the window and its two-minute wait', async () => {
  for (const env of [{ WAYLAND_DISPLAY: 'wayland-0' }, { DISPLAY: ':0' }]) for (const unreadable of ['failure', 'malformed']) {
    const calls = [];
    const s = screen({ platform: 'linux', env, execute: async (cmd, args, options) => {
      calls.push(cmd);
      if (cmd === 'zenity') {
        assert.equal(args.at(-1), '120');
        assert.equal(options.timeout, 150000);
        throw Object.assign(new Error('window timed out'), { code: 5 });
      }
      assert.equal(options.timeout, 2000);
      if (unreadable === 'failure') throw new Error('probe unavailable');
      return { stdout: 'unreadable' };
    } });
    assert.equal(await s.present(), true);
    assert.equal(await s.ask('t', 'm', ['No', 'Allow']), null);
    assert.equal(calls.includes('xprintidle'), !!env.DISPLAY);
  }
  assert.equal(screen({ platform: 'linux', env: { DISPLAY: ':0', TEXT_NO_WINDOW: '1' } }), null);
});
