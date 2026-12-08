// Presentation data crosses this boundary. No token, HTTP or action callback does.
// Each mod gets the vocabulary of the interface version its manifest declares; version 3 adds to version 2.
export const API_VERSION = 3;
const ACTION_NAMES = {
  2: ['posting.open', 'posting.preview', 'posting.approve', 'posting.skip', 'question.open', 'refresh'],
  3: ['posting.open', 'posting.preview', 'posting.approve', 'posting.skip', 'posting.apply', 'question.open', 'refresh']};
export const ACTIONS_FOR = Object.freeze(Object.fromEntries(Object.entries(ACTION_NAMES).map(([version, names]) =>
  [version, Object.freeze({version: Number(version), names: Object.freeze(names)})])));
export const ACTIONS = ACTIONS_FOR[2];
// Screen text a mod may reword. Action buttons, submit, approval and consent wording stay with the base.
const WORDING_V2 = ['listings.search', 'listings.empty', 'listings.review',
  'listings.approved', 'listings.skipped', 'listings.applied', 'listings.other'];
export const WORDING_FOR = Object.freeze({2: Object.freeze(WORDING_V2), 3: Object.freeze([...WORDING_V2,
  'tabs.home', 'tabs.jobs', 'tabs.questions', 'tabs.applied', 'tabs.settings', 'views.list',
  'home.title', 'home.paste', 'home.latest', 'home.needs', 'home.today', 'home.stats',
  'jobs.title', 'jobs.all',
  'posting.role', 'posting.location', 'posting.start', 'posting.pay', 'posting.open-link', 'posting.full-description',
  'posting.the-job', 'posting.required',
  'questions.title', 'questions.ready', 'questions.waiting', 'questions.empty',
  'applied.title', 'applied.waiting', 'applied.active', 'applied.closed', 'applied.empty',
  'settings.title'])});
export const WORDING = WORDING_FOR[2];
// Base colours a version 3 theme may set, and the CSS custom property each one drives.
export const THEME = Object.freeze({accent: '--accent', 'on-accent': '--on-accent', background: '--bg', surface: '--card',
  text: '--fg', 'muted-text': '--fg2', separator: '--sep',
  ...Object.fromEntries(['new', 'filling', 'waiting', 'sent', 'reply'].flatMap(stage =>
    [['stage-' + stage, '--stage-' + stage], ['stage-' + stage + '-fill', '--stage-' + stage + '-fill']]))});
const SLOTS = {2: ['today', 'inbox', 'questions', 'applied'],
  3: ['today', 'inbox', 'questions', 'applied', 'home', 'jobs', 'posting', 'settings']};
const VIEW_SLOTS = ['today', 'inbox', 'questions', 'applied', 'home', 'jobs'];
const object = value => value !== null && typeof value === 'object' &&
  (Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null);
const text = value => typeof value === 'string' && value.length <= 4000 && !!value.trim();
const id = value => typeof value === 'string' && /^[a-z][a-z0-9-]{0,63}$/.test(value);
const keys = (value, required, optional = []) => object(value) && required.every(key => Object.hasOwn(value, key)) &&
  Object.keys(value).every(key => required.includes(key) || optional.includes(key));
const fail = message => { throw Error(message); };

const color = value => text(value) && !/var\(|url\(|[;{}<>]/i.test(value) && CSS.supports('color', value);

export function validatePresentation(value, data, mod) {
  const version = mod.api_version === 3 ? 3 : 2;
  if (!keys(value, [], version === 3 ? ['grouping', 'wording', 'style', 'theme', 'layout'] : ['grouping', 'wording', 'style', 'layout']) ||
      JSON.stringify(value).length > 1_000_000)
    fail('Return bounded presentation data from the supported hooks.');
  const postingIds = new Set(data.postings.map(posting => posting.id)), questionIds = new Set(data.questions.map(question => question.id));
  if (Object.hasOwn(value, 'grouping')) {
    if (!Array.isArray(value.grouping) || value.grouping.length > 5000) fail('Grouping must list the posting partition.');
    const seen = new Set(), groups = new Set();
    for (const group of value.grouping) {
      if (!keys(group, ['id', 'label', 'posting_ids']) || !id(group.id) || groups.has(group.id) || !text(group.label) ||
          !Array.isArray(group.posting_ids) || !group.posting_ids.length) fail('Grouping needs distinct named groups.');
      groups.add(group.id);
      for (const entry of group.posting_ids) {
        if (!postingIds.has(entry) || seen.has(entry)) fail('Grouping must contain each actual posting exactly once.');
        seen.add(entry);
      }
    }
    if (seen.size !== postingIds.size) fail('Grouping omitted an actual posting.');
  }
  if (Object.hasOwn(value, 'wording') && (!object(value.wording) ||
      Object.entries(value.wording).some(([key, label]) => !WORDING_FOR[version].includes(key) || !text(label))))
    fail('Wording must use the documented non-authority text keys.');
  if (Object.hasOwn(value, 'style')) {
    if (!object(value.style)) fail('Style must be an object.');
    for (const [key, entry] of Object.entries(value.style)) {
      if (['color', 'backgroundColor', 'borderColor'].includes(key)) {
        if (!color(entry)) fail('Use a valid color.');
      } else if (key === 'fontWeight') {
        if (![400, 500, 600, 700].includes(entry)) fail('Use a supported font weight.');
      } else {
        const limits = {fontSize: [12, 28], gap: [0, 32], padding: [0, 32], borderRadius: [0, 24]};
        const bounds = Object.hasOwn(limits, key) ? limits[key] : null;
        if (!bounds || !Number.isFinite(entry) || entry < bounds[0] || entry > bounds[1]) fail('Unsupported or unbounded style property.');
      }
    }
  }
  if (Object.hasOwn(value, 'theme')) {
    const scheme = (entry, nested) => {
      if (!object(entry)) fail('Theme must be an object of base colours.');
      for (const [key, shade] of Object.entries(entry)) {
        if (key === 'dark' && !nested) scheme(shade, true);
        else if (!Object.hasOwn(THEME, key) || !color(shade)) fail('Theme uses the documented base colours and valid colors.');
      }
    };
    scheme(value.theme, false);
  }
  if (Object.hasOwn(value, 'layout')) {
    if (!Array.isArray(value.layout) || value.layout.length > 50) fail('Layout must list bounded extension panels.');
    let count = 0;
    const node = (entry, depth = 0) => {
      if (++count > 500 || depth > 8 || !object(entry)) fail('Layout is too large or deeply nested.');
      if (entry.type === 'text') {
        if (!keys(entry, ['type', 'text']) || !text(entry.text)) fail('Text blocks require literal text.');
      } else if (['row', 'stack'].includes(entry.type)) {
        if (!keys(entry, ['type', 'children']) || !Array.isArray(entry.children)) fail('Containers need child blocks.');
        entry.children.forEach(child => node(child, depth + 1));
      } else if (['posting', 'materials'].includes(entry.type) || version === 3 && entry.type === 'job') {
        if (!keys(entry, ['type', 'id']) || !postingIds.has(entry.id)) fail('Use a current posting id.');
      } else if (version === 3 && entry.type === 'deck') {
        if (!keys(entry, ['type', 'posting_ids'], ['empty']) || !Array.isArray(entry.posting_ids) || entry.posting_ids.length > 5000 ||
            new Set(entry.posting_ids).size !== entry.posting_ids.length || entry.posting_ids.some(id => !postingIds.has(id)) ||
            Object.hasOwn(entry, 'empty') && !text(entry.empty))
          fail('A deck lists distinct current posting ids.');
      } else if (entry.type === 'action') {
        if (!keys(entry, ['type', 'name'], ['id']) || !ACTIONS_FOR[version].names.includes(entry.name) ||
            (entry.name.startsWith('posting.') ? !postingIds.has(entry.id) :
             entry.name === 'question.open' ? !questionIds.has(entry.id) : Object.hasOwn(entry, 'id')))
          fail('Actions name a base-owned operation and its actual record.');
      } else fail('Unknown layout block.');
    };
    const panels = new Set(), tabs = new Set([...SLOTS[version], ...(mod.tabs || []).map(tab => 'mod/' + tab.id)]);
    for (const panel of value.layout) {
      if (!keys(panel, ['id', 'tab', 'title', 'blocks'], version === 3 ? ['placement', 'posting_id'] : []) || !id(panel.id) || panels.has(panel.id) ||
          !tabs.has(panel.tab) || !text(panel.title) || !Array.isArray(panel.blocks)) fail('Use a declared extension panel.');
      if (Object.hasOwn(panel, 'placement') && !(['before', 'after'].includes(panel.placement) ||
          panel.placement === 'view' && VIEW_SLOTS.includes(panel.tab)))
        fail('Place a panel before or after the screen, or as a view of a list screen.');
      if ((panel.tab === 'posting') !== Object.hasOwn(panel, 'posting_id') || panel.tab === 'posting' && !postingIds.has(panel.posting_id))
        fail('A posting panel names one current posting.');
      panels.add(panel.id); panel.blocks.forEach(entry => node(entry));
    }
  }
  return structuredClone(value);
}

export function createModsRuntime({workerURL = '/web/mods-worker.js', timeoutMs = 2500} = {}) {
  const entries = new Map();
  let sequence = 0;
  const dispose = entry => { entry.worker?.terminate(); entry.worker = null; };
  const disable = (entry, error) => {
    dispose(entry); entry.state = 'disabled'; entry.reason = String(error?.message || error).slice(0, 1000);
  };
  const request = (entry, type, payload) => new Promise((resolve, reject) => {
    const worker = entry.worker, token = ++sequence;
    const finish = (error, value) => {
      clearTimeout(timer); worker.removeEventListener('message', received); worker.removeEventListener('error', crashed);
      if (error) reject(error); else resolve(value);
    };
    const received = ({data}) => {
      if (!data || data.id !== token) return;
      if (data.type === 'error') finish(Error(String(data.error || 'Mod failed.')));
      else if (data.type === (type === 'load' ? 'ready' : 'result')) finish(null, data.value);
      else finish(Error('Invalid mod runtime response.'));
    };
    const crashed = () => finish(Error('The mod worker could not run.'));
    const timer = setTimeout(() => finish(Error('The mod exceeded its response deadline.')), timeoutMs);
    worker.addEventListener('message', received); worker.addEventListener('error', crashed);
    worker.postMessage({id: token, type, ...payload});
  });
  return {
    async update(mods, data) {
      const ids = new Set(mods.map(mod => mod.id));
      for (const [key, entry] of entries) if (!ids.has(key)) { dispose(entry); entries.delete(key); }
      const result = [];
      for (const mod of mods) {
        let entry = entries.get(mod.id);
        const signature = JSON.stringify([mod.runtime, mod.tabs, mod.api_version]);
        if (!entry || entry.signature !== signature) {
          if (entry) dispose(entry);
          entry = {id: mod.id, label: mod.label || mod.id, file: mod.runtime?.file || mod.module,
            sha256: mod.runtime?.sha256, signature, state: 'loading', worker: null};
          entries.set(mod.id, entry);
          try {
            if (!mod.runtime || typeof mod.runtime.source !== 'string' || !/^[a-f0-9]{64}$/.test(mod.runtime.sha256)) fail('Missing module source/digest.');
            const digest = [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(mod.runtime.source)))].map(n => n.toString(16).padStart(2, '0')).join('');
            if (digest !== mod.runtime.sha256) fail('The module source differs from its loaded digest.');
            entry.worker = new Worker(workerURL);
            await request(entry, 'load', {source: mod.runtime.source, version: mod.api_version});
            entry.state = 'active';
          } catch (error) { disable(entry, error); }
        }
        if (entry.state !== 'active') continue;
        entry.label = mod.label || mod.id;
        try {
          const version = mod.api_version === 3 ? 3 : 2;
          const value = await request(entry, 'render', {context: {DATA: {...structuredClone(data), version}, ACTIONS: ACTIONS_FOR[version]}});
          result.push({id: mod.id, label: mod.label || mod.id, api_version: version, tabs: mod.tabs || [], ...validatePresentation(value, data, mod)});
        } catch (error) { disable(entry, error); }
      }
      return {api_version: API_VERSION, active: result, status: [...entries.values()].map(({id, label, file, sha256, state, reason}) => ({id, label, file, sha256, state, ...(reason ? {reason} : {})}))};
    },
    dispose() { for (const entry of entries.values()) dispose(entry); entries.clear(); }
  };
}
