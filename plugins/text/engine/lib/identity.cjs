const { handleOf } = require('./agents.cjs');
// The engine resolves current names through the roster; formatting never reads a harness's private storage.
function identity(target) {
  return handleOf(target.name || (target.kind === 'standing' ? target.id : String(target.cwd || '').replace(/\/+$/, '').split('/').pop())) || target.agent;
}
module.exports = { identity };
