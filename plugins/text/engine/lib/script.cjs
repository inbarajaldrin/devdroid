const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
async function runScript(argv, args, { timeoutSeconds = 60 } = {}) {
  try {
    const result = await promisify(execFile)(argv[0], [...argv.slice(1), ...(args ? [args] : [])], {timeout:timeoutSeconds*1000,maxBuffer:1024*1024});
    return result.stdout;
  } catch (e) {
    e.notDelivered = true;
    if(e.killed)e.code='SCRIPT_TIMEOUT';
    throw e;
  }
}
module.exports = {runScript};
