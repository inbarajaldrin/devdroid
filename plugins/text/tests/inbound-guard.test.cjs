const test = require('node:test');
const assert = require('node:assert/strict');
const { createInboundGuard } = require('../engine/lib/inbound-guard.cjs');

test('single-number fromMe input routes unless it is a daemon send echo', () => {
  const guard = createInboundGuard(new Set());
  const typed = { key: { id: 'USER_TYPED', fromMe: true } };
  assert.equal(guard.isOwn(typed, 'self-chat'), true);
  assert.equal(guard.consumeDaemonSend(typed.key.id), false);

  guard.noteDaemonSend('DAEMON_SENT');
  const echo = { key: { id: 'DAEMON_SENT', fromMe: true } };
  assert.equal(guard.isOwn(echo, 'self-chat'), true);
  assert.equal(guard.consumeDaemonSend(echo.key.id), true);
  assert.equal(guard.consumeDaemonSend(echo.key.id), false);
});
