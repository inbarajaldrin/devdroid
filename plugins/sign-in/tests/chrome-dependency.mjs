import './environment.mjs';
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';

export function chromeDependency(){
  const binary=process.env.SIGN_IN_TEST_CHROME;
  assert.ok(binary&&path.isAbsolute(binary),'Set SIGN_IN_TEST_CHROME to the Chrome executable used with disposable test profiles');
  fs.accessSync(binary,fs.constants.X_OK);
  return binary;
}
