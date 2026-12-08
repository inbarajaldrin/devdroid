// The server gives this worker its own CSP: no connections/imports/child workers.
// User source never runs in the paired page or receives an HTTP/token capability.
'use strict';
let hooks = null;
// Hooks run in this order. Version 3 adds theme (the base colours).
const HOOKS = {2: ['grouping', 'wording', 'style', 'layout'], 3: ['grouping', 'wording', 'style', 'theme', 'layout']};
const freeze = value => {
  if (value && typeof value === 'object') { Object.values(value).forEach(freeze); Object.freeze(value); }
  return value;
};
const errorText = error => String(error?.message || error).slice(0, 1000);
self.addEventListener('message', async ({data}) => {
  const {id, type} = data || {};
  try {
    if (type === 'load') {
      if (hooks) throw Error('A mod may register only once.');
      // The manifest names the interface version; the module must register that same version.
      const version = data.version === 3 ? 3 : 2, names = HOOKS[version];
      let registrations = 0;
      const register = value => {
        registrations++;
        if (registrations !== 1 || !value || value.api_version !== version ||
            Object.keys(value).some(key => !['api_version', 'hooks'].includes(key)) ||
            !value.hooks || typeof value.hooks !== 'object' || Array.isArray(value.hooks) ||
            !Object.keys(value.hooks).length || Object.entries(value.hooks).some(([name, fn]) =>
              !names.includes(name) || typeof fn !== 'function'))
          throw Error(`Register version 2 or 3, matching the manifest's api_version ${version}, with its supported presentation hooks.`);
        hooks = Object.freeze({...value.hooks});
      };
      // This is the sole source evaluation boundary, in an isolated worker.
      new Function('CareerMod', '"use strict";\n' + data.source)(Object.freeze({register}));
      if (registrations !== 1) throw Error('The module did not register its hooks.');
      self.postMessage({id, type: 'ready'});
    } else if (type === 'render') {
      if (!hooks) throw Error('Register the mod before rendering.');
      const context = freeze(data.context), result = {};
      for (const name of HOOKS[3])
        if (hooks[name]) result[name] = await hooks[name](context);
      self.postMessage({id, type: 'result', value: result});
    } else throw Error('Unknown presentation operation.');
  } catch (error) {
    self.postMessage({id, type: 'error', error: errorText(error)});
  }
});
