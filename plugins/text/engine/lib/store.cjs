const fs = require('node:fs');
const path = require('node:path');
function read(file, initial) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8'),(_key,value)=>value?.type==='Buffer' && Array.isArray(value.data)?Buffer.from(value.data):value); }
  catch (e) { if (e.code === 'ENOENT') return structuredClone(initial); if(e instanceof SyntaxError)e.code='INVALID_JSON';e.message=String(file)+': '+e.message;e.file=file;throw e; }
}
function write(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
  const temp = `${file}.${process.pid}.tmp`;
  const fd = fs.openSync(temp, 'w', 0o600);
  try { fs.writeFileSync(fd, JSON.stringify(value, null, 2) + '\n'); fs.fsyncSync(fd); }
  finally { fs.closeSync(fd); }
  fs.renameSync(temp, file);
  // A receipt may follow this return: persist the rename as well as the contents.
  const dir = fs.openSync(path.dirname(file), 'r');
  try { fs.fsyncSync(dir); } finally { fs.closeSync(dir); }
}
module.exports = { read, write };
