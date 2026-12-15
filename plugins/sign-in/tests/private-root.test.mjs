import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { privateRoot } from '../lib/setup.mjs';

// An existing login folder readable by others is made private, so commands do not refuse.
test('setup makes an existing login folder private to its owner', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'private-root-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.chmodSync(root, 0o755);
  privateRoot(root);
  assert.equal(fs.statSync(root).mode & 0o777, 0o700);
});
