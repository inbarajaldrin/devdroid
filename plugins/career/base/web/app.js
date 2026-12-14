// Job Search: shared web and phone screens over the authenticated application API.
// Applied, Setup and Pair, for a laptop (or phone) browser.
// The phone shell displays this same server-owned client.
// Reference: icon paths "settings" and "rotate-cw" from Feather icons, https://github.com/feathericons/feather (MIT).
//
// Talks only to its own origin: GET/POST /web/api/<endpoint> with `Authorization: Bearer <token>` (serve.py strips
// the /web/api prefix and runs the same token-checked API the phone uses). The token lives in localStorage after
// a one-time paste on the Pair screen; it is never put in a URL. Record data is always inserted as text nodes.
(() => {
  'use strict';

  const API = '/web/api';
  // Where the page is published. The API is always this page's own origin, so either address works unchanged.
  const PUBLIC_WEB = new URL('/web/', location.origin).href;
  const TOKEN_KEY = 'careerapp.token';
  const BY = window.__careerClient === 'phone' ? 'phone' : 'web';
  const ID_RE = /^[A-Za-z0-9][A-Za-z0-9-]{0,200}$/;
  const WIDE = window.matchMedia('(min-width: 920px)');

  // ---------- state ----------
  const S = {
    token: readToken(),
    authRefused: false,
    postings: [], byId: new Map(),
    questions: [], qById: new Map(),
    batch: null,                  // GET /batch: {created_at, note, items: [{why, record}], open, cleared, missing}
    loaded: { postings: false, questions: false, batch: false },
    errors: { postings: null, questions: null, batch: null },
    loading: false,
    lastRefreshed: null,
    query: '',
    opened: new Set(),            // inbox groups opened this session: "<section>|<company>"
    searchCollapsed: new Set(),   // while searching every group starts open; this tracks the ones closed
    actOpen: new Set(),           // folded Act-soon companies opened
    showAnswered: false,
    showCleared: false,           // Today: cleared batch rows listed under their toggle
    appliedFilter: 'waiting',
    jobFilter: 'new', selectedJobs: new Set(), context: null, contextError: null,
    contextVersion: 0, savedPreference: null,
    previewDocs: new Map(),       // posting id -> {data|null, error|null}: GET /postings/<id>/preview
    previewBack: null,            // where the preview's Back goes (the page it was opened from)      // Applied: 'active' (submitted, under review, interview, offer) | 'closed'
    drafts: new Map(),            // question id -> {draft, comment, choice, editing, changing, expanded, ctxOpen (folded by the user)}
    reviews: new Map(),           // posting id -> {key, data|null, loading}
    previews: new Map(),          // "<posting id>|<path>" -> true when the inline preview is open
    route: { tab: 'today', id: null },
    view: null,                   // which list the split view shows: 'today' | 'inbox' | 'questions'
    detailSig: null,
    busy: false,
    screens: null,
    today: null,
    batchOff: new Set(),
    qFold: new Map(),
    request: null,
    revealPending: false,
    blockedUntil: 0,              // after a 429: no token-checked request before this time (ms)
    seen: new Map(),              // list -> ids he has been shown; newer ones wait behind "N new, tap to show"
  };
  const SETUP = { node: null, plan: null, busy: false, error: '', proposal: null, receipt: null, drafts: new Map() };

  function readToken() { try { return localStorage.getItem(TOKEN_KEY) || ''; } catch { return ''; } }
  function saveToken(t) { try { localStorage.setItem(TOKEN_KEY, t); return true; } catch { return false; } }
  function dropToken() { try { localStorage.removeItem(TOKEN_KEY); } catch { /* storage blocked */ } }

  const MODS = {runtime: null, active: [], status: [], context: null, desired: null, pending: false, generation: 0};
  Object.defineProperty(window, 'CareerMods', {value: Object.freeze({api_version: 3,
    status: () => structuredClone([...MODS.status, ...(S.screens?.mods?.disabled || [])])})});
  function modData() {
    const text = value => typeof value === 'string' ? value.slice(0, 4000) : '';
    return {version: 2, client: BY,
      postings: S.postings.map(p => ({id: p.id, company: text(p.company), title: text(p.title),
        status: text(p.status), location: text(p.location), first_seen: text(p.first_seen), fit: fitOf(p) || null,
        application_state: text(p.application?.state) || null,
        materials: MATERIAL_ROWS.filter(([key]) => !!p.materials?.[key]).map(([key]) => key)})),
      questions: S.questions.map(q => ({id: q.id, title: text(q.title), topic: text(q.topic),
        status: text(q.status), kind: text(q.kind), posting_id: text(q.posting_id) || null}))};
  }
  function scheduleMods() {
    const mods = (S.screens?.mods?.enabled || []).filter(mod => mod.api_version >= 2);
    if (!mods.length && !MODS.runtime && !MODS.active.length && !MODS.status.length) return;
    const data = modData(), key = JSON.stringify([S.token, S.authRefused, mods, data]);
    if (MODS.desired?.key === key) return;
    MODS.desired = {key, token: S.token, mods, data};
    if (!MODS.pending) runMods();
  }
  async function runMods() {
    const job = MODS.desired;
    MODS.pending = true;
    try {
      if (MODS.context !== job.token) {
        MODS.runtime?.dispose(); MODS.runtime = null; MODS.active = []; MODS.status = []; MODS.context = job.token;
      }
      let result = {active: [], status: []};
      if (job.token && !S.authRefused && job.mods.length) {
        const {createModsRuntime} = await import('/web/mods-runtime.js');
        MODS.runtime ||= createModsRuntime();
        result = await MODS.runtime.update(job.mods, job.data);
      } else { MODS.runtime?.dispose(); MODS.runtime = null; }
      if (MODS.desired.key === job.key && S.token === job.token) {
        MODS.active = result.active; MODS.status = result.status; MODS.generation++;
      }
    } catch (error) {
      if (MODS.desired.key === job.key && S.token === job.token) {
        MODS.active = [];
        MODS.status = job.mods.map(mod => ({id: mod.id, file: mod.runtime?.file || mod.module,
          state: 'disabled', reason: String(error.message || error)}));
      }
    } finally {
      MODS.pending = false;
      if (MODS.desired.key !== job.key) runMods();
      else {
        renderModTabs(); applyTheme();
        window.dispatchEvent(new CustomEvent('career:mods-status', {detail: {api_version: 3, status: structuredClone(MODS.status)}}));
        render({data: true});
      }
    }
  }
  const modPresentations = () => (S.screens?.mods?.enabled || []).map(mod => mod.api_version >= 2 ?
    MODS.active.find(entry => entry.id === mod.id) : mod).filter(Boolean);
  const modWording = (key, fallback) => MODS.active.filter(mod => Object.hasOwn(mod.wording || {}, key)).at(-1)?.wording[key] || fallback;
  const modExtensions = slot => (S.screens?.mods?.enabled || []).filter(mod => mod.api_version === 1).flatMap(mod =>
    (mod[slot] || []).map(extension => ({ ...extension, mod: mod.id })));
  const modFailures = () => [...(S.screens?.mods?.disabled || []), ...MODS.status.filter(mod => mod.state === 'disabled')];
  function modStyle(node, style = {}) {
    for (const [key, value] of Object.entries(style)) node.style[key] = typeof value === 'number' && key !== 'fontWeight' ? value + 'px' : String(value);
    return node;
  }
  // Version 3 themes set the base colours (U15). The last mod to set a colour wins; dark values apply in dark mode.
  const DARK = window.matchMedia('(prefers-color-scheme: dark)');
  const THEME_VARS = {accent: '--accent', 'on-accent': '--on-accent', background: '--bg', surface: '--card', text: '--fg',
    'muted-text': '--fg2', separator: '--sep', ...Object.fromEntries(['new', 'filling', 'waiting', 'sent', 'reply'].flatMap(stage =>
      [['stage-' + stage, '--stage-' + stage], ['stage-' + stage + '-fill', '--stage-' + stage + '-fill']]))};
  function applyTheme() {
    const root = document.documentElement, chosen = {};
    for (const mod of MODS.active) if (mod.theme) Object.assign(chosen, mod.theme, DARK.matches ? mod.theme.dark || {} : {});
    for (const [key, name] of Object.entries(THEME_VARS)) {
      if (typeof chosen[key] === 'string') root.style.setProperty(name, chosen[key]); else root.style.removeProperty(name);
    }
  }
  DARK.addEventListener?.('change', applyTheme);
  const MOD_ACTION_LABELS = {'posting.open': 'Open posting', 'posting.preview': 'Review application preview',
    'posting.approve': 'Approve posting', 'posting.skip': 'Skip posting', 'posting.apply': 'Apply',
    'question.open': 'Open question', refresh: 'Refresh data'};
  function modBlock(block, key = '') {
    if (block.type === 'text') return h('p', null, block.text);
    if (block.type === 'row' || block.type === 'stack') return h('div', {class: block.type === 'row' ? 'hstack' : 'stack'},
      block.children.map(child => modBlock(child, key)));
    if (block.type === 'deck') return modDeck(block, key);
    const posting = S.byId.get(block.id);
    if (block.type === 'posting') return posting ? postingRow(posting) : h('p', null, 'Posting unavailable');
    if (block.type === 'job') return posting ? h('div', {class: 'mod-job'}, postingHeader(posting), postingContent(posting, () => render({data: true}))) :
      h('p', null, 'Posting unavailable');
    if (block.type === 'materials') return posting ? materialsCard(posting) : h('p', null, 'Materials unavailable');
    return h('button', {type: 'button', class: block.name === 'posting.apply' ? 'btn small primary' : 'btn small',
      'data-mod-action': block.name, 'data-record': block.id || '', onclick: event => {
      if (!event.isTrusted || !S.token || S.authRefused) return;
      if (block.name === 'refresh') return refreshAll({announce: true});
      if (block.name === 'question.open' && S.qById.has(block.id)) return go('#/questions/' + encodeURIComponent(block.id));
      const actual = S.byId.get(block.id);
      if (!actual) return toast('Reload the current record before acting.', 'error');
      if (block.name === 'posting.open') return go(postingHash(actual.id));
      if (block.name === 'posting.preview') return go(previewHash(actual.id));
      if (block.name === 'posting.apply') return canDecide(actual) ? openApply(actual) : go(postingHash(actual.id));
      if (block.name === 'posting.approve' || block.name === 'posting.skip') return rule(actual, block.name === 'posting.skip' ? 'skipped' : 'approved');
    }}, MOD_ACTION_LABELS[block.name]);
  }
  // A deck shows one of the mod's postings at a time, with the posting page's own content and its Skip / Apply.
  // Swiping (or the arrows) only moves between cards; deciding always takes a tap on Skip or Apply.
  function modDeck(block, key) {
    S.decks ||= new Map();
    const ids = block.posting_ids.filter(id => S.byId.has(id));
    const place = S.decks.get(key) || {id: null, index: 0};
    let index = ids.indexOf(place.id);
    if (index < 0) index = Math.min(place.index, ids.length - 1);
    const box = h('section', {class: 'mod-deck', 'aria-label': 'One job at a time', 'data-deck': key});
    if (!ids.length) {
      S.decks.set(key, {id: null, index: 0});
      return add(box, [h('p', {class: 'empty'}, block.empty || 'No jobs to show.')]);
    }
    const p = S.byId.get(ids[index]);
    S.decks.set(key, {id: p.id, index});
    const move = step => {
      const next = Math.max(0, Math.min(ids.length - 1, index + step));
      if (next === index) return;
      S.decks.set(key, {id: ids[next], index: next});
      box.replaceWith(modDeck(block, key));
    };
    const card = h('article', {class: 'deck-card', 'data-id': p.id}, postingHeader(p),
      postingContent(p, () => box.replaceWith(modDeck(block, key))));
    // Horizontal swipes move between cards; vertical scrolling is left to the page.
    let start = null;
    card.addEventListener('pointerdown', event => {
      if (event.target.closest('a,button,input,textarea,select')) return;
      start = {x: event.clientX, y: event.clientY, id: event.pointerId};
    });
    card.addEventListener('pointermove', event => {
      if (!start || event.pointerId !== start.id) return;
      const dx = event.clientX - start.x;
      if (Math.abs(dx) > Math.abs(event.clientY - start.y)) card.style.transform = `translateX(${dx}px) rotate(${dx / 40}deg)`;
    });
    const release = event => {
      if (!start || event.pointerId !== start.id) return;
      const dx = event.clientX - start.x, dy = event.clientY - start.y;
      start = null; card.style.transform = '';
      if (event.type === 'pointerup' && Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy)) move(dx < 0 ? 1 : -1);
    };
    card.addEventListener('pointerup', release);
    card.addEventListener('pointercancel', release);
    const actions = h('div', {class: 'deck-actions'});
    if (canDecide(p)) actions.append(
      h('button', {type: 'button', class: 'btn', 'data-deck-action': 'skip', onclick: async event => {
        if (!event.isTrusted) return;
        if (await rule(p, 'skipped')) { S.decks.set(key, {id: ids[index + 1] || ids[index - 1] || null, index}); render({data: true}); }
      }}, 'Skip'),
      h('button', {type: 'button', class: 'btn primary', 'data-deck-action': 'apply', onclick: event => {
        if (event.isTrusted) openApply(p);
      }}, 'Apply'));
    return add(box, [h('div', {class: 'deck-nav'},
      h('button', {type: 'button', class: 'btn link small', 'aria-label': 'Previous job', disabled: index === 0, onclick: () => move(-1)}, '‹'),
      h('span', {class: 'small muted num'}, `${index + 1} of ${ids.length}`),
      h('button', {type: 'button', class: 'btn link small', 'aria-label': 'Next job', disabled: index === ids.length - 1, onclick: () => move(1)}, '›')),
      card, actions]);
  }
  // Version 3 slot names follow the tabs; the earlier names stay valid.
  const SLOT = {home: 'today', jobs: 'inbox'};
  const slotOf = panel => SLOT[panel.tab] || panel.tab;
  function modPanel(mod, panel, view = false) {
    const key = mod.id + '--' + panel.id;
    return modStyle(h('section', {class: view ? 'mod-panel mod-view' : 'card mod-panel', 'data-mod-panel': key},
      view ? null : h('h2', null, panel.title), panel.blocks.map(block => modBlock(block, key))), mod.style);
  }
  function modPanels(tab, onlyMod = null, placement = null, postingId = null) {
    return MODS.active.filter(mod => !onlyMod || mod.id === onlyMod).flatMap(mod => (mod.layout || []).filter(panel =>
      slotOf(panel) === tab && (!placement || (panel.placement || 'after') === placement) && panel.placement !== 'view' &&
      (!postingId || panel.posting_id === postingId)).map(panel => modPanel(mod, panel)));
  }
  // Views are other layouts of a list screen (for example swipe mode for Jobs). The base list stays one tap away.
  const VIEW_KEY = 'careerapp.view.';
  function modViews(tab) {
    return MODS.active.flatMap(mod => (mod.layout || []).filter(panel => panel.placement === 'view' && slotOf(panel) === tab)
      .map(panel => ({key: mod.id + '--' + panel.id, mod, panel})));
  }
  function chosenView(tab) {
    const views = modViews(tab);
    if (!views.length) return null;
    let saved = null;
    try { saved = localStorage.getItem(VIEW_KEY + tab); } catch { /* storage blocked */ }
    if (saved === 'list') return null;
    return views.find(view => view.key === saved) || views[0];
  }
  function renderModTabs() {
    const nav = $('nav.tabs');
    for (const [tab, key] of [['today', 'tabs.home'], ['inbox', 'tabs.jobs'], ['questions', 'tabs.questions'], ['applied', 'tabs.applied'], ['settings', 'tabs.settings']]) {
      const label = $(`.tabs a[data-tab="${tab}"] .tab-label`);
      if (label) label.textContent = modWording(key, label.dataset.base || (label.dataset.base = label.textContent));
    }
    for (const old of nav.querySelectorAll('[data-mod-tab]')) old.remove();
    for (const tab of modExtensions('tabs')) nav.append(h('a', {
      href: '#/mod/' + tab.mod + '--' + tab.id, 'data-mod-tab': tab.id }, tab.label));
    for (const mod of MODS.active) for (const tab of mod.tabs) nav.append(h('a', {
      href: '#/mod/' + mod.id + '--' + tab.id, 'data-mod-tab': mod.id + '--' + tab.id}, tab.label));
  }
  function renderModPage(main, id) {
    const tab = modExtensions('tabs').find(tab => tab.mod + '--' + tab.id === id);
    const module = MODS.active.find(mod => mod.tabs.some(tab => mod.id + '--' + tab.id === id));
    if (module) {
      const own = module.tabs.find(tab => module.id + '--' + tab.id === id);
      main.replaceChildren(h('section', {class: 'single stack'}, h('h1', null, own.label), modPanels('mod/' + own.id, module.id)));
      S.view = 'mod'; return;
    }
    main.replaceChildren(h('section', {class: 'single stack'},
      h('h1', null, tab?.label || 'Mod unavailable'), h('p', null, tab?.text || 'Check the flagged mods in Today.')));
    S.view = 'mod';
  }
  function renderModPanels(pane, tab) {
    for (const node of pane.querySelectorAll(':scope > [data-mod-panel],:scope > .mod-disabled,:scope > .mod-views')) node.remove();
    const views = modViews(tab), view = chosenView(tab);
    const heading = pane.querySelector(':scope > .page-heading');
    if (views.length) {
      // The chosen view replaces the base content below the heading; the switch goes back to the list.
      const pick = key => { try { localStorage.setItem(VIEW_KEY + tab, key); } catch { /* storage blocked */ } render({data: true}); };
      const toggle = h('div', {class: 'segmented mod-views', 'aria-label': 'View'},
        [['list', modWording('views.list', 'List')], ...views.map(entry => [entry.key, entry.panel.title])].map(([key, label]) =>
          h('button', {type: 'button', class: 'seg', 'data-view': key, 'aria-pressed': String((view?.key || 'list') === key), onclick: () => pick(key)}, label)));
      if (view) {
        document.body.classList.remove('has-selection');
        pane.replaceChildren(...(heading ? [heading] : []), toggle, modPanel(view.mod, view.panel, true));
      } else if (heading) heading.after(toggle); else pane.prepend(toggle);
    }
    const top = pane.querySelector(':scope > .mod-views') || heading;
    const before = view ? [] : modPanels(tab, null, 'before');
    if (top) top.after(...before); else pane.prepend(...before);
    for (const panel of view ? [] : modExtensions('panels').filter(panel => (panel.tab || 'today') === tab)) {
      pane.append(h('section', {class: 'card mod-panel', 'data-mod-panel': panel.mod + '--' + panel.id}, h('h2', null, panel.label), h('p', null, panel.text)));
    }
    if (!view) pane.append(...modPanels(tab, null, 'after'));
    const failures = modFailures();
    if (tab === 'today' && failures.length) pane.append(h('details', {class: 'card mod-disabled'},
      h('summary', null, `${failures.length} mods disabled`),
      failures.map(mod => h('p', null, `${mod.file}: ${mod.reason}`))));
  }
  function modRowExtras(p) {
    return h('span', {class: 'mod-columns'}, modExtensions('columns').map(column =>
      h('span', {class: 'chip'}, `${column.label}: ${String(p[column.field] ?? '')}`)));
  }
  function modActions(p) {
    return modExtensions('actions').map(action => h('a', {class: 'btn small',
      href: action.href.replaceAll('{id}', encodeURIComponent(p.id)),
      rel: 'noopener noreferrer', target: action.href.startsWith('https:') ? '_blank' : null}, action.label));
  }
  function requestStatus(result) {
    return h('div', {class: 'request-status', role: 'status'},
      h('p', null, `Request ${result.request_id}: ${result.state}`),
      (result.applications || []).map(application => h('p', null,
        typeof application === 'string' ? application : `${application.id || application.posting_id}: ${application.state || application.status || 'queued'}`)));
  }
  function todayPlan(item) {
    const content = item.approved_content;
    const destination = url => safeUrl(url) ? h('a', {href: safeUrl(url), target: '_blank', rel: 'noopener noreferrer'}, url) :
      h('span', null, url || 'Destination unavailable');
    return h('article', {class: 'today-plan'},
      h('h4', null, `${item.record.company}: ${item.record.title}`),
      h('p', {class: 'today-destination'}, 'Application destination: ', destination(content.url)),
      (content.rows || []).map(row => {
        const name = row.name || 'Unnamed field';
        const file = row.type === 'file' || row.write?.command === 'upload';
        return h('section', {class: 'today-answer'},
          file && typeof row.file_link === 'string' && row.file_link ? materialRow(item.record, name, row.file_link, row.upload_name) :
            [h('strong', null, name), h('div', {class: 'pv-value'}, file ?
              (row.upload_name || (row.value ? 'File preview unavailable' : 'No file selected')) :
              (row.value == null || row.value === '' ? 'No answer supplied' : String(row.value)))],
          file && row.material_role ? h('p', {class: 'small'}, `Material: ${row.material_role}`) : null,
          file && row.upload_name && !row.file_link ? h('p', {class: 'small'}, 'File preview unavailable') : null);
      }),
      h('section', {class: 'today-terms'}, h('h5', null, 'Submission terms'),
        h('div', {class: 'pre'}, content.submission_terms || 'No submission terms recorded')),
      (content.steps || []).filter(step => step.url && step.url !== content.url ||
        step.submission_terms && step.submission_terms !== content.submission_terms).map(step =>
        h('section', {class: 'today-step'}, h('h5', null, step.heading || step.label || 'Application step'),
          step.url && step.url !== content.url ? h('p', null, 'Step destination: ', destination(step.url)) : null,
          step.submission_terms && step.submission_terms !== content.submission_terms ? h('div', {class: 'pre'}, step.submission_terms) : null)));
  }
  function todayApplyPanel(items) {
    const selected = () => items.filter(({p}) => !S.batchOff.has(p.id)).map(({p}) => p.id);
    const button = h('button', {type: 'button', class: 'btn primary today-apply'}, `Apply to ${selected().length}`);
    const status = h('div'), plans = h('section', {class: 'today-plans'});
    let shown = null, sequence = 0, preparing = false;
    function displayPreview(doc) {
      shown = doc && Array.isArray(doc.items) ? doc : null;
      // One tap fills and sends each selected application. What is sent is the filled form the
      // reviewer passed; a proposed answer preview is only a guide and is never needed.
      plans.replaceChildren(...(shown?.mode === 'one_tap' ? [
        h('p', {class: 'small'}, 'Fills and sends each one. Anything unclear or flagged waits for you in Questions.'),
        ...shown.items.map(item => item.approved_content ? todayPlan(item) : h('article', null,
          h('h4', null, `${item.record.company}: ${item.record.title}`),
          h('p', null, 'No answer preview yet. You can prepare one to see the likely answers first.'))),
        shown.items.some(item => !item.approved_content) ? h('button', {type: 'button', class: 'btn today-propose', disabled: preparing,
          onclick: async event => {
            if (preparing) return;
            const pending = shown.items.filter(item => !item.approved_content).map(item => item.id);
            preparing = true; button.disabled = true; event.currentTarget.disabled = true;
            status.replaceChildren(h('p', {role: 'status'}, 'Preparing answer previews…'));
            const results = [];
            for (const id of pending) {
              try {
                const plan = await api('/postings/' + encodeURIComponent(id) + '/propose', {method: 'POST', body: {}});
                results.push(h('p', null, plan.state === 'proposed' ? `${id}: answer preview prepared.` :
                  `${id}: ${plan.reason || 'No answer preview for this one.'} Applying still works; new questions wait for you in Questions.`));
              } catch (error) { results.push(h('p', {class: 'error', role: 'alert'}, `${id}: ${error.message}`)); }
            }
            preparing = false;
            status.replaceChildren(...results);
            await refreshSelection();
          }}, 'Prepare answer preview') : null] : []).filter(Boolean));
      button.textContent = `Apply to ${selected().length}`;
      button.disabled = preparing || !selected().length;
    }
    async function refreshSelection() {
      const request = ++sequence, ids = selected();
      shown = null; button.disabled = true;
      if (!ids.length) { plans.replaceChildren(); return; }
      try {
        const doc = await api('/today?ids=' + encodeURIComponent(ids.join(',')));
        if (request === sequence) displayPreview(doc);
      } catch (error) {
        if (request === sequence) {
          status.replaceChildren(h('p', {class: 'error', role: 'alert'}, error.message));
          button.disabled = preparing || !selected().length;
        }
      }
    }
    if (S.today && JSON.stringify(S.today.items.map(item => item.id)) === JSON.stringify(selected())) displayPreview(S.today);
    else refreshSelection();
    button.addEventListener('click', async () => {
      if (preparing) return;
      button.disabled = true;
      try {
        S.request = await api('/today/apply', {method: 'POST', body: {ids: selected(), by: BY,
          seen: shown?.seen || undefined}});
        status.replaceChildren(requestStatus(S.request));
        refreshAll({quiet: true});
      } catch (error) { status.replaceChildren(h('p', {class: 'error', role: 'alert'}, error.message)); button.disabled = !selected().length; }
    });
    return h('section', {class: 'card today-selection', 'aria-label': 'Selected applications'},
      items.map(({p}) => h('label', {class: 'hstack'}, h('input', {type: 'checkbox', checked: !S.batchOff.has(p.id),
        'data-select-application': p.id, onchange: event => {
          if (event.target.checked) S.batchOff.delete(p.id); else S.batchOff.add(p.id);
          refreshSelection();
        }}), `${p.company}: ${p.title}`)), plans, button, status);
  }

  // ---------- DOM helpers ----------
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    if (props) {
      for (const [k, v] of Object.entries(props)) {
        if (v == null || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = v;
        else if (k === 'style') el.style.cssText = v;
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (v === true) el.setAttribute(k, '');
        else el.setAttribute(k, String(v));
      }
    }
    add(el, kids);
    return el;
  }
  function add(el, kids) {
    for (const k of kids.flat(Infinity)) {
      if (k == null || k === false || k === '') continue;
      el.append(k instanceof Node ? k : String(k));
    }
    return el;
  }
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const str = (v) => (typeof v === 'string' && v.trim() ? v.trim() : null);
  const arr = (v) => (Array.isArray(v) ? v.filter((x) => typeof x === 'string' && x.trim()) : []);
  const safeUrl = (u) => (typeof u === 'string' && /^https?:\/\//i.test(u.trim()) ? u.trim() : null);
  // Provenance labels come from records written before the no-em-dash ruling; show them with a colon instead.
  const noDash = (s) => String(s).replace(/\s*[\u2014\u2013]\s*/g, ': ');

  // ---------- icons (24x24 stroke paths) ----------
  const circ = (cx, cy, r) => `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`;
  const ICONS = {
    home: 'M3 11l9-8 9 8M5 10v11h5v-6h4v6h5V10',
    briefcase: 'M8 6V3h8v3M3 6h18v15H3zM3 11l9 3 9-3M12 12v4',
    user: circ(12, 7, 4) + 'M4 21v-2a8 8 0 0116 0v2',
    chevron: 'M9 6l6 6-6 6',
    check: 'M5 12.5l4.5 4.5L19 7',
    x: 'M6 6l12 12M18 6L6 18',
    flag: 'M5 21V4M5 4h11l-2 4 2 4H5',
    alarm: circ(12, 13, 8) + 'M12 9v4l2.5 2M5 3L2 6M19 3l3 3',
    alert: circ(12, 12, 9) + 'M12 7.5v5.5M12 16.5v.5',
    clock: circ(12, 12, 9) + 'M12 7v5l3 2',
    calendar: 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4',
    pin: 'M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0113 0c0 5.4-6.5 11-6.5 11z' + circ(12, 10, 2.2),
    gear: circ(12, 12, 3) + 'M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z',
    refresh: 'M23 4v6h-6M20.49 15a9 9 0 1 1-2.12-9.36L23 10',
    keyboard: 'M3 6h18v12H3zM7 10h.01M11 10h.01M15 10h.01M19 10h.01M7 14h10',
    cpu: 'M7 7h10v10H7zM10 10h4v4h-4zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4',
    external: 'M14 4h6v6M20 4l-9 9M18 14v6H4V6h6',
    doc: 'M6 3h9l4 4v14H6zM14 3v5h5M9 13h6M9 17h6',
    plane: 'M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z',
    seal: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM8.5 12l2.5 2.5 4.5-5',
    tray: 'M3 13h5l2 3h4l2-3h5M5.5 5h13L21 13v6H3v-6z',
    bubble: 'M4 5h16v11H9l-5 4z',
    list: circ(5, 7, 1) + circ(5, 12, 1) + circ(5, 17, 1) + 'M9 7h11M9 12h11M9 17h11',
    checkCircle: circ(12, 12, 9) + 'M8 12.5l3 3 5-6',
    turn: 'M5 4v7a4 4 0 004 4h10M15 11l4 4-4 4',
    uturn: 'M9 14L4 9l5-5M4 9h11a5 5 0 010 10h-3',
    person: 'M4 5h16v14H4zM8 16c.6-1.6 1.8-2.5 3-2.5s2.4.9 3 2.5' + circ(11, 10, 2) + 'M16 9h2M16 12h2',
    globe: circ(12, 12, 9) + 'M3 12h18M12 3c2.6 3 2.6 15 0 18M12 3c-2.6 3-2.6 15 0 18',
    code: 'M9 7l-5 5 5 5M15 7l5 5-5 5',
    people: circ(9, 8, 3) + 'M3 20c0-3 2.7-5 6-5s6 2 6 5M16 5.5a3 3 0 010 5.5M18 15c2 .6 3 2.3 3 5',
    question: circ(12, 12, 9) + 'M9.5 9.5a2.5 2.5 0 114 2c-1 .6-1.5 1.2-1.5 2.5M12 17v.5',
    pencil: 'M4 20h4L19 9l-4-4L4 16zM14 6l4 4',
    expand: 'M4 10V4h6M20 14v6h-6M4 4l6 6M20 20l-6-6',
    download: 'M12 4v11M7 10l5 5 5-5M4 20h16',
    eye: 'M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z' + circ(12, 12, 3),
    link: 'M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1',
    copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
    cash: 'M2 6h20v12H2z' + circ(12, 12, 2.5) + 'M6 9.5v.01M18 14.5v.01',
  };
  function icon(name, cls) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    if (cls) svg.setAttribute('class', cls);
    const p = document.createElementNS(ns, 'path');
    p.setAttribute('d', ICONS[name] || ICONS.question);
    svg.append(p);
    return svg;
  }
  const kbd = (k) => h('kbd', null, k);

  // ---------- API ----------
  class ApiError extends Error {
    constructor(msg, status, data) { super(msg); this.status = status; this.data = data; }
  }

  // serve.py answers 429 after 20 failed sign-ins from one address in 10 minutes. The page never feeds that counter:
  // after one refusal it sends nothing token-checked until the user pairs again, and after a 429 it waits it out.
  const blockedMessage = () => `Too many failed sign-ins from this network. Try again in ${Math.max(1, Math.ceil((S.blockedUntil - Date.now()) / 60000))} min.`;

  async function api(path, opts = {}) {
    const token = opts.token != null ? opts.token : S.token;
    if (!token) throw new ApiError('This browser is not paired yet.', 401);
    if (S.blockedUntil > Date.now()) throw new ApiError(blockedMessage(), 429);
    if (S.authRefused && opts.token == null) throw new ApiError('The server refused the saved token.', 401);
    const init = { method: opts.method || 'GET', headers: { Authorization: 'Bearer ' + token }, cache: 'no-store' };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    let r;
    try {
      r = await fetch(API + path, init);
    } catch {
      throw new ApiError("Can't reach the server. Is serve.py running?", 0);
    }
    if (r.ok && opts.raw) return r;
    let data = null;
    if ((r.headers.get('Content-Type') || '').includes('json')) {
      try { data = await r.json(); } catch { data = null; }
    }
    if (r.status === 429) {
      const wait = parseInt(r.headers.get('Retry-After') || '600', 10);
      S.blockedUntil = Date.now() + (Number.isFinite(wait) ? wait : 600) * 1000;
      throw new ApiError(blockedMessage(), 429, data);
    }
    if (!r.ok) {
      if (r.status === 401 && opts.token == null) onUnauthorized();
      const msg = (data && data.error) || `HTTP ${r.status}`;
      throw new ApiError(r.status === 401 ? 'The server refused the token.' : msg, r.status, data);
    }
    return data;
  }

  function onUnauthorized() {
    if (S.authRefused) return;
    S.authRefused = true;
    toast('The server refused the saved token. Paste a new pairing link.', 'error');
    render();
  }

  // Files come through the token-checked API, so <img>/<iframe> get blob: URLs made from an authorised fetch.
  const blobs = new Map();
  const filePath = (rel) => '/files/' + rel.split('/').map(encodeURIComponent).join('/');
  function fetchFile(rel, fresh) {
    if (!fresh && blobs.has(rel)) return blobs.get(rel);
    const p = api(filePath(rel), { raw: true }).then(async (r) => {
      const blob = await r.blob();
      return { blob, url: URL.createObjectURL(blob), type: blob.type || '' };
    });
    blobs.set(rel, p);
    p.catch(() => { if (blobs.get(rel) === p) blobs.delete(rel); });
    return p;
  }
  async function fileText(rel) { return (await fetchFile(rel, true)).blob.text(); }
  function dropBlobs() {
    for (const p of blobs.values()) p.then((f) => URL.revokeObjectURL(f.url)).catch(() => {});
    blobs.clear();
  }

  function remoteImg(rel, alt, cls, fresh) {
    const img = h('img', { class: cls, alt: alt || '', decoding: 'async' });
    if (rel) fetchFile(rel, fresh).then((f) => { img.src = f.url; }).catch(() => img.classList.add('failed'));
    return img;
  }

  // ---------- data ----------
  // A link pasted or forwarded a moment ago has no details yet: show its site and "Getting details…" until the agent
  // fills in the company and title. Display only; the stored record keeps its own placeholder.
  function present(p) {
    if (!p || !p.untrusted || p.title !== 'Forwarded link' || p.company !== 'Unknown company') return p;
    let site = '';
    try { site = new URL(p.url).hostname.replace(/^www\./, ''); } catch { /* no readable link */ }
    return {...p, company: site || 'Pasted link', title: 'Getting details…', intake_pending: true};
  }
  function setPostings(list) {
    S.postings = Array.isArray(list) ? list.filter((p) => p && typeof p.id === 'string').map(present) : [];
    S.byId = new Map(S.postings.map((p) => [p.id, p]));
  }
  function upsertPosting(rec) {
    rec = present(rec);
    const i = S.postings.findIndex((p) => p.id === rec.id);
    if (i >= 0) S.postings[i] = rec; else S.postings.push(rec);
    S.byId.set(rec.id, rec);
  }
  function setQuestions(list) {
    S.questions = Array.isArray(list) ? list.filter((q) => q && typeof q.id === 'string') : [];
    S.qById = new Map(S.questions.map((q) => [q.id, q]));
  }
  function upsertQuestion(q) {
    const i = S.questions.findIndex((x) => x.id === q.id);
    if (i >= 0) S.questions[i] = q; else S.questions.push(q);
    S.qById.set(q.id, q);
  }

  let todayLoading = null;
  function refreshToday() {
    if (todayLoading) return todayLoading;
    todayLoading = api('/today').then(value => { S.today = Array.isArray(value?.items) ? value : null; },
      () => { S.today = null; }).finally(() => {
      todayLoading = null;
      if (editing()) S.repaint = true; else render({data: true});
    });
    return todayLoading;
  }
  async function refreshAll(opts = {}) {
    if (!S.token || S.authRefused || S.blockedUntil > Date.now()) return;
    if (S.loading) { S.refreshAgain = true; return; }
    S.loading = true;
    const contextVersion = S.contextVersion;
    if (!opts.quiet) spin(true);
    try { S.dataStamp = (await api('/stamp')).stamp; } catch { S.dataStamp = null; }   // read first: a later change is caught
    // The day's previews (/today) can take seconds for a full batch, so they load after the screens draw.
    const [p, q, b, screens, context] = await Promise.allSettled([api('/postings'), api('/questions'), api('/batch'), api('/screens?client=' + BY), api('/app-state')]);
    refreshToday();
    if (contextVersion === S.contextVersion) {
      S.context = context.status === 'fulfilled' ? context.value : null;
      S.contextError = context.status === 'rejected' ? context.reason.message : null;
    }
    if (screens.status === 'fulfilled') { S.screens = screens.value; renderModTabs(); }
    if (p.status === 'fulfilled') { setPostings(p.value); S.loaded.postings = true; S.errors.postings = null; }
    else S.errors.postings = p.reason.message;
    if (q.status === 'fulfilled') { setQuestions(q.value); S.loaded.questions = true; S.errors.questions = null; }
    else S.errors.questions = q.reason.message;
    if (b.status === 'fulfilled') { S.batch = b.value && Array.isArray(b.value.items) ? b.value : null; S.loaded.batch = true; S.errors.batch = null; }
    else S.errors.batch = b.reason.message;
    if (p.status === 'fulfilled' || q.status === 'fulfilled') {
      S.lastRefreshed = new Date();
      S.authRefused = false;
      // A re-fill or a new status changes the review; reload it on the next render.
      for (const [id, r] of S.reviews) { if (!S.byId.has(id) || r.key !== reviewKey(S.byId.get(id))) S.reviews.delete(id); }
    }
    S.loading = false;
    spin(false);
    document.body.classList.toggle('review-copy', S.context?.review_copy === true);
    if (p.status === 'rejected' || q.status === 'rejected' || b.status === 'rejected') S.dataStamp = null;   // try again
    if (opts.announce) {
      S.seen.clear();   // he asked for a refresh: show everything
      if (p.status === 'rejected' && q.status === 'rejected') toast(p.reason.message, 'error');
      else toast('Refreshed');
    }
    if (opts.quiet && (editing() || $('.settings-card[data-dirty]'))) { S.repaint = true; updateChrome(); } else render({ data: true });
    chatPoll();
    if (S.refreshAgain) { S.refreshAgain = false; refreshAll({ quiet: true }); }
  }

  // ---------- staying current without a reload ----------
  // GET /stamp costs a few milliseconds and changes when anything the app shows changes, so the page asks it every
  // POLL_MS while visible, on focus and on every navigation, and fetches the 3 MB postings list only when it moved. A
  // preview is always fetched fresh on arrival. Fresh data never lands on top of what he is doing: while a dialog or a
  // text box in the page is open it waits, and paints when he leaves it. A new build of the page reloads it, same rule.
  const POLL_MS = 12000;
  // A finger or mouse still down counts too: a repaint between press and release would move the button he is tapping.
  const editing = () => $('#dialog').open || $('#viewer').open || S.busy || S.pointerDown
    || (document.activeElement instanceof Element && !!document.activeElement.closest('#main textarea, #main select, ' +
      '#main input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit])'));
  const unsent = () => !!$('.settings-card[data-dirty]') || [...S.drafts.values()].some((d) => (d.comment || '').trim() || (d.draft || '').trim()
    || d.answered !== undefined || d.choice || d.selections?.length || d.rewrite || d.approve || d.images?.length)
    || !!($('#chat-input') && $('#chat-input').value.trim());

  async function checkFresh(force) {
    if (!S.token || S.authRefused || S.blockedUntil > Date.now() || document.visibilityState !== 'visible') return;
    let st;
    try { st = await api('/stamp'); } catch { return; }           // a missed poll is fine; the next one catches up
    if (st.web) {
      if (S.webBuild && st.web !== S.webBuild) S.newBuild = st.web;
      else if (!S.webBuild) S.webBuild = st.web;
    }
    const moved = S.dataStamp !== st.stamp;
    S.dataStamp = st.stamp;
    if (moved || force) {
      if (S.loaded.postings || force) refreshAll({ quiet: true });
      if (['preview', 'today'].includes(S.route.tab) && S.route.id) refreshPreview(S.route.id);
    }
    settle();
  }

  // Whatever had to wait for him: a held-back paint. The paint keeps his place (render's keepPlace).
  function settle() {
    if (editing()) return;
    if (S.repaint && !$('.settings-card[data-dirty]')) { S.repaint = false; render({ data: true }); }
  }
  // A new build of the page reloads it only when he is between screens (a navigation) or away from the page, never
  // under him while he reads or types.
  function reloadForBuild() {
    if (S.newBuild && !unsent()) {
      let done = null;
      try { done = sessionStorage.getItem('careerapp.reloadedFor'); sessionStorage.setItem('careerapp.reloadedFor', S.newBuild); } catch { /* storage blocked */ }
      if (done !== S.newBuild) location.reload();                 // once per build, so a bad deploy cannot loop
      S.newBuild = null;
    }
  }

  function spin(on) { const b = $('#btn-refresh'); if (b) b.classList.toggle('spin', on); }

  // ---------- dates (port of Dates.swift) ----------
  const fmtShort = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' });
  const fmtLong = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  const fmtStamp = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  const fmtTime = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' });
  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' });

  function parseDay(s) {
    if (typeof s !== 'string') return null;
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s.trim());
    if (!m) return null;
    const d = new Date(+m[1], +m[2] - 1, +m[3]);
    return isNaN(d) ? null : d;
  }
  const dayStart = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const daysUntil = (d) => Math.round((dayStart(d) - dayStart(new Date())) / 86400000);
  const shortDay = (d) => (d.getFullYear() === new Date().getFullYear() ? fmtShort : fmtLong).format(d);
  function stamp(iso) { const d = new Date(iso); return isNaN(d) ? String(iso) : fmtStamp.format(d); }
  const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
  const zoneCity = zone => String(zone || '').split('/').pop().replace(/_/g, ' ');
  // A schedule time shown in the schedule's own time zone, naming it when it is not this device's.
  function zoneStamp(iso, zone) {
    const d = new Date(iso);
    if (isNaN(d) || !zone || zone === browserZone()) return stamp(iso);
    try {
      return new Intl.DateTimeFormat(undefined, {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: zone}).format(d) + ` ${zoneCity(zone)} time`;
    } catch { return stamp(iso); }
  }
  function relative(iso) {
    const d = new Date(iso);
    if (isNaN(d)) return null;
    const s = (d - new Date()) / 1000;
    const units = [['year', 31536000], ['month', 2592000], ['week', 604800], ['day', 86400], ['hour', 3600], ['minute', 60]];
    for (const [u, n] of units) if (Math.abs(s) >= n) return rtf.format(Math.round(s / n), u);
    return 'just now';
  }

  const LEVELS = ['now', 'week', 'soon', 'rolling', 'none'];
  function datesOf(p) {
    const u = (p.urgency && typeof p.urgency === 'object') ? p.urgency : {};
    const lv = String(u.level || '').toLowerCase();
    const level = LEVELS.includes(lv) ? lv : 'none';
    const body = p.posting || {};
    const rawDeadline = str(body.deadline);
    const deadline = parseDay(rawDeadline);
    const posted = parseDay(body.posted_on);
    const actBy = parseDay(u.by) || deadline;
    const daysLeft = actBy ? daysUntil(actBy) : (Number.isFinite(u.days_left) ? Math.round(u.days_left) : null);
    return { level, rawDeadline, deadline, posted, actBy, daysLeft, note: str(body.deadline_note), reason: str(u.reason) };
  }
  const actSoon = (d) => d.level === 'now' || d.level === 'week';
  function rowChipText(d) {
    if (d.deadline) return 'by ' + shortDay(d.deadline);
    if (d.posted) { const n = Math.max(0, -daysUntil(d.posted)); return n === 0 ? 'posted today' : `posted ${n} d ago`; }
    return null;
  }
  function actChipText(d) {
    const dt = d.actBy ? shortDay(d.actBy) : null;
    if (d.daysLeft == null) return dt || (d.level === 'now' ? 'act now' : 'this week');
    const n = d.daysLeft;
    const tail = n < 0 ? 'passed, still open' : n === 0 ? 'today' : `${n} d`;
    return dt ? `${dt} · ${tail}` : tail;
  }
  function detailLine(d) {
    if (d.deadline) {
      const n = daysUntil(d.deadline);
      const tail = n < 0 ? (d.level === 'now' ? 'passed, still open' : 'passed') : n === 0 ? 'today' : `${n} ${n === 1 ? 'day' : 'days'} left`;
      return { text: `Deadline ${fmtLong.format(d.deadline)} · ${tail}`, hard: true };
    }
    if (d.rawDeadline) return { text: 'Deadline ' + d.rawDeadline, hard: true };
    if (d.actBy && actSoon(d)) {
      const n = d.daysLeft;
      const tail = n == null ? '' : n < 0 ? ' · passed, still open' : n === 0 ? ' · today' : ` · ${n} ${n === 1 ? 'day' : 'days'} left`;
      return { text: `Act by ${fmtLong.format(d.actBy)}${tail}`, hard: true };
    }
    if (d.posted) return { text: `Posted ${shortDay(d.posted)} · rolling`, hard: false };
    return null;
  }
  const levelIcon = (lv) => (lv === 'now' ? 'alert' : lv === 'week' ? 'clock' : 'calendar');
  function dateChip(text, level) {
    const strong = level === 'now' || level === 'week' || level === 'soon';
    return h('span', { class: `chip num ${level === 'now' || level === 'week' ? level : ''} ${strong ? 'strong' : ''}` },
      icon(levelIcon(level)), text);
  }

  // ---------- pay (data/postings/SCHEMA.md "Pay": posting.pay_normalized, parsed by tools/pay.mjs) ----------
  // "$40-50/hr · ≈$83K-104K/yr": both forms, the side the posting did not state marked with a faint "≈".
  function payOf(p) {
    const n = p.posting && p.posting.pay_normalized;
    return n && Array.isArray(n.hourly) && Array.isArray(n.yearly) ? n : null;
  }
  function paySpan([a, b], fmt, separator = '-') { return a === b ? fmt(a) : `${fmt(a)}${separator}${fmt(b)}`; }
  const payCurrency = (n) => str(n.currency) || 'USD';
  function payLabel(n) {
    const currency = payCurrency(n);
    return `Pay: ${n.unit !== 'hour' ? 'about ' : ''}${paySpan(n.hourly, String, ' to ')} ${currency} an hour, `
      + `${n.unit !== 'year' ? 'about ' : ''}${paySpan(n.yearly, (v) => Math.round(v / 1000), ' to ')} thousand ${currency} a year. `
      + "Conversions use the workspace's pay settings.";
  }
  function payParts(n) {
    const currency = payCurrency(n), prefix = currency === 'USD' ? '$' : currency + ' ';
    const approx = (on) => (on ? h('span', { class: 'approx', title: "converted using the workspace's pay settings" }, '≈') : null);
    return [approx(n.unit !== 'hour'), prefix + paySpan(n.hourly, String) + '/hr', ' · ',
      approx(n.unit !== 'year'), prefix + paySpan(n.yearly, (v) => `${Math.round(v / 1000)}K`) + '/yr'];
  }
  function payChip(p) {
    const n = payOf(p);
    return n ? h('span', { class: 'chip num pay', title: str(p.posting.pay), 'aria-label': payLabel(n) }, h('span', null, payParts(n))) : null;
  }
  function payValue(p) {
    const n = payOf(p);
    return n ? h('span', {class: 'num pay', 'aria-label': payLabel(n)}, payParts(n)) : str(p.posting?.pay);
  }

  // ---------- small views ----------
  const FIT_RANK = { direct: 0, adjacent: 1, 'off-target': 2 };
  const fitOf = (p) => { const f = p.summary_ai && p.summary_ai.fit; return f in FIT_RANK ? f : null; };
  const fitBadge = (fit) => (fit ? h('span', { class: `chip fit-${fit}`, title: 'Fit' }, fit) : null);
  const statusBadge = (s) => h('span', { class: 'chip' }, s);

  function monogram(name) {
    const words = String(name || '?').split(/[^\p{L}\p{N}]+/u).filter(Boolean);
    if (words.length === 1 && words[0].length <= 3) return words[0].toUpperCase();
    return words.slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?';
  }
  function logoOf(p) {
    const l = p && p.company_info && p.company_info.logo;
    return l && typeof l === 'object' && str(l.file) ? l : null;
  }
  function logoView(logo, company, size = 40, radius = 8) {
    const box = h('span', { class: 'logo', 'aria-hidden': 'true' });
    box.style.cssText = `width:${size}px;height:${size}px;border-radius:${radius}px;font-size:${Math.round(size * 0.4)}px`;
    const mono = () => { box.className = 'logo'; box.replaceChildren(monogram(company)); };
    if (!logo) { mono(); return box; }
    const bg = String(logo.background || '').toLowerCase();
    const tile = bg === 'light' ? 'tile-light' : bg === 'dark' ? 'tile-dark' : 'tile-any';
    fetchFile('data/postings/' + str(logo.file)).then((f) => {
      const img = h('img', { alt: '' });
      img.addEventListener('error', mono);
      img.src = f.url;
      box.className = `logo ${tile} has-img`;
      box.replaceChildren(img);
    }).catch(mono);
    return box;
  }

  function linkify(text) {
    const out = [];
    const re = /https?:\/\/[^\s<>"'”)\]]+/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      let url = m[0].replace(/[.,;:!?]+$/, '');
      if (m.index > last) out.push(text.slice(last, m.index));
      out.push(h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, url));
      last = m.index + url.length;
      re.lastIndex = last;
    }
    if (last < text.length) out.push(text.slice(last));
    return out;
  }
  // Shell commands (data/questions/SCHEMA.md "Commands"): with `commands`, a fenced ``` block or a line starting
  // with "$ " plus its backslash continuations becomes a monospace block with a Copy button. Display only.
  // Markdown that agents write (headings, lists, emphasis, code, links) shown as formatted text. Built from DOM
  // nodes only, never innerHTML, so nothing in the text can become markup; links pass through safeUrl. Form answers
  // and other text that is sent verbatim stay literal elsewhere. `commands`: fenced blocks get the Copy button.
  function mdText(raw) {
    let text = String(raw ?? '').replace(/\r\n?/g, '\n');
    return text.replace(/(?<!\\)\\n/g, '\n');   // an escaped newline that leaked into the text
  }
  function mdInline(text) {
    const out = [];
    const re = /(`[^`\n]+`)|(\*\*[^*\n]+?\*\*|__[^_\n]+?__)|(\[[^\]\n]+\]\([^)\s]+\))|(\*[^*\s][^*\n]*?\*|(?<![\w])_[^_\s][^_\n]*?_(?![\w]))/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) out.push(...linkify(text.slice(last, m.index)));
      const t = m[0];
      if (m[1]) out.push(h('code', null, t.slice(1, -1)));
      else if (m[2]) out.push(h('strong', null, ...mdInline(t.slice(2, -2))));
      else if (m[3]) {
        const [, label, url] = t.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
        out.push(safeUrl(url) ? h('a', {href: safeUrl(url), target: '_blank', rel: 'noopener noreferrer'}, label) : label);
      } else out.push(h('em', null, ...mdInline(t.slice(1, -1))));
      last = m.index + t.length;
    }
    if (last < text.length) out.push(...linkify(text.slice(last)));
    return out;
  }
  function markdown(raw, {commands = false} = {}) {
    const lines = mdText(raw).split('\n'), out = [];
    let para = [], list = null;
    const endPara = () => { if (para.length) out.push(h('p', null, ...mdInline(para.join('\n')))); para = []; };
    const endList = () => { if (list) out.push(list.node); list = null; };
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      let m;
      if (/^\s*```/.test(line)) {
        endPara(); endList();
        const lang = line.trim().slice(3).trim().toLowerCase();
        const body = [];
        while (i + 1 < lines.length && !/^\s*```/.test(lines[i + 1])) body.push(lines[++i]);
        i++;
        const code = body.join('\n').replace(/^\n+|\s+$/g, '');
        // ```text or ```markdown holds prose (a draft); only an untagged or shell block is a command to copy.
        const prose = ['text', 'txt', 'md', 'markdown', 'plain'].includes(lang);
        if (code) out.push(prose ? h('div', {class: 'md-block'}, markdown(code)) :
          commands && (!lang || ['sh', 'bash', 'shell', 'zsh', 'console'].includes(lang)) ? commandBlock(code) : h('pre', {class: 'md-code'}, code));
      } else if (commands && /^\s*\$ /.test(line)) {
        endPara(); endList();
        const body = [line.replace(/^\s*\$ /, '')];
        while (/\\$/.test(body[body.length - 1]) && i + 1 < lines.length) body.push(lines[++i]);
        out.push(commandBlock(body.join('\n')));
      } else if (!line.trim()) { endPara(); endList(); }
      else if ((m = line.match(/^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/))) { endPara(); endList(); out.push(h('p', {class: 'md-h'}, ...mdInline(m[2]))); }
      else if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { endPara(); endList(); out.push(h('hr')); }
      else if ((m = line.match(/^\s{0,3}>\s?(.*)$/))) { endPara(); endList(); out.push(h('blockquote', {class: 'md-quote'}, ...mdInline(m[1]))); }
      else if ((m = line.match(/^\s{0,6}([-*+•]|\d{1,3}[.)])\s+(.*)$/))) {
        endPara();
        const ordered = /\d/.test(m[1]);
        if (!list || list.ordered !== ordered) { endList(); list = {ordered, node: h(ordered ? 'ol' : 'ul')}; }
        list.node.append(h('li', null, ...mdInline(m[2])));
      } else if (list && /^\s{2,}\S/.test(line)) list.node.lastChild.append('\n', ...mdInline(line.trim()));
      else { endList(); para.push(line); }
    }
    endPara(); endList();
    return h('div', {class: 'md'}, ...out);
  }
  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
    } catch { /* denied or unavailable: fall back below */ }
    // Plain http (the tailnet IP) has no async clipboard; a selected off-screen textarea and execCommand still work.
    const ta = h('textarea', { class: 'clip-buffer', readonly: true, 'aria-hidden': 'true', tabindex: '-1' });
    ta.value = text;
    const back = document.activeElement;
    document.body.append(ta);
    ta.select();
    ta.setSelectionRange(0, text.length);
    let ok = false;
    try { ok = document.execCommand('copy'); } catch { ok = false; }
    ta.remove();
    if (back && typeof back.focus === 'function') back.focus();
    return ok;
  }
  function commandBlock(cmd) {
    const code = h('code', null, cmd);
    const label = h('span', null, 'Copy');
    let timer = 0;
    const btn = h('button', { type: 'button', class: 'btn small cmd-copy', title: 'Copy the command', 'aria-label': 'Copy the command' },
      icon('copy'), label);
    btn.addEventListener('click', async (e) => {
      e.stopPropagation();
      const ok = await copyText(cmd);
      if (!ok) {                                // let the user copy by hand: select the command
        const r = document.createRange();
        r.selectNodeContents(code);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(r);
      }
      label.textContent = ok ? 'Copied' : 'Selected, press Cmd+C';
      btn.classList.toggle('done', ok);
      clearTimeout(timer);
      timer = setTimeout(() => { label.textContent = 'Copy'; btn.classList.remove('done'); }, ok ? 1600 : 4000);
    });
    return h('div', { class: 'cmd' }, h('pre', { class: 'cmd-text' }, code), btn);
  }

  function extLink(url, label) {
    const u = safeUrl(url);
    return u ? h('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, label || u) : h('span', { class: 'muted' }, label || String(url));
  }
  const bullets = (items) => h('ul', { class: 'bullets' }, items.map((t) => h('li', null, t)));

  // Company homepage (company_info.website, data/postings/SCHEMA.md). Rows are links to the posting, so the row label is
  // a span with link semantics: it opens the site in a new tab and keeps the row from opening.
  const websiteOf = (p) => safeUrl(p && p.company_info && p.company_info.website);
  function siteName(url) {
    try {
      const u = new URL(url);
      const host = u.hostname.replace(/^www\./, '');
      return host;
    } catch { return url; }
  }
  function siteLabel(p) {
    const url = websiteOf(p);
    if (!url) return null;
    const name = siteName(url);
    const open = (e) => { e.preventDefault(); e.stopPropagation(); window.open(url, '_blank', 'noopener,noreferrer'); };
    return h('span', { class: 'site', role: 'link', tabindex: '0', title: url, 'aria-label': `${name}, company website, opens in a new tab`,
      onclick: open, onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') open(e); } }, icon('globe'), name);
  }

  function firstSentences(text, n) {
    if (typeof Intl.Segmenter === 'function') {
      const seg = new Intl.Segmenter(undefined, { granularity: 'sentence' });
      const parts = Array.from(seg.segment(text), (s) => s.segment);
      return parts.length <= n ? text : parts.slice(0, n).join('').trim();
    }
    const parts = text.match(/[^.!?]+[.!?]+(\s|$)|[^.!?]+$/g) || [text];
    return parts.length <= n ? text : parts.slice(0, n).join('').trim();
  }

  // A small, safe Markdown renderer for form answers and cover letters: headings, paragraphs, lists, quotes,
  // fenced code, **bold**, *italic*, `code`, [text](https://...) and bare URLs. Everything becomes text nodes.
  function renderMarkdown(md) {
    const root = h('div', { class: 'md' });
    const lines = md.replace(/\r\n?/g, '\n').replace(/<!--[\s\S]*?-->/g, '').split('\n');
    let para = [], list = null, i = 0;
    const flush = () => {
      if (para.length) { root.append(h('p', null, inline(para.join(' ')))); para = []; }
      list = null;
    };
    while (i < lines.length) {
      const line = lines[i];
      let m;
      if (/^```/.test(line)) {
        flush();
        const buf = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
        root.append(h('pre', null, h('code', null, buf.join('\n'))));
      } else if ((m = /^(#{1,6})\s+(.*)$/.exec(line))) {
        flush();
        root.append(h('h' + Math.min(4, m[1].length), null, inline(m[2])));
      } else if ((m = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(line))) {
        const ordered = /\d/.test(m[1]);
        if (para.length) { root.append(h('p', null, inline(para.join(' ')))); para = []; }
        if (!list || list.ordered !== ordered) { list = { el: h(ordered ? 'ol' : 'ul'), ordered }; root.append(list.el); }
        list.el.append(h('li', null, inline(m[2])));
      } else if ((m = /^>\s?(.*)$/.exec(line))) {
        flush();
        root.append(h('blockquote', null, inline(m[1])));
      } else if (!line.trim()) {
        flush();
      } else {
        list = null;
        para.push(line.trim());
      }
      i++;
    }
    flush();
    return root;
  }
  function inline(text) {
    const out = [];
    const re = /(\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\*([^*\s][^*]*)\*|https?:\/\/[^\s<>)]+)/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) out.push(text.slice(last, m.index));
      if (m[2]) out.push(h('strong', null, m[2]));
      else if (m[3]) out.push(h('code', null, m[3]));
      else if (m[4]) out.push(extLink(m[5], m[4]));
      else if (m[6]) out.push(h('em', null, m[6]));
      else out.push(extLink(m[0]));
      last = re.lastIndex;
    }
    if (last < text.length) out.push(text.slice(last));
    return out;
  }

  // Every text box: Enter sends, Shift + Enter is a new line. A phone's on-screen Return has no Shift, so there it stays a
  // new line and the Send button sends. Input-method composition (e.isComposing) is left alone.
  const TOUCH_KEYBOARD = window.matchMedia('(hover: none) and (pointer: coarse)');
  const sendKey = (e) => e.key === 'Enter' && !e.shiftKey && !e.isComposing && (!TOUCH_KEYBOARD.matches || e.metaKey || e.ctrlKey);
  const enterHint = () => (TOUCH_KEYBOARD.matches ? '' : 'Enter sends, Shift + Enter makes a new line.');

  // ---------- toasts and dialogs ----------
  let noticeTimer;
  function toast(text, kind = 'ok', ms) {
    const host = $('#toasts');
    if (host.firstElementChild?.dataset.message === text && host.firstElementChild?.dataset.kind === kind) return;
    clearTimeout(noticeTimer);
    const el = h('div', { class: `toast ${kind}`, role: kind === 'error' ? 'alert' : 'status' },
      icon(kind === 'error' ? 'alert' : 'checkCircle'), h('span', null, text));
    el.dataset.message = text; el.dataset.kind = kind;
    host.replaceChildren(el);
    noticeTimer = setTimeout(() => el.remove(), ms || (kind === 'error' ? 6000 : 2600));
  }

  // One modal at a time. Resolves {ok, value}. `field` adds a text box; `required` keeps Confirm disabled until filled.
  function ask({ title, message, field, confirm = 'OK', danger = false }) {
    const dlg = $('#dialog');
    return new Promise((resolve) => {
      let done = false;
      const finish = (ok) => {
        if (done) return;
        done = true;
        const value = input ? input.value.trim() : '';
        dlg.close();
        resolve({ ok, value });
      };
      const input = field ? h(field.multiline ? 'textarea' : 'input', {
        class: field.multiline ? '' : 'text', placeholder: field.placeholder || '', rows: field.multiline ? 4 : null,
        'aria-label': field.placeholder || title, autocomplete: 'off',
      }) : null;
      if (input && field.value) input.value = field.value;
      const ok = h('button', { type: 'button', class: `btn ${danger ? 'danger' : 'primary'}`, onclick: () => finish(true) }, confirm);
      const sync = () => { ok.disabled = !!(field && field.required && !input.value.trim()); };
      if (input) {
        input.addEventListener('input', sync);
        input.addEventListener('keydown', (e) => {
          if (field.multiline ? sendKey(e) : e.key === 'Enter') { e.preventDefault(); if (!ok.disabled) finish(true); }
        });
      }
      sync();
      dlg.replaceChildren(h('div', { class: 'dlg' },
        h('h2', { id: 'dialog-title' }, title),
        message ? h('p', null, message) : null,
        input,
        h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => finish(false) }, 'Cancel'), ok)));
      // `close` is queued as a task: a late one from the previous dialog must not close this one.
      dlg.onclose = () => { if (!dlg.open) finish(false); };
      dlg.showModal();
      (input || ok).focus();
    });
  }

  function showKeys() {
    const rows = [
      ['1', 'Home'], ['2', 'Jobs'], ['3', 'Questions'], ['4', 'Applied'], ['5', 'Settings'], ['j / k', 'Next / previous row'], ['Enter', 'Open the row'],
      ['/', 'Search the inbox'], ['Esc', 'Back to the list, or leave a text box'], ['r', 'Refresh'],
      ['a / s', 'Approve / Skip the open posting'], ['y / n', 'Yes / No on a yes-no question'],
      ['c', 'Write a comment on the open question'], ['Enter', 'Send from a text box'], ['Shift + Enter', 'New line in a text box'],
      ['← / →', 'Previous / next image in the viewer'], ['?', 'This list'],
    ];
    const dlg = $('#dialog');
    dlg.replaceChildren(h('div', { class: 'dlg' }, h('h2', { id: 'dialog-title' }, 'Keyboard shortcuts'),
      h('div', { class: 'keys' }, rows.map(([k, t]) => [h('span', null, kbd(k)), h('span', null, t)])),
      h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn primary', onclick: () => dlg.close() }, 'Done'))));
    dlg.onclose = null;
    dlg.showModal();
  }

  // Full-screen image viewer: [{rel, caption, source_url, source, relevance}], arrows page, Esc closes.
  function openViewer(items, start = 0, opts = {}) {
    const dlg = $('#viewer');
    let i = start;
    const draw = () => {
      const it = items[i];
      const imgBox = h('div', { class: `vimg ${opts.tall ? 'tall' : ''}` }, remoteImg(it.rel, it.caption || 'Image', '', opts.fresh));
      const src = safeUrl(it.source_url);
      dlg.replaceChildren(h('div', { class: 'vwrap' },
        h('div', { class: 'vtop' },
          h('span', { class: 'small' }, items.length > 1 ? `${i + 1} of ${items.length}` : (opts.title || '')),
          h('span', { class: 'grow' }),
          items.length > 1 ? h('button', { type: 'button', class: 'vbtn', 'aria-label': 'Previous image', onclick: () => go(-1) }, '←') : null,
          items.length > 1 ? h('button', { type: 'button', class: 'vbtn', 'aria-label': 'Next image', onclick: () => go(1) }, '→') : null,
          h('button', { type: 'button', class: 'vbtn', onclick: () => dlg.close() }, 'Close')),
        imgBox,
        (it.caption || it.relevance || src) ? h('div', { class: 'vcap' },
          it.caption ? h('div', null, it.caption) : null,
          it.relevance ? h('div', { class: 'r' }, it.relevance) : null,
          src ? h('div', { class: 'r' }, 'Source: ', extLink(src, it.source || src)) : null) : null));
    };
    const go = (d) => { i = (i + d + items.length) % items.length; draw(); };
    dlg.onkeydown = (e) => {
      if (e.key === 'ArrowRight' && items.length > 1) { e.preventDefault(); go(1); }
      if (e.key === 'ArrowLeft' && items.length > 1) { e.preventDefault(); go(-1); }
    };
    draw();
    dlg.showModal();
  }

  // ---------- routing ----------
  function parseRoute() {
    const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent);
    const id = parts[1] && ID_RE.test(parts[1]) ? parts[1] : null;
    // A job opened from Questions keeps the Questions tab: the side pane on wide screens, a page with a way back on phones.
    if (parts[0] === 'questions' && parts[1] === 'job') return { tab: 'questions', id: parts[2] && ID_RE.test(parts[2]) ? parts[2] : null, job: true };
    if (parts[0] === 'questions') return { tab: 'questions', id };
    if (parts[0] === 'posting') return { tab: 'inbox', id };
    if (['inbox', 'listings', 'jobs'].includes(parts[0])) return { tab: 'inbox', id: null };
    if (['settings', 'you'].includes(parts[0])) return { tab: 'settings', id: ['personal', 'agents', 'preferences', 'signins'].includes(parts[1]) ? parts[1] : null };
    if (parts[0] === 'description') return { tab: 'description', id };
    if (parts[0] === 'pair') return { tab: 'pair', id: null };
    if (parts[0] === 'setup') return { tab: 'setup', id: null };
    if (parts[0] === 'applied') return { tab: 'applied', id };
    if (parts[0] === 'preview') return { tab: 'preview', id };
    if (parts[0] === 'mod') return { tab: 'mod', id };
    return { tab: 'today', id: parts[0] === 'today' ? id : null };
  }
  const go = (hash) => { if (location.hash !== hash) location.hash = hash; else render(); };
  const postingHash = (id) => '#/posting/' + encodeURIComponent(id);
  const todayHash = (id) => '#/today/' + encodeURIComponent(id);
  const appliedHash = (id) => '#/applied/' + encodeURIComponent(id);
  const previewHash = (id) => '#/preview/' + encodeURIComponent(id);
  // The list a posting detail goes back to: Today's rows open postings under #/today/<id>, the Inbox's under #/posting/,
  // the Applied tab's under #/applied/<id>.
  const LIST_OF = { today: ['#/home', 'Home'], applied: ['#/applied', 'Applied'], questions: ['#/questions', 'Questions'] };
  const listHash = () => (LIST_OF[S.route.tab] || ['#/inbox'])[0];
  const listName = () => S.route.tab === 'today' ? modWording('tabs.home', 'Home') : S.route.tab === 'applied' ? modWording('tabs.applied', 'Applied') :
    S.route.tab === 'questions' ? modWording('questions.title', 'Questions') : modWording('tabs.jobs', 'Jobs');
  const isPostingTab = (tab) => tab === 'inbox' || tab === 'today' || tab === 'applied';
  const questionHash = (id) => '#/questions/' + encodeURIComponent(id);

  // ---------- render ----------
  // Fresh data never moves him (round 4): a repaint of the same screen keeps his scroll place, the sections he opened
  // and the long texts he expanded. A new screen starts at the top as before.
  function render(opts = {}) {
    const before = S.route, place = keepPlace();
    renderScreen(opts);
    const same = before && before.tab === S.route.tab && before.id === S.route.id && !!before.job === !!S.route.job;
    if (same && !S.placedOnPurpose) place.restore();
    S.placedOnPurpose = false;
  }

  // What a repaint must give back: open <details>, expanded long texts, and one anchor per scroller (the first item
  // that starts in view) so content added or removed above it does not shift what he is looking at.
  const ANCHOR = '[data-id], [data-question-item], [data-sent-item], [data-keep], .application-label, .company-card > header, ' +
    '.section-heading, .pv-section > h2, .ff, .posting-section > h2, .full-description > *, .set-group, h1, h2, h3, p, li';
  function uiKey(el) {
    const tagged = el.dataset.keep || el.dataset.id || el.dataset.questionItem || el.dataset.sentItem;
    if (tagged) return el.tagName + '#' + tagged;
    if (el.tagName === 'DETAILS') return 'details#' + ($(':scope > summary', el)?.textContent || '').trim();
    return el.tagName + '|' + el.className + '|' + el.textContent.trim().slice(0, 80);
  }
  function keyed(nodes) {
    const seen = new Map();
    return nodes.map(el => { const k = uiKey(el), n = seen.get(k) || 0; seen.set(k, n + 1); return [k + '@' + n, el]; });
  }
  function keepPlace() {
    const main = $('#main');
    if (!main || !main.firstChild) return {restore() {}};
    const opened = new Set(keyed($$('details', main)).filter(([, el]) => el.open).map(([k]) => k));
    const shut = new Set(keyed($$('details', main)).filter(([, el]) => !el.open).map(([k]) => k));
    const expanded = new Set(keyed($$('.long-text', main)).filter(([, el]) => !$(':scope > .clamped', el)).map(([k]) => k));
    // The page scrolls on a phone; on wide screens the list and detail panes scroll on their own.
    const panes = () => $$('.pane-list, .pane-detail', main).filter(el => el.scrollHeight > el.clientHeight + 1 && getComputedStyle(el).overflowY !== 'visible');
    const pool = (box, scrolling) => keyed($$(ANCHOR, box || main).filter(el => el.getClientRects().length
      && (box || !scrolling.some(pane => pane.contains(el)))));
    const scrolling = panes();
    const anchors = [null, ...scrolling].map(box => {
      const top = box ? box.getBoundingClientRect().top : 0;
      const items = pool(box, scrolling);
      const hit = items.find(([, el]) => el.getBoundingClientRect().top >= top - 1) || items.find(([, el]) => el.getBoundingClientRect().bottom > top);
      return hit && {pane: box && (box.classList.contains('pane-list') ? '.pane-list' : '.pane-detail'), key: hit[0],
        offset: hit[1].getBoundingClientRect().top - top};
    });
    return {restore() {
      for (const [k, el] of keyed($$('details', main))) { if (opened.has(k)) el.open = true; else if (shut.has(k)) el.open = false; }
      for (const [k, el] of keyed($$('.long-text', main))) if (expanded.has(k) && $(':scope > .clamped', el)) $(':scope > .show-all', el)?.click();
      const now = panes();
      for (const a of anchors) {
        if (!a) continue;
        const box = a.pane ? $(a.pane, main) : null;
        const top = box ? box.getBoundingClientRect().top : 0;
        const el = pool(box, now).find(([k]) => k === a.key)?.[1];
        if (!el) continue;
        const delta = el.getBoundingClientRect().top - top - a.offset;
        if (Math.abs(delta) >= 1) { if (box) box.scrollTop += delta; else window.scrollBy(0, delta); }
      }
    }};
  }

  function renderScreen(opts = {}) {
    scheduleMods();
    const prev = S.route;
    S.route = parseRoute();
    // A merged follow-up id (an old WhatsApp link) shows the thread that holds it; the URL is fixed in place.
    if (S.route.tab === 'questions' && S.route.id && !S.route.job && S.loaded.questions) {
      const shown = displayId(S.route.id);
      if (shown !== S.route.id) { history.replaceState(null, '', questionHash(shown)); S.route.id = shown; }
    }
    const routeChanged = !prev || prev.tab !== S.route.tab || prev.id !== S.route.id || !!prev.job !== !!S.route.job;
    if (!routeChanged && S.route.tab === 'settings' && opts.data && !opts.preferencesSaved && $('.settings-card[data-dirty]')) {
      S.repaint = true; updateChrome(); return;
    }
    if (opts.preferencesSaved) S.repaint = false;
    if (routeChanged && prev) reloadForBuild();
    if (routeChanged) window.scrollTo(0, 0);
    if (S.route.tab === 'preview' && prev && prev.tab !== 'preview') S.previewBack = routeHash(prev);
    if (routeChanged && prev) setTimeout(() => { if (['preview', 'today'].includes(S.route.tab) && S.route.id) refreshPreview(S.route.id); checkFresh(); }, 0);
    updateChrome();
    const main = $('#main');
    if (S.token && !S.authRefused && S.route.tab === 'preview') {
      S.view = 'preview';
      S.detailSig = null;
      renderPreviewPage(main, S.route.id, opts);
      if (routeChanged) window.scrollTo(0, 0);
      return;
    }
    if (!S.token || S.authRefused || S.route.tab === 'pair') {
      S.view = 'pair';
      S.detailSig = null;
      return renderPair(main);
    }
    if (S.route.tab === 'setup') return renderSetup(main);
    if (S.route.tab === 'settings') return renderSettings(main, S.route.id);
    if (S.route.tab === 'description') return renderDescription(main, S.route.id);
    if (S.route.tab === 'mod') return renderModPage(main, S.route.id);
    const kind = S.route.tab;
    let split = $('.split', main);
    const fresh = !split || S.view !== kind;
    if (fresh) {
      split = h('div', { class: 'split' }, h('section', { class: 'pane-list', 'aria-label': kind === 'today' ? 'Home' : kind === 'inbox' ? 'Jobs' : kind === 'applied' ? 'Applications' : 'Questions' }),
        h('section', { class: 'pane-detail', 'aria-label': 'Detail' }));
      main.replaceChildren(split);
      S.view = kind;
      S.seen.clear();
      S.detailSig = null;
    }
    split.classList.toggle('has-detail', !!S.route.id);
    const list = $('.pane-list', split), detail = $('.pane-detail', split);
    if (fresh || opts.data || opts.list) {
      if (kind === 'today') renderHome(list); else if (kind === 'inbox') renderJobs(list);
      else if (kind === 'applied') renderApplied(list); else renderCompanyQuestions(list);
      renderModPanels(list, kind);
    }
    if (routeChanged) S.revealPending = !!S.route.id;
    if (S.revealPending && S.route.id) revealCurrent(list, kind);
    markCurrent(list);
    const sig = detailSignature(kind, S.route.id);
    if (fresh || opts.detail || sig !== S.detailSig || routeChanged) {
      S.detailSig = sig;
      const scroll = routeChanged ? 0 : (WIDE.matches ? detail.scrollTop : window.scrollY);
      if (kind === 'today' && S.route.id && ['ready', 'applied', 'interview', 'offer', 'rejected', 'closed'].includes(S.byId.get(S.route.id)?.status)) renderPreviewPage(detail, S.route.id, opts);
      else if (isPostingTab(kind) || S.route.job) renderPostingDetail(detail, S.route.id); else renderQuestionDetail(detail, S.route.id);
      // A thread opens at its end (the latest ask, its controls and the composer), like any chat; so does a fresh reply.
      const toEnd = kind === 'questions' && S.route.id && !S.route.job && (routeChanged || S.scrollThreadEnd);
      S.scrollThreadEnd = false;
      if (toEnd) { S.placedOnPurpose = true; if (WIDE.matches) detail.scrollTop = detail.scrollHeight; else window.scrollTo(0, document.documentElement.scrollHeight); }
      else if (WIDE.matches) detail.scrollTop = scroll; else if (routeChanged) window.scrollTo(0, 0);
    }
  }

  function detailSignature(kind, id) {
    if (!id) return `${kind}|none|${S.loaded.postings}|${S.loaded.questions}|${S.loaded.batch && JSON.stringify(todayCounts())}` +
      (kind === 'questions' ? `|${S.questionCompany}|${pendingQuestions().map(q => q.id + q.status).join()}` : '');
    const rec = isPostingTab(kind) || S.route.job ? S.byId.get(id) : S.qById.get(id);
    const extra = kind === 'questions' && rec && !S.route.job ? JSON.stringify([conversation(rec).turns, rec.posting_id && S.byId.has(rec.posting_id)]) : '';
    const rv = isPostingTab(kind) && S.reviews.get(id);
    return `${MODS.generation}|${kind}|${S.route.job ? 'job|' : ''}${id}|${rec ? JSON.stringify(rec) : 'missing'}|${extra}|${rv ? (rv.data ? 'r' : 'l') : ''}|${S.loaded.postings}|${S.loaded.questions}`;
  }

  function updateChrome() {
    const tab = S.route.tab;
    for (const a of $$('.tabs a')) a.toggleAttribute('aria-current', false);
    const cur = $(`.tabs a[data-tab="${tab}"]`);
    if (cur) cur.setAttribute('aria-current', 'page');
    // Questions: open questions (minus the ones a top row already stands for) plus Ready to submit.
    const open = pendingQuestions().filter(q => !sentNotApplied(q)).length
      + S.postings.filter(readyToSend).length;   // in one tap, a filled application still here is held for him
    const badge = $('#qbadge');
    badge.hidden = !open;
    badge.textContent = String(open);
    const left = S.loaded.batch ? todayCounts().open : 0;
    const tbadge = $('#tbadge');
    tbadge.hidden = !left;
    tbadge.textContent = String(left);
    const active = S.postings.filter((p) => p.application && p.application.active).length;
    const abadge = $('#abadge');
    abadge.hidden = !active;
    abadge.textContent = String(active);
    // Listings carries no badge: badges are for things that wait on him.
    $('#btn-pair').toggleAttribute('aria-current', tab === 'pair');
    document.body.dataset.screen = tab;
    document.body.classList.toggle('has-posting', !!S.route.id && isPostingTab(tab));
    chatChrome();
    document.title = open ? `(${open}) Job Search` : 'Job Search';
  }

  function markCurrent(list) {
    for (const el of $$('[data-id]', list)) el.setAttribute('aria-current', String(el.dataset.id === S.route.id));
    decorateCopy(list);
  }

  // ---------- "Copy ref": one line that points your agent (terminal or app chat) at a posting or a question ----------
  const jobRef = (p) => `job: ${p.id} · ${p.company} · ${p.title}`;
  const questionRef = (q) => `question: ${q.id} · ${q.title}`;
  function copyRef(text, cls) {
    // A span, not a button: it sits inside row links; it never follows the link.
    return h('span', { class: `copy-ref ${cls || ''}`, role: 'button', tabindex: '0', title: text, 'aria-label': 'Copy ref',
      onclick: (e) => { e.preventDefault(); e.stopPropagation(); copyText(text).then((ok) => toast(ok ? 'Copied' : 'Could not copy', ok ? 'ok' : 'error', 1600)); },
      onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); e.currentTarget.click(); } },
    }, icon('copy'), 'Copy ref');
  }
  // Every list row carries one, added after the list renders: rows know only their data-id.
  function decorateCopy(root) {
    for (const row of $$('a.row[data-id]', root)) {
      if ($(':scope > .copy-ref', row)) continue;
      const id = row.dataset.id;
      const q = S.qById.get(id);
      const p = q ? null : S.byId.get(id);
      if (q) row.append(copyRef(questionRef(q)));
      else if (p) row.append(copyRef(jobRef(p)));
    }
  }

  // Deep links keep the matching flat-list row visible on wide screens.
  function revealCurrent(list, kind) {
    if (isPostingTab(kind)) {
      const p = S.byId.get(S.route.id);
      if (!p) return;
      S.revealPending = false;
      if (kind === 'inbox' && !$(`[data-id="${CSS.escape(p.id)}"]`, list)) {
        S.jobFilter = 'all'; S.query = ''; renderJobs(list);
      }
    } else {
      const q = S.route.job ? S.byId.get(S.route.id) : S.qById.get(S.route.id);
      if (!q) return;
      S.revealPending = false;
    }
    const row = $(`[data-id="${CSS.escape(S.route.id)}"]`, list);
    const toggle = row?.closest('section.group')?.querySelector('button.company[aria-expanded=false]');
    if (toggle) toggle.click();
    if (row && WIDE.matches) row.scrollIntoView({ block: 'nearest' });
  }

  function loadState(which, label) {
    if (S.errors[which] && !S.loaded[which]) {
      return h('div', { class: 'empty' }, h('div', { class: 'big' }, "Can't reach the server"), h('div', null, S.errors[which]),
        h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => refreshAll({ announce: true }) }, 'Retry'),
          h('a', { class: 'btn', href: '#/pair' }, 'Pairing')));
    }
    if (!S.loaded[which]) return h('div', { class: 'empty' }, `Loading ${label}…`);
    return null;
  }

  // ---------- today (the batch the coordinating session picked; serve.py GET /batch, tools/batch.py) ----------
  // Rows read the freshest copy of each record (a ruling made here updates S.byId at once), so an item clears the
  // moment it is approved or skipped. Open = status new or enriched, as batch.py counts it.
  const isOpenStatus = (st) => st === 'new' || st === 'enriched';
  function todayItems() {
    const items = (S.batch && Array.isArray(S.batch.items) ? S.batch.items : []).filter((it) => it && it.record && typeof it.record.id === 'string');
    const all = items.map((it) => {
      const p = S.byId.get(it.record.id) || it.record;
      return { p, why: str(it.why), cleared: !isOpenStatus(p.status) };
    });
    return [...all.filter((x) => !x.cleared), ...all.filter((x) => x.cleared)];
  }
  function todayCounts() {
    const items = todayItems();
    const cleared = items.filter((x) => x.cleared).length;
    return { open: items.length - cleared, cleared, total: items.length };
  }
  // The run agent's curated batch, still open, in its order: Jobs' "New for you" and Home's one-tap button.
  const curatedPicks = () => todayItems().filter(x => !x.cleared).map(x => x.p);
  function nextOpenAfter(id) {
    const items = (S.batch && Array.isArray(S.batch.items) ? S.batch.items : []).map((it) => it && it.record && it.record.id).filter(Boolean);
    const open = items.filter((x) => x !== id && isOpenStatus((S.byId.get(x) || {}).status));
    const i = items.indexOf(id);
    return open.find((x) => items.indexOf(x) > i) || open[0] || null;
  }

  function dailyReviewPanel(ids) {
    const panel = h('section', { class: 'card daily-review', 'aria-label': 'Daily application review' });
    const load = h('button', { type: 'button', class: 'btn' }, 'Review daily applications');
    const off = new Set();
    const selection = ids.map(id => {
      const p = S.byId.get(id);
      return h('label', {class: 'hstack'}, h('input', {type: 'checkbox', checked: true, onchange: event => {
        if (event.target.checked) off.delete(id); else off.add(id);
        load.disabled = off.size === ids.length;
      }}), p ? `${p.company}: ${p.title}` : id);
    });
    load.addEventListener('click', async () => {
      load.disabled = true;
      try {
        const shown = await api('/daily?ids=' + encodeURIComponent(ids.filter(id => !off.has(id)).join(',')));
        const entries = shown.items.map(item => h('article', { class: 'daily-application' },
          h('h3', null, `${item.record.company}: ${item.record.title}`),
          h('p', { class: 'small' }, `Fill digest: ${item.fill_digest}`),
          item.preview.submission_terms ? h('pre', null, typeof item.preview.submission_terms === 'string' ? item.preview.submission_terms : JSON.stringify(item.preview.submission_terms, null, 2)) : null,
          ...(item.preview.warnings || []).map(warning => h('p', { class: 'error' }, warning)),
          ...(item.preview.boxes || []).map(box => h('div', { class: 'daily-field' },
            h('strong', null, box.label || box.name), h('pre', null, String(box.value == null ? '' : box.value)),
            box.upload_sha256 ? h('p', { class: 'small' }, `Attachment SHA-256: ${box.upload_sha256}`) : null,
            box.human_completed ? h('p', null, 'Personal action completed in the application form') : null,
            ...(box.flags || []).map(flag => h('p', { class: 'error' }, flag.message || flag.text || JSON.stringify(flag))))),
          ...item.holds.map(hold => h('p', { class: 'error' }, hold)),
          h('details', null, h('summary', null, 'Complete form data and review'),
            h('pre', null, JSON.stringify({ fill: item.fill, review: item.review, gate: item.gate }, null, 2)))));
        const approve = h('button', { type: 'button', class: 'btn primary', disabled: !shown.items.length || shown.items.some(i => i.holds.length) },
          `Approve ${shown.items.length} applications as previewed`);
        approve.addEventListener('click', async () => {
          approve.disabled = true;
          try {
            const result = await api('/daily/submit', { method: 'POST', body: {
              items: shown.items.map(i => ({ id: i.id, seen: i.seen })), batch_digest: shown.batch_digest, by: BY } });
            S.request = result;
            panel.replaceChildren(requestStatus(result));
          } catch (error) {
            panel.replaceChildren(h('p', { class: 'error', role: 'alert' }, error.message), load);
            load.disabled = false;
          }
        });
        panel.replaceChildren(h('h2', null, 'Review every application'),
          h('p', null, 'Your approval covers exactly the answers, attachments and completed consent boxes displayed here.'),
          ...entries, approve);
      } catch (error) {
        panel.replaceChildren(h('p', { class: 'error', role: 'alert' }, error.message), load);
        load.disabled = false;
      }
    });
    panel.append(...selection, load);
    return panel;
  }

  // The base screens share the same record and action contracts as mods.
  function pageTitle(title, subtitle) {
    return h('header', {class: 'page-heading'}, h('h1', null, title), subtitle ? h('p', null, subtitle) : null);
  }
  const NEEDS_YOU_MAIL = ['interview', 'assessment', 'needs_answer'];
  function applicationGroup(p) {
    const a = p.application;
    if (!a) return null;
    if (a.active === false || ['rejected', 'closed', 'withdrawn'].includes(a.state)) return 'closed';
    if (a.has_reply) return 'active';
    return ['submitted', 'submitting', 'unconfirmed', 'viewed', 'under_review', 'waiting'].includes(a.state) ? 'waiting' : 'active';
  }
  // Home's one tap for the day's curated picks. It goes through the same current request as Apply to N
  // (GET /today for the exact preview, then POST /today/apply naming these ids). In two-tap mode it is the
  // fill-only first tap.
  function picksButton(picks) {
    const done = S.homeRequest ? h('p', {class: 'small home-apply-note', role: 'status'}, S.homeRequest) : null;
    if (!picks.length) return done;
    const oneTap = S.context?.settings?.review_mode === 'one_tap';
    const ids = picks.map(p => p.id);
    const label = oneTap ? `Apply to these ${ids.length}` : `Fill these ${ids.length}`;
    const button = h('button', {type: 'button', class: 'btn primary home-apply', 'data-apply-picks': String(ids.length)}, label);
    const status = h('p', {class: 'small home-apply-note', role: 'status'},
      oneTap ? 'Fills and sends each one. Anything unclear or flagged waits for you in Questions.' : 'Fills each one for you to check before it is sent.');
    button.addEventListener('click', async () => {
      if (button.disabled) return;
      button.disabled = true; button.textContent = oneTap ? 'Applying…' : 'Filling…';
      try {
        const same = S.today && JSON.stringify(S.today.items.map(item => item.id)) === JSON.stringify(ids);
        const shown = same ? S.today : await api('/today?ids=' + encodeURIComponent(ids.join(',')));
        S.request = await api('/today/apply', {method: 'POST', body: {ids, by: BY, seen: shown?.seen || undefined}});
        const paused = S.request.delivery?.error?.code === 'REVIEW_COPY';
        S.homeRequest = paused ? `Your request for these ${ids.length} is saved. This review copy pauses websites, agents and sending.`
          : S.request.state === 'delivery_failed' ? `Your request for these ${ids.length} is saved, but your agent did not get it. Ask your agent to check it.`
          : oneTap && S.request.state === 'queued' ? `Applying to ${ids.length}. Sent ones move to Applied.`
          : `Filling ${ids.length}. Each one comes to Questions for you to check.`;
        refreshAll({quiet: true});
      } catch (error) {
        status.textContent = error.message; status.classList.add('warn-line');
        button.disabled = false; button.textContent = label;
      }
    });
    return h('div', {class: 'home-apply-wrap'}, done, button, status);
  }
  function homeLink(label, count, href, action) {
    return h('a', {class: 'home-row', href}, h('span', {class: 'grow'}, h('b', {class: 'num'}, String(count)), ' ', label),
      h('span', {class: 'small'}, action));
  }
  function renderHome(pane) {
    const state = loadState('postings', 'your jobs') || loadState('questions', 'questions');
    if (state) return pane.replaceChildren(pageTitle(modWording('home.title', 'Job Search')), state);
    const date = new Intl.DateTimeFormat(undefined, {weekday: 'long', month: 'short', day: 'numeric'}).format(new Date());
    const next = S.context?.next_run;
    const runZone = S.context?.settings?.daily_run?.timezone || S.context?.schedule?.timezone;
    // A time already passed means the run is starting now, or waits for the computer to be awake.
    const when = !next ? 'No run scheduled' : new Date(next) <= new Date() ? 'run due now' : 'next run ' + zoneStamp(next, runZone);
    const heading = pageTitle(modWording('home.title', 'Job Search'), `${date} · ${when}`);
    // Paste bar (U6): the person's own paste is the permission. The typed link and focus survive data refreshes.
    const input = h('input', {type: 'url', inputmode: 'url', placeholder: modWording('home.paste', 'Paste a job link'), 'aria-label': 'Job link',
      autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', value: S.pasteDraft || ''});
    const add = h('button', {type: 'submit', class: 'btn link'}, 'Add');
    const message = h('p', {class: 'small paste-message', role: 'status'}, S.pasteError || '');
    const say = text => { S.pasteError = text; message.textContent = text; message.classList.toggle('warn-line', !!text); };
    message.classList.toggle('warn-line', !!S.pasteError);
    input.addEventListener('input', () => { S.pasteDraft = input.value; if (S.pasteError) say(''); });
    const paste = h('form', {class: 'paste-bar', novalidate: true, onsubmit: async event => {
      event.preventDefault();
      const url = input.value.trim();
      if (!url) { say(''); input.focus(); return; }
      if (!/^https:\/\/[^\s/]+\.[^\s]+$/i.test(url)) { say('Paste the full job link, starting with https://'); input.focus(); return; }
      if (add.disabled) return;
      add.disabled = true; add.textContent = 'Adding…'; say('');
      try {
        const event = await api('/intake', {method: 'POST', body: {url, channel: 'app'}});
        S.pasteDraft = ''; input.value = '';
        add.disabled = false; add.textContent = 'Add'; input.blur();
        toast(event.state === 'duplicate' ? 'Already in Jobs' : 'Added to Jobs');
        refreshAll({quiet: true});
      } catch (error) {
        add.disabled = false; add.textContent = 'Add';
        say(error.data?.code === 'REVIEW_COPY' ? 'This review copy cannot check links on the web, so nothing was added.' : error.message);
        input.focus();
      }
    }}, input, add);
    const all = S.postings.filter(p => p.application);
    const picks = curatedPicks();
    const ready = S.postings.filter(readyToSend);   // in one tap only held applications are still here
    const questions = pendingQuestions();
    const signins = questions.filter(isSignIn);
    const latest = h('section', {class: 'home-card'}, h('h2', null, modWording('home.latest', 'Latest')));
    const run = S.context?.run;
    if (run?.at) latest.append(h('button', {type: 'button', class: 'home-row', onclick: () => showRun(run)}, h('span', {class: 'grow'},
      `Run ${dayOf(run.at)} · ${run.today?.items?.length ?? 0} jobs`), h('span', {class: 'small'}, 'Read')));
    // Replies (Q20): interviews, assessments and anything needing an answer from the last month first, then newest.
    const month = Date.now() - 30 * 86400000;
    const firstUp = e => NEEDS_YOU_MAIL.includes(e.category) && Date.parse(e.at || e.date) >= month;
    const events = all.flatMap(p => (p.application.mail || []).filter(e => e.category !== 'confirmation').map(e => ({p, e})))
      .sort((a, b) => (firstUp(b.e) - firstUp(a.e)) || String(b.e.at || b.e.date).localeCompare(String(a.e.at || a.e.date)));
    latest.append(...events.slice(0, 3).map(({p, e}) => h('a', {class: 'home-row', href: postingHash(p.id)},
      h('span', {class: 'grow'}, `${p.company}: ${noDash(e.subject || e.text || 'Reply')}`), h('span', {class: 'small muted'}, dayOf(e.at || e.date)))));
    if (!run?.at && !events.length) latest.append(h('p', {class: 'muted'}, 'Replies and run summaries will appear here.'));
    const needs = h('section', {class: 'home-card'}, h('h2', null, modWording('home.needs', 'Needs you')),
      homeLink('ready to send', ready.length, '#/questions', 'Questions'),
      homeLink('questions to answer', questions.length, '#/questions', 'Questions'),
      homeLink('new jobs to approve', picks.length, '#/jobs', 'Jobs'), picksButton(picks),
      ...signins.map(q => h('a', {class: 'home-row', href: '#/settings/signins', onclick: event => {
        const site = signInSite(q); if (site) { event.preventDefault(); openSignIn(site, event.currentTarget); }
      }}, h('span', {class: 'grow'}, q.title), h('span', {class: 'small'}, 'Sign in'))));
    const target = S.context?.settings?.daily_target;
    const submitted = all.filter(p => p.application.sent);
    const localDay = value => new Date(value).toLocaleDateString();
    const today = submitted.filter(p => localDay(p.application.submitted_at) === localDay(new Date())).length;
    const days = new Set(submitted.map(p => localDay(p.application.submitted_at)));
    let streak = 0, day = new Date();
    if (!days.has(localDay(day))) day.setDate(day.getDate() - 1);
    while (days.has(localDay(day))) { streak++; day.setDate(day.getDate() - 1); }
    const progress = h('section', {class: 'home-card'}, h('h2', null, modWording('home.today', 'Today')),
      h('div', {class: 'meter', role: 'progressbar', 'aria-label': 'Daily target', 'aria-valuemin': 0,
        'aria-valuemax': target || Math.max(1, today), 'aria-valuenow': Math.min(today, target || today)}, meterFill(target ? Math.min(100, today / target * 100) : 0)),
      h('p', {class: 'small muted'}, `${today}${target ? ' of ' + target : ' sent · target not set'} · ${streak}-day streak`));
    const week = Date.now() - 7 * 86400000;
    const replies = events.filter(({e}) => e.category !== 'viewed' && Date.parse(e.at || e.date) >= week).length;
    const stats = h('section', {class: 'home-card'}, h('h2', null, modWording('home.stats', 'Stats')), h('div', {class: 'stats-grid'},
      [[submitted.length, 'sent'], ...['waiting', 'active', 'closed'].map(kind => [all.filter(p => applicationGroup(p) === kind).length, kind])]
        .map(([n, label]) => h('a', {href: '#/applied', class: 'stat'}, h('b', {class: 'num'}, n), h('span', null, label)))),
      h('p', {class: 'small muted'}, `This week: ${submitted.filter(p => Date.parse(p.application.submitted_at) >= week).length} sent · ${replies} ${replies === 1 ? 'reply' : 'replies'}`));
    pane.replaceChildren(heading, paste, message, latest, needs, progress, stats,
      ...(S.contextError ? [h('p', {class: 'warn-line'}, S.contextError)] : []));
  }

  function showRun(run) {
    const dlg = $('#dialog');
    const items = run.today?.items || [];
    dlg.replaceChildren(h('div', {class: 'dlg stack'}, h('h2', {id: 'dialog-title'}, 'Run summary'),
      h('p', {class: 'muted'}, stamp(run.at)),
      h('p', null, `${items.length} jobs · ${run.state || 'Recorded'}`),
      items.map(item => h('p', null, [item.company, item.title, item.state || item.status].filter(Boolean).join(' · '))),
      (run.mail || []).map(item => h('p', null, item.subject || item.text || 'Mail update')),
      h('a', {href: '#/jobs', onclick: () => dlg.close()}, 'View jobs'),
      h('button', {type: 'button', class: 'btn', onclick: () => dlg.close()}, 'Done')));
    dlg.onclose = null; dlg.showModal();
  }

  function showEmail(p, chosen) {
    const mail = chosen || p.application?.reply || p.application?.mail?.[0];
    if (!mail) return;
    const dlg = $('#dialog');
    dlg.replaceChildren(h('div', {class: 'dlg stack'}, h('h2', {id: 'dialog-title'}, mail.subject || 'Email received'),
      h('p', {class: 'muted'}, [mail.sender, dayOf(mail.at) ? stamp(mail.at) : mail.date].filter(Boolean).join(' · ')),
      h('p', null, mail.text && mail.text !== mail.subject ? mail.text : 'Only the subject and sender were recorded; the message itself is in your mailbox.'),
      safeUrl(mail.url) ? extLink(mail.url, 'Open original email') : h('button', {type: 'button', class: 'btn', onclick: () => {
        dlg.close(); chatToggle(true); $('#chat-input').value = `Open the saved email about ${p.title} at ${p.company}. Message: ${mail.message_id || mail.thread_id || mail.subject}`;
        $('#chat-input').dispatchEvent(new Event('input'));
      }}, 'Ask your agent to open it'),
      h('button', {type: 'button', class: 'btn', onclick: () => dlg.close()}, 'Done')));
    dlg.onclose = null; dlg.showModal();
  }

  // Items that arrive while he is on a list wait behind one line, "2 new, tap to show", so the list never moves under
  // him. `ids` is everything the list could show (before his search); a new screen, the Refresh button or the line
  // itself shows them all.
  function arrivals(list, ids) {
    const seen = S.seen.get(list);
    if (!seen) { S.seen.set(list, new Set(ids)); return {held: () => false, line: null}; }
    const fresh = new Set(ids.filter(id => !seen.has(id)));
    if (!fresh.size) return {held: () => false, line: null};
    return {held: id => fresh.has(id), line: h('button', {type: 'button', class: 'new-items', onclick: () => {
      S.seen.delete(list); S.placedOnPurpose = true; render({data: true, detail: true}); window.scrollTo(0, 0);
    }}, `${fresh.size} new, tap to show`)};
  }

  const lineOf = news => news.line ? [news.line] : [];

  function renderJobs(pane) {
    const state = loadState('postings', 'your jobs');
    if (state) return pane.replaceChildren(pageTitle(modWording('jobs.title', 'Jobs')), state);
    const input = h('input', {type: 'search', class: 'search', placeholder: modWording('listings.search', 'Search jobs'), 'aria-label': 'Search jobs', value: S.query});
    const rows = h('div', {class: 'jobs-list list-body'}), selection = h('div', {class: 'job-selection'});
    // New for you: only the run agent's curated batch, in its order. All jobs: the full list, newest first.
    const picks = curatedPicks(), every = S.postings.filter(p => p.status !== 'variant' && (p.kind || 'job') === 'job')
      .sort((a, b) => String(b.first_seen || '').localeCompare(String(a.first_seen || '')));
    const news = arrivals('jobs:' + S.jobFilter, (S.jobFilter === 'new' ? picks : every).map(p => p.id));
    const update = () => {
      selection.replaceChildren();
      if (S.request) selection.append(requestStatus(S.request));
      const picked = [...S.selectedJobs].map(id => S.byId.get(id)).filter(p => p && isOpenStatus(p.status));
      if (picked.length) {
        // The selected IDs still pass through the existing current-request preview.
        S.batchOff = new Set();
        selection.append(todayApplyPanel(picked.map(p => ({p}))));
      }
      document.body.classList.toggle('has-selection', !!picked.length);
    };
    const draw = () => {
      const q = S.query.trim().toLowerCase();
      const match = p => !q || `${p.title} ${p.company} ${p.location || ''}`.toLowerCase().includes(q);
      const posts = (S.jobFilter === 'new' ? picks : every).filter(p => match(p) && !news.held(p.id));
      const row = p => {
        const tick = isOpenStatus(p.status) ? h('input', {type: 'checkbox', checked: S.selectedJobs.has(p.id), 'data-job-select': p.id,
          'aria-label': `Select ${p.title} at ${p.company}`, onchange: event => {
            if (event.target.checked) S.selectedJobs.add(p.id); else S.selectedJobs.delete(p.id);
            update();
          }}) : null;
        return h('article', {class: 'job-list-row'}, tick, h('a', {class: 'row', href: postingHash(p.id), 'data-id': p.id},
          logoView(logoOf(p), p.company, 38, 10), h('span', {class: 'body'}, h('span', {class: 'title'}, p.title),
            h('span', {class: 'sub'}, [p.company, str(p.location)].filter(Boolean).join(' · '),
              payOf(p) || p.posting?.pay ? [' · ', h('span', {class: 'pay-summary'}, payValue(p))] : null),
            modRowExtras(p))));
      };
      if (modPresentations().some(mod => mod.grouping)) {
        rows.replaceChildren(...groupByCompany(posts).map(group => {
          const key = 'jobs-mod|' + group.key;
          const content = h('div', {hidden: !S.opened.has(key)}, group.rows.map(row));
          const toggle = h('button', {type: 'button', class: 'company', 'aria-expanded': String(!content.hidden), onclick: () => {
            content.hidden = !content.hidden;
            if (content.hidden) S.opened.delete(key); else S.opened.add(key);
            toggle.setAttribute('aria-expanded', String(!content.hidden));
          }}, h('span', {class: 'name'}, group.company), String(group.rows.length));
          return h('section', {class: 'group'}, toggle, content);
        }));
      } else rows.replaceChildren(...posts.map(row));
      if (!posts.length) rows.append(h('div', {class: 'empty'}, !S.loaded.postings ? 'Loading jobs…' :
        S.jobFilter === 'new' && !q ? modWording('listings.empty', 'No new picks. The daily run puts the day\'s picks here.') :
          modWording('listings.empty', 'No jobs here yet.')));
    };
    input.addEventListener('input', () => { S.query = input.value; draw(); });
    pane.replaceChildren(pageTitle(modWording('jobs.title', 'Jobs')), h('div', {class: 'segmented', 'aria-label': 'Jobs shown'},
      [['new', modWording('listings.review', 'New for you')], ['all', modWording('jobs.all', 'All jobs')]].map(([id, label]) => h('button', {type: 'button', class: 'seg',
        'aria-pressed': String(S.jobFilter === id), onclick: () => { S.jobFilter = id; S.seen.delete('jobs:' + id); renderJobs(pane); }}, label))), input, ...lineOf(news), rows, selection);
    draw(); update();
  }

  function renderDescription(main, id) {
    const p = S.byId.get(id);
    main.replaceChildren(h('section', {class: 'single stack'}, backButton(postingHash(id || ''), 'Posting'),
      pageTitle('Full description', p ? `${p.company} · ${p.title}` : ''), p ? postingCard(p) : h('p', null, 'Posting not found.')));
    S.view = 'description';
  }

  function renderToday(pane) {
    const state = loadState('batch', 'the batch');
    if (state) return pane.replaceChildren(state);
    const items = todayItems();
    const c = todayCounts();
    const out = [];
    if (S.request) out.push(requestStatus(S.request));
    const acts = readyList(S.postings);
    if (acts.length) {
      out.push(dailyReviewPanel(acts.map(p => p.id)));
      const n = (a) => acts.filter((p) => a.includes(ACTION_OF(p))).length;
      const parts = [[n(['submit']), 'ready to submit'], [n(['answer']), 'need your answer'], [n(['hold']), 'on hold']]
        .filter(([k]) => k).map(([k, t]) => `${k} ${t}`);
      out.push(h('a', { class: 'card hstack today-actions', href: '#/questions' }, icon('plane', 'inline-icon'),
        h('span', { class: 'grow' }, parts.join(' · ')), h('span', { class: 'small' }, 'Questions'), icon('chevron', 'chev')));
    }
    if (!items.length) {
      out.push(h('div', { class: 'empty' }, h('div', { class: 'big' }, 'No batch.'), 'Ask your agent for the next batch.'));
    } else {
      const pct = Math.round((100 * c.cleared) / c.total);
      out.push(h('div', { class: 'today-head' },
        h('div', { class: 'today-count' }, h('span', { class: 'num' }, `${c.cleared} of ${c.total}`), ' cleared'),
        h('div', { class: 'meter', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': String(c.total), 'aria-valuenow': String(c.cleared), 'aria-label': 'Batch cleared' },
          meterFill(pct)),
        str(S.batch.note) ? h('div', { class: 'today-note' }, S.batch.note) : null));
      const open = items.filter((x) => !x.cleared);
      if (open.length) out.push(todayApplyPanel(open));
      const done = items.filter((x) => x.cleared);
      if (open.length) {
        out.push(h('div', { class: 'sec-head' }, icon('list'), `To clear · ${open.length}`),
          h('div', { class: 'group' }, open.map((x) => todayRow(x))));
      } else {
        out.push(h('div', { class: 'card muted hstack today-done' }, icon('checkCircle', 'inline-icon'), 'Batch cleared. Ask your agent for the next batch.'));
      }
      if (done.length) {
        const toggle = h('button', { type: 'button', class: 'company cleared-toggle', 'aria-expanded': String(S.showCleared),
          onclick: () => { S.showCleared = !S.showCleared; renderToday(pane); markCurrent(pane); const t = $('.cleared-toggle', pane); if (t) t.focus(); },
        }, icon('checkCircle', 'inline-icon'), h('span', { class: 'name' }, `${S.showCleared ? 'Hide' : 'Show'} cleared · ${done.length}`), icon('chevron', 'chev'));
        out.push(h('div', { class: 'sec-head' }, ''), h('div', { class: 'group' }, toggle, S.showCleared ? done.map((x) => todayRow(x)) : null));
      }
    }
    if (S.lastRefreshed) out.push(h('div', { class: 'sec-foot' }, `Updated ${fmtTime.format(S.lastRefreshed)} · press r to refresh`));
    pane.replaceChildren(...out);
  }

  // CSP has no 'unsafe-inline' for styles, so the meter's width is set through the CSSOM, never a style attribute.
  function meterFill(pct) {
    const bar = h('span', { class: 'meter-fill' });
    bar.style.width = `${pct}%`;
    return bar;
  }

  function todayRow({ p, why, cleared }) {
    const d = datesOf(p);
    const chip = actSoon(d) ? dateChip(actChipText(d), d.level) : rowChipText(d) ? dateChip(rowChipText(d), d.level) : null;
    const decided = cleared ? todayStatusChip(p) : null;
    return h('a', { class: `row today-row ${cleared ? 'cleared' : ''}`, href: todayHash(p.id), 'data-id': p.id },
      logoView(logoOf(p), p.company, 28, 6),
      h('span', { class: 'body' },
        h('span', { class: 'title' }, p.title),
        h('span', { class: 'sub' }, [p.company, str(p.location)].filter(Boolean).join(' · ')),
        h('span', { class: 'chips' }, decided, chip, payChip(p), siteLabel(p)),
        why ? h('span', { class: 'why' }, why) : null, modRowExtras(p)));
  }

  function todayStatusChip(p) {
    const st = p.status;
    if (st === 'skipped') return h('span', { class: 'chip' }, icon('x'), 'skipped');
    if (['approved', 'tailored', 'ready'].includes(st)) return h('span', { class: 'chip green' }, icon('check'), 'approved');
    if (['applied', 'interview', 'offer'].includes(st)) return h('span', { class: 'chip green' }, icon('plane'), 'applied');
    return h('span', { class: 'chip' }, st);
  }

  // ---------- filled postings, sorted by what the user has to do (serve.py review_summary.action) ----------
  // submit: the gate approve-submit enforces is empty, so the row carries an Approve submit button. answer: a box waits
  // on him; the row opens its question. hold: the agent is fixing something or the reviewer has not read the current
  // fill; nothing to do. submitting: approved, so it has left here for the Applied tab. Approved postings that are not filled yet
  // stay under "Approved"; once submitted, a posting moves to the Applied tab.
  const ACTION_OF = (p) => (p && p.status === 'ready' && p.review_summary && typeof p.review_summary === 'object' ? p.review_summary.action : null);
  const needsReview = (p) => ['submit', 'answer', 'hold'].includes(ACTION_OF(p));
  const readyToSend = p => p.status === 'ready' && (p.review_summary?.daily_ready === true || ACTION_OF(p) === 'submit');
  const waitsOnUser = (p) => ['submit', 'answer'].includes(ACTION_OF(p));
  const SUBMIT_YES = 'Submit it';
  const reviewBoxOf = (q) => {
    const to = (q && q.applies_to) || {};
    if (to.review_box) return to.review_box;
    return Array.isArray(to.review_boxes) && to.review_boxes.length === 1 ? to.review_boxes[0] : null;
  };
  const submitTarget = (q) => (q && q.applies_to && typeof q.applies_to.approve_submit === 'string' ? q.applies_to.approve_submit : null);
  // The open submit question for a posting (ask.py applies_to.approve_submit), answered by the row's button.
  const submitQuestionOf = (p) => S.questions.find((q) => q.status === 'open' && q.applies_to && q.applies_to.approve_submit === p.id);
  // Questions a top row already stands for, so each application shows once: the submit question of a Ready to
  // submit row, and the questions a Needs your answer row opens.
  function questionsShownAsRows() {
    const out = new Set();
    for (const p of S.postings) {
      const a = ACTION_OF(p);
      if (a === 'submit' || a === 'submitting') { const q = submitQuestionOf(p); if (q) out.add(q.id); }
      if (a === 'answer') for (const q of p.review_summary.questions || []) if (q && q.id && !S.qById.get(q.id)?.applies_to?.form_question) out.add(q.id);
    }
    return out;
  }
  function readyList(rows) {
    const left = (p) => { const d = datesOf(p).daysLeft; return d == null ? Infinity : d; };
    return rows.filter(needsReview).sort((a, b) => left(a) - left(b) || cmp(a.company, b.company) || cmp(a.title, b.title));
  }
  // A comment on the whole application: an app chat message tied to the posting (POST /chat with posting_id). It
  // reaches the session with the job ref and keeps the application On hold until the session resolves it.
  async function commentOnApplication(p, about) {
    const res = await ask({ title: `Comment on ${p.company}`, message: `${p.title}. Your agent reads it and fixes the application. It stays on hold until then.`,
      field: { multiline: true, required: true, placeholder: 'What should change?' }, confirm: 'Send comment' });
    if (!res.ok || !res.value) return;
    try {
      const text = about ? `${about}: ${res.value}` : res.value;
      chatMerge([await api('/chat', { method: 'POST', body: { text, by: BY, posting_id: p.id } })]);
      toast('Comment sent to your agent');
    } catch (e) { toast(e.message, 'error', 7000); }
    afterPreviewChange(p);
  }
  function dueChip(p) {
    const d = datesOf(p);
    return actSoon(d) ? dateChip(actChipText(d), d.level) : rowChipText(d) ? dateChip(rowChipText(d), d.level) : null;
  }
  function submitItem(p) {
    return h('div', { class: 'ready-item' },
      h('a', { class: 'row', href: previewHash(p.id), 'data-id': p.id },
        logoView(logoOf(p), p.company, 28, 6),
        h('span', { class: 'body' },
          h('span', { class: 'title' }, p.title),
          h('span', { class: 'sub' }, p.company),
          h('span', { class: 'chips' }, dueChip(p)))),
      h('div', { class: 'ready-actions' },
        h('a', { class: 'btn small submit-now', href: previewHash(p.id) }, icon('eye'), 'Review and submit')));
  }
  function answerItem(p) {
    const r = p.review_summary;
    const q = Array.isArray(r.questions) && r.questions[0];
    return h('div', { class: 'ready-item' }, h('a', { class: 'row', href: q && q.id ? questionHash(q.id) : previewHash(p.id), 'data-id': p.id },
      logoView(logoOf(p), p.company, 28, 6),
      h('span', { class: 'body' },
        h('span', { class: 'title' }, p.title),
        h('span', { class: 'sub' }, p.company),
        h('span', { class: 'chips' }, dueChip(p), h('span', { class: 'chip strong state orange' }, icon('question'), r.why || 'A question for you')))));
  }
  function holdItem(p, href) {
    const r = p.review_summary;
    return h('div', { class: 'ready-item' }, h('a', { class: 'row hold-row', href, 'data-id': p.id },
      logoView(logoOf(p), p.company, 28, 6),
      h('span', { class: 'body' },
        h('span', { class: 'title' }, p.title),
        h('span', { class: 'sub' }, [p.company, r.why].filter(Boolean).join(' · ')))));
  }
  // Questions first: Needs your answer sits with the open questions, the rest goes below them.
  function answerSection(rows) {
    const answer = rows.filter((p) => ACTION_OF(p) === 'answer');
    return answer.length ? [h('div', { class: 'sec-head ready-head' }, icon('question'), `Needs your answer · ${answer.length}`),
      h('div', { class: 'group' }, answer.map((p) => answerItem(p)))] : [];
  }
  function submitAndHoldSections(rows) {
    const by = (a) => rows.filter((p) => ACTION_OF(p) === a);
    const submit = by('submit'), hold = by('hold');
    const out = [];
    if (submit.length) {
      out.push(h('div', { class: 'sec-head ready-head' }, icon('plane'), `Ready to submit · ${submit.length}`),
        h('div', { class: 'group' }, submit.map((p) => submitItem(p))));
    }
    if (hold.length) {
      out.push(h('div', { class: 'sec-head' }, icon('clock'), `On hold · ${hold.length}`),
        h('div', { class: 'group' }, hold.map((p) => holdItem(p, previewHash(p.id)))));
    }
    return out;
  }

  // ---------- application preview: the filled form as the employer receives it (serve.py /postings/<id>/preview) ----
  // The one place a submit is approved from; the button sits after every field. Also the Applied tab's "What was sent".
  function routeHash(r) {
    if (!r) return '#/questions';
    if (r.tab === 'applied') return r.id ? appliedHash(r.id) : '#/applied';
    if (r.tab === 'questions') return r.id ? questionHash(r.id) : '#/questions';
    if (r.tab === 'today') return r.id ? todayHash(r.id) : '#/home';
    if (r.tab === 'inbox') return r.id ? postingHash(r.id) : '#/jobs';
    if (r.tab === 'settings') return '#/settings' + (r.id ? '/' + r.id : '');
    return '#/questions';
  }

  // The last copy shows at once; a fresh GET replaces it when it lands, and only a real change repaints.
  // `force`: he just changed something, so an answer already on its way is out of date.
  function refreshPreview(id, force) {
    let entry = S.previewDocs.get(id);
    if (!entry) { entry = { data: null, error: null, loading: false, req: 0 }; S.previewDocs.set(id, entry); }
    if (entry.loading && !force) return entry;
    entry.loading = true;
    const req = ++entry.req;
    api(`/postings/${encodeURIComponent(id)}/preview`).then((d) => {
      if (req !== entry.req) return false;
      const changed = JSON.stringify(d) !== JSON.stringify(entry.data);
      entry.data = d;
      entry.error = null;
      return changed;
    }).catch((e) => {
      if (entry.data || req !== entry.req) return false;           // keep showing what he has
      entry.error = e.message;
      return true;
    }).then((changed) => {
      if (req === entry.req) entry.loading = false;
      if (!changed || !['preview', 'today'].includes(S.route.tab) || S.route.id !== id) return;
      S.detailSig = null;
      if (editing()) S.repaint = true; else render();
    });
    return entry;
  }

  function renderPreviewPage(main, id, opts) {
    if (opts && opts.data && S.previewDocs.get(id) && !S.previewDocs.get(id).data) S.previewDocs.delete(id);
    const entry = id ? (S.previewDocs.get(id) || refreshPreview(id)) : null;
    const back = h('button', { type: 'button', class: 'back', onclick: () => go(S.previewBack || '#/questions') }, icon('chevron'), 'Back');
    if (!entry || (!entry.data && !entry.error)) return main.replaceChildren(h('div', { class: 'single stack preview-page' }, back, h('div', { class: 'empty' }, 'Loading the application…')));
    if (entry.error) return main.replaceChildren(h('div', { class: 'single stack preview-page' }, back, h('div', { class: 'empty' }, h('div', { class: 'big' }, 'Could not load the preview'), entry.error)));
    const doc = entry.data;
    if (S.previewShown === doc && $('.preview-page .pv-section', main)) return;   // same document: leave the page alone
    S.previewShown = doc;
    const p = S.byId.get(id) || { id, company: doc.company, title: doc.title };
    const d = datesOf(p);
    const line = detailLine(d);
    const head = h('div', { class: 'preview-head' },
      h('div', { class: 'd-company' }, logoView(logoOf(p), doc.company, 28, 6), doc.company, copyRef(jobRef({ ...p, company: doc.company, title: doc.title }), 'inline')),
      h('h1', { class: 'd-title' }, doc.title),
      h('div', { class: `pv-status ${doc.submitted || /^Everything/.test(doc.status_line || '') ? 'ok' : /^On hold/.test(doc.status_line || '') ? 'hold' : 'act'}` },
        icon(doc.submitted ? 'checkCircle' : /^Everything/.test(doc.status_line || '') ? 'seal' : /^On hold/.test(doc.status_line || '') ? 'clock' : 'question'),
        doc.submitted ? 'What was sent' : noDash(doc.status_line || 'Application preview')),
      line ? h('div', { class: `datebox ${line.hard ? d.level : ''}` }, h('div', { class: `main ${line.hard ? 'hard' : 'soft'}` }, icon(levelIcon(d.level)), line.text)) : null,
      !doc.submitted && (doc.warnings || []).length ? h('div', { class: 'card warn-card' }, h('div', { class: 'warn-title' }, icon('alert'), 'Read before you submit'),
        h('ul', { class: 'bullets' }, doc.warnings.map((w) => h('li', null, noDash(w))))) : null,
      (doc.open_comments || []).length ? h('div', { class: 'card pv-open' }, h('div', { class: 'warn-title' }, icon('clock'), 'Your comment: being fixed'),
        doc.open_comments.map((c) => h('div', { class: 'ff-your' }, markdown(c.text)))) : null,
      appCommentRow(p));
    const sections = (doc.sections || []).map((sec) => h('section', { class: 'card pv-section' },
      h('h2', null, sec.title),
      sec.groups.map((g) => h('div', { class: `pv-group ${g.title ? 'block' : ''}` },
        g.title ? h('h3', null, g.title) : null,
        g.fields.map((f) => formField(p, doc, f))))));
    if (!sections.length) sections.push(h('div', { class: 'card muted' }, doc.submitted ? 'The filled form was not saved for this application.' : 'Nothing was filled for this posting yet.'));
    const info = doc.info_notes || [];
    if (info.length) {
      sections.push(h('details', { class: 'card pv-info', open: S.previewInfoOpen, ontoggle: (e) => { S.previewInfoOpen = e.currentTarget.open; } }, h('summary', null, `Reviewer notes (${info.length})`),
        h('ul', { class: 'bullets' }, info.map((n) => h('li', null, h('strong', null, n.label + ': '), noDash(n.text || ''))))));
    }
    const shots = doc.screenshots || [];
    const strip = shots.length ? h('section', { class: 'card' }, h('h2', null, doc.submitted ? 'Screenshots' : 'Screenshots of the filled form'),
      h('div', { class: 'pv-shots' }, shots.map((sh, i) => h('button', { type: 'button', class: 'pv-shot', 'aria-label': `Open ${sh.caption}`,
        onclick: () => openViewer(shots.map((x) => ({ rel: x.file, caption: x.caption })), i, { tall: true, fresh: true }) },
      remoteImg(sh.file, sh.caption, '', true), h('span', { class: 'cap' }, sh.caption))))) : null;
    main.replaceChildren(h('div', { class: 'single stack preview-page' }, back, head, sections, strip, previewFooter(p, doc)));
  }

  // One field drawn like the employer's form: label (asterisk when required), then a read-only control. Only a field
  // that waits on him is highlighted with Approve and Comment; any other field takes a comment when tapped.
  function formField(p, doc, f) {
    const box = f.box || null;
    const label = h('div', { class: 'ff-label' }, f.label, f.required ? h('span', { class: 'ff-req', 'aria-label': 'required' }, ' *') : null);
    let control;
    if (f.control === 'file') {
      control = f.kind === 'empty' ? h('div', { class: 'ff-input blank' }, 'No file attached')
        : f.file ? h('button', { type: 'button', class: 'ff-attach', onclick: (e) => { e.stopPropagation(); openBlob(f.file, false); } }, icon('doc'), f.value)
          : h('span', { class: 'ff-attach static' }, icon('doc'), f.value);
    } else if (f.control === 'check') {
      return fieldWrap(p, doc, f, box, [h('div', { class: 'ff-check' }, h('span', { class: `ff-box ${f.kind === 'empty' ? '' : 'on'}` }, f.kind === 'empty' ? '' : '✓'),
        h('span', null, f.label, f.required ? h('span', { class: 'ff-req' }, ' *') : null))]);
    } else if (f.control === 'checks') {
      control = h('div', { class: 'ff-checks' }, (f.options || []).map((o) => h('div', { class: 'ff-check' }, h('span', { class: 'ff-box on' }, '✓'), h('span', null, o))));
    } else if (f.control === 'radio') {
      control = h('div', { class: 'ff-radios' }, (f.options || [f.value]).map((o) => h('span', { class: `ff-radio ${o === f.value ? 'on' : ''}` }, h('span', { class: 'dot' }), o)));
    } else if (f.control === 'note') {
      control = h('div', { class: 'ff-note-text' }, f.value);
    } else {
      control = h('div', { class: `${f.control === 'select' ? 'ff-input select' : 'ff-value pre'} ${f.kind === 'empty' ? 'blank' : ''}` },
        f.value, f.control === 'select' ? h('span', { class: 'chev' }, '▾') : null);
    }
    return fieldWrap(p, doc, f, box, [label, control]);
  }

  function fieldWrap(p, doc, f, box, kids) {
    const waits = !doc.submitted && !doc.read_only && box && box.waits;
    const notes = box && Array.isArray(box.notes) ? box.notes : [];
    const yours = box && Array.isArray(box.comments) ? box.comments : [];
    // Every field has a visible comment icon. A field with no review box (the skills summary) comments on the application.
    const icn = doc.submitted || doc.read_only ? null : h('button', { type: 'button', class: 'ff-comment', title: 'Comment on this field', 'aria-label': `Comment on ${f.label}`,
      onclick: () => (box && box.key ? boxComment(p, f, box) : commentOnApplication(p, f.label)) }, icon('bubble'));
    // He writes the answer himself (review.py use_own_text) by tapping the answer box; the small pencil is only a hint.
    // Not offered where a refill could not use it.
    const editable = !doc.submitted && !doc.read_only && !doc.submit_approved_at && box && f.edit;
    const editBtn = editable ? h('button', { type: 'button', class: 'ff-edit', title: 'Edit this answer yourself',
      'aria-label': `Edit ${f.label}`, onclick: () => editField(p, f, box, el) }, icon('pencil')) : null;
    const el = h('div', { class: `ff ${waits ? 'waits' : ''} ${editBtn ? 'editable' : ''}` },
      icn, editBtn, kids,
      yours.map((c) => h('div', { class: 'ff-your pre' }, h('strong', null, 'Your note: '), c.text || '')),
      notes.map((n) => h('div', { class: `ff-flag ${n.severity}` }, icon('alert'), noDash(n.text || ''))),
      waits ? h('div', { class: 'ff-actions' },
        h('button', { type: 'button', class: 'btn small primary', onclick: (e) => { e.stopPropagation(); boxApprove(p, f, box); } }, icon('check'), box.question && box.question.approve === 'Leave it empty' ? 'Leave it empty' : 'Approve'),
        h('button', { type: 'button', class: 'btn small', onclick: (e) => { e.stopPropagation(); boxComment(p, f, box); } }, icon('bubble'), 'Comment')) : null);
    if (editable) {
      const target = el.querySelector('.ff-value, .ff-input, .ff-radios, .ff-checks, .ff-check, .ff-note-text');
      if (target) {
        const open = event => { if (event.target.closest?.('a, button') || getSelection()?.toString()) return; editField(p, f, box, el); };
        Object.assign(target, {tabIndex: 0, title: 'Tap to edit'});
        target.setAttribute('role', 'button'); target.setAttribute('aria-label', `Edit ${f.label}`); target.classList.add('ff-tap');
        target.addEventListener('click', open);
        target.addEventListener('keydown', event => { if (event.key === 'Enter' && event.target === target) { event.preventDefault(); open(event); } });
      }
      // An edit he had open survives a repaint of the page, with what he typed.
      if (S.fieldEdits?.has(fieldEditKey(p, box))) editField(p, f, box, el, {restore: true});
    }
    return el;
  }
  const fieldEditKey = (p, box) => p.id + '|' + box.key;

  // The editor: the form's own options when it has them, else a text box. Enter is a new line here (essays have
  // paragraphs); Ctrl or Cmd + Enter uses the text.
  function editorDialog(f) {
    const dlg = $('#dialog');
    const e = f.edit || {};
    const opts = Array.isArray(e.options) ? e.options : [];
    return new Promise((resolve) => {
      let done = false;
      const finish = (value) => { if (done) return; done = true; dlg.close(); resolve(value); };
      let read, control;
      if (opts.length && e.multi) {
        const have = new Set(String(e.value || '').split(';').map((x) => x.trim()));
        const ticks = opts.map((o) => { const c = h('input', { type: 'checkbox', checked: have.has(o) }); return [o, c, h('label', { class: 'ed-tick' }, c, h('span', null, o))]; });
        control = h('div', { class: 'ed-ticks' }, ticks.map((t) => t[2]));
        read = () => ticks.filter((t) => t[1].checked).map((t) => t[0]).join('; ');
      } else if (opts.length) {
        const sel = h('select', { class: 'ed-select', 'aria-label': f.label }, (opts.includes(e.value) ? opts : [e.value, ...opts]).filter((o) => o !== '').map((o) => h('option', { value: o, selected: o === e.value }, o)));
        control = sel;
        read = () => sel.value;
      } else {
        const ta = h('textarea', { class: 'ed-text', rows: e.long ? 14 : 3, 'aria-label': f.label });
        ta.value = e.value || '';
        ta.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); finish(ta.value.trim()); } });
        control = ta;
        read = () => ta.value.trim();
      }
      dlg.replaceChildren(h('div', { class: 'dlg editor' },
        h('h2', { id: 'dialog-title' }, f.label),
        control,
        h('p', { class: 'small muted' }, 'Your text goes on the form as written. Your agent updates the form, and it can be submitted after that.'),
        h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => finish(null) }, 'Cancel'),
          h('button', { type: 'button', class: 'btn primary', onclick: () => finish(read()) }, 'Use my text'))));
      dlg.onclose = () => { if (!dlg.open) finish(null); };
      dlg.showModal();
      control.focus();
    });
  }

  async function editField(p, f, box, inline = null, {restore = false} = {}) {
    const displayed = inline?.querySelector('.ff-value');
    if (displayed && !f.edit?.options?.length) {
      S.fieldEdits ||= new Map();
      const key = fieldEditKey(p, box);
      const input = h('textarea', {class: 'ed-text', rows: f.edit?.long ? 6 : 2, 'aria-label': f.label});
      input.value = S.fieldEdits.get(key) ?? f.edit?.value ?? f.value ?? '';
      S.fieldEdits.set(key, input.value);
      input.addEventListener('input', () => S.fieldEdits.set(key, input.value));
      const message = h('p', {class: 'small', role: 'status'});
      const editor = h('div', {class: 'stack inline-field-editor'}, input);
      const edit = inline.querySelector('.ff-edit'); if (edit) edit.hidden = true;
      const undo = () => { S.fieldEdits.delete(key); editor.replaceWith(displayed); if (edit) edit.hidden = false; };
      const save = async rewrite => {
        if (!rewrite && !input.value.trim()) { message.textContent = 'Enter an answer, or add a note to ask your agent.'; return; }
        editor.querySelectorAll('button,textarea').forEach(node => { node.disabled = true; });
        try {
          await api(`/postings/${encodeURIComponent(p.id)}/review/${encodeURIComponent(box.key)}/${rewrite ? 'comment' : 'edit'}`,
            {method: 'POST', body: {by: BY, text: rewrite ? 'Please rewrite this answer.' : input.value.trim()}});
          S.fieldEdits.delete(key);
          toast(rewrite ? 'Rewrite requested' : 'Saved');
          await afterPreviewChange(p);
        } catch (error) {
          message.textContent = error.message;
          editor.querySelectorAll('button,textarea').forEach(node => { node.disabled = false; });
        }
      };
      editor.append(h('div', {class: 'btn-row'},
        h('button', {type: 'button', class: 'btn small primary', onclick: () => save(false)}, 'Done'),
        h('button', {type: 'button', class: 'btn small', onclick: undo}, 'Undo'),
        h('button', {type: 'button', class: 'btn small', onclick: () => save(true)}, 'Rewrite')), message);
      displayed.replaceWith(editor);
      if (!restore) { input.focus(); input.setSelectionRange(input.value.length, input.value.length); }
      return;
    }
    const text = await editorDialog(f);
    if (text == null) return;
    if (!text) return toast('An answer cannot be empty. Comment if it should be left empty.', 'error', 6000);
    try {
      await api(`/postings/${encodeURIComponent(p.id)}/review/${encodeURIComponent(box.key)}/edit`, { method: 'POST', body: { text, by: BY } });
      toast('Saved. Your agent updates the form with your text.');
    } catch (e) { toast(e.message, 'error', 7000); }
    afterPreviewChange(p);
  }

  // A review question's draft: the same editor, reached from the question.
  async function editFromQuestion(q) {
    const rb = reviewBoxOf(q);
    if (!rb) return;
    try {
      const doc = await api(`/postings/${encodeURIComponent(rb.posting_id)}/preview`);
      const f = (doc.sections || []).flatMap((s) => s.groups).flatMap((g) => g.fields).find((x) => x.box && x.box.key === rb.key);
      if (!f || !f.edit) return toast('This field cannot be edited here. Comment instead.', 'error', 6000);
      await editField(S.byId.get(rb.posting_id) || { id: rb.posting_id, company: doc.company, title: doc.title }, f, f.box);
    } catch (e) { toast(e.message, 'error', 7000); }
  }

  async function afterPreviewChange(p) {
    refreshPreview(p.id, true);
    S.reviews.delete(p.id);
    try { upsertPosting(await api(`/postings/${encodeURIComponent(p.id)}`)); } catch { /* the preview reload says enough */ }
    try { setQuestions(await api('/questions')); } catch { /* next refresh */ }
    render({ data: true });
  }

  async function boxApprove(p, f, box) {
    if (S.busy) return;
    S.busy = true;
    try {
      if (box.question && box.question.approve) {
        const nq = await api(`/questions/${encodeURIComponent(box.question.id)}/answer`, { method: 'POST', body: { answer: box.question.approve, by: BY } });
        if (nq.apply_error) throw new ApiError(nq.apply_error, 409);
      } else {
        await api(`/postings/${encodeURIComponent(p.id)}/review/${encodeURIComponent(box.key)}/approve`, { method: 'POST', body: { by: BY, seen: box.seen || null } });
      }
      toast(`Approved: ${f.label.length > 40 ? f.label.slice(0, 40) + '…' : f.label}`);
    } catch (e) { toast(e.message, 'error', 7000); }
    S.busy = false;
    afterPreviewChange(p);
  }

  async function boxComment(p, f, box) {
    const res = await ask({ title: `Comment on "${f.label.length > 60 ? f.label.slice(0, 60) + '…' : f.label}"`, message: 'Your agent reads it, fixes the field, and shows it again.',
      field: { multiline: true, required: true, placeholder: 'What should change?' }, confirm: 'Send comment' });
    if (!res.ok || !res.value) return;
    try {
      if (box.question && box.question.change) {
        await api(`/questions/${encodeURIComponent(box.question.id)}/answer`, { method: 'POST', body: { answer: box.question.change, note: res.value, by: BY } });
      } else {
        await api(`/postings/${encodeURIComponent(p.id)}/review/${encodeURIComponent(box.key)}/comment`, { method: 'POST', body: { text: res.value, by: BY } });
      }
      toast('Comment sent to your agent');
    } catch (e) { toast(e.message, 'error', 7000); }
    afterPreviewChange(p);
  }

  // The posting detail's pointer to the Application preview (which replaced the per-box "Review every box" cards).
  function applicationCard(p) {
    const r = p.review_summary || {};
    const done = !!p.application && p.application.state !== 'submitting';
    const line = done ? 'Submitted. See every field as it was sent.'
      : r.action === 'submit' ? 'Everything checked, ready to submit'
        : r.action === 'answer' ? (r.why || 'An answer is needed')
          : r.action === 'hold' ? `On hold: ${r.why || ''}`
            : r.action === 'submitting' ? 'Submit approved. Your agent is submitting it.' : 'The filled form, as the employer will receive it';
    return h('div', { class: 'card' }, h('h2', null, done ? 'What was sent' : 'Application'),
      h('div', { class: 'small muted' }, noDash(line)),
      h('a', { class: 'btn primary', href: previewHash(p.id) }, icon('eye'), done ? 'What was sent' : 'Open the application'));
  }

  const appCommentRow = (p) => h('div', { class: 'pv-comment-row' },
    modActions(p),
    h('button', { type: 'button', class: 'btn', onclick: () => commentOnApplication(p) }, icon('bubble'), 'Comment on this application'));

  function previewFooter(p, doc) {
    if (doc.submitted) {
      const a = p.application;
      return h('div', { class: 'card ok-line' }, icon('checkCircle'), a && a.submitted_at ? `Submitted ${stamp(a.submitted_at)}.` : 'Submitted.');
    }
    if (doc.action === 'submitting') return h('div', { class: 'card ok-line' }, icon('plane'), 'Submit approved. Your agent is submitting it and will tell you.');
    if (doc.status !== 'ready') return h('div', { class: 'card muted' }, `Not filled yet (status ${doc.status}).`);
    const btn = h('button', { type: 'button', class: 'btn primary pv-submit', disabled: !doc.can_submit || S.busy,
      onclick: () => approveSubmit(p, doc).then(() => refreshPreview(p.id, true)) }, icon('plane'), 'Approve submit');
    return h('div', { class: 'card pv-end' },
      h('div', { class: 'small muted' }, 'You have reached the end of the application.'),
      doc.can_submit ? null : h('div', { class: 'warn-line' }, icon('alert'), 'Not ready to submit yet: ' + (doc.gate || []).map(noDash).join('; ')),
      btn);
  }

  // ---------- applied: every application from the submit onward (serve.py `application`) ----------
  const STATE_CHIP = { submitting: 'accent', submitted: 'green', under_review: 'orange', interview: 'reply', offer: 'reply', rejected: 'red', closed: '' };
  const STATE_ICON = { submitting: 'plane', submitted: 'plane', under_review: 'clock', interview: 'people', offer: 'seal', rejected: 'x', closed: 'x' };
  const actAt = (p) => { const d = new Date(p.application.last_activity_at || p.application.submitted_at || 0); return isNaN(d) ? 0 : +d; };
  function appliedList() {
    const first = (p) => (p.application.state === 'submitting' ? 0 : 1);        // being sent now: on top
    return S.postings.filter((p) => p.application && typeof p.application === 'object')
      .sort((a, b) => first(a) - first(b) || actAt(b) - actAt(a) || cmp(a.company, b.company));
  }
  function stateChip(a) {
    return h('span', { class: `chip strong state ${STATE_CHIP[a.state] || ''}` }, icon(STATE_ICON[a.state] || 'plane'), a.label || a.state);
  }
  const dayOf = (iso) => { const d = iso ? new Date(iso) : null; return d && !isNaN(d) ? shortDay(d) : null; };

  // The row opens the application, whose page carries "What was sent"; a side button here starved the title of width.
  function appliedRow(p) {
    return appliedLink(p);
  }

  function appliedLink(p) {
    const a = p.application;
    const sub = dayOf(a.submitted_at);
    const days = a.days_since_submitted;
    // Only what the company did shows here; the importer's and agents' own log lines stay in the timeline.
    const last = a.last_event?.kind === 'email' && str(a.last_event.text);
    return h('a', { class: 'row applied-row', href: appliedHash(p.id), 'data-id': p.id },
      logoView(logoOf(p), p.company, 28, 6),
      h('span', { class: 'body' },
        h('span', { class: 'title' }, p.title),
        h('span', { class: 'sub' }, [p.company, sub ? `submitted ${sub}` : null,
          days != null ? (days === 0 ? 'today' : `${days} d ago`) : null].filter(Boolean).join(' · ')),
        h('span', { class: 'chips' }, stateChip(a),
          a.viewed ? h('span', {class: 'chip accent'}, 'Viewed') : null,
          a.reply ? h('span', {class: 'chip reply'}, 'Email received') : null,
          last && !/^submitted\b/i.test(last) ? h('span', { class: 'small muted' }, noDash(last) + (dayOf(a.last_event.at) ? `, ${dayOf(a.last_event.at)}` : '')) : null),
        modRowExtras(p)));
  }

  function renderApplied(pane) {
    const state = loadState('postings', 'postings');
    if (state) return pane.replaceChildren(pageTitle(modWording('applied.title', 'Applied')), state);
    const all = appliedList();
    const groups = Object.fromEntries(['waiting', 'active', 'closed'].map(kind => [kind, all.filter(p => applicationGroup(p) === kind)]));
    const want = ['waiting', 'active', 'closed'].includes(S.appliedFilter) ? S.appliedFilter : 'waiting';
    const seg = h('div', { class: 'segmented', role: 'group', 'aria-label': 'Applications shown' },
      [['waiting', modWording('applied.waiting', 'Waiting'), groups.waiting.length], ['active', modWording('applied.active', 'Active'), groups.active.length],
        ['closed', modWording('applied.closed', 'Closed'), groups.closed.length]].map(([v, label, n]) => h('button', {
        type: 'button', class: 'seg', 'aria-pressed': String(want === v),
        onclick: () => { S.appliedFilter = v; renderApplied(pane); markCurrent(pane); },
      }, label, h('span', { class: 'seg-count num' }, String(n)))));
    const rows = groups[want];
    const out = [pageTitle(modWording('applied.title', 'Applied')), seg];
    if (!all.length) {
      out.push(h('div', { class: 'empty' }, h('div', { class: 'big' }, modWording('applied.empty', 'Nothing submitted yet.')),
        'Applications appear here after you approve the submit.'));
    } else if (!rows.length) {
      out.push(h('div', { class: 'empty' }, `No ${want} applications.`));
    } else {
      out.push(h('div', { class: 'sec-head' }, `${modWording('applied.' + want, want[0].toUpperCase() + want.slice(1))} · ${rows.length}`),
        h('div', { class: 'group' }, rows.map((p) => appliedRow(p))));
    }
    if (S.lastRefreshed) out.push(h('div', { class: 'sec-foot' }, `Updated ${fmtTime.format(S.lastRefreshed)} · press r to refresh`));
    pane.replaceChildren(...out);
  }

  function timelineCard(p) {
    const a = p.application;
    const items = Array.isArray(a.timeline) ? a.timeline : [];
    return h('div', { class: 'card' },
      h('div', { class: 'hstack timeline-head' }, h('h2', null, 'Application'), stateChip(a),
        h('a', { class: 'btn small', href: previewHash(p.id) }, icon('doc'), 'What was sent')),
      h('div', { class: 'small muted' }, [a.state === 'submitting' ? 'Submit approved. Your agent is submitting it.' : a.submitted_at ? `Submitted ${stamp(a.submitted_at)}` : 'Submitted',
        a.days_since_submitted != null ? (a.days_since_submitted === 0 ? 'today' : `${a.days_since_submitted} d ago`) : null].filter(Boolean).join(' · ')),
      items.length ? h('ol', { class: 'timeline' }, items.map((e) => h('li', { class: e.kind === 'email' ? 'email' : '' },
        h('span', { class: 'dot' }), h('span', { class: 'at' }, stamp(e.at)),
        h('span', { class: 'ev' }, noDash(e.text || '')),
        str(e.subject) ? h('span', { class: 'subj' }, e.subject) : null))) : null);
  }

  // ---------- inbox ----------
  const SECTIONS = [['review', 'To review'], ['approved', 'Approved'], ['skipped', 'Skipped'], ['applied', 'Applied'], ['other', 'Other']];
  function sectionOf(status) {
    if (status === 'new' || status === 'enriched') return 'review';
    if (status === 'approved' || status === 'tailored' || status === 'ready') return 'approved';
    if (status === 'skipped') return 'skipped';
    if (['applied', 'interview', 'offer', 'rejected', 'closed'].includes(status)) return 'applied';
    return 'other';
  }
  const cmp = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' });

  function groupByCompany(rows) {
    const m = new Map(), chosen = modPresentations().filter(mod => mod.grouping).at(-1);
    const groups = Array.isArray(chosen?.grouping) ? chosen.grouping : null;
    const field = chosen?.grouping?.field || 'company';
    for (const p of rows) {
      const group = groups?.find(group => group.posting_ids.includes(p.id));
      const value = group ? chosen.id + ':' + group.id : String(p[field] || 'Unspecified');
      if (!m.has(value)) m.set(value, {company: group?.label || value, key: value, order: group ? groups.indexOf(group) : null, rows: []});
      m.get(value).rows.push(p);
    }
    const rank = (p) => { const f = fitOf(p); return f ? FIT_RANK[f] : 3; };
    return Array.from(m.values(), group => ({...group,
      rows: group.rows.sort((a, b) => rank(a) - rank(b) || cmp(a.title, b.title)),
      direct: group.rows.filter((p) => fitOf(p) === 'direct').length,
      logo: group.rows.map(logoOf).find(Boolean) || null,
    })).sort((a, b) => groups ? a.order - b.order : b.direct - a.direct || cmp(a.company, b.company));
  }

  function renderInbox(pane) {
    let search = $('input.search', pane);
    let body = $('.list-body', pane);
    if (!search) {
      search = h('input', { class: 'search', type: 'search', placeholder: 'Company or title  ( / )', 'aria-label': 'Search postings', autocomplete: 'off' });
      search.value = S.query;
      search.addEventListener('input', () => {
        S.query = search.value;
        S.searchCollapsed.clear();
        renderInbox(pane);
        markCurrent(pane);
      });
      body = h('div', { class: 'list-body' });
      pane.replaceChildren(search, body);
    }
    search.placeholder = modWording('listings.search', 'Company or title  ( / )');
    const state = loadState('postings', 'postings');
    if (state) return body.replaceChildren(state);

    const q = S.query.trim().toLowerCase();
    const searching = !!q;
    const match = (p) => String(p.company).toLowerCase().includes(q) || String(p.title).toLowerCase().includes(q);
    const all = S.postings.filter((p) => p.status !== 'variant');
    const mine = q ? all.filter(match) : all;
    const out = [];

    if (!all.length) {
      out.push(h('div', { class: 'empty' }, h('div', { class: 'big' }, modWording('listings.empty', 'No postings yet')), 'Your agent has not found anything to review.'));
    } else if (!mine.length) {
      out.push(h('div', { class: 'empty' }, h('div', { class: 'big' }, searching ? 'No matches here' : 'No job postings'), searching ? `Nothing matches “${S.query.trim()}”.` : ''));
    }

      // Act soon: urgency now + week across companies, soonest first. Three or more from one company fold into one line.
      const urgent = mine.map((p) => [p, datesOf(p)]).filter(([, d]) => actSoon(d)).sort(([pa, a], [pb, b]) => {
        if (a.actBy && b.actBy && +a.actBy !== +b.actBy) return a.actBy - b.actBy;
        if (a.actBy && !b.actBy) return -1;
        if (!a.actBy && b.actBy) return 1;
        const da = a.daysLeft == null ? Infinity : a.daysLeft, db = b.daysLeft == null ? Infinity : b.daysLeft;
        return da - db || cmp(pa.company, pb.company);
      });
      if (urgent.length) {
        const dates = new Map(urgent);
        out.push(h('div', { class: 'sec-head' }, icon('alarm'), `Act soon · ${urgent.length}`));
        out.push(foldedGroup(urgent.map(([p]) => p), searching, pane, (p, indent) => actRow(p, dates.get(p), indent),
          (p) => dateChip(actChipText(dates.get(p)), dates.get(p).level), 'reqs'));
      }
      for (const [key, title] of SECTIONS) {
        const rows = mine.filter((p) => sectionOf(p.status) === key);
        if (!rows.length) continue;
        out.push(h('div', { class: 'sec-head' }, `${modWording('listings.' + key, title)} · ${rows.length}`));
        const box = h('div', { class: 'group' });
        for (const g of groupByCompany(rows)) {
          const gk = key + '|' + g.key;
          const open = searching ? !S.searchCollapsed.has(gk) : S.opened.has(gk);
          const hot = g.rows.map(datesOf).filter(actSoon);
          const level = hot.some((d) => d.level === 'now') ? 'now' : 'week';
          box.append(h('button', {
            type: 'button', class: 'company', 'aria-expanded': String(open), 'data-gk': gk,
            'aria-label': `${g.company}, ${g.rows.length} ${g.rows.length === 1 ? 'posting' : 'postings'}`,
            onclick: () => {
              if (searching) { if (open) S.searchCollapsed.add(gk); else S.searchCollapsed.delete(gk); }
              else if (open) S.opened.delete(gk); else S.opened.add(gk);
              renderInbox(pane);
              markCurrent(pane);
              const again = $$('button.company', pane).find((b) => b.dataset.gk === gk);
              if (again) again.focus();
            },
          }, logoView(g.logo, g.company, 40, 8), h('span', { class: 'name' }, g.company),
          hot.length ? h('span', { class: `chip strong ${level}`, title: 'Postings with urgency now or this week' }, icon('alarm'), `${hot.length} act soon`) : null,
          h('span', { class: 'pill' }, String(g.rows.length)), icon('chevron', 'chev')));
          if (open) for (const p of g.rows) box.append(postingRow(p));
        }
        out.push(box);
      }
    if (S.lastRefreshed) out.push(h('div', { class: 'sec-foot' }, `Updated ${fmtTime.format(S.lastRefreshed)} · press r to refresh`));
    body.replaceChildren(...out);
  }

  // An Act-soon list where three or more rows from one company or organizer fold into one line that opens.
  function foldedGroup(rows, searching, pane, rowFor, chipFor, noun) {
    const byCo = new Map();
    for (const p of rows) { if (!byCo.has(p.company)) byCo.set(p.company, []); byCo.get(p.company).push(p); }
    const group = h('div', { class: 'group' });
    const done = new Set();
    for (const p of rows) {
      const mates = byCo.get(p.company);
      if (mates.length < 3) { group.append(rowFor(p, false)); continue; }
      if (done.has(p.company)) continue;
      done.add(p.company);
      const key = S.inboxView + '|' + p.company;
      const open = searching || S.actOpen.has(key);
      group.append(h('button', { type: 'button', class: 'company', 'aria-expanded': String(open), 'data-gk': 'act|' + key,
        onclick: () => {
          if (S.actOpen.has(key)) S.actOpen.delete(key); else S.actOpen.add(key);
          renderInbox(pane);
          markCurrent(pane);
          const again = $$('button.company', pane).find((b) => b.dataset.gk === 'act|' + key);
          if (again) again.focus();
        },
      }, logoView(logoOf(p), p.company, 28, 6), h('span', { class: 'name' }, `${p.company} · ${mates.length} ${noun}`),
      chipFor(p), icon('chevron', 'chev')));
      if (open) for (const m of mates) group.append(rowFor(m, true));
    }
    return group;
  }

  function actRow(p, d, indent) {
    return h('a', { class: `row ${indent ? 'indent' : ''}`, href: postingHash(p.id), 'data-id': p.id },
      logoView(logoOf(p), p.company, 28, 6),
      h('span', { class: 'body' }, h('span', { class: 'title' }, p.title),
        h('span', { class: 'chips' }, dateChip(actChipText(d), d.level), payChip(p), h('span', { class: 'small muted' }, p.company), siteLabel(p))));
  }

  function postingRow(p) {
    const d = datesOf(p);
    const chip = rowChipText(d);
    const img = Array.isArray(p.company_info && p.company_info.images) && p.company_info.images.find((x) => x && str(x.file));
    const flags = arr(p.summary_ai && p.summary_ai.flags).length;
    const variants = (Array.isArray(p.variants) ? p.variants : []).map((v) => v && str(v.label || v.id)).filter(Boolean);
    return h('a', { class: 'row indent', href: postingHash(p.id), 'data-id': p.id },
      img ? remoteImg('data/postings/' + str(img.file), '', 'thumb') : null,
      h('span', { class: 'body' },
        h('span', { class: 'title' }, p.title),
        str(p.location) ? h('span', { class: 'sub' }, p.location) : null,
        variants.length ? h('span', { class: 'sub' }, 'Also posted as: ' + variants.join(', ')) : null,
        h('span', { class: 'chips' }, chip ? dateChip(chip, d.level) : null, payChip(p),
          flags ? h('span', { class: 'chip', title: `${flags} flags` }, icon('flag'), String(flags)) : null, siteLabel(p))));
  }

  // ---------- posting detail ----------
  function backButton(hash, label) {
    return h('button', { type: 'button', class: 'back', onclick: () => go(hash) }, icon('chevron'), label);
  }

  function renderPostingDetail(pane, id) {
    if (!id && S.route.tab === 'today') {
      const c = todayCounts();
      return pane.replaceChildren(h('div', { class: 'placeholder' }, !S.loaded.batch ? '' : !c.total ? 'No batch. Ask your agent for the next batch.'
        : c.open ? `Pick a posting. ${c.open} of ${c.total} left in this batch.` : 'Batch cleared. Ask your agent for the next batch.'));
    }
    if (!id && S.route.tab === 'applied') {
      const n = appliedList().length;
      return pane.replaceChildren(h('div', { class: 'placeholder' }, !S.loaded.postings ? '' : n ? 'Pick an application to see its timeline.'
        : 'Nothing submitted yet. Applications appear here after you approve the submit.'));
    }
    if (!id) {
      const n = S.postings.filter((p) => sectionOf(p.status) === 'review').length;
      return pane.replaceChildren(h('div', { class: 'placeholder' }, S.loaded.postings ? `Pick a posting. ${n} postings to review.` : ''));
    }
    const p = S.byId.get(id);
    if (!p) {
      return pane.replaceChildren(backButton(listHash(), listName()),
        S.loaded.postings ? h('div', { class: 'empty' }, h('div', { class: 'big' }, 'Posting not found'), id) : h('div', { class: 'empty' }, 'Loading…'));
    }
    const inner = h('div', { class: 'detail-inner stack' },
      h('div', null, backButton(listHash(), listName()), postingHeader(p)),
      postingContent(p, () => renderPostingDetail(pane, id)),
      ...modPanels('posting', null, null, p.id),
      ...modActions(p));
    const actions = h('div', {class: 'actionbar'}, h('div', {class: 'inner'}));
    if (canDecide(p)) {
      $('.inner', actions).append(h('button', {type: 'button', class: 'btn', onclick: () => rule(p, 'skipped')}, 'Skip'),
        h('button', {type: 'button', class: 'btn primary', onclick: () => openApply(p)}, 'Apply'));
    }
    pane.replaceChildren(inner, ...($('.inner', actions).childElementCount ? [actions] : []));
  }

  // Skip and Apply show only while a posting is new (or skipped) and nothing waits on the user's answer.
  function canDecide(p) {
    return ['new', 'enriched', 'skipped'].includes(p.status) &&
      !pendingQuestions().some(q => (q.posting_id || q.applies_to?.posting_id) === p.id);
  }
  // Apply for one job: the same current-request preview as "Apply to N"; nothing is sent until the user taps it.
  function openApply(p) {
    S.batchOff = new Set();
    const dlg = $('#dialog');
    dlg.replaceChildren(h('div', {class: 'dlg stack'}, h('h2', {id: 'dialog-title'}, `Apply · ${p.company}`),
      todayApplyPanel([{p}]), h('button', {type: 'button', class: 'btn', onclick: () => dlg.close()}, 'Close')));
    dlg.onclose = null; dlg.showModal();
  }

  // The posting page's content (U13): facts, Open link before Full description, then The job and Required.
  function postingContent(p, redraw) {
    const b = p.posting || {};
    // Full description unfolds in place below the links; Show less folds it back.
    S.openDescriptions ||= new Set();
    const descOpen = S.openDescriptions.has(p.id);
    const fold = () => { S.openDescriptions.delete(p.id); redraw(); };
    const descToggle = h('button', {type: 'button', class: 'btn link desc-toggle', 'aria-expanded': String(descOpen), onclick: () => {
      if (descOpen) return fold();
      S.openDescriptions.add(p.id); redraw();
    }}, descOpen ? 'Show less' : modWording('posting.full-description', 'Full description'));
    const facts = [[modWording('posting.role', 'Role'), b.role || b.team || p.title], [modWording('posting.location', 'Location'), p.location || b.location],
      [modWording('posting.start', 'Start'), b.start || b.term], [modWording('posting.pay', 'Pay'), payValue(p)]];
    const job = modWording('posting.the-job', 'The job'), required = modWording('posting.required', 'Required');
    return h('div', {class: 'posting-content stack'},
      h('dl', {class: 'job-facts'}, facts.map(([key, value]) => [h('dt', null, key), h('dd', null, value || 'Not stated')])),
      h('div', {class: 'posting-links'}, safeUrl(b.apply_url || p.url) ? extLink(b.apply_url || p.url, modWording('posting.open-link', 'Open link') + ' ↗') : null,
        descToggle),
      ...(descOpen ? [fullDescription(p, fold)] : arr(b.responsibilities).length || arr(b.requirements).length ? [
        h('section', {class: 'posting-section'}, h('h2', null, job), arr(b.responsibilities).length ? bullets(arr(b.responsibilities).slice(0, 5)) : h('p', {class: 'muted'}, 'See the full description.')),
        h('section', {class: 'posting-section'}, h('h2', null, required), arr(b.requirements).length ? bullets(arr(b.requirements).slice(0, 6)) : h('p', {class: 'muted'}, 'See the full description.'))]
        : [h('p', {class: 'muted small'}, 'The duties and requirements are in the full description.')]));
  }

  // ---------- the posting's full description ----------
  // The stored text is often a whole scraped page: site navigation, cookie banners, "Apply now", then the job, then
  // footer links; or one run-together paragraph from a flattened page. It is cleaned conservatively and drawn as real
  // headings, lists and paragraphs, built from DOM nodes (stored HTML is read through an inert DOMParser document and
  // only its text and structure are kept). A page with no job text left shows only the link to the posting.
  const DESC_CHROME = new RegExp('^(?:' + [
    'skip to [a-z ]+', 'start of main content', 'apply(?: now| for this job| on company site)?', 'easy apply', 'save(?: job)?',
    'sign in', 'sign up', 'log ?in', 'share(?: this job)?', 'back to (?:jobs|search|results)', 'show (?:more|less|\\d+ more)',
    '(?:…|\\.\\.\\.) ?more', 'see more', 'read more', 'report job', 'decline', 'accept(?: all)?(?: cookies)?', 'deny ?accept', 'reject all',
    'cookie (?:policy|settings|preferences)', 'privacy notice', 'manage cookies', '.{0,80} page is loaded', 'jobs powered by.*',
    '.{0,60} home page', 'search(?: for jobs)?', 'careers(?: page)?', 'english', 'job details', 'full job description', 'about the job',
    'job description:?', 'description', 'my career', 'messages unread count \\d+', '\\d+ notifications?', 'employers / post job',
    'promoted by hirer.*', 'use ai to assess how you fit', 'show match details', 'tailor my resume', 'help me stand out',
    'retry premium', 'for business', 'notifications', 'messaging', 'network', 'home', 'me', 'more', 'jobs', 'company reviews',
    'find salaries', 'new update', '[·•|\\-–—\\s]*', '\\d{1,3}', '[\\p{Extended_Pictographic}\\s]+'].join('|') + ')$', 'iu');
  // Lines dropped even from a clean description: page buttons that leaked into it.
  const DESC_BUTTONS = /^(?:skip to [a-z ]+|apply(?: now| for this job| on company site)?|easy apply|show (?:more|less)|(?:…|\.\.\.) ?more|see more)$/i;
  const DESC_COOKIE = /\b(?:uses? cookies|use of cookies|cookie policy|we use cookies)\b/i;
  const DESC_START = /^(?:about the job|full job description|job description:?|description|job details)$/i;
  const DESC_END = /^(?:report job|set alert for similar jobs|(?:…|\.\.\.) ?more|similar jobs(?: \(\d+\))?|related jobs|more jobs|follow us|privacy and data|jobs powered by.*|looking for talent\?|about the company|recruitment process & tips|hiring lab|©.*)$/i;
  const DESC_HEADS = ['about the job', 'about the role', 'about the team', 'about the position', 'about you', 'about us', 'who we are', 'company overview',
    'overview', 'position overview', 'role overview', 'job summary', 'summary', 'the opportunity', 'the role', 'responsibilities', 'key responsibilities',
    'key job responsibilities', 'job responsibilities', "what you'll do", 'what you will do', "what you'll be doing", 'what you will be doing',
    'what you could work on', "what you'll work on", 'your role', 'your impact', 'qualifications', 'basic qualifications', 'minimum qualifications',
    'preferred qualifications', 'required qualifications', 'desired qualifications', 'additional qualifications', 'requirements', 'required skills',
    'preferred skills', 'desired skills', 'required specific experience', 'desired specific experience', 'preferred experience', 'required experience', "what we're looking for", 'what we are looking for',
    'what we need to see', 'ways to stand out from the crowd', 'who you are', 'you might be a good fit if', 'nice to have', 'nice to haves', 'bonus points',
    'bonus', 'benefits', 'perks', 'perks and benefits', 'compensation', 'pay', 'salary', 'why join us', 'why us', 'internship details',
    'additional information', 'job description summary', 'job description', 'duties/responsibilities', 'duties and responsibilities', 'equal opportunity', 'a day in the life', 'about the team', 'how we work', 'the team', 'education', 'skills', 'location'];
  const DESC_LISTY = /responsibilit|qualification|requirement|skills|experience|looking for|need to see|stand out|you are|good fit|nice to|bonus|benefits|perks|what you|work on|your role/i;
  const descWords = text => (String(text).match(/[\p{L}\p{N}][\p{L}\p{N}'’-]*/gu) || []).length;
  const isHeadLine = line => {
    const t = line.trim().replace(/:$/, '');
    if (!t || t.length > 60 || /[.!?,;]$/.test(t) || descWords(t) > 8 || !/^[\p{Lu}\p{N}]/u.test(t)) return false;
    return DESC_HEADS.includes(t.toLowerCase().replace(/[’]/g, "'")) || /:$/.test(line.trim()) || /^[\p{Lu}\p{N}\s&/,'’()-]{4,}$/u.test(t)
      || /^About\s\S/.test(t) && descWords(t) <= 6;
  };
  // Stored HTML: block structure and text only, through an inert document (no scripts, no loads), never innerHTML.
  function descFromHtml(raw) {
    const doc = new DOMParser().parseFromString(String(raw), 'text/html');
    const lines = [];
    const walk = node => {
      for (const child of node.childNodes) {
        if (child.nodeType === Node.TEXT_NODE) { const t = child.textContent.replace(/\s+/g, ' '); if (t.trim()) lines.push((lines.pop() ?? '') + t); continue; }
        if (child.nodeType !== Node.ELEMENT_NODE || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|SVG|IFRAME|BUTTON|NAV|FOOTER|HEADER|FORM)$/.test(child.tagName)) continue;
        const tag = child.tagName;
        if (tag === 'BR') { lines.push(''); continue; }
        const block = /^(P|DIV|SECTION|ARTICLE|UL|OL|LI|H[1-6]|TR|BLOCKQUOTE|PRE|TABLE)$/.test(tag);
        if (!block) { walk(child); continue; }
        lines.push('', tag === 'LI' ? '- ' : /^H[1-6]$/.test(tag) ? '### ' : '');
        walk(child);
        lines.push('');
      }
    };
    walk(doc.body);
    return lines.map(l => l.replace(/^(- |### )\s+/, '$1').trimEnd()).join('\n').replace(/^(?:- |### )$/gm, '');
  }
  // A flattened page: one long line with headings inside it. Break before a known heading that follows a sentence,
  // or a Title Case one of three words or more. Short generic words (Location, Pay) stay inline labels.
  const DESC_INLINE_HEADS = DESC_HEADS.filter(x => x.includes(' ') || ['responsibilities', 'qualifications', 'requirements', 'benefits', 'perks'].includes(x));
  function splitRunTogether(line) {
    if (line.length < 400) return [line];
    const heads = [...DESC_INLINE_HEADS].sort((a, b) => b.length - a.length).map(x => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/'/g, "['’]"));
    const re = new RegExp(`(^|\\s+)(${heads.join('|')}):?\\s+(?=[\\p{Lu}\\p{N}])`, 'giu');
    const parts = [];
    let last = 0, m;
    while ((m = re.exec(line))) {
      const before = line.slice(0, m.index).trimEnd(), words = m[2].split(/\s+/);
      const titled = words.length >= 3 && words.every(w => /^[\p{Lu}\p{N}]/u.test(w) || ['a', 'an', 'the', 'to', 'of', 'for', 'on', 'in', 'we', 'you'].includes(w));
      if (before && !/[.!?:)”"]$/.test(before) && !titled) continue;
      const at = m.index + m[1].length;
      if (at > last) parts.push(line.slice(last, at).trim());
      parts.push('### ' + m[2].replace(/^\p{Ll}/u, c => c.toUpperCase()));
      last = m.index + m[0].length;
    }
    parts.push(line.slice(last).trim());
    return parts.filter(Boolean);
  }
  const ABBREV = /\b(?:Ph\.D|M\.S|B\.S|B\.A|M\.A|U\.S|U\.K|e\.g|i\.e|etc|vs|Inc|Ltd|Co|Jr|Sr|Dr|Mr|Ms|No|approx)\.$/i;
  function sentences(text) {
    const out = [];
    let cur = '';
    for (const piece of text.split(/(?<=[.!?])\s+(?=[\p{Lu}\p{N}(“"])/u)) {
      cur = cur ? cur + ' ' + piece : piece;
      if (!ABBREV.test(cur)) { out.push(cur); cur = ''; }
    }
    if (cur) out.push(cur);
    return out;
  }
  function descriptionBlocks(raw) {
    let text = String(raw ?? '');
    if (/<\/?(?:p|div|ul|ol|li|br|h[1-6]|strong|b|em|span)\b[^>]*>/i.test(text)) text = descFromHtml(text);
    let lines = mdText(text).replace(/\u00a0/g, ' ').replace(/\t/g, ' ').split('\n').map(l => l.replace(/\s+$/, ''));
    // A scraped page: keep what lies between the page's own "About the job"-style start and its footer.
    const chromeAt = lines.slice(0, 60).findIndex(l => DESC_CHROME.test(l.trim()) && l.trim() && !DESC_START.test(l.trim()));
    const scraped = chromeAt >= 0 || lines.some(l => DESC_COOKIE.test(l) && l.length < 400);
    if (scraped) {
      const start = lines.findIndex((l, i) => i < lines.length * 0.6 && DESC_START.test(l.trim()));
      if (start >= 0) lines = lines.slice(start + 1);
      // The footer starts at its first marker after the job text has begun (some 60 words in).
      let words = 0;
      const end = lines.findIndex(l => (words += descWords(l)) > 60 && DESC_END.test(l.trim()));
      if (end >= 0) lines = lines.slice(0, end);
    }
    lines = lines.filter(l => !(scraped ? DESC_CHROME : DESC_BUTTONS).test(l.trim()) && !(DESC_COOKIE.test(l) && l.length < 400)).flatMap(l => splitRunTogether(l.trim()));
    // Navigation left at either end: a run of short label lines (Home, Network, Jobs...) before or after the text.
    const shortLine = l => !l || (descWords(l) <= 5 && !/[$€£]/.test(l) && !/[.!?:]$/.test(l) && !/^(?:[-*•·▪◦–]|\d+[.)])\s/.test(l) && !isHeadLine(l));
    const trimEnds = () => {
      let a = 0; while (a < lines.length && shortLine(lines[a])) a++;
      let b = lines.length; while (b > a && shortLine(lines[b - 1])) b--;
      lines = lines.slice(a, b);
    };
    if (scraped) trimEnds();
    // Blocks: a heading, a list (marked bullets, or plain short lines under a list-type heading), or a paragraph.
    const blocks = [];
    let list = null, lastHead = '';
    const push = b => { list = null; blocks.push(b); };
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (!line) { continue; }
      let m;
      if ((m = line.match(/^#{1,6}\s+(.*)$/)) || isHeadLine(line) && (lines[i + 1] !== undefined)) {
        const t = (m ? m[1] : line).replace(/:$/, '').replace(/^\*\*(.*)\*\*$/, '$1').trim();
        if (t) { push({type: 'h', text: t}); lastHead = t; }
        continue;
      }
      if ((m = line.match(/^(?:[-*+•·▪◦–]|\d{1,3}[.)])\s+(.*)$/))) {
        if (!list) { list = {type: 'ul', items: []}; blocks.push(list); }
        list.items.push(m[1].trim()); continue;
      }
      // Plain lines straight under a list-type heading, one item per line, read as a list.
      const afterHead = blocks.at(-1)?.type === 'h';
      const nextPlain = lines[i + 1] && !isHeadLine(lines[i + 1]) && !/^#/.test(lines[i + 1]);
      if (DESC_LISTY.test(lastHead) && line.length < 320 && (list?.plain || afterHead && nextPlain)) {
        if (!list) { list = {type: 'ul', items: [], plain: true}; blocks.push(list); }
        list.items.push(line); continue;
      }
      // A run-together list under a list-type heading: one sentence per item.
      if (DESC_LISTY.test(lastHead) && afterHead && line.length >= 320) {
        // The list ends where the closing notes (equal opportunity, pay range, accommodations) begin.
        const items = sentences(line), stop = items.findIndex(t => /equal opportunity|discriminat|accommodation|inclusive culture|(?:pay|salary) range|starting pay|fair chance|los angeles county/i.test(t));
        const listed = stop < 0 ? items : items.slice(0, stop);
        if (listed.length >= 3) { push({type: 'ul', items: listed}); if (stop >= 0) push({type: 'p', text: items.slice(stop).join(' ')}); continue; }
      }
      // A wall of text reads as paragraphs of three sentences.
      if (line.length > 700) {
        const parts = sentences(line);
        for (let k = 0; k < parts.length; k += 3) push({type: 'p', text: parts.slice(k, k + 3).join(' ')});
        continue;
      }
      push({type: 'p', text: line});
    }
    // A heading with nothing under it is dropped.
    const out = blocks.filter((b, i) => b.type !== 'h' || (blocks[i + 1] && blocks[i + 1].type !== 'h'));
    const boilerplate = /artificial intelligence \(AI\) tools|equal opportunity|cookies|privacy/i;
    const content = out.filter(b => b.type !== 'h').reduce((n, b) => n + (b.type === 'p' ? (boilerplate.test(b.text) && b.text.length < 700 ? 0 : descWords(b.text))
      : b.items.reduce((k, t) => k + descWords(t), 0)), 0);
    return {blocks: out, clean: content > 0 && (!scraped || content >= 60)};
  }
  function descriptionView(p) {
    const b = p.posting || {};
    const url = safeUrl(b.apply_url || p.url);
    const openLink = () => url ? extLink(url, 'Open the posting ↗') : h('span', {class: 'muted'}, 'The posting text was not saved.');
    if (str(b.description)) {
      const {blocks, clean} = descriptionBlocks(b.description);
      if (clean) return blocks.map(block => block.type === 'h' ? h('h3', null, block.text) :
        block.type === 'ul' ? h('ul', null, block.items.map(t => h('li', null, ...mdInline(t)))) : h('p', null, ...mdInline(block.text)));
    }
    return [h('p', {class: 'desc-missing'}, openLink())];
  }

  function fullDescription(p, fold) {
    return h('section', {class: 'posting-section full-description', 'aria-label': 'Full description'}, descriptionView(p),
      h('button', {type: 'button', class: 'btn link small', onclick: fold}, 'Show less'));
  }

  function postingHeader(p) {
    const a = p.application;
    let state = '', text = '', link = null;
    if (a) {
      state = applicationGroup(p) === 'active' ? 'reply' : applicationGroup(p) === 'closed' ? 'new' : 'sent';
      // One plain line per stage (U14); internal history entries never show here.
      const sent = `Sent${a.submitted_at ? ' ' + dayOf(a.submitted_at) : ''}`;
      text = state === 'new' ? `${a.label}${a.last_activity_at ? ' · ' + dayOf(a.last_activity_at) : ''}` :
        a.sent && a.state === 'submitted' ? sent + (a.confirmation_received || p.submission?.confirmed_at ? ' · confirmation received' : '') : sent + ' · ' + a.label;
      if (a.viewed && !a.reply && state === 'sent') text += ' · viewed';
      if (['submitting', 'unconfirmed'].includes(a.state)) { state = 'filling'; text = a.label; }
      link = h('a', {href: previewHash(p.id)}, 'What was sent');
      if (a.reply) {
        // U14 reply stage: "Reply 20 Dec: interview request", with the email and what was sent.
        if (state === 'sent') state = 'reply';
        const day = dayOf(a.reply.at || a.reply.date);
        text = `Reply${day ? ' ' + day : ''}: ${noDash(a.reply.subject || 'email received')}`;
        link = h('span', {class: 'stage-links'}, h('button', {type: 'button', class: 'btn link', onclick: () => showEmail(p, a.reply)}, 'Open email'),
          h('a', {href: previewHash(p.id)}, 'What was sent'));
      }
    } else if (p.status === 'ready') {
      state = ACTION_OF(p) === 'hold' ? 'filling' : 'waiting';
      text = readyToSend(p) ? 'Ready for your review' : ACTION_OF(p) === 'answer' ? 'Waiting on your answer' : 'Your agent is checking this application';
      link = h('a', {href: !readyToSend(p) && ACTION_OF(p) === 'answer' ? '#/questions' : previewHash(p.id)}, !readyToSend(p) && ACTION_OF(p) === 'answer' ? 'Answer' : 'Review');
    } else if (['approved', 'tailored'].includes(p.status)) { state = 'filling'; text = 'Filling the application'; }
    if (!a && p.status !== 'ready') {
      const open = pendingQuestions().filter(q => (q.posting_id || q.applies_to?.posting_id) === p.id && !sentNotApplied(q)).length;
      if (open) {
        state = 'waiting'; text = `Waiting on you: ${open} ${open === 1 ? 'question' : 'questions'}`;
        link = h('a', {href: '#/questions'}, 'Answer');
      }
    }
    return h('div', {class: 'posting-heading'}, h('div', {class: 'd-company'}, p.company), h('h1', {class: 'd-title'}, p.title),
      text ? h('div', {class: `posting-stage stage-${state}`}, h('span', {class: 'grow'}, text), link) : null);
  }

  function payLine(p) {
    const raw = str(p.posting && p.posting.pay);
    if (!raw) return null;
    const n = payOf(p);
    return h('div', { class: 'payline' },
      h('div', { class: 'line' }, icon('cash'), n ? h('span', { class: 'num strong', 'aria-label': payLabel(n) }, payParts(n)) : raw),
      n ? h('div', { class: 'note' }, `Posting says: ${raw}`) : null);
  }

  function imageGrid(images) {
    const items = images.map((x) => ({ rel: 'data/postings/' + str(x.file), caption: str(x.caption), source_url: x.source_url, source: str(x.source), relevance: str(x.relevance) }));
    return h('div', { class: `images ${images.length === 1 ? 'one' : ''}` }, items.map((it, i) =>
      h('button', { type: 'button', class: 'imgcard', 'aria-label': it.caption || `Company image ${i + 1}`, onclick: () => openViewer(items, i) },
        h('div', { class: 'frame' }, remoteImg(it.rel, '', '')),
        it.caption ? h('div', { class: 'cap' }, it.caption) : null)));
  }

  function aiLabel(text) { return h('div', { class: 'ai-label' }, icon('cpu'), noDash(text)); }
  const pendingCard = (t) => h('div', { class: 'card muted' }, t);

  function summaryCard(s) {
    const reasons = arr(s.fit_reasons), flags = arr(s.flags);
    const fit = s.fit in FIT_RANK ? s.fit : null;
    return h('div', { class: 'card' },
      aiLabel(str(s.label) || 'AI-generated summary'),
      str(s.text) ? h('p', null, firstSentences(s.text.trim(), 3)) : null,
      fit || reasons.length ? h('div', { class: 'chips' }, fitBadge(fit), reasons.map((r) => h('span', { class: 'chip wrap' }, r))) : null,
      flags.length ? h('div', { class: 'chips' }, flags.map((f) => h('span', { class: 'chip wrap flag' }, /^F-?1/.test(f) ? icon('flag') : null, f))) : null,
      s.model ? h('div', { class: 'tiny faint' }, `model ${s.model}` + (s.generated_at ? ` · ${s.generated_at}` : '')) : null);
  }

  function companyCard(c, company) {
    const facts = [c.hq && `HQ ${c.hq}`, c.size && `size ${c.size}`, c.ats && `ATS ${c.ats}`].filter(Boolean);
    const links = arr(c.sources);
    if (str(c.careers_url) && !links.includes(c.careers_url)) links.push(c.careers_url);
    const recent = arr(c.recent), people = arr(c.people);
    const more = facts.length || recent.length || people.length || links.length;
    const site = safeUrl(c.website);
    return h('div', { class: 'card' },
      aiLabel(str(c.label) || 'AI-researched'),
      site ? h('div', { class: 'line website' }, icon('globe'), extLink(site)) : null,
      str(c.what_they_do) ? h('p', null, c.what_they_do) : null,
      str(c.robotics_work) ? h('p', null, c.robotics_work) : null,
      more ? h('details', null, h('summary', null, `More about ${company}`, icon('chevron', 'chev')),
        h('div', { class: 'inside' },
          facts.length ? h('div', { class: 'small muted' }, facts.join(' · ')) : null,
          recent.length ? [h('div', { class: 'sub-head' }, 'Recent'), bullets(recent)] : null,
          people.length ? [h('div', { class: 'sub-head' }, 'People'), bullets(people)] : null,
          links.length ? [h('div', { class: 'sub-head' }, 'Sources'), h('div', { class: 'linklist' }, links.map((u) => extLink(u)))] : null)) : null);
  }

  function postingCard(p) {
    const b = p.posting;
    let inside;
    if (b && typeof b === 'object') {
      const facts = [b.term && `Term ${b.term}`, b.duration, b.degree && `Degree ${b.degree}`, b.deadline ? `Deadline ${b.deadline}` : 'Deadline not stated', b.team].filter((x) => typeof x === 'string' && x);
      inside = [
        h('div', { class: 'small muted' }, facts.join(' · ')),
        h('div', { class: 'full-description' }, descriptionView(p)),
        h('div', { class: 'sub-head' }, 'Work authorization'),
        str(b.work_authorization) ? h('blockquote', { class: 'quote' }, `“${b.work_authorization}”`) : h('div', { class: 'muted' }, 'Posting says nothing.'),
        str(b.pay) ? [h('div', { class: 'sub-head' }, 'Pay'), h('div', null, b.pay)] : null,
        b.fetched_at ? h('div', { class: 'tiny faint' }, `fetched ${b.fetched_at}`) : null,
      ];
    } else {
      inside = [h('div', { class: 'muted' }, 'Posting text not fetched yet.')];
    }
    const orig = safeUrl((b && b.apply_url) || p.url);
    return h('div', { class: 'card' }, h('details', { open: '' },
      h('summary', null, icon('doc', 'inline-icon'), 'Job description', icon('chevron', 'chev')),
      h('div', { class: 'inside' }, inside,
        orig ? h('a', { href: orig, target: '_blank', rel: 'noopener noreferrer', class: 'small' }, 'Open the original posting ', icon('external')) : null)));
  }

  const MATERIAL_ROWS = [
    ['resume_pdf', 'Resume (PDF)'], ['figure_png', 'Figure (PNG)'], ['clip_mp4', 'Clip (MP4)'],
    ['cover_letter_md', 'Cover letter'], ['form_answers_md', 'Form answers'],
  ];
  const APPLY_ROWS = [
    ['form_screenshot', 'Filled form (screenshot)'], ['form_questions_md', 'Form questions'], ['form_fill_json', 'Form fill (JSON)'],
    ['confirmation_png', 'Confirmation page'], ['confirmation_txt', 'Confirmation text'],
  ];

  function materialsCard(p) {
    const m = (p.materials && typeof p.materials === 'object') ? p.materials : {};
    const rows = MATERIAL_ROWS.map(([k, n]) => [n, str(m[k])]).concat(APPLY_ROWS.filter(([k]) => str(m[k])).map(([k, n]) => [n, str(m[k])]));
    return h('div', { class: 'card' }, h('h2', null, 'Materials'), h('div', null, rows.map(([name, rel]) => materialRow(p, name, rel))));
  }

  function materialRow(p, name, rel, filename) {
    if (!rel) return h('div', { class: 'mat' }, h('span', { class: 'name' }, name), h('span', { class: 'small faint' }, 'not yet generated'));
    const key = p.id + '|' + rel;
    const box = h('div', { class: 'preview', hidden: !S.previews.get(key) });
    const toggle = h('button', { type: 'button', class: 'btn small', 'aria-expanded': String(!!S.previews.get(key)) }, icon('eye'), S.previews.get(key) ? 'Hide' : 'Preview');
    const fill = () => { box.replaceChildren(h('div', { class: 'small muted', style: 'padding:12px' }, 'Loading…')); fillPreview(box, rel, name); };
    toggle.addEventListener('click', () => {
      const open = !S.previews.get(key);
      S.previews.set(key, open);
      box.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));
      toggle.replaceChildren(icon('eye'), open ? 'Hide' : 'Preview');
      if (open) fill();
    });
    if (S.previews.get(key)) fill();
    const file = filename || rel.split('/').pop();
    return h('div', { class: 'mat' },
      h('span', { class: 'name' }, name, h('span', { class: 'file' }, file)),
      toggle,
      h('button', { type: 'button', class: 'btn small', onclick: () => openBlob(rel, false) }, icon('external'), 'Open'),
      h('button', { type: 'button', class: 'btn small', 'aria-label': `Download ${file}`, onclick: () => openBlob(rel, true, file) }, icon('download')),
      box);
  }

  async function openBlob(rel, download, filename) {
    try {
      const f = await fetchFile(rel, true);
      const a = h('a', { href: f.url, target: '_blank', rel: 'noopener' });
      if (download) a.setAttribute('download', filename || rel.split('/').pop());
      document.body.append(a);
      a.click();
      a.remove();
    } catch (e) { toast(`Could not open ${rel.split('/').pop()}: ${e.message}`, 'error'); }
  }

  async function fillPreview(box, rel, title) {
    const ext = (rel.split('.').pop() || '').toLowerCase();
    try {
      const f = await fetchFile(rel, true);
      let el;
      if (ext === 'pdf') el = h('iframe', { src: f.url, title });
      else if (['png', 'jpg', 'jpeg', 'gif', 'webp'].includes(ext)) {
        el = h('img', { src: f.url, alt: title, style: 'cursor:zoom-in' });
        el.addEventListener('click', () => openViewer([{ rel, caption: title }], 0, { tall: true, title }));
      } else if (['mp4', 'mov', 'm4v', 'webm'].includes(ext)) el = h('video', { src: f.url, controls: true, preload: 'metadata' });
      else if (['md', 'markdown'].includes(ext)) el = renderMarkdown(await f.blob.text());
      else if (ext === 'json') {
        let t = await f.blob.text();
        try { t = JSON.stringify(JSON.parse(t), null, 2); } catch { /* show as is */ }
        el = h('div', { class: 'txt' }, t);
      } else if (['txt', 'yml', 'yaml', 'csv', 'log', 'tex'].includes(ext)) el = h('div', { class: 'txt' }, await f.blob.text());
      else el = h('div', { class: 'small muted', style: 'padding:12px' }, 'No inline preview for this file type. Use Open or Download.');
      box.replaceChildren(el);
    } catch (e) {
      box.replaceChildren(h('div', { class: 'warn-line', style: 'padding:12px' }, icon('alert'), `Could not load the file: ${e.message}`));
    }
  }

  function historyCard(items) {
    return h('div', { class: 'card' }, h('h2', null, 'History'),
      h('div', { class: 'history' }, items.map((it) => [h('span', { class: 'at' }, (it && it.at) || ''), h('span', { class: 'ev' }, (it && it.event) || '')])));
  }

  // ---------- review card (port of ApplicationReview.swift) ----------
  function showsReview(p) {
    if (p.status === 'ready') return true;
    const m = p.materials || {};
    return sectionOf(p.status) === 'applied' && !!(m.confirmation_png || m.confirmation_txt || p.submission);
  }
  const reviewKey = (p) => [p.status, (p.ruling || {}).submit_approved_at || '', (p.materials || {}).form_fill_json || '', (p.materials || {}).confirmation_txt || ''].join('|');

  function reviewFor(p) {
    const key = reviewKey(p);
    const cur = S.reviews.get(p.id);
    if (cur && cur.key === key) return cur.data;
    const entry = { key, data: null };
    S.reviews.set(p.id, entry);
    loadReview(p).then((data) => {
      if (S.reviews.get(p.id) !== entry) return;
      entry.data = data;
      if (isPostingTab(S.route.tab) && S.route.id === p.id) render({ detail: true });
    });
    return null;
  }

  async function loadReview(p) {
    const r = { fill: null, gate: null, questions: [], confirmationText: null, reviewText: null, error: null, boxes: null };
    const m = p.materials || {};
    if (p.status === 'ready') {
      try { r.fill = await api(`/postings/${encodeURIComponent(p.id)}/fill`); } catch (e) { r.error = e.message; }
      // The per-box review (tools/review.py); 404 until the session runs `review.py build`.
      try { r.boxes = await api(`/postings/${encodeURIComponent(p.id)}/review`); } catch (e) { if (e.status !== 404) r.boxesError = e.message; }
      try { r.gate = await api(`/postings/${encodeURIComponent(p.id)}/approve-submit`); } catch { r.gate = localGate(p, r.fill); }
      if (str(m.form_questions_md)) { try { r.questions = parseFormQuestions(await fileText(m.form_questions_md)); } catch { /* additional */ } }
      if (str(m.review_txt)) { try { r.reviewText = (await fileText(m.review_txt)).trim(); } catch { /* additional */ } }
    }
    if (str(m.confirmation_txt)) { try { r.confirmationText = (await fileText(m.confirmation_txt)).trim(); } catch { /* additional */ } }
    return r;
  }

  const needsUser = (row) => String((row && row.status) || '').includes('needs user');
  const fillRows = (fill) => (fill && Array.isArray(fill.rows) ? fill.rows.filter((x) => x && typeof x === 'object') : []);

  function localGate(p, fill) {
    const missing = [];
    if (p.status !== 'ready') missing.push(`status is '${p.status}', must be 'ready'`);
    if ((p.ruling || {}).decision !== 'approved') missing.push('the posting is not approved');
    if (fill) {
      if (fill.dry_run) missing.push('the form was only filled as a rehearsal (--dry-run)');
      const nu = fillRows(fill).filter(needsUser);
      if (nu.length) missing.push(`${nu.length} field(s) still need the user: ` + nu.map((x) => `"${x.label || '?'}"`).join('; '));
    } else missing.push('no form_fill.json yet');
    return { allowed: !missing.length, missing };
  }

  function approval(p, review) {
    const at = (p.ruling || {}).submit_approved_at;
    if (at && ACTION_OF(p) !== 'hold') {                    // a comment after the approval holds it
      const filled = review && review.fill && review.fill.filled_at;
      if (!(filled && at < filled)) return { kind: 'approved', at, by: (p.ruling || {}).submit_approved_by };
    }
    if (!review || !review.gate) return { kind: 'loading' };
    const missing = Array.isArray(review.gate.missing) ? review.gate.missing : [];
    const sm = review.boxes && review.boxes.summary;
    if (sm && !sm.all_approved) {
      return { kind: 'blocked', reason: `${sm.approved} of ${sm.total} boxes approved` + (sm.blocked ? `, ${sm.blocked} flagged block` : ''), missing };
    }
    if (review.gate.allowed) return { kind: 'allowed' };
    return { kind: 'blocked', reason: missing.length ? missing[0] + (missing.length > 1 ? ` (+${missing.length - 1} more)` : '') : 'The server refused the approval.', missing };
  }

  function parseFormQuestions(md) {
    const out = [];
    let cur = null, body = [];
    const flush = () => { if (cur != null) { const a = body.join('\n').trim(); out.push({ question: cur, answer: a || null }); } };
    for (const line of md.split(/\r?\n/)) {
      if (line.startsWith('### ')) { flush(); cur = line.slice(4).trim(); body = []; }
      else if (cur != null) { const t = line.trim(); if (t.startsWith('<!--') && t.endsWith('-->')) continue; body.push(line); }
    }
    flush();
    return out;
  }

  function sourceText(row) {
    if (needsUser(row)) return row.question ? 'answer in questions file' : 'needs user';
    const s = str(row.source);
    if (!s) return 'none';
    const i = s.indexOf(': ');
    if (i < 0) return s;
    const key = s.slice(i + 2).split('.').pop() || '';
    return `${s.slice(0, i)} · ${key.replace(/_/g, ' ')}`;
  }

  function fieldValue(row) {
    if (needsUser(row)) return h('span', { class: 'warn' }, '● ', row.value != null && row.value !== '' ? String(row.value) : 'needs you');
    let v = row.value;
    if (typeof v === 'boolean') v = v ? 'Yes' : 'No';
    if (v == null || v === '') return h('span', { class: 'faint' }, 'blank');
    v = String(v);
    if (row.type === 'file') v = v.split('/').pop();
    return [v, row.verified ? h('span', { class: 'ok', title: 'verified on the page', 'aria-label': 'verified on the page' }, ' ✓') : null];
  }

  function reviewCard(p, review) {
    const m = p.materials || {};
    const card = h('div', { class: 'card' });
    if (p.status === 'ready') {
      const r = p.ruling || {};
      card.append(h('h2', { class: 'hstack' }, icon('doc', 'inline-icon'), 'Review application'),
        h('p', { class: 'small muted' }, 'Your agent filled the form and stopped before Submit. Check it, then approve the submit below.'));
      if (r.submit_approved_at) card.append(h('div', { class: 'ok-line' }, icon('seal'), `Submit approved ${stamp(r.submit_approved_at)}` + (r.submit_approved_by ? ` by ${r.submit_approved_by}` : '')));
      const shotRel = str(m.form_screenshot) || (review && review.fill && str(review.fill.screenshot));
      if (shotRel) {
        card.append(h('button', { type: 'button', class: 'shot', 'aria-label': 'Filled form, open full size', onclick: () => openViewer([{ rel: shotRel, caption: 'Filled form: Submit not pressed' }], 0, { tall: true, fresh: true, title: 'Filled form' }) },
          remoteImg(shotRel, '', '', true), h('span', { class: 'badge' }, 'Full size')),
        h('div', { class: 'small muted' }, 'Filled form: Submit not pressed'));
      }
      // Multi-step forms: every step as filled (the last is the review page), so the whole application can be seen.
      const steps = (Array.isArray(m.application_steps) ? m.application_steps : []).map(str).filter(Boolean);
      if (steps.length) {
        const names = ((review && review.fill && review.fill.steps) || []).map((s) => str(s && s.name));
        const items = steps.map((rel, i) => ({ rel, caption: `Step ${i + 1} of ${steps.length}` + (names[i] ? `: ${names[i]}` : '') }));
        card.append(h('div', { class: 'hstack', style: 'margin:6px 0 10px' },
          h('button', { type: 'button', class: 'btn', onclick: () => openViewer(items, 0, { tall: true, fresh: true, title: 'Application steps' }) },
            `View every step (${steps.length})`),
          h('span', { class: 'small muted' }, 'each page of the application as filled; the last is the site\'s review page')));
      }
      if (review && review.reviewText) {
        card.append(h('details', null, h('summary', null, 'Review page text (what will be sent)', icon('chevron', 'chev')),
          h('div', { class: 'inside' }, h('div', { class: 'txt mono small muted pre' }, review.reviewText))));
      }
      if (!review) card.append(h('div', { class: 'small muted' }, 'Loading the field list…'));
      else if (review.boxes) card.append(boxesSection(p, review));
      else {
        if (review.boxesError) card.append(h('div', { class: 'warn-line' }, icon('alert'), `Could not load the box review: ${review.boxesError}`));
        if (review.fill) {
          const f = review.fill;
          const meta = [f.filled_at && `filled ${stamp(f.filled_at)}`, f.submit_control && f.submit_control.text && `stops before “${f.submit_control.text}”`].filter(Boolean);
          if (meta.length) card.append(h('div', { class: 'small muted' }, meta.join(' · ')));
          if (f.dry_run) card.append(h('div', { class: 'warn-line' }, icon('alert'), 'Rehearsal fill (--dry-run). Run apply for real before approving.'));
          const rows = fillRows(f);
          const nu = rows.filter(needsUser).length;
          card.append(h('div', { class: 'hstack' }, h('h2', null, 'Fields'), h('span', { class: 'grow' }),
            h('span', { class: nu ? 'small warn' : 'small muted' }, nu ? `${nu} of ${rows.length} need you` : `${rows.length} filled`)),
          h('table', { class: 'fields' },
            h('thead', null, h('tr', null, h('th', null, 'Field'), h('th', null, 'Value'), h('th', null, 'Source'))),
            h('tbody', null, rows.map((row) => h('tr', { class: needsUser(row) ? 'needs' : '' },
              h('td', { class: 'label' }, row.label || 'Field'), h('td', null, fieldValue(row)), h('td', { class: 'src' }, sourceText(row)))))));
        } else if (review.error) card.append(h('div', { class: 'warn-line' }, icon('alert'), `Could not load the field list: ${review.error}`));
        else card.append(h('div', { class: 'small muted' }, 'No form_fill.json for this posting yet.'));
        if (review.questions.length) {
          card.append(h('h2', null, 'Questions on the form'), h('div', null, review.questions.map((q) => h('div', { style: 'margin:6px 0 10px' },
            h('div', { style: 'font-weight:500' }, q.question),
            q.answer ? h('div', { class: 'muted pre' }, q.answer) : h('div', { class: 'small warn' }, 'Not answered yet: write it in form_questions.md on the server.')))));
        }
      }
    } else {
      const s = p.submission || {};
      card.append(h('h2', { class: 'hstack' }, icon('plane', 'inline-icon'), 'Application submitted'));
      const when = s.confirmed_at || s.submitted_at || s.clicked_at;
      if (when) card.append(h('div', { class: 'small muted' }, `Submitted by your agent ${stamp(when)}`));
      const line = str(s.confirmation) || str(s.confirmation_text);
      if (line) card.append(h('blockquote', { class: 'quote' }, `“${line}”`));
      if (str(m.confirmation_png)) {
        card.append(h('button', { type: 'button', class: 'shot', 'aria-label': 'Confirmation page, open full size', onclick: () => openViewer([{ rel: m.confirmation_png, caption: 'Confirmation page' }], 0, { tall: true, fresh: true, title: 'Confirmation' }) },
          remoteImg(m.confirmation_png, '', '', true), h('span', { class: 'badge' }, 'Full size')));
      }
      if (review && review.confirmationText) {
        card.append(h('details', null, h('summary', null, 'Confirmation page text', icon('chevron', 'chev')),
          h('div', { class: 'inside' }, h('div', { class: 'txt mono small muted pre' }, review.confirmationText))));
      }
    }
    return card;
  }

  // ---------- per-box review (review.json, tools/review.py) ----------
  const SEVERITY = { block: 'Block', warn: 'Warning', info: 'Note' };
  const STATE = { pending: 'Pending', approved: 'Approved', commented: 'Commented' };
  const activeBlocks = (b) => (Array.isArray(b.flags) ? b.flags : []).filter((f) => f && f.severity === 'block' && !f.stale);

  function boxesSection(p, review) {
    const rv = review.boxes;
    const boxes = Array.isArray(rv.boxes) ? rv.boxes.filter((b) => b && typeof b.key === 'string') : [];
    const sm = rv.summary || { total: boxes.length, approved: boxes.filter((b) => b.state === 'approved').length, blocked: 0 };
    const pct = sm.total ? Math.round((100 * sm.approved) / sm.total) : 0;
    const wrap = h('div', { class: 'boxes' },
      h('div', { class: 'hstack' }, h('h2', null, 'Review every box'), h('span', { class: 'grow' }),
        h('span', { class: sm.all_approved ? 'small ok' : 'small muted', id: 'box-count' }, `${sm.approved} of ${sm.total} boxes approved`)),
      h('span', { class: 'meter', 'aria-hidden': 'true' }, meterFill(pct)),
      h('p', { class: 'small muted' }, 'Approve each value, or comment on it. A comment goes to your agent, who fixes it and shows the box again. Approve submit opens once every box is approved.'));
    if (review.fill && review.fill.dry_run) wrap.append(h('div', { class: 'warn-line' }, icon('alert'), 'Rehearsal fill (--dry-run). Run apply for real before approving.'));
    for (const b of boxes) wrap.append(boxView(p, b));
    return wrap;
  }

  function boxView(p, b) {
    const st = STATE[b.state] ? b.state : 'pending';
    const flags = (Array.isArray(b.flags) ? b.flags : []).filter((f) => f && SEVERITY[f.severity]);
    const blocks = activeBlocks(b).length;
    const comments = (Array.isArray(b.comments) ? b.comments : []).filter((c) => c && str(c.text));
    let value = b.value == null ? '' : String(b.value);
    return h('div', { class: `rbox ${st}`, id: `box-${b.key}` },
      h('div', { class: 'rbox-head' },
        h('span', { class: 'rbox-label' }, b.label || 'Field'), h('span', { class: 'grow' }),
        h('span', { class: `chip state-${st}` }, st === 'approved' ? icon('check') : st === 'commented' ? icon('bubble') : null, STATE[st])),
      h('div', { class: 'chips' }, h('span', { class: 'chip' }, b.kind === 'answer' ? 'Custom answer' : 'Field'),
        b.kind !== 'answer' && str(b.source) ? h('span', { class: 'chip' }, sourceText(b)) : null,
        b.required ? h('span', { class: 'chip' }, 'required') : null),
      h('div', { class: 'rbox-value pre' }, value || h('span', { class: 'faint' }, b.kind === 'answer' ? 'Not drafted yet' : 'blank')),
      flags.length ? h('ul', { class: 'rflags' }, flags.map((f) => h('li', { class: `rflag ${f.severity}${f.stale ? ' stale' : ''}` },
        icon(f.severity === 'info' ? 'question' : 'alert'),
        h('span', null, h('b', null, `${SEVERITY[f.severity]}: `), noDash(f.text || ''),
          h('span', { class: 'faint' }, ` (${f.by === 'career' ? 'career check' : 'reviewer'}${f.stale ? ', on an earlier value' : ''})`))))) : null,
      comments.length ? h('div', { class: 'rcomments' }, comments.map((c) => h('div', { class: `rcomment${c.by === 'phone' || c.by === 'web' ? ' mine' : ''}` },
        h('div', { class: 'small muted' }, `${c.by === 'phone' || c.by === 'web' ? 'You' : 'Agent'} · ${stamp(c.at)}`),
        h('div', { class: 'pre' }, c.text)))) : null,
      h('div', { class: 'btn-row rbox-actions' },
        h('button', { type: 'button', class: 'btn small', onclick: () => commentBox(p, b) }, icon('bubble'), 'Comment'),
        h('button', { type: 'button', class: 'btn small primary', disabled: st === 'approved' || blocks > 0 || S.busy,
          title: blocks ? 'Flagged block: comment, and your agent fixes it or clears the flag' : null, onclick: () => approveBox(p, b) },
          icon('check'), st === 'approved' ? 'Approved' : 'Approve')));
  }

  async function afterBoxAction(p, rv) {
    // A box change can move the posting between Ready to submit, Needs your answer and On hold: fetch it again.
    api(`/postings/${encodeURIComponent(p.id)}`).then((rec) => { upsertPosting(rec); render({ list: true }); }).catch(() => {});
    const entry = S.reviews.get(p.id);
    if (entry && entry.data) {
      entry.data.boxes = rv;
      try { entry.data.gate = await api(`/postings/${encodeURIComponent(p.id)}/approve-submit`); } catch { /* keep the last gate */ }
    }
    render({ detail: true });
  }

  async function approveBox(p, b) {
    S.busy = true;
    try {
      const rv = await api(`/postings/${encodeURIComponent(p.id)}/review/${encodeURIComponent(b.key)}/approve`,
        { method: 'POST', body: { by: BY, seen: b.value_changed_at || null } });
      await afterBoxAction(p, rv);
    } catch (e) {
      toast(e.message, 'error', 7000);
      S.reviews.delete(p.id);
      render({ detail: true });
    } finally { S.busy = false; }
  }

  async function commentBox(p, b) {
    const res = await ask({ title: `Comment on "${b.label}"`, message: 'Your agent reads it, applies it, and shows the box again.',
      field: { multiline: true, required: true, placeholder: 'What should change?' }, confirm: 'Send comment' });
    if (!res.ok || !res.value) return;
    try {
      const rv = await api(`/postings/${encodeURIComponent(p.id)}/review/${encodeURIComponent(b.key)}/comment`,
        { method: 'POST', body: { text: res.value, by: BY } });
      toast('Comment sent to your agent');
      await afterBoxAction(p, rv);
    } catch (e) { toast(e.message, 'error', 7000); }
  }

  // ---------- action bar ----------
  function actionBar(p, review) {
    const bar = h('div', { class: 'actionbar' });
    const inner = h('div', { class: 'inner' });
    bar.append(inner);
    const st = p.status;
    if (['new', 'enriched', 'approved', 'skipped'].includes(st)) {
      inner.append(h('div', { class: 'btns' },
        h('button', { type: 'button', class: 'btn danger', 'data-key': 's', disabled: st === 'skipped', onclick: () => rule(p, 'skipped') }, icon('x'), 'Skip ', kbd('s')),
        h('button', { type: 'button', class: 'btn primary', 'data-key': 'a', disabled: st === 'approved', onclick: () => rule(p, 'approved') }, icon('check'), 'Approve ', kbd('a'))));
    } else if (st === 'ready') {
      const a = approval(p, review);
      if (a.kind === 'blocked') inner.append(h('div', { class: 'warn-line gate', title: a.missing.join('\n') }, icon('alert'), a.reason));
      if (a.kind === 'approved') inner.append(h('div', { class: 'ok-line gate' }, icon('seal'), `Approved ${stamp(a.at)}: your agent will submit`));
      inner.append(h('div', { class: 'btns' },
        h('button', { type: 'button', class: 'btn', title: 'For an application you submitted yourself, outside your agent', onclick: () => confirmApplied(p, true) }, 'Confirm applied'),
        // The submit is approved only at the end of the Application preview, after every field.
        h('a', { class: 'btn primary', 'data-key': 'a', href: previewHash(p.id) },
          icon('eye'), a.kind === 'approved' ? 'Submit approved' : 'Review and submit')));
    } else if (st === 'tailored') {
      inner.append(h('div', { class: 'btns' }, h('button', { type: 'button', class: 'btn primary', onclick: () => confirmApplied(p, false) }, icon('plane'), 'Confirm applied')));
    } else {
      inner.append(h('div', { class: 'status' }, `Status: ${st}`));
    }
    return bar;
  }

  async function rule(p, decision) {
    const skip = decision === 'skipped';
    const res = await ask({
      title: skip ? 'Skip posting' : 'Approve posting',
      message: skip ? 'The reason is stored in the record so your agent stops surfacing similar postings.' : 'additional note. It goes into ruling.reason; the tailoring step reads it.',
      field: { placeholder: skip ? 'Why skip? One line.' : 'Note for the tailoring step (additional)', required: skip },
      confirm: skip ? 'Skip' : 'Approve', danger: skip,
    });
    if (!res.ok) return;
    const inToday = S.route.tab === 'today' && S.route.id === p.id;
    try {
      const rec = await api(`/postings/${encodeURIComponent(p.id)}/ruling`, { method: 'POST', body: { decision, reason: res.value || null, by: BY } });
      upsertPosting(rec);
      toast(skip ? `Skipped: ${p.title}` : `Approved: ${p.title}`);
      // Clearing a batch: open the next open item, so the batch is worked through without going back to the list.
      if (inToday && S.route.id === p.id) {
        const next = nextOpenAfter(p.id);
        if (next) { render({ data: true }); return go(todayHash(next)); }
        if (todayItems().length) toast('Batch cleared. Ask your agent for the next batch.');
      }
      render({ data: true });
      return true;
    } catch (e) { toast(e.message, 'error'); }
  }

  async function confirmApplied(p, ready) {
    const res = await ask({
      title: 'Mark as applied?',
      message: ready ? 'Only for an application you already submitted yourself. Your agent will not press Submit.' : 'Only do this after the application is actually submitted on the company site.',
      confirm: 'Confirm applied',
    });
    if (!res.ok) return;
    try {
      upsertPosting(await api(`/postings/${encodeURIComponent(p.id)}/applied`, { method: 'POST', body: { by: BY } }));
      toast('Marked as applied');
      render({ data: true });
    } catch (e) { toast(e.message, 'error'); }
  }

  // Only the Application preview calls this, from its button at the end of the form.
  async function approveSubmit(p, doc) {
    const res = await ask({ title: `Submit ${p.title} at ${p.company}?`, message: "I'll submit it and tell you.", confirm: 'Approve submit' });
    if (!res.ok) return;
    S.busy = true;
    try {
      S.request = await api(`/postings/${encodeURIComponent(p.id)}/approve-submit`, { method: 'POST', body: {
        by: BY, from: 'preview', fill_digest: doc.fill_digest, seen: doc.seen } });
      S.reviews.delete(p.id);
      toast(`Request ${S.request.request_id}: ${S.request.state}`);
      refreshAll({quiet: true});
    } catch (e) {
      const missing = e.data && Array.isArray(e.data.missing) && e.data.missing.length ? e.data.missing.join('; ') : e.message;
      toast(`Not approved: ${missing}`, 'error', 9000);
      S.reviews.delete(p.id);
    } finally {
      S.busy = false;
      render({ data: true, detail: true });
    }
  }

  // ---------- questions ----------
  // A question is one thread. Records with `thread` carry the conversation; older records
  // are read as a chain (`follow_up_of` / `superseded_by`) plus their `events`, so both shapes render the same way.
  const TOPICS = [
    ['application', 'Applications', 'plane'], ['profile', 'Profile', 'person'], ['site', 'Website', 'globe'],
    ['github', 'GitHub', 'code'], ['referral', 'Referrals', 'people'], ['other', 'Other', 'question'],
  ];
  const topicOf = (q) => TOPICS.find((t) => t[0] === q.topic) || TOPICS[5];
  const KIND_ICON = { multiselect: 'list', choice: 'list', yesno: 'checkCircle', text: 'bubble', confirm: 'seal' };
  const kindOf = (q) => (q && q.kind in KIND_ICON ? q.kind : 'text');
  const answeredByComment = (q) => q.needs_reading === true && q.answer == null;

  // Merged follow-ups are hidden. The server leaves `merged_into` records out of the list and names them in the
  // thread's `merged_from`; until a pair is merged, an original whose follow-up is still listed stands for it.
  function mergedInto(q) {
    const t = str(q.merged_into);
    if (t && t !== q.id) return t;
    if (q.superseded_by && q.superseded_by !== q.id && S.qById.has(q.superseded_by)) return q.superseded_by;
    return null;
  }
  // The record an id stands for: a merged id resolves through `merged_from`, then along the chain to the visible end.
  function displayId(id) {
    let cur = id;
    if (!S.qById.has(cur)) {
      const holder = S.questions.find((q) => Array.isArray(q.merged_from) && q.merged_from.includes(cur));
      if (holder) cur = holder.id;
    }
    for (let i = 0; i < 20; i++) {
      const q = S.qById.get(cur);
      const next = q && mergedInto(q);
      if (!next || !S.qById.has(next)) return cur;
      cur = next;
    }
    return cur;
  }
  const visibleQuestions = () => S.questions.filter((q) => !mergedInto(q));

  // Follow-up contexts written before threads quote the earlier question and the reply; the thread shows both already.
  const stripEcho = (ctx) => (ctx ? ctx.replace(/^Earlier question:[\s\S]*?You said:\s*“[\s\S]*?”\s*/, '').trim() || null : null);

  function userTurnsOf(q) {
    const out = [];
    if (Array.isArray(q.events) && q.events.length) {
      for (const e of q.events) {
        if (!e || (e.answer == null && !str(e.note))) continue;
        out.push({ role: 'user', at: e.at, by: e.by, answer: e.answer == null ? null : String(e.answer), note: str(e.note) });
      }
    } else {
      const notes = Array.isArray(q.notes) ? q.notes.filter((n) => n && str(n.text)) : [];
      for (const n of notes) out.push({ role: 'user', at: n.at, by: n.by, answer: n.with_answer || null, note: n.text });
      if (q.answer != null && !notes.some((n) => n.with_answer === q.answer)) {
        out.push({ role: 'user', at: q.answered_at, by: q.answered_by, answer: String(q.answer), note: null });
      }
      if (!notes.length && q.answer == null && str(q.note)) out.push({ role: 'user', at: q.note_at, by: q.note_by, answer: null, note: q.note });
    }
    if (q.status === 'dismissed') out.push({ role: 'system', at: q.dismissed_at, text: 'Dismissed' });
    return out.sort((a, b) => String(a.at || '').localeCompare(String(b.at || '')));
  }

  // {target, turns, latestAsk}: `target` is the record answers go to and whose status counts. A record that still
  // points at an unmerged original (`follow_up_of`) shows that original's turns first.
  function conversation(q, depth = 0) {
    let turns;
    if (Array.isArray(q.thread) && q.thread.length) {
      turns = q.thread.filter((t) => t && typeof t === 'object').map((t) => {
        if (t.role === 'ask') return { role: 'ask', at: t.at, by: t.by, text: str(t.text) || '', kind: t.kind || q.kind, options: t.options, context: str(t.context), title: str(t.title), command: str(t.command) };
        if (t.role === 'user') {
          const answer = t.answer == null ? null : String(t.answer);
          const note = str(t.note) || str(t.text);
          return { role: 'user', at: t.at, by: t.by, answer, note: note && note !== answer ? note : (answer == null ? note : null) };
        }
        return { role: 'system', at: t.at, text: str(t.text) || String(t.role || '') };
      });
      if (q.status === 'dismissed' && !turns.some((t) => t.role === 'system')) turns.push({ role: 'system', at: q.dismissed_at, text: 'Dismissed' });
    } else {
      turns = [askOf(q, false), ...userTurnsOf(q)];
    }
    const orig = q.follow_up_of && depth < 10 && S.qById.get(q.follow_up_of);
    if (orig && orig.id !== q.id && !(Array.isArray(q.merged_from) && q.merged_from.includes(orig.id))) {
      const first = turns.find((t) => t.role === 'ask');
      if (first) { first.context = stripEcho(first.context); if (!first.title) first.title = q.title; }
      turns = conversation(orig, depth + 1).turns.concat(turns);
    }
    const asks = turns.filter((t) => t.role === 'ask');
    return { target: q, turns, latestAsk: asks[asks.length - 1] || askOf(q, false) };
  }
  function askOf(rec, followUp) {
    return { role: 'ask', at: rec.asked_at, by: rec.by, text: rec.question || '', kind: rec.kind, options: rec.options,
      context: followUp ? stripEcho(str(rec.context)) : str(rec.context), title: followUp ? rec.title : null, command: str(rec.command) };
  }

  function whoAsked(by) {
    if (by === 'career') return 'Your agent';
    if (by === 'session' || !str(by)) return 'A session';
    return by.startsWith('agent:') ? 'Agent ' + by.slice(6) : by;
  }
  const fmtClock = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' });
  function turnTime(iso) {
    const d = new Date(iso);
    if (!iso || isNaN(d)) return '';
    return dayStart(d).getTime() === dayStart(new Date()).getTime() ? fmtClock.format(d) : fmtStamp.format(d);
  }
  const via = (by) => (by === 'web' ? 'web' : by === 'phone' ? 'phone' : by === 'session' ? 'a session' : str(by) || '');

  function renderQuestionList(pane) {
    const state = loadState('questions', 'questions');
    if (state) return pane.replaceChildren(state);
    const hidden = questionsShownAsRows();
    const shown = visibleQuestions();
    const open = shown.filter((q) => q.status === 'open' && !hidden.has(q.id));
    const closed = shown.filter((q) => q.status !== 'open');
    const filled = readyList(S.postings);
    const out = answerSection(filled.filter(p => !p.review_summary?.questions?.length));
    if (!shown.length && !filled.length) {
      out.push(h('div', { class: 'empty' }, h('div', { class: 'big' }, 'No questions'), 'Nothing from your agent is waiting on you.'));
    } else if (!open.length && !S.postings.some(waitsOnUser)) {
      out.push(h('div', { class: 'card muted hstack', style: 'margin-top:12px' }, icon('checkCircle', 'inline-icon'), 'Nothing is waiting on you.'));
    }
    const groups = new Map();
    for (const q of open) {
      const pid = q.posting_id || q.applies_to?.posting_id;
      const key = pid || topicOf(q)[0];
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(q);
    }
    for (const [key, rows] of groups) {
      const posting = S.byId.get(key);
      const title = posting ? `${posting.company}: ${posting.title}` : topicOf(rows[0])[1];
      const details = h('details', { class: 'group question-group', open: S.qFold.get(key) === true || rows.some(q => q.id === S.route.id),
        ontoggle: event => S.qFold.set(key, event.currentTarget.open) },
        h('summary', null, `${title} · ${rows.length}`), rows.map(q => questionRow(q, false)));
      out.push(details);
    }
    out.push(...submitAndHoldSections(filled));
    const answers = h('div');
    out.push(h('details', null, h('summary', {onclick:async()=>{
      try {
        const rows=await api('/answers');
        answers.replaceChildren(...rows.map(row=>{
          const input=h('input',{value:row.value,'aria-label':row.name || 'Saved answer'});
          const scope=h('select',{'aria-label':'Answer scope'},['person','country','employer','application'].map(value=>h('option',{value,selected:value===(row.scope || 'application')},value)));
          const meaning=h('input',{value:row.meaning || row.name || '', 'aria-label':'Answer meaning'});
          const error=h('p',{class:'warn'});
          return h('section',null,h('h3',null,row.name || 'Saved answer'),h('label',null,'Scope',scope),h('label',null,'Meaning',meaning),input,
            h('button',{type:'button',class:'btn',onclick:async()=>{
              try {const saved=await api('/answers/'+row.id,{method:'POST',body:{value:input.value,scope:scope.value,meaning:meaning.value,by:BY}});Object.assign(row,saved);scope.value=saved.scope;meaning.value=saved.meaning;error.textContent='Saved. Resume an active application to use the change.';}catch(e){error.textContent=e.message;}
            }},'Save answer'),h('button',{type:'button',class:'btn',onclick:()=>{input.value='Ask me every time';}},'Ask me every time'),error);
        }));
      }catch(e){answers.textContent=e.message;}
    }},'Saved answers'),answers));

    if (closed.length) {
      const toggle = h('button', { type: 'button', class: 'company answered-toggle', 'aria-expanded': String(S.showAnswered),
        onclick: () => { S.showAnswered = !S.showAnswered; renderQuestionList(pane); markCurrent(pane); const t = $('.answered-toggle', pane); if (t) t.focus(); },
      }, icon('tray', 'inline-icon'), h('span', { class: 'name' }, `Answered · ${closed.length}`), icon('chevron', 'chev'));
      out.push(h('div', { class: 'sec-head' }, ''), h('div', { class: 'group' }, toggle, S.showAnswered ? closed.map((q) => questionRow(q, true)) : null));
    }
    if (S.lastRefreshed) out.push(h('div', { class: 'sec-foot' }, `Updated ${fmtTime.format(S.lastRefreshed)} · press r to refresh`));
    pane.replaceChildren(...out);
  }

  function companyOfQuestion(q) {
    const p = S.byId.get(q.posting_id || q.applies_to?.posting_id);
    return p?.company || (isSignIn(q) ? 'Sign-ins' : 'Your search');
  }
  function pendingQuestions() {
    const rows = visibleQuestions().filter(q => (q.status === 'open' || q.status === 'answered' && q.apply_error && !q.applied) && !submitTarget(q));
    for (const p of S.postings) {
      for (const field of p.review_summary?.flagged_fields || []) {
        if (rows.some(q => (q.posting_id || q.applies_to?.posting_id) === p.id &&
          (q.applies_to?.form_question === field.name || reviewBoxOf(q)?.key === field.key))) continue;
        rows.push({id: `review-${p.id}-${field.key}`, posting_id: p.id, status: 'open', kind: 'confirm',
          title: field.label, question: field.label, context: String(field.value ?? ''), review_field: field,
          applies_to: {review_box: {posting_id: p.id, key: field.key}}});
      }
    }
    return rows;
  }
  function questionContext(q) {
    const lines = (str(q.context) || '').split('\n');
    const pid = q.posting_id || q.applies_to?.posting_id, p = S.byId.get(pid);
    if (p && lines.at(-1)?.startsWith('In the app: ') && lines.at(-1).endsWith('/web/#/posting/' + pid)) {
      lines.pop();
      if (lines.at(-1) === 'Posting: ' + (p.apply_url || p.posting?.apply_url || p.url || p.posting?.url)) lines.pop();
    }
    return lines.join('\n').trim();
  }
  function proposedAnswer(q) {
    if (q.apply_error && q.status === 'answered') return q.kind === 'confirm' && q.answer === 'Confirmed' ? str(q.context) : str(q.answer);
    if (q.status !== 'open') return null;
    return q.kind === 'confirm' && !q.applies_to?.human_step ? str(q.context) : str(q.proposed_answer || q.draft_answer);
  }
  // The turns before the current ask, when he has replied at least once: empty for a question asked only once.
  function earlierTurns(q) {
    const turns = conversation(q).turns, last = turns.map(t => t.role).lastIndexOf('ask');
    const before = last > 0 ? turns.slice(0, last) : [];
    return before.some(t => t.role === 'user') ? before : [];
  }
  function markedAnswer(q) {
    const d = draftOf(q.id), ask = conversation(q).latestAsk;
    if (d.rewrite) return null;
    if (q.review_field) return d.answered !== undefined ? d.answered.trim() || null : d.approve ? 'Confirmed' : null;
    // A pick counts only while its option is still on screen: when the agent re-asks with new options, a draft
    // pick of a vanished option is dropped, so Send carries the note alone instead of an answer the server refuses.
    const kind = kindOf(ask), offered = kind === 'yesno' ? ['Yes', 'No'] : arr(ask?.options);
    if (['choice', 'yesno'].includes(kind)) {
      if (d.choice != null && !offered.includes(d.choice)) d.choice = null;
      return d.choice || null;
    }
    if (kind === 'multiselect') {
      d.selections = (d.selections || []).filter(option => offered.includes(option));
      return d.selections.length ? d.selections.join('; ') : null;
    }
    if (d.answered !== undefined) return d.answered.trim() || null;
    return proposedAnswer(q) ? (q.kind === 'confirm' ? 'Confirmed' : proposedAnswer(q)) : null;
  }
  // Long agent text stays short by default (U9); Show all opens it in place.
  // A draft carried over from the old review boxes keeps its reviewer's note (career_import.agent_note): one short
  // muted line under the draft, its first sentence, with More for the rest.
  function reviewerNote(q) {
    const full = (str(q.career_import?.agent_note) || '').replace(/^warn:\s*/i, '').trim();
    if (!full) return null;
    const firstLine = full.split('\n')[0], first = firstLine.match(/^.*?[.!?](?=\s|$)/)?.[0] || firstLine;
    const text = h('span', {class: 'reviewer-note-text'}, first);
    const line = h('p', {class: 'small muted reviewer-note'}, text);
    if (first === full && first.length <= 90) return line;
    const more = h('button', {type: 'button', class: 'btn link small', 'aria-expanded': 'false', onclick: () => {
      const open = more.getAttribute('aria-expanded') !== 'true';
      text.textContent = open ? full : first; line.classList.toggle('open', open);
      more.setAttribute('aria-expanded', String(open)); more.textContent = open ? 'Less' : 'More';
    }}, 'More');
    line.append(more);
    return line;
  }
  function longText(text, cls) {
    const body = h('div', {class: cls}, text);
    const plain = typeof text === 'string' ? text : text.textContent;
    if (plain.length <= 280 && plain.split('\n').length <= 5 && (typeof text === 'string' || text.children.length <= 4)) return body;
    body.classList.add('clamped');
    const more = h('button', {type: 'button', class: 'btn link small show-all', 'aria-expanded': 'false', onclick: () => {
      const open = body.classList.toggle('clamped') === false;
      more.textContent = open ? 'Show less' : 'Show all'; more.setAttribute('aria-expanded', String(open));
    }}, 'Show all');
    return h('div', {class: 'long-text'}, body, more);
  }
  function awaitingAgent(q) {
    if (q.status !== 'answered' || q.needs_reading !== true) return false;
    const last = conversation(q).turns.at(-1);
    return !last || last.role === 'user';
  }
  // The job an item belongs to, linked to its posting: "Intern Software Engineer · Wilmington, MA (on-site)".
  function jobLine(p, q) {
    const job = q?.job || {};
    const place = job.location || str(p.location) || str(p.posting?.location);
    const where = place ? place + (job.workplace && !/\(/.test(place) ? ` (${job.workplace})` : '') : null;
    return [p.title, where].filter(Boolean).join(' · ');
  }
  // A link to the actual job posting (its apply or posting page) in a new tab; plain text when none was saved.
  function postingLink(p, label, cls = null) {
    const url = safeUrl(p?.posting?.apply_url || p?.apply_url || p?.url);
    return url ? h('a', {class: cls, href: url, target: '_blank', rel: 'noopener noreferrer', title: 'Open the job posting'}, label, ' ↗')
      : h('span', {class: cls}, label);
  }
  // Sent answers that could not be applied yet: never shown as unanswered, kept at the bottom with Try again.
  const sentNotApplied = q => q.status === 'answered' && !!q.apply_error && !q.applied;
  function companyQuestionCard(company, rows, waiting = []) {
    rows = [...rows].sort((a, b) => cmp(a.posting_id || a.applies_to?.posting_id || '', b.posting_id || b.applies_to?.posting_id || ''));
    const unapplied = rows.filter(sentNotApplied);
    rows = rows.filter(q => !sentNotApplied(q));
    const pids = [...new Set([...rows, ...waiting, ...unapplied].map(q => q.posting_id || q.applies_to?.posting_id).filter(pid => S.byId.has(pid)))];
    const body = h('div', {class: 'company-questions'});
    const count = h('span', {class: 'small muted'}), status = h('p', {class: 'small', role: 'status'});
    const send = h('button', {type: 'button', class: 'btn primary company-send'}, 'Send');
    const marked = q => !!(markedAnswer(q) || draftOf(q.id).comment.trim() || draftOf(q.id).rewrite || draftOf(q.id).images?.length);
    const update = () => {
      const n = rows.filter(marked).length;
      count.textContent = `${n} of ${rows.length} marked`; send.disabled = !n || S.busy;
      for (const q of rows) body.querySelector(`[data-question-item="${q.id}"]`)?.classList.toggle('marked', marked(q));
    };
    let lastPosting = null;
    for (const q of rows) {
      const pid = q.posting_id || q.applies_to?.posting_id, p = S.byId.get(pid);
      if (pid !== lastPosting && p) body.append(postingLink(p, jobLine(p, q), 'application-label'));
      lastPosting = pid;
      const d = draftOf(q.id), ask = conversation(q).latestAsk, kind = kindOf(ask), proposed = proposedAnswer(q);
      const item = h('section', {class: 'question-item', 'data-question-item': q.id, 'data-review-field': q.review_field?.name});
      // A question the agent asked again keeps its history on the card, oldest first above the current ask: his
      // earlier notes and answers in full, the asks they replied to as their text only, so the options stay in view.
      const history = earlierTurns(q);
      if (history.length) {
        const replies = history.filter(t => t.role === 'user').length;
        item.append(h('details', {class: 'question-history', open: d.historyOpen !== false,
          ontoggle: event => { d.historyOpen = event.currentTarget.open; }},
          h('summary', {class: 'small muted'}, `Earlier in this thread · ${replies} ${replies === 1 ? 'reply' : 'replies'} from you`),
          h('div', {class: 'thread'}, history.map((t, i) => t.role === 'ask' ? askBubble(q, {...t, context: '', command: ''}, d, i, false)
            : t.role === 'user' ? userBubble(t) : h('div', {class: 'turn-sys'}, [t.text, turnTime(t.at)].filter(Boolean).join(' · '))))));
      }
      const label = h('div', {class: 'question-label'}, h('span', null, q.question || q.title));
      item.append(label);
      // The agent's context and proposal: a pick he confirms (U17), with the reason in one line.
      const hint = q.status === 'open' ? q.suggestion : null;
      if (hint?.context) item.append(h('p', {class: 'small muted suggestion-context'}, hint.context));
      if (hint?.reason && hint.value != null) item.append(h('p', {class: 'small muted suggestion-reason'},
        ['choice', 'yesno', 'multiselect'].includes(kind) ? `Suggested: ${hint.value}. ${hint.reason}` : hint.reason));
      // A drafted email reply says who receives it; Send on this card is the request to send it (Q20).
      const offer = q.applies_to?.followup;
      if (offer?.kind === 'reply') item.append(h('p', {class: 'small muted reply-to'},
        `To ${[...arr(offer.recipients?.to), ...arr(offer.recipients?.cc)].join(', ')} · ${offer.subject}`));
      // A reviewer flag reads: question, the flag, the draft, then Approve under the draft (mockup questions-v5).
      const approve = q.review_field ? h('button', {type: 'button', class: 'btn small', 'aria-pressed': String(!!d.approve), onclick: event => {
        d.approve = !d.approve; event.currentTarget.setAttribute('aria-pressed', String(d.approve)); update();
      }}, 'Approve') : null;
      if (q.review_field) item.append(...q.review_field.flags.map(flag => h('p', {class: 'small flag-note'}, flag.text || flag.message)));
      const human = !!q.applies_to?.human_step;
      if (questionContext(q) && !proposed && !human) item.append(longText(markdown(questionContext(q), {commands: true}), 'small'));
      if (human) {
        item.append(h('p', {class: 'small muted'}, q.context || 'Complete this step on the website, then mark it done here.'),
          ...(q.command ? [commandBlock(q.command)] : []),
          ...(/SIGN_IN|ACCOUNT/i.test(q.applies_to.human_step) ? [h('a', {class: 'btn small', href: '#/settings/signins', onclick: event => {
            const site = signInSite(q); if (site) { event.preventDefault(); openSignIn(site, event.currentTarget); }
          }}, 'Sign in')] : []),
          h('button', {type: 'button', class: 'btn small', 'aria-pressed': String(d.answered === 'Confirmed'), onclick: event => {
            d.answered = d.answered === 'Confirmed' ? '' : 'Confirmed';
            event.currentTarget.setAttribute('aria-pressed', String(d.answered === 'Confirmed')); update();
          }}, /SIGN_IN|ACCOUNT/i.test(q.applies_to.human_step) ? 'I have signed in' : 'I have completed this step'));
      } else if (['choice', 'yesno', 'multiselect'].includes(kind)) {
        const options = kind === 'yesno' ? ['Yes', 'No'] : arr(ask.options);
        const optionBox = h('div', {class: 'options'});
        const selected = option => kind === 'multiselect' ? (d.selections || []).includes(option) : d.choice === option;
        for (const option of options) optionBox.append(h('button', {type: 'button', class: 'opt', 'aria-pressed': String(selected(option)),
          onclick: () => {
            if (kind === 'multiselect') d.selections = selected(option) ? d.selections.filter(value => value !== option) : [...(d.selections || []), option];
            else d.choice = selected(option) ? null : option;
            [...optionBox.children].forEach((node, i) => node.setAttribute('aria-pressed', String(selected(options[i])))); update();
          }}, option));
        item.append(optionBox);
      } else {
        const field = h('div');
        // The draft itself is the edit target (round 4): a tap or click on the box opens it for typing, with the
        // caret at the end; Show all inside it still only unfolds. Untouched, the draft is what Send carries.
        const draw = () => {
          if (proposed && !d.editing) {
            const value = longText(d.rewrite ? 'Rewrite requested. Send to ask your agent.' : d.answered ?? proposed, 'question-value');
            if (!q.review_field || q.review_field.editable) {
              const open = event => {
                if (event.target.closest?.('.show-all, a') || getSelection()?.toString()) return;
                d.editing = true; d.editStart = d.answered ?? proposed; draw();
                const box = field.querySelector('textarea');
                if (box) { box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
              };
              field.replaceChildren(h('div', {class: 'draft-box', role: 'button', tabindex: '0', title: 'Tap to edit',
                'aria-label': `Edit your answer to ${q.question || q.title}`, onclick: open,
                onkeydown: event => { if ((event.key === 'Enter' || event.key === ' ') && event.target === event.currentTarget) { event.preventDefault(); open(event); } }},
                value, h('span', {class: 'draft-hint', 'aria-hidden': 'true'}, icon('pencil'))));
            } else field.replaceChildren(value);
          } else {
            const input = h('textarea', {rows: proposed ? 4 : 2, placeholder: 'Type your answer', 'aria-label': q.question || q.title});
            input.value = d.answered ?? proposed ?? '';
            input.addEventListener('input', () => { d.answered = input.value; d.rewrite = false; update(); });
            field.replaceChildren(input);
            if (proposed) field.append(h('div', {class: 'btn-row'},
              h('button', {type: 'button', class: 'btn small primary', onclick: () => {
                // Done on an unchanged draft leaves it as the agent's draft, so Send still approves it as is.
                if (input.value === proposed && d.editStart === proposed) delete d.answered; else d.answered = input.value;
                d.editing = false; draw(); update();
              }}, 'Done'),
              h('button', {type: 'button', class: 'btn small', onclick: () => { delete d.answered; d.rewrite = false; d.editing = false; draw(); update(); }}, 'Undo'),
              h('button', {type: 'button', class: 'btn small', onclick: () => { delete d.answered; d.rewrite = true; d.editing = false; draw(); update(); }}, 'Rewrite')));
          }
        };
        item.append(field); draw();
        const remark = reviewerNote(q);
        if (remark) item.append(remark);
      }
      if (approve) item.append(approve);
      const note = h('textarea', {class: 'question-note', rows: 2, placeholder: 'Add a note', 'aria-label': `Note for ${q.title}`, hidden: !d.comment && !d.noteOpen});
      note.value = d.comment;
      note.addEventListener('input', () => { d.comment = note.value; update(); });
      // Images ride with the note (the canvas plugin's drop handling): drop one anywhere on the item, paste it into
      // the note, or pick it. Each uploads at once; Send adds its saved path to the note the agent reads.
      const strip = h('div', {class: 'note-images'});
      const drawImages = () => strip.replaceChildren(...(d.images || []).map(image => h('figure', {class: 'note-image'},
        h('img', {src: image.url, alt: image.name}),
        h('figcaption', {class: 'small muted'}, image.error ? 'Upload failed' : image.path ? image.name : 'Uploading...'),
        h('button', {type: 'button', class: 'icon-btn', 'aria-label': `Remove ${image.name}`, onclick: () => {
          d.images = d.images.filter(other => other !== image); drawImages(); update();
        }}, '\u00d7'))));
      const addImages = files => {
        const images = [...files].filter(file => /^image\//.test(file.type));
        if (!images.length) return;
        note.hidden = false; d.noteOpen = true;
        for (const file of images) {
          const image = {name: file.name || 'pasted-image.png', url: URL.createObjectURL(file)};
          image.upload = fetch(`${API}/questions/${encodeURIComponent(q.id)}/media?filename=${encodeURIComponent(image.name)}`,
            {method: 'POST', headers: {Authorization: 'Bearer ' + S.token, 'Content-Type': file.type}, body: file})
            .then(async r => { const body = await r.json().catch(() => ({}));
              if (!r.ok) throw new Error(body.error || `HTTP ${r.status}`); Object.assign(image, body); })
            .catch(error => { image.error = error.message; toast(`${image.name}: ${error.message}`, 'error', 9000); })
            .finally(() => { drawImages(); update(); });
          d.images = [...(d.images || []), image];
        }
        drawImages(); update();
      };
      note.addEventListener('paste', event => {
        const files = [...(event.clipboardData?.files || [])];
        if (files.some(file => /^image\//.test(file.type))) { event.preventDefault(); addImages(files); }
      });
      item.addEventListener('dragover', event => { if (event.dataTransfer?.types?.includes('Files')) { event.preventDefault(); item.classList.add('drop-over'); } });
      item.addEventListener('dragleave', event => { if (!item.contains(event.relatedTarget)) item.classList.remove('drop-over'); });
      item.addEventListener('drop', event => { event.preventDefault(); item.classList.remove('drop-over'); addImages(event.dataTransfer?.files || []); });
      const picker = h('input', {type: 'file', accept: 'image/*', multiple: true, hidden: true, onchange: () => { addImages(picker.files); picker.value = ''; }});
      item.append(h('div', {class: 'note-actions'},
        h('button', {type: 'button', class: 'btn link small note-toggle', onclick: () => {
          note.hidden = !note.hidden; d.noteOpen = !note.hidden; if (!note.hidden) note.focus();
        }}, 'Add a note'),
        h('button', {type: 'button', class: 'btn link small note-toggle', title: 'Or drop or paste an image here', onclick: () => picker.click()}, 'Add image'),
        picker), note, strip);
      drawImages();
      body.append(item);
    }
    send.addEventListener('click', async () => {
      if (S.busy) return;
      await Promise.all(rows.flatMap(q => (draftOf(q.id).images || []).map(image => image.upload)));
      const selected = rows.filter(marked).map(q => ({q, answer: markedAnswer(q), note: [draftOf(q.id).comment.trim(),
        draftOf(q.id).rewrite ? 'Please rewrite this answer.' : '',
        ...(draftOf(q.id).images || []).filter(image => image.path).map(image => `Image: ${image.path}`)].filter(Boolean).join('\n')}));
      if (!selected.length) return;
      S.busy = true; update();
      body.querySelectorAll('input, textarea, button').forEach(node => { node.disabled = true; });
      const errors = [];
      let followup = null;
      for (const {q, answer, note} of selected) {
        try {
          if (q.review_field) {
            const p = S.byId.get(q.posting_id), field = q.review_field;
            if (answer) {
              const edit = draftOf(q.id).answered !== undefined;
              await api(`/postings/${encodeURIComponent(p.id)}/review/${encodeURIComponent(field.key)}/${edit ? 'edit' : 'approve'}`,
                {method: 'POST', body: {by: BY, ...(edit ? {text: answer} : {seen: field.seen})}});
            }
            if (note) chatMerge([await api('/chat', {method: 'POST', body: {by: BY, text: note, posting_id: p.id, field_name: field.name}})]);
            upsertPosting(await api(`/postings/${encodeURIComponent(p.id)}`));
          } else {
            const saved = await api(`/questions/${encodeURIComponent(q.id)}/answer`, {method: 'POST', body: {by: BY, ...(answer ? {answer} : {note_only: true}), ...(note ? {note} : {})}});
            upsertQuestion(saved);
            if (saved.apply_error) throw new Error(saved.apply_error);
            if (saved.followup?.delivery) followup = saved.followup;
          }
          S.drafts.delete(q.id);
        } catch (error) { errors.push(`${q.title}: ${error.message}`); }
      }
      S.busy = false;
      render({data: true, detail: true});
      if (errors.length) toast(errors.join('\n'), 'error', 9000);
      else if (followup) {
        const d = followup.delivery;
        toast(d.ok ? (followup.kind === 'reply' ? 'Approved. Your agent sends the reply now.' : 'Approved. Your agent has it now.') :
          d.error?.message || 'Approved. Your agent has not been told yet.', d.ok ? undefined : 'error', 9000);
      } else toast('Sent');
      refreshAll({quiet: true});
    });
    // Sent items move out of the way: notes waiting for the agent's reply, and answers not applied yet, fold into one
    // line at the bottom of the card.
    if (waiting.length || unapplied.length) {
      const parts = [waiting.length ? `${waiting.length} waiting for the agent` : null,
        unapplied.length ? `${unapplied.length} sent, not applied yet` : null].filter(Boolean);
      const sent = h('details', {class: 'sent-items'}, h('summary', {class: 'small muted'}, parts.join(' · ')));
      for (const q of waiting) sent.append(h('div', {class: 'sent-item', 'data-sent-item': q.id},
        h('span', null, q.question || q.title), h('p', {class: 'small muted'}, 'Waiting for the agent’s reply'),
        h('a', {class: 'small', href: questionHash(q.id)}, 'View conversation')));
      for (const q of unapplied) {
        // His answer stays editable here (Aldrin, 2026-12-13): tap it to change it, then Try again sends the box's text.
        const answer = h('textarea', {class: 'unapplied-answer', rows: 1, 'aria-label': `Your answer: ${q.question || q.title}`});
        answer.value = String(q.answer ?? '');
        const retry = h('button', {type: 'button', class: 'btn link small', onclick: async () => {
          const text = answer.value.trim();
          if (!text) { toast('Enter an answer, or add a note to ask your agent.', 'error', 6000); return; }
          retry.disabled = true; answer.disabled = true;
          try { const saved = await api(`/questions/${encodeURIComponent(q.id)}/answer`, {method: 'POST', body: {by: BY, answer: text}});
            upsertQuestion(saved); if (saved.apply_error) toast(`Not applied yet: ${saved.apply_error}`, 'error', 9000); else toast('Applied');
            render({data: true, detail: true});
          } catch (error) { toast(error.message, 'error', 9000); retry.disabled = false; answer.disabled = false; }
        }}, 'Try again');
        answer.addEventListener('input', () => { retry.textContent = answer.value.trim() === String(q.answer ?? '').trim() ? 'Try again' : 'Send change'; });
        sent.append(h('div', {class: 'sent-item', 'data-sent-item': q.id}, h('span', null, q.question || q.title),
          h('label', {class: 'small'}, 'You answered: ', answer), h('p', {class: 'small muted'}, `Not applied yet: ${q.apply_error}`), retry));
      }
      body.append(sent);
    }
    update();
    // The company name opens the job posting on its own site when the card is about one application.
    const name = pids.length === 1 ? postingLink(S.byId.get(pids[0]), company) : company;
    if (!rows.length) return h('section', {class: 'company-card waiting-only'}, h('header', {class: 'hstack'}, h('h3', {class: 'grow'}, name)), body);
    return h('section', {class: 'company-card'}, h('header', {class: 'hstack'}, h('h3', {class: 'grow'}, name), count), body, status, send);
  }
  const waitingHeading = n => { const label = modWording('questions.waiting', 'Waiting on you');
    return h('h2', {class: 'section-heading'}, n ? `${label} · ${n} ${n === 1 ? 'company' : 'companies'}` : label); };
  function renderCompanyQuestions(pane, onlyCompany = null) {
    const state = loadState('questions', 'questions') || loadState('postings', 'your applications');
    if (state) return pane.replaceChildren(pageTitle(modWording('questions.title', 'Questions')), state);
    const news = arrivals('questions', [...S.postings.filter(readyToSend).map(p => 'ready:' + p.id), ...pendingQuestions().map(q => q.id)]);
    const ready = S.postings.filter(p => readyToSend(p) && !news.held('ready:' + p.id));   // in one tap only held applications are still here
    const groups = new Map();
    for (const q of pendingQuestions()) {
      if (news.held(q.id)) continue;
      const company = companyOfQuestion(q);
      if (onlyCompany && onlyCompany !== company) continue;
      if (!groups.has(company)) groups.set(company, []);
      groups.get(company).push(q);
    }
    const readyLabel = modWording('questions.ready', 'Ready to send');
    const readySection = h('section', {class: 'ready-section'}, h('h2', null, ready.length ? `${readyLabel} · ${ready.length}` : readyLabel));
    if (ready.length) {
      const selected = new Set(ready.map(p => p.id));
      const button = h('button', {type: 'button', class: 'btn primary'}, `Send ${selected.size}`);
      const preview = h('div');
      const review = () => { preview.replaceChildren(dailyReviewPanel([...selected])); };
      readySection.append(...ready.map(p => h('div', {class: 'ready-row'}, h('input', {type: 'checkbox', checked: true,
        'aria-label': `Select ${p.title}`, onchange: event => {
          if (event.target.checked) selected.add(p.id); else selected.delete(p.id);
          button.disabled = !selected.size; button.textContent = `Send ${selected.size}`; preview.replaceChildren();
        }}), h('a', {class: 'grow', href: postingHash(p.id)}, `${p.company} · ${p.title}`), h('a', {href: previewHash(p.id)}, 'Review'))));
      // Show every selected application's exact current preview before approval.
      button.addEventListener('click', () => { review(); preview.querySelector('button')?.click(); });
      readySection.append(button, preview);
    } else readySection.append(h('p', {class: 'muted small'}, 'Applications ready for your final review appear here.'));
    const waiting = new Map();
    for (const q of visibleQuestions().filter(awaitingAgent)) {
      const company = companyOfQuestion(q);
      if (onlyCompany && onlyCompany !== company) continue;
      if (!groups.has(company)) groups.set(company, []);
      if (!waiting.has(company)) waiting.set(company, []);
      waiting.get(company).push(q);
    }
    // A company whose items are all sent (waiting for the agent, or not applied yet) sorts below those that need him.
    const companiesNeedingFirst = map => [...map].map((entry, i) => [entry, i])
      .sort(([[, a], i], [[, b], j]) => Number(!a.some(q => !sentNotApplied(q))) - Number(!b.some(q => !sentNotApplied(q))) || i - j)
      .map(([entry]) => entry);
    // Wide screens: the list holds Ready to send and one line per company; the chosen company's card fills the right pane.
    if (!onlyCompany && WIDE.matches && pane.classList.contains('pane-list')) {
      const chosen = groups.has(S.questionCompany) ? S.questionCompany : [...groups.keys()][0];
      S.questionCompany = chosen;
      return pane.replaceChildren(pageTitle(modWording('questions.title', 'Questions')), ...lineOf(news), readySection, waitingHeading(groups.size),
        groups.size ? h('nav', {class: 'company-index', 'aria-label': 'Companies'}, [...groups].map(([company, rows]) =>
          h('a', {href: '#/questions', 'aria-current': String(company === chosen), onclick: event => {
            event.preventDefault(); S.questionCompany = company; render({data: true, detail: true});
          }}, h('span', null, company), h('span', {class: 'small'}, String(rows.length))))) :
          h('p', {class: 'empty'}, modWording('questions.empty', 'Nothing is waiting on you.')));
    }
    pane.replaceChildren(...(onlyCompany && pane.classList.contains('pane-detail') ? [] : [pageTitle(modWording('questions.title', 'Questions')), ...lineOf(news)]),
      ...(!onlyCompany ? [readySection, waitingHeading(groups.size)] : []),
      ...companiesNeedingFirst(groups).map(([company, rows]) => companyQuestionCard(company, rows, waiting.get(company))),
      ...(!groups.size ? [h('p', {class: 'empty'}, modWording('questions.empty', 'Nothing is waiting on you.'))] : []));
  }

  function questionRow(q, closedRow) {
    const isOpen = q.status === 'open';
    const c = conversation(q);
    const company = q.posting_id && S.byId.get(q.posting_id) && S.byId.get(q.posting_id).company;
    const last = c.turns[c.turns.length - 1];
    const asks = c.turns.filter((t) => t.role === 'ask').length;
    const lastAt = (last && last.at) || q.asked_at;
    const when = lastAt && relative(lastAt);
    const meta = [closedRow ? topicOf(q)[1] : null, company, asks > 1 ? `${asks} asks` : null,
      when && (last && last.role === 'user' ? `you replied ${when}` : `asked ${when}`)].filter(Boolean).join(' · ');
    let sub;
    if (isOpen) sub = c.latestAsk.text;
    else if (q.status === 'dismissed') sub = 'Dismissed';
    else {
      const u = c.turns.filter((t) => t.role === 'user').pop();
      sub = u ? 'You: ' + [u.answer, u.note].filter(Boolean).join(' · ') : 'Answered';
    }
    const href = isOpen && submitTarget(q) ? previewHash(submitTarget(q)) : questionHash(q.id);
    return h('a', { class: `row ${closedRow ? 'indent' : ''}`, href, 'data-id': q.id },
      h('span', { style: 'margin-top:2px;' + (isOpen ? 'color:var(--accent)' : 'color:var(--fg3)') }, icon(KIND_ICON[kindOf(c.latestAsk)], 'kind')),
      h('span', { class: 'body' },
        h('span', { class: 'title', style: isOpen ? '' : 'font-weight:400' }, q.title),
        h('span', { class: 'clamp2' }, sub),
        meta ? h('span', { class: 'meta' }, meta) : null));
  }

  function draftOf(id) {
    if (!S.drafts.has(id)) {
      const d = { draft: '', comment: '', choice: null, editing: false, changing: false, expanded: false, ctxOpen: {} };
      const q = S.qById.get(id);
      if (q?.status === 'answered' && q.apply_error && q.answer != null) {
        d.comment = q.note || '';
        if (['choice', 'yesno'].includes(q.kind)) d.choice = q.answer;
        else if (q.kind === 'multiselect') d.selections = q.answer.split('; ').filter(Boolean);
        else if (!(q.kind === 'confirm' && q.answer === 'Confirmed')) d.answered = q.answer;
      } else if (q?.status === 'open' && q.proposed_answer != null) {
        // The agent's proposal starts picked (U17): untouched, it is what Send carries.
        const options = q.kind === 'yesno' ? ['Yes', 'No'] : arr(q.options);
        if (['choice', 'yesno'].includes(q.kind) && options.includes(q.proposed_answer)) d.choice = q.proposed_answer;
        else if (q.kind === 'multiselect') d.selections = String(q.proposed_answer).split('; ').filter(o => options.includes(o));
      }
      S.drafts.set(id, d);
    }
    return S.drafts.get(id);
  }

  function effectLine(q, kind) {
    const to = q.applies_to || {};
    if (to.profile_key) return `Your answer is written to profile.yml (${to.profile_key}).`;
    if (to.form_question) return kind === 'confirm' ? `Confirming makes this text the form's answer to “${to.form_question}”.` : `Your answer becomes the form's answer to “${to.form_question}”.`;
    if (to.ruling === 'approve') return 'Yes approves this posting, the same as Approve in Listings. No changes nothing.';
    return 'Your answer is kept with the question for your agent to act on.';
  }

  function renderQuestionDetail(pane, id) {
    if (!id && WIDE.matches && S.questionCompany) return renderCompanyQuestions(pane, S.questionCompany);
    if (!id) {
      const hidden = questionsShownAsRows();
      const n = visibleQuestions().filter((q) => q.status === 'open' && !hidden.has(q.id)).length;
      const k = S.postings.filter((p) => ACTION_OF(p) === 'submit').length;
      const parts = [k ? `${k} ready to submit` : null, n ? `${n} open ${n === 1 ? 'question' : 'questions'}` : null].filter(Boolean);
      return pane.replaceChildren(h('div', { class: 'placeholder' }, S.loaded.questions ? (parts.length ? `${parts.join(', ')}.` : 'Nothing is waiting on you.') : ''));
    }
    const q = S.qById.get(id);
    if (!q) {
      return pane.replaceChildren(backButton('#/questions', 'Questions'),
        S.loaded.questions ? h('div', { class: 'empty' }, h('div', { class: 'big' }, 'Question not found'), id) : h('div', { class: 'empty' }, 'Loading…'));
    }
    if (!submitTarget(q)) {
      const section = h('div', {class: 'detail-inner stack'}, backButton('#/questions', 'Questions'));
      if (q.status === 'open') {
        const company = h('div'); renderCompanyQuestions(company, companyOfQuestion(q)); section.append(company);
      } else {
        // An approved follow-up is done: answering it again would request a second send, so its card shows only
        // while the approval still has to be retried.
        const done = !!q.applies_to?.followup && q.status === 'answered' && !(q.apply_error && !q.applied);
        section.append(pageTitle(q.title), threadView(q, conversation(q), draftOf(q.id), true),
          ...(q.needs_reading ? [h('p', {class: 'small muted'}, 'Waiting for the agent’s reply')] : []),
          ...(done ? [] : [companyQuestionCard(companyOfQuestion(q), [q])]));
      }
      pane.replaceChildren(section); return;
    }
    const d = draftOf(id);
    const isOpen = q.status === 'open';
    const topic = topicOf(q);
    const c = conversation(q);
    const pid = q.posting_id || (q.applies_to && q.applies_to.posting_id);
    const controls = isOpen || d.changing;
    const inner = h('div', { class: 'detail-inner stack' },
      h('div', null, backButton('#/questions', 'Questions'),
        h('div', { class: 'chips' }, h('span', { class: 'chip' }, icon(topic[2]), topic[1]),
          !isOpen ? h('span', { class: `chip ${q.status === 'dismissed' ? '' : 'green'}` }, icon(q.status === 'dismissed' ? 'x' : 'checkCircle'), q.status === 'dismissed' ? 'Dismissed' : 'Answered') : null),
        h('h1', { class: 'd-title', style: 'margin-top:8px' }, q.title), copyRef(questionRef(q), 'inline')),
      pid ? postingLinkCard(pid) : null,
      threadView(q, c, d, !controls),
      // A submit question is answered only at the end of the Application preview, after every field.
      submitTarget(q) && isOpen ? h('div', { class: 'card' },
        h('div', { class: 'small muted' }, 'See every field as the employer will receive it, then approve the submit at the end.'),
        h('a', { class: 'btn primary', href: previewHash(submitTarget(q)) }, icon('eye'), 'Open the application preview'))
        : (controls ? answerPanel(q, c, d) : resultPanel(q, c, d)),
      isOpen && reviewBoxOf(q) ? h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => editFromQuestion(q) }, icon('pencil'), 'Edit it myself')) : null,
      submitTarget(q) && isOpen ? null : composer(q, c, d));
    pane.replaceChildren(inner);
  }

  // The conversation: agent asks on the left, the user's replies on the right. A closed thread shows its last
  // exchange with the earlier turns folded behind "Show the whole thread".
  function threadView(q, c, d, collapsible) {
    let turns = c.turns;
    let hiddenCount = 0;
    if (collapsible && !d.expanded) {
      const lastAsk = turns.map((t) => t.role).lastIndexOf('ask');
      hiddenCount = Math.max(0, lastAsk);
      turns = turns.slice(lastAsk < 0 ? 0 : lastAsk);
    }
    const box = h('div', { class: 'thread', role: 'log', 'aria-label': 'Conversation' });
    if (hiddenCount) {
      box.append(h('button', { type: 'button', class: 'btn link thread-more', onclick: () => { d.expanded = true; render({ detail: true }); } },
        `Show the whole thread (${hiddenCount} earlier ${hiddenCount === 1 ? 'message' : 'messages'})`));
    } else if (collapsible && d.expanded && c.turns.length > 2) {
      box.append(h('button', { type: 'button', class: 'btn link thread-more', onclick: () => { d.expanded = false; render({ detail: true }); } }, 'Fold the thread'));
    }
    const lastAskIdx = turns.map((t) => t.role).lastIndexOf('ask');
    turns.forEach((t, i) => {
      if (t.role === 'ask') box.append(askBubble(q, t, d, i, i === lastAskIdx));
      else if (t.role === 'user') box.append(userBubble(t));
      else box.append(h('div', { class: 'turn-sys' }, [t.text, turnTime(t.at)].filter(Boolean).join(' · ')));
    });
    return box;
  }

  const CTX_FOLDABLE = 1500;     // characters; below this a context has no fold control at all
  function askBubble(q, t, d, i, latest) {
    const kind = kindOf(t);
    const ctxKey = `${i}|${t.at || ''}`;
    let ctx = null;
    if (t.context) {
      // a confirm context is the proposed answer itself, so it is never split into commands
      const parts = kind === 'confirm' ? [h('div', { class: 'pre' }, linkify(t.context))] : [markdown(t.context, {commands: true})];
      // Drafted essays live here: always shown in full at first. Only a very long one offers "Show less", which the
      // user chooses; nothing folds on its own.
      const long = t.context.length > CTX_FOLDABLE && !parts.some((n) => n.classList.contains('cmd'));
      const open = !long || !d.ctxOpen[ctxKey];
      ctx = h('div', { class: 'bubble-ctx' },
        h('div', { class: 'ctx-head' }, kind === 'confirm' ? 'Proposed answer' : 'Context'),
        h('div', { class: 'ctx-body', style: open ? '' : 'max-height:9.5em;overflow:hidden' }, parts),
        long ? h('button', { type: 'button', class: 'btn link', onclick: () => { d.ctxOpen[ctxKey] = !d.ctxOpen[ctxKey]; render({ detail: true }); } }, open ? 'Show less' : 'Show more') : null);
    }
    return h('div', { class: `turn ask ${latest ? 'latest' : ''}` },
      h('div', { class: 'turn-meta' }, whoAsked(t.by), t.at ? ` · ${turnTime(t.at)}` : ''),
      h('div', { class: 'bubble' },
        t.title && t.title !== q.title ? h('div', { class: 'bubble-title' }, t.title) : null,
        markdown(t.text, {commands: true}),
        t.command ? commandBlock(t.command) : null,
        ctx));
  }

  function userBubble(t) {
    // An "Image: <path>" line a question note carries shows as the image itself, fetched through /files/.
    const lines = String(t.note || '').split('\n'), rels = [];
    const text = lines.filter(line => { const m = /^Image: .*\/(data\/questions\/media\/[^/]+\/[^/]+)$/.exec(line.trim());
      if (m) rels.push(m[1]); return !m; }).join('\n').trim();
    const images = rels.map(rel => { const img = h('img', {class: 'note-image-sent', alt: rel.split('/').pop()});
      fetchFile(rel).then(f => { img.src = f.url; }).catch(() => { img.alt = `${img.alt} (not found)`; });
      img.addEventListener('click', () => openBlob(rel)); return img; });
    return h('div', { class: 'turn user' },
      h('div', { class: 'turn-meta' }, 'You', via(t.by) ? ` · ${via(t.by)}` : '', t.at ? ` · ${turnTime(t.at)}` : ''),
      h('div', { class: 'bubble' },
        t.answer != null ? h('div', { class: 'bubble-answer' }, t.answer) : null,
        text ? markdown(text) : null, ...images));
  }

  function postingLinkCard(pid) {
    const p = S.byId.get(pid);
    if (!p) return h('div', { class: 'line small' }, icon('doc'), `Posting ${pid}`);
    return h('a', { class: 'linkcard', href: postingHash(pid) },
      logoView(logoOf(p), p.company, 36, 8),
      h('span', { class: 'body', style: 'flex:1;min-width:0' }, h('div', { class: 't' }, p.title), h('div', { class: 's' }, `${p.company} · ${p.status}`)),
      icon('chevron', 'chev'));
  }

  // Controls for the latest ask, under the thread. A text question is answered from the composer itself.
  function answerPanel(q, c, d) {
    const ask = c.latestAsk;
    const kind = kindOf(ask);
    const panel = h('div', { class: `answer-panel ${S.busy ? 'busy' : ''}` });
    panel.append(h('div', { class: 'small muted' }, (d.changing ? 'Change your answer. ' : '') + effectLine(q, kind)));
    if (kind === 'yesno') {
      panel.append(h('div', { class: 'btn-row stack-narrow' },
        h('button', { type: 'button', class: 'btn primary', 'data-key': 'y', onclick: () => sendAnswer(c.target, 'Yes') }, icon('check'), 'Yes ', kbd('y')),
        h('button', { type: 'button', class: 'btn', 'data-key': 'n', onclick: () => sendAnswer(c.target, 'No') }, icon('x'), 'No ', kbd('n'))));
    } else if (kind === 'choice' || kind === 'multiselect') {
      const opts = arr(ask.options), multi = kind === 'multiselect';
      d.selections ||= [];
      const selected = o => multi ? d.selections.includes(o) : d.choice === o;
      const chosen = () => multi ? opts.filter(selected).join('; ') : d.choice;
      const send = h('button', { type: 'button', class: 'btn primary', disabled: !chosen(), onclick: () => chosen() && sendAnswer(c.target, chosen()) }, multi ? 'Save choices' : 'Send');
      panel.append(h('div', { class: 'options', role: 'group', 'aria-label': multi ? 'Choose all that apply' : 'Options' }, opts.map((o) => h('button', {
        type: 'button', class: 'opt', 'aria-pressed': String(selected(o)), 'data-label': o,
        onclick: (e) => {
          if (multi) d.selections = selected(o) ? d.selections.filter(v => v !== o) : [...d.selections,o];
          else d.choice = o;
          for (const b of $$('.opt', e.currentTarget.parentNode)) { const sel = selected(b.dataset.label); b.setAttribute('aria-pressed', String(sel)); b.replaceChildren(sel ? icon('check') : '', b.dataset.label); }
          send.disabled = !chosen();
        },
      }, selected(o) ? icon('check') : null, o))), h('div', { class: 'btn-row' }, send));
    } else if (kind === 'confirm') {
      if (d.editing) {
        const ta = h('textarea', { class: 'answer-field', rows: 5, 'aria-label': 'Edit the answer' });
        ta.value = d.draft;
        const send = h('button', { type: 'button', class: 'btn primary', disabled: !d.draft.trim(), onclick: () => sendAnswer(c.target, d.draft) }, icon('plane'), 'Send the edited answer');
        ta.addEventListener('input', () => { d.draft = ta.value; send.disabled = !ta.value.trim(); });
        ta.addEventListener('keydown', (e) => { if (sendKey(e)) { e.preventDefault(); if (ta.value.trim()) sendAnswer(c.target, ta.value); } });
        panel.append(ta, h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => { d.editing = false; render({ detail: true }); } }, 'Cancel edit'), send));
      } else {
        panel.append(h('div', { class: 'btn-row stack-narrow' },
          h('button', { type: 'button', class: 'btn primary', 'data-key': 'y', onclick: () => sendAnswer(c.target, 'Confirmed') }, icon('seal'), 'Confirm ', kbd('y')),
          h('button', { type: 'button', class: 'btn', onclick: () => { d.draft = ask.context || ''; d.editing = true; render({ detail: true }); focusField('.answer-field'); } }, icon('pencil'), 'Edit first')));
      }
    } else {
      panel.append(h('div', { class: 'small muted' }, 'Write your answer in the box below.'));
    }
    const foot = h('div', { class: 'hstack' }, h('span', { class: 'grow' }));
    if (d.changing) foot.append(h('button', { type: 'button', class: 'btn small', onclick: () => { d.changing = false; d.editing = false; render({ detail: true }); } }, 'Cancel'));
    else if (q.status === 'open') foot.append(h('button', { type: 'button', class: 'btn small danger', 'data-dismiss': c.target.id, title: 'Moves it to Answered without an answer' }, icon('x'), 'Dismiss question'));
    panel.append(foot);
    return panel;
  }

  function resultPanel(q, c, d) {
    const panel = h('div', { class: 'answer-panel quiet' });
    const t = c.target;
    if (answeredByComment(t)) panel.append(h('div', { class: 'small muted' }, 'Answered with a comment. The agent that asked reads it and asks again in this thread if needed.'));
    if (t.apply_error) panel.append(h('div', { class: 'warn-line' }, icon('alert'), `Not applied yet: ${t.apply_error}`));
    else if (t.applied && typeof t.applied === 'object' && t.applied.result) panel.append(h('div', { class: 'small muted hstack' }, icon('checkCircle', 'inline-icon'), t.applied.result));
    const nextOpen = visibleQuestions().find((x) => x.status === 'open' && x.id !== q.id);
    panel.append(h('div', { class: 'hstack' },
      h('button', { type: 'button', class: 'btn small', onclick: () => {
        const kind = kindOf(c.latestAsk);
        d.choice = kind === 'choice' ? t.answer : null;
        d.selections = kind === 'multiselect' ? (t.answer || '').split('; ').filter(Boolean) : [];
        d.editing = false;
        d.changing = true;
        render({ detail: true });
      } }, q.status === 'dismissed' ? 'Answer anyway' : 'Change the answer'),
      h('span', { class: 'grow' }),
      nextOpen ? h('a', { class: 'btn small', href: questionHash(nextOpen.id) }, 'Next open question ', icon('chevron')) : null));
    return panel;
  }

  // The comment box is the composer. Sent alone it answers an open question (a text question takes it as the answer);
  // on an answered one it adds a comment. Pressing an answer button above sends whatever is typed here with it.
  function composer(q, c, d) {
    const t = c.target;
    const kind = kindOf(c.latestAsk);
    const open = t.status === 'open' || d.changing;
    const textAnswer = open && kind === 'text';
    const label = textAnswer ? 'Send answer' : t.status === 'answered' && !d.changing ? 'Add comment' : open ? 'Answer with comment' : 'Send comment';
    const placeholder = textAnswer ? 'Type your answer' : open ? 'Comment (additional). Sent with your answer, or alone.' : 'Add a comment to this thread';
    const ta = h('textarea', { class: 'comment-field', rows: 2, placeholder, 'aria-label': textAnswer ? 'Your answer' : 'Comment' });
    ta.value = d.comment;
    const send = () => (textAnswer ? sendAnswer(t, d.comment) : sendComment(t));
    const btn = h('button', { type: 'button', class: 'btn primary', disabled: !d.comment.trim(), onclick: send }, icon('plane'), label);
    const grow = () => { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight + 2, 320) + 'px'; };
    ta.addEventListener('input', () => { d.comment = ta.value; btn.disabled = !ta.value.trim(); grow(); });
    ta.addEventListener('keydown', (e) => { if (sendKey(e)) { e.preventDefault(); if (ta.value.trim()) send(); } });
    setTimeout(grow, 0);
    const hint = [textAnswer ? null : open ? 'Goes with the answer you pick above, or alone.' : 'Your answer stays as it is.', enterHint()].filter(Boolean).join(' ');
    return h('div', { class: `composer ${S.busy ? 'busy' : ''}` }, ta,
      h('div', { class: 'composer-foot' }, h('span', { class: 'hint' }, kbd('c'), ' ', hint), btn));
  }

  function focusField(sel) { setTimeout(() => { const el = $('.pane-detail ' + sel); if (el) { el.focus(); el.setSelectionRange && el.setSelectionRange(el.value.length, el.value.length); } }, 0); }

  async function sendAnswer(q, answer) {
    const text = String(answer || '').trim();
    if (!text || S.busy) return;
    const d = draftOf(S.route.id || q.id);
    const kind = q.kind;
    const note = kind === 'text' && text === d.comment.trim() ? '' : d.comment.trim();
    S.busy = true;
    render({ detail: true });
    try {
      const nq = await api(`/questions/${encodeURIComponent(q.id)}/answer`, { method: 'POST', body: note ? { answer: text, note, by: BY } : { answer: text, by: BY } });
      upsertQuestion(nq);
      Object.assign(d, { draft: '', comment: '', choice: null, editing: false, changing: false });
      toast(nq.apply_error ? `Saved, not applied yet: ${nq.apply_error}` : `Sent: ${text.length > 40 ? text.slice(0, 40) + '…' : text}`, nq.apply_error ? 'error' : 'ok');
      refreshPostingsQuietly(q);
    } catch (e) { toast(e.message, 'error'); }
    S.busy = false;
    S.scrollThreadEnd = true;
    render({ data: true, detail: true });
  }

  async function sendComment(q) {
    const d = draftOf(S.route.id || q.id);
    const note = d.comment.trim();
    if (!note || S.busy) return;
    S.busy = true;
    render({ detail: true });
    try {
      upsertQuestion(await api(`/questions/${encodeURIComponent(q.id)}/answer`, { method: 'POST', body: { note, by: BY } }));
      Object.assign(d, { comment: '', changing: false });
      toast('Comment sent');
    } catch (e) { toast(e.message, 'error'); }
    S.busy = false;
    S.scrollThreadEnd = true;
    render({ data: true, detail: true });
  }

  async function dismissQuestion(q) {
    const res = await ask({ title: 'Dismiss this question?', message: 'It moves to Answered without an answer. Nothing is written.', confirm: 'Dismiss', danger: true });
    if (!res.ok) return;
    try {
      upsertQuestion(await api(`/questions/${encodeURIComponent(q.id)}/dismiss`, { method: 'POST', body: { by: BY } }));
      toast('Dismissed');
      render({ data: true, detail: true });
    } catch (e) { toast(e.message, 'error'); }
  }

  // An answer can approve a posting or write its form answers: pull that posting again so the Inbox matches.
  function refreshPostingsQuietly(q) {
    const pid = q.posting_id || (q.applies_to && q.applies_to.posting_id);
    if (!pid) return;
    api(`/postings/${encodeURIComponent(pid)}`).then((rec) => { upsertPosting(rec); render({ data: true }); }).catch(() => {});
  }

  // ---------- pair ----------
  const friendly = key => key.replaceAll('_', ' ').replace(/\b\w/g, c => c.toUpperCase());
  function factsView(value) {
    if (value === null || value === undefined || value === '') return h('span', {class: 'muted'}, 'Not set');
    if (typeof value !== 'object') return h('span', {class: 'pre'}, typeof value === 'boolean' ? value ? 'Yes' : 'No' : String(value));
    if (Array.isArray(value)) return h('ul', {class: 'bullets'}, value.map(item => h('li', null, factsView(item))));
    return h('dl', {class: 'review-facts'}, Object.entries(value).map(([key, item]) => [h('dt', null, friendly(key)), h('dd', null, factsView(item))]));
  }
  function objectFields(value, changed, path = '') {
    const box = h('div', {class: 'object-fields'});
    for (const [key, item] of Object.entries(value)) {
      const label = friendly(key), id = [path, key].filter(Boolean).join('.');
      if (item !== null && typeof item === 'object') {
        box.append(h('fieldset', {class: 'info-group'}, h('legend', null, label), objectFields(item, changed, id)));
      } else {
        const input = typeof item === 'boolean' ? h('select', {'aria-label': id},
          h('option', {value: 'true', selected: item === true}, 'Yes'), h('option', {value: 'false', selected: item === false}, 'No')) :
          h('input', {type: 'text', value: item ?? '', 'aria-label': id, placeholder: item == null ? 'Not provided' : ''});
        input.addEventListener('input', () => {
          value[key] = typeof item === 'boolean' ? input.value === 'true' : typeof item === 'number' && input.value.trim() ? Number(input.value) : input.value || null;
          changed();
        });
        box.append(h('label', {class: 'settings-field'}, h('span', null, label), input));
      }
    }
    return box;
  }
  async function savePreferences(section, values, button, message, revision) {
    button.disabled = true;
    S.contextVersion += 1;
    try {
      S.context = await api('/app-state', {method: 'POST', body: {section, values, revision}});
      S.contextVersion += 1;
      S.contextError = null;
      S.savedPreference = {section, revision: S.context.revision};
      // The form says Saved beside its button; a second notice would only repeat it.
      message.textContent = 'Saved'; message.className = 'small ok-line';
      return true;
    } catch (error) { message.textContent = error.message; message.className = 'small warn-line'; }
    finally { button.disabled = false; }
    return false;
  }
  function settingForm(section, title, values, fields) {
    const revision = S.context.revision;
    const message = preferenceMessage(section);
    const button = h('button', {type: 'submit', class: 'btn primary'}, 'Save');
    const form = h('form', {class: 'settings-card stack', 'data-settings-section': section, onsubmit: async event => {
      event.preventDefault();
      try {
        const chosen = Object.fromEntries(fields.map(field => [field.key, field.read()]));
        if (await savePreferences(section, chosen, button, message, revision)) render({data: true, preferencesSaved: true});
      } catch (error) { message.textContent = error.message; }
    }}, h('h2', null, title), ...fields.map(field => field.node), h('div', {class: 'btn-row'}, button, message));
    return form;
  }
  function preferenceMessage(section) {
    const saved = S.savedPreference?.section === section && S.savedPreference.revision === S.context?.revision;
    return h('p', {class: saved ? 'small ok-line' : 'small', role: 'status'}, saved ? 'Saved' : '');
  }
  function dirtyPreferences(form) {
    if (!form) return;
    form.setAttribute('data-dirty', 'true');
    if (S.savedPreference?.section === form.dataset.settingsSection) S.savedPreference = null;
    const message = form.querySelector('[role=status]');
    if (message?.textContent === 'Saved') { message.textContent = ''; message.className = 'small'; }
  }
  function renderSettings(main, page) {
    S.view = 'settings';
    const shell = h('section', {class: 'single stack settings-page'});
    main.replaceChildren(shell);
    if (!S.context?.settings) {
      shell.append(pageTitle(modWording('settings.title', 'Settings')), h('p', {class: 'muted'}, S.contextError || 'Loading your preferences…'),
        h('button', {type: 'button', class: 'btn', onclick: () => refreshAll({announce: true})}, 'Reload'));
      return;
    }
    const settings = S.context.settings;
    const titles = {personal: 'Personal info', agents: 'Agents', preferences: 'Job preferences', signins: 'Sign-ins'};
    if (page) shell.append(backButton('#/settings', 'Settings'));
    shell.append(pageTitle(titles[page] || modWording('settings.title', 'Settings')));
    if (page === 'agents') { const box = h('div', {class: 'stack'}); shell.append(box); renderRoleSettings(box); return; }
    if (page === 'personal') {
      const profile = structuredClone(S.context.profile), revision = S.context.revision;
      const message = preferenceMessage('personal'), save = h('button', {type: 'submit', class: 'btn primary'}, 'Save personal info');
      const form = h('form', {class: 'settings-card stack', 'data-settings-section': 'personal', onsubmit: async event => {
        event.preventDefault(); if (await savePreferences('personal', {profile}, save, message, revision)) render({data: true, preferencesSaved: true});
      }}, objectFields(profile, () => { message.textContent = ''; }), h('div', {class: 'btn-row'}, save, message));
      const key = h('input', {placeholder: 'New fact', 'aria-label': 'New fact name'});
      const val = h('input', {placeholder: 'Value', 'aria-label': 'New fact value'});
      form.append(h('details', null, h('summary', null, 'Add a fact'), key, val,
        h('button', {type: 'button', class: 'btn small', onclick: () => {
          if (!/^[a-z][a-z0-9_]*$/.test(key.value) || Object.hasOwn(profile, key.value)) { message.textContent = 'Use a new name made of lowercase letters and underscores.'; return; }
          const fact = key.value; profile[fact] = val.value;
          dirtyPreferences(form);
          const edit = h('input', {value: val.value, 'aria-label': fact}); edit.addEventListener('input', () => { profile[fact] = edit.value; });
          form.prepend(h('label', {class: 'settings-field'}, friendly(fact), edit));
          key.value = ''; val.value = ''; message.textContent = 'Added to this draft. Save personal info to keep it.';
        }}, 'Add')));
      shell.append(form, h('section', {class: 'settings-card'}, h('h2', null, 'CV'),
        h('p', null, (settings.resume_pdf || settings.resume || '').split('/').pop() || 'No CV selected'),
        h('p', {class: 'small muted'}, settings.resume_mode || ''),
        h('button', {type: 'button', class: 'btn link', onclick: () => {
          chatToggle(true); $('#chat-input').value = 'Help me choose or update my CV.';
          $('#chat-input').dispatchEvent(new Event('input'));
        }}, 'Choose or update your CV')));
      return;
    }
    if (page === 'preferences') {
      const roles = h('textarea', {rows: 3, 'aria-label': 'Roles', placeholder: 'One role per line'}); roles.value = (settings.target_roles || []).join('\n');
      const targets = structuredClone(settings.targets || {});
      // Companies and sources remain agent-managed; this page edits search preferences only.
      const fields = h('div', {class: 'stack'});
      const kinds = h('select', {'aria-label': 'Type of work'}, [['', 'Not set'], ['internship', 'Internship'], ['full-time', 'Full-time'], ['either', 'Either']]
        .map(([value, label]) => h('option', {value}, label))); kinds.value = targets.work_type || '';
      kinds.addEventListener('change', () => { if (kinds.value) targets.work_type = kinds.value; else delete targets.work_type; });
      fields.append(h('label', {class: 'settings-field'}, 'Type of work', kinds));
      for (const [key, label, multiline] of [['locations', 'Locations', true], ['start', 'Start', false], ['end', 'End', false], ['relevance', 'Relevance', false], ['exclusions', 'Exclusions', true]]) {
        const input = h(multiline ? 'textarea' : 'input', {'aria-label': label, placeholder: multiline ? 'One per line' : 'Not set', rows: multiline ? 2 : null});
        const current = targets[key]; input.value = Array.isArray(current) ? current.join('\n') : typeof current === 'string' ? current : '';
        input.addEventListener('input', () => { if (input.value.trim()) targets[key] = multiline ? input.value.split('\n').filter(s => s.trim()) : input.value; else delete targets[key]; });
        fields.append(h('label', {class: 'setup-field'}, label, input));
      }
      const editable = Object.fromEntries(Object.entries(targets).filter(([key]) => !['companies', 'sources', 'work_type', 'locations', 'start', 'end', 'relevance', 'exclusions'].includes(key)));
      shell.append(settingForm('preferences', 'Your search', {}, [
        {key: 'target_roles', node: h('label', {class: 'setup-field'}, 'Roles', roles), read: () => roles.value.split('\n').map(s => s.trim()).filter(Boolean)},
        {key: 'targets', node: h('div', {class: 'stack'}, fields, objectFields(editable, () => {})), read: () => ({...targets, ...editable})}]));
      return;
    }
    if (page === 'signins') {
      shell.append(h('section', {class: 'settings-card'}, h('h2', null, settings.account || 'Jobs login'),
        h('p', {class: 'small muted'}, 'Sign in and grant fill permission in your jobs browser. Passwords and verification codes stay on the website.')));
      const rows = visibleQuestions().filter(isSignIn);
      if (!rows.length) shell.append(h('p', {class: 'muted'}, 'No sign-ins are waiting on you.'));
      for (const q of rows) shell.append(h('a', {class: 'settings-link', href: questionHash(q.id)}, h('span', {class: 'grow'}, q.title), 'Sign in'));
      const inventory = h('div', {class: 'stack'}); shell.append(inventory); renderSignIns(inventory);
      shell.append(h('button', {type: 'button', class: 'btn', onclick: () => { chatToggle(true); $('#chat-input').value = 'Show my jobs sign-ins and fill permissions.'; $('#chat-input').dispatchEvent(new Event('input')); }}, 'Ask about sign-ins'));
      return;
    }
    shell.append(...modPanels('settings', null, 'before'), ...settingsHome(settings, titles), ...modPanels('settings', null, 'after'));
  }

  // Settings home (mockup settings-v2): pairing on top, then Applying, Schedule and More as grouped cards of on-page
  // controls. Every control saves on its own as soon as it changes; a group shows Saved, or the error, in its header.
  const FREQUENCIES = [[3600, 'Every hour'], [14400, 'Every 4 hours'], [86400, 'Once a day'], [604800, 'Once a week']];
  const frequencyName = seconds => FREQUENCIES.find(([value]) => value === seconds)?.[1] || `Every ${Math.round(seconds / 60)} minutes`;
  function clockName(at) {
    const [hour, minute] = String(at || '').split(':').map(Number);
    if (!Number.isInteger(hour)) return null;
    return new Date(2000, 0, 1, hour, minute || 0).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
  }
  function scheduleName(value, daily) {
    if (!value?.enabled) return 'Off';
    const seconds = value.interval_seconds ?? 86400;
    if (daily && seconds === 86400) {
      const zone = value.timezone && value.timezone !== browserZone() ? ` (${zoneCity(value.timezone)} time)` : '';
      return [clockName(value.at), 'every day' + zone].filter(Boolean).join(', ');
    }
    return frequencyName(seconds);
  }
  let settingQueue = Promise.resolve();
  function saveSetting(group, section, values, {onError} = {}) {
    const status = group.querySelector('.set-status');
    group.setAttribute('data-dirty', 'true');
    status.textContent = 'Saving…'; status.className = 'set-status small';
    settingQueue = settingQueue.then(async () => {
      try {
        S.contextVersion += 1;
        S.context = await api('/app-state', {method: 'POST', body: {section, values, revision: S.context.revision}});
        S.contextVersion += 1; S.contextError = null;
        status.textContent = 'Saved'; status.className = 'set-status small ok-line';
        S.settingStatus = {group: group.dataset.settingsSection, text: 'Saved', revision: S.context.revision};
      } catch (error) {
        status.textContent = error.message; status.className = 'set-status small warn-line';
        S.settingStatus = null;
        onError?.();
      } finally {
        group.removeAttribute('data-dirty');
        if (S.repaint) { S.repaint = false; render({data: true, preferencesSaved: true}); }
      }
    });
    return settingQueue;
  }
  function settingsGroup(title, ...rows) {
    // The latest Saved stays in its group header across redraws until anything else changes the settings.
    const shown = S.settingStatus?.group === title.toLowerCase() && S.settingStatus.revision === S.context?.revision;
    const group = h('section', {class: 'settings-card set-group-wrap', 'data-settings-section': title.toLowerCase()},
      h('h2', {class: 'set-gh'}, h('span', null, title), h('span', {class: `set-status small ${shown ? 'ok-line' : ''}`, role: 'status'}, shown ? 'Saved' : '')),
      h('div', {class: 'set-group'}, ...rows.flat().filter(Boolean)));
    return group;
  }
  const setRow = (label, control, extra = {}) => h('div', {class: 'set-row', ...extra}, h('span', {class: 'set-label'}, label), control);
  function segmentedSetting(label, value, options, onPick) {
    const box = h('div', {class: 'seg2', role: 'radiogroup', 'aria-label': label});
    const draw = current => box.replaceChildren(...options.map(([id, name]) => h('button', {type: 'button', role: 'radio',
      'aria-checked': String(current === id), class: current === id ? 'on' : '', onclick: () => { if (current !== id) { draw(id); onPick(id, () => draw(current)); } }}, name)));
    draw(value);
    return setRow(label, box);
  }
  function stepperSetting(label, value, {min = 1, max = 99, nullable = false, start = 10}, onChange) {
    let current = value ?? null, timer;
    const number = h('input', {type: 'number', inputmode: 'numeric', min, max, 'aria-label': label, class: 'step-value', placeholder: nullable ? 'Off' : ''});
    const show = () => { number.value = current == null ? '' : String(current); less.disabled = current == null || (!nullable && current <= min); more.disabled = current != null && current >= max; };
    // The group counts as being edited from the first tap, so a refresh cannot redraw it under the person.
    const commit = () => {
      clearTimeout(timer); number.closest('.settings-card')?.setAttribute('data-dirty', 'true');
      const before = value ?? null; timer = setTimeout(() => onChange(current, () => { current = before; show(); }), 500);
    };
    const less = h('button', {type: 'button', class: 'step-btn', 'aria-label': `Less ${label}`, onclick: () => {
      current = current == null ? null : current <= min ? (nullable ? null : min) : current - 1; show(); commit(); }}, '−');
    const more = h('button', {type: 'button', class: 'step-btn', 'aria-label': `More ${label}`, onclick: () => {
      current = current == null ? start : Math.min(max, current + 1); show(); commit(); }}, '+');
    number.addEventListener('change', () => {
      const n = number.value.trim() === '' ? null : Number(number.value);
      if (n == null ? !nullable : !Number.isSafeInteger(n) || n < min || n > max) { show(); return; }
      current = n; show(); commit();
    });
    show();
    return setRow(label, h('div', {class: 'stepper'}, less, number, more));
  }
  function switchControl(label, checked, onChange) {
    const input = h('input', {type: 'checkbox', role: 'switch', class: 'switch', checked, 'aria-label': label});
    input.addEventListener('change', () => onChange(input.checked, () => { input.checked = !input.checked; }));
    return input;
  }
  function scheduleRow(group, key, label, value, daily) {
    // An unsaved zone is the one the scheduler already uses (this computer's), not this browser's.
    const current = {enabled: false, interval_seconds: 86400, ...(value || {})};
    current.timezone = current.timezone || S.context?.schedule?.timezone || browserZone();
    const summary = h('span', {class: 'set-value'}, scheduleName(current, daily));
    const editor = h('div', {class: 'set-editor', hidden: true});
    // A control he is still using is never rebuilt under him: a redraw waits until focus leaves the editor.
    let redrawLater = false;
    const redraw = () => { if (editor.contains(document.activeElement)) redrawLater = true; else draw(); };
    editor.addEventListener('focusout', () => setTimeout(() => {
      if (redrawLater && !editor.contains(document.activeElement)) { redrawLater = false; draw(); }
    }, 0));
    let saved = {...current};
    // What is saved, in words, so a wrong save is obvious at a glance.
    const savedLine = () => saved.enabled ? `Saved: ${daily && (saved.interval_seconds ?? 86400) === 86400 && saved.at
      ? `runs at ${clockName(saved.at)} every day, ${String(saved.timezone || '').replace(/_/g, ' ')} time`
      : frequencyName(saved.interval_seconds ?? 86400).toLowerCase()}` : 'Saved: off';
    const save = patch => {
      Object.assign(current, patch); summary.textContent = scheduleName(current, daily); redraw();
      const sent = {enabled: current.enabled, interval_seconds: current.interval_seconds, timezone: current.timezone,
        at: daily && current.interval_seconds === 86400 ? current.at || '07:00' : null};
      if (sent.at) current.at = sent.at;
      // Redraw once saved so Next and the saved line show what the scheduler will use.
      saveSetting(group, 'schedule', {[key]: sent}).then(() => {
        saved = {...current};
        // The saved line updates at once, even while he is still in a field (the controls wait for focus to leave).
        const line = editor.querySelector('.set-saved'); if (line) line.textContent = savedLine();
        if (editor.isConnected) redraw();
      });
    };
    const draw = () => {
      const frequency = h('select', {'aria-label': `${label} frequency`}, FREQUENCIES.map(([v, name]) => h('option', {value: v}, name)));
      if (!FREQUENCIES.some(([v]) => v === current.interval_seconds)) frequency.append(h('option', {value: current.interval_seconds}, frequencyName(current.interval_seconds)));
      frequency.value = String(current.interval_seconds);
      frequency.addEventListener('change', () => save({interval_seconds: Number(frequency.value), enabled: true}));
      // The time saves when he is done with it (focus leaves, or Enter), never on the first keystroke:
      // typing "9" already reads as 09:00, before he switches AM to PM.
      const time = h('input', {type: 'time', value: current.at || '07:00', 'aria-label': `${label} time`});
      let pause;
      const commitTime = () => { clearTimeout(pause); if (time.value && time.value !== current.at) save({at: time.value, enabled: true}); };
      // Any change only restarts a short pause (AM/PM included); leaving the field or Enter saves at once.
      const later = () => { clearTimeout(pause); pause = setTimeout(commitTime, 2500); };
      time.addEventListener('change', later);
      time.addEventListener('input', later);
      time.addEventListener('blur', commitTime);
      time.addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); commitTime(); } });
      const zones = (Intl.supportedValuesOf ? Intl.supportedValuesOf('timeZone') : []).filter(zone => zone !== current.timezone);
      const zone = h('select', {'aria-label': `${label} time zone`},
        [current.timezone, ...zones].map(name => h('option', {value: name}, name.replace(/_/g, ' '))));
      zone.value = current.timezone;
      zone.addEventListener('change', () => save({timezone: zone.value, enabled: true}));
      const timed = daily && current.interval_seconds === 86400;
      // The time the scheduler will actually use next, from the last save.
      const upcoming = S.context?.schedule?.[daily ? 'daily' : 'mail'];
      editor.replaceChildren(
        setRow('On', switchControl(`${label} on`, current.enabled, on => save({enabled: on}))),
        setRow('How often', frequency),
        timed ? setRow('Time', time) : null,
        timed ? setRow('Time zone', zone) : null,
        h('p', {class: 'small set-saved'}, savedLine()),
        current.enabled && upcoming ? h('p', {class: 'small muted set-next'}, `Next: ${zoneStamp(upcoming, timed ? current.timezone : null)}`) : null);
    };
    draw();
    const row = h('button', {type: 'button', class: 'set-row set-link', 'aria-expanded': 'false', onclick: () => {
      editor.hidden = !editor.hidden; row.setAttribute('aria-expanded', String(!editor.hidden));
    }}, h('span', {class: 'set-label'}, label), summary);
    return [row, editor];
  }
  function settingsHome(settings, titles) {
    const paired = BY === 'phone' || S.context.phone?.installed;
    const pairing = paired
      ? h('section', {class: 'set-group pairing-card paired'}, h('a', {class: 'set-row set-link', href: BY === 'phone' ? 'careerapp://phone-options' : '#/pair'},
          h('span', {class: 'set-ok'}, 'iPhone connected'), h('span', {class: 'set-value set-chev'}, BY === 'phone' ? 'This iPhone' : 'Job Search app')))
      : h('section', {class: 'pairing-card'}, h('h2', null, 'Get Job Search on your iPhone'),
          h('ol', null, h('li', null, 'Keep your iPhone unlocked and nearby'), h('li', null, 'Tap Pair, then approve on the phone')),
          h('a', {class: 'btn primary small', href: '#/pair'}, 'Pair iPhone'));
    const applying = settingsGroup('Applying');
    const body = $('.set-group', applying);
    const save = (key, value, undo) => saveSetting(applying, 'applying', {[key]: value}, {onError: undo});
    body.append(
      segmentedSetting('Approve', settings.review_mode || 'two_tap', [['two_tap', 'Two taps'], ['one_tap', 'One tap']], (mode, undo) => save('review_mode', mode, undo)),
      stepperSetting('Daily target', settings.daily_target, {nullable: true, start: 10}, (n, undo) => save('daily_target', n, undo)),
      stepperSetting('Offer one tap after', settings.learning_window ?? 10, {}, (n, undo) => save('learning_window', n, undo)),
      stepperSetting('Workers at once', settings.workers ?? 3, {max: 12}, (n, undo) => save('workers', n, undo)));
    const schedule = settingsGroup('Schedule');
    const sbody = $('.set-group', schedule);
    const whatsapp = settings.notification_preferences?.daily_summary_whatsapp ?? settings.notifications === 'Enabled';
    sbody.append(...scheduleRow(schedule, 'daily_run', 'Daily run', settings.daily_run, true),
      ...scheduleRow(schedule, 'mail', 'Check mail', settings.mail, false),
      setRow('Summary on WhatsApp', switchControl('Summary on WhatsApp', whatsapp,
        (on, undo) => saveSetting(schedule, 'schedule', {summary_on_whatsapp: on}, {onError: undo}))));
    const t = settings.targets || {};
    const name = S.context.profile?.name;
    const values = {personal: typeof name === 'string' ? name : name?.full_name || name?.preferred_name || '',
      agents: '6 roles', preferences: [(settings.target_roles || [])[0], arr(t.locations)[0]].filter(Boolean).join(' · '),
      signins: settings.account || 'jobs'};
    const more = settingsGroup('More', Object.entries(titles).map(([id, title]) =>
      h('a', {href: '#/settings/' + id, class: 'set-row set-link'}, h('span', {class: 'set-label'}, title), h('span', {class: 'set-value set-chev'}, str(values[id]) || 'Not set'))));
    return [pairing, applying, schedule, more];
  }
  const signInSite = q => str(q.applies_to?.human_scope?.site || q.applies_to?.job_site || q.applies_to?.site);
  // A sign-in item asks the person to sign in or make an account. The 'site' topic alone also covers website
  // questions (portfolio and the like), so it does not make an item a sign-in.
  function isSignIn(q) {
    return /SIGN_IN|ACCOUNT|sign.in|log.in/i.test(q.applies_to?.human_step || '') || !!signInSite(q) ||
      /^(sign|log) in\b/i.test(str(q.title) || '');
  }
  async function openSignIn(site, button) {
    if (button.dataset.opening) return;
    button.dataset.opening = 'true'; button.setAttribute('aria-busy', 'true');
    try { await api('/signins/open', {method: 'POST', body: {site}}); toast('Continue in your jobs sign-in window.'); }
    catch (error) { toast(error.message, 'error', 9000); }
    finally { delete button.dataset.opening; button.removeAttribute('aria-busy'); }
  }
  async function renderSignIns(box) {
    box.replaceChildren(h('p', {class: 'small muted'}, 'Loading registered sites…'));
    try {
      const data = await api('/signins');
      box.replaceChildren(...data.sites.map(site => h('section', {class: 'settings-card'}, h('h2', null, site.site),
        h('p', {class: 'small muted'}, site.identityRecorded ? 'Sign-in check configured. Current sign-in has not been checked here.' : 'Sign-in check needs setup.'),
        h('button', {type: 'button', class: 'btn small', onclick: event => openSignIn(site.site, event.currentTarget)}, 'Sign in'),
        h('h3', {class: 'small'}, 'Fill permissions'),
        ...data.permissions.filter(p => p.site === site.site && ['fill', 'upload'].includes(p.action)).map(p => h('p', {class: 'small'}, `${friendly(p.action)} · ${p.resource}: ${p.userWords}`)),
        !data.permissions.some(p => p.site === site.site && ['fill', 'upload'].includes(p.action)) ? h('p', {class: 'small muted'}, 'No saved fill or upload permission.') : null)));
      if (!data.sites.length) box.append(h('p', {class: 'muted'}, 'No sites are registered in this login.'));
    } catch { box.replaceChildren(h('p', {class: 'small muted'}, 'Your agent needs to connect the jobs sign-in list. Ask in chat to finish it.')); }
  }

  function parsePairing(text) {
    const t = String(text || '').trim();
    if (!t) return null;
    if (/^careerapp:/i.test(t)) {
      try {
        const u = new URL(t), code = u.searchParams.get('code');
        if (u.searchParams.has('token')) return null;
        if (u.hostname === 'pair' && code && /^[A-Za-z0-9_.~-]{16,200}$/.test(code)) return { code };
      } catch { return null; }
      return null;
    }
    return /^[A-Za-z0-9_.~-]{16,200}$/.test(t) ? { token: t } : null;
  }

  function renderPair(main) {
    const paired = !!S.token && !S.authRefused;
    const status = h('div', { class: 'small muted' });
    const ta = h('textarea', { rows: 3, placeholder: 'careerapp://pair?host=…&code=…  or the token alone', 'aria-label': 'Pairing link or token', autocomplete: 'off', spellcheck: 'false' });
    const pairBtn = h('button', { type: 'button', class: 'btn primary', disabled: true }, icon('link'), 'Pair');
    ta.addEventListener('input', () => { pairBtn.disabled = !ta.value.trim(); status.textContent = ''; });
    ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); if (!pairBtn.disabled) pairBtn.click(); } });
    pairBtn.addEventListener('click', async () => {
      const pairing = parsePairing(ta.value);
      if (!pairing) { status.className = 'warn-line'; status.replaceChildren(icon('alert'), 'That is not a pairing link or a token.'); return; }
      pairBtn.disabled = true;
      status.className = 'small muted';
      status.textContent = 'Testing the connection…';
      try {
        const token = pairing.code ? (await api('/pair', { method: 'POST', token: pairing.code, body: { code: pairing.code } })).token : pairing.token;
        const health = await api('/health', { token });
        S.token = token;
        S.authRefused = false;
        if (!saveToken(token)) toast('This browser blocks local storage; the pairing lasts until the tab closes.', 'error');
        ta.value = '';
        toast(`Paired: ${health.postings} postings, ${health.questions_open || 0} open questions`);
        if (location.hash === '#/pair' || !location.hash) location.hash = '#/home';
        else render();
        refreshAll();
      } catch (e) {
        pairBtn.disabled = false;
        status.className = 'warn-line';
        status.replaceChildren(icon('alert'), e.status === 401 ? 'The server refused this token. Print a fresh link with serve.py --pair-tailnet, or --pair for configured HTTPS.' : e.message);
      }
    });
    const forget = h('button', { type: 'button', class: 'btn danger', onclick: () => {
      dropToken();
      S.token = '';
      S.authRefused = false;
      dropBlobs();
      setPostings([]); setQuestions([]);
      C.messages=[];C.last=0;C.loaded=false;C.seen=0;
      S.batch = null; S.showCleared = false; S.context = null; S.selectedJobs.clear(); S.drafts.clear();
      S.loaded = { postings: false, questions: false, batch: false };
      S.reviews.clear();
      toast('This browser forgot the token.');
      render();
    } }, 'Forget');
    const conn = h('div', { class: 'small muted' });
    if (paired) {
      conn.textContent = 'Checking the connection…';
      api('/health').then((hl) => { conn.className = 'ok-line'; conn.replaceChildren(icon('checkCircle'), `Connected: ${hl.postings} postings, ${hl.questions_open || 0} open questions.`); })
        .catch((e) => { conn.className = 'warn-line'; conn.replaceChildren(icon('alert'), e.message); });
    }
    main.replaceChildren(h('div', { class: 'single stack' },
      h('h1', { class: 'd-title' }, paired ? 'Pairing' : 'Pair this browser'),
      paired ? h('div', { class: 'card' }, h('div', { class: 'pair-status' }, icon('checkCircle'), 'This browser is paired.'), conn,
        h('div', { class: 'btn-row' }, h('a', { class: 'btn primary', href: '#/home' }, 'Go to Home'), forget)) : null,
      S.authRefused ? h('div', { class: 'card warn-line' }, icon('alert'), 'The server refused the saved token. It was probably rotated. Paste a new pairing link below.') : null,
      h('div', { class: 'card' },
        h('h2', null, paired ? 'Pair again' : 'Paste the pairing link'),
        h('ol', { class: 'steps' },
          h('li', null, 'Ask your agent for a pairing link.'),
          h('li', null, 'Paste it here and press Pair.')),
        ta, status,
        h('div', { class: 'btn-row' }, pairBtn, S.token && !paired ? forget : null),
        h('div', { class: 'hint' }, 'The token stays in this browser’s local storage and is sent only to this page’s own server. It never goes into a URL. Forget removes it.')),
      h('div', { class: 'card small muted' },
        h('div', { class: 'sub-head', style: 'margin-top:0' }, 'About this page'),
        h('p', null, 'Job Search: Home, Jobs, Questions, Applied and Settings. Your phone and browser use the same saved information.'),
        h('p', null, 'Server: ', extLink(PUBLIC_WEB)),
        h('p', null, `You are on ${location.host}. Each address keeps its own pairing, so pair once per address, with the link from serve.py --pair. The token never goes into a URL. Question links from WhatsApp open here on a laptop and in the phone app on an iPhone.`))));
    if (!paired) setTimeout(() => ta.focus(), 0);
  }

  async function renderRoleSettings(box) {
    try {
      const catalog = await api('/roles');
      box.replaceChildren(h('p', {class: 'small muted'}, 'Choose the app, model and effort for each role. Your prompts stay yours.'),
        ...(catalog.notices || []).map(notice => h('p', {class: 'warn'}, `${notice.role}: ${notice.message}`)),
        ...catalog.roles.map(role => {
          const name = role.requested_role || role.name;
          const settings = role.editable_settings;
          if (!settings || typeof settings !== 'object' || Array.isArray(settings)) return h('section', {'data-role': name},
            h('h3', null, name), h('p', {class: 'error', role: 'alert'}, 'The role catalog must supply editable settings for this role. Reload after updating the server.'));
          const input = h('textarea', {'data-role-settings': name, rows: 9, spellcheck: 'false'}, JSON.stringify(settings, null, 2));
          const readable = h('pre', {class: 'role-json-preview'}, JSON.stringify(settings, null, 2));
          const confirmation = h('input', {type: 'checkbox', 'data-role-confirm': name});
          const override = h('input', {type: 'checkbox', 'data-role-override': name});
          const prompt = h('textarea', {'data-role-prompt': name, rows: 6, disabled: true, placeholder: 'Enter the full replacement prompt.'});
          const error = h('p', {class: 'error role-error', role: 'alert'}), receipt = h('div', {class: 'role-receipt', role: 'status'});
          const resolvedPreview = h('pre', null, JSON.stringify(role, null, 2));
          const sourcePrompt = h('pre', {class: 'role-source-prompt'}, role.source_prompt);
          const fields = h('div');
          function drawFields() {
            let chosen;
            try { chosen = JSON.parse(input.value); } catch { return; }
            const visible = Object.fromEntries(['app', 'model', 'reasoning_effort', 'count', 'enabled'].map(key => [key, chosen[key] ?? null]));
            fields.replaceChildren(objectFields(visible, () => {
              Object.assign(chosen, visible); input.value = JSON.stringify(chosen, null, 2);
              readable.textContent = input.value; edited();
            }));
          }
          let busy = false;
          function edited() { confirmation.checked = false; error.textContent = ''; receipt.replaceChildren(); }
          input.addEventListener('input', () => {
            edited();
            try { readable.textContent = JSON.stringify(JSON.parse(input.value), null, 2); }
            catch { readable.textContent = 'Enter a valid JSON object to preview these settings.'; }
            drawFields();
          });
          prompt.addEventListener('input', edited);
          override.addEventListener('change', () => { edited(); prompt.disabled = !override.checked; });
          const form = h('form', {class: 'settings-card role-editor stack', 'data-role': name, onsubmit: async event => {
            event.preventDefault(); if (busy) return;
            try {
              const chosen = JSON.parse(input.value);
              if (!chosen || typeof chosen !== 'object' || Array.isArray(chosen)) throw Error('Supply a JSON settings object.');
              if (typeof chosen.enabled !== 'boolean' || !Number.isSafeInteger(chosen.count) || chosen.count < 0) throw Error('Choose enabled (true or false) and a nonnegative whole-number count explicitly.');
              if (chosen.enabled && chosen.count > 0 && !chosen.merged_into &&
                  ['app', 'model', 'reasoning_effort'].some(key => typeof chosen[key] !== 'string' || !chosen[key].trim())) throw Error('Choose app, model and reasoning_effort explicitly.');
              if (!confirmation.checked) throw Error('Confirm this role’s settings explicitly before applying.');
              if (override.checked && !prompt.value.trim()) throw Error('Enter the full replacement prompt, or leave prompt replacement unchecked.');
              busy = true; error.textContent = ''; receipt.replaceChildren();
              for (const control of form.elements) control.disabled = true;
              const resolved = await api('/roles/' + encodeURIComponent(name), {method: 'POST', body: {
                settings: chosen, confirmed: true, ...(override.checked ? {prompt: prompt.value} : {})}});
              input.value = JSON.stringify(resolved.editable_settings, null, 2);
              drawFields();
              readable.textContent = input.value;
              sourcePrompt.textContent = resolved.source_prompt;
              resolvedPreview.textContent = JSON.stringify(resolved, null, 2);
              receipt.replaceChildren(h('p', null, 'Saved'), h('details', null, h('summary', null, 'Saved settings'), h('pre', null, JSON.stringify(resolved, null, 2))));
              confirmation.checked = false;
            } catch (failure) { error.textContent = failure.message; }
            busy = false;
            for (const control of form.elements) control.disabled = false;
            prompt.disabled = !override.checked;
          }}, h('h2', null, friendly(name)), fields,
          h('details', null, h('summary', null, 'Prompt'), sourcePrompt,
            h('label', {class: 'hstack'}, override, 'Replace this prompt'), h('label', {class: 'setup-field'}, 'New prompt', prompt)),
          h('details', null, h('summary', null, 'Advanced settings'),
            h('label', {class: 'setup-field'}, 'Role settings (JSON)', input), readable,
            h('details', null, h('summary', null, 'Resolved role'), resolvedPreview)),
          h('label', {class: 'hstack'}, confirmation, 'I confirm these settings, including app, model and reasoning effort.'),
          h('button', {type: 'submit', class: 'btn primary role-save'}, 'Save agent'), error, receipt);
          drawFields();
          return form;
        }));
    }catch(e){box.textContent=e.message;}
  }



  // ---------- keyboard ----------
  function moveRow(delta) {
    const pane = $('.pane-list');
    if (!pane) return;
    const items = $$('a.row, button.company', pane).filter((el) => el.offsetParent !== null);
    if (!items.length) return;
    let i = items.indexOf(document.activeElement);
    if (i < 0) i = items.findIndex((el) => el.getAttribute('aria-current') === 'true');
    const next = items[Math.max(0, Math.min(items.length - 1, i < 0 ? (delta > 0 ? 0 : items.length - 1) : i + delta))];
    next.focus();
    next.scrollIntoView({ block: 'nearest' });
    if (WIDE.matches && next.matches('a.row')) location.hash = next.getAttribute('href');
  }

  document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || $('#dialog').open || $('#viewer').open) return;
    const t = e.target;
    const typing = t instanceof Element && t.closest('input, textarea, select, [contenteditable="true"]');
    if (typing) {
      if (e.key === 'Escape') { t.blur(); e.preventDefault(); }
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const detailKey = (k) => { const b = $(`.pane-detail [data-key="${k}"]`); if (b && !b.disabled) { e.preventDefault(); b.click(); return true; } return false; };
    switch (e.key) {
      case '1': e.preventDefault(); go('#/today'); break;
      case '2': e.preventDefault(); go('#/inbox'); break;
      case '3': e.preventDefault(); go('#/questions'); break;
      case '4': e.preventDefault(); go('#/applied'); break;
      case '5': e.preventDefault(); go('#/settings'); break;
      case '/': { const s = $('input.search'); if (s) { e.preventDefault(); if (S.route.id && !WIDE.matches) go('#/inbox'); s.focus(); s.select(); } break; }
      case 'r': e.preventDefault(); refreshAll({ announce: true }); break;
      case 'j': e.preventDefault(); moveRow(1); break;
      case 'k': e.preventDefault(); moveRow(-1); break;
      case '?': e.preventDefault(); showKeys(); break;
      case 'c': { const c = $('.pane-detail .comment-field'); if (c) { e.preventDefault(); c.focus(); } break; }
      case 'a': case 's': case 'y': case 'n': detailKey(e.key); break;
      case 'Escape':
        if (S.route.tab === 'preview') { e.preventDefault(); go(S.previewBack || '#/questions'); }
        else if (S.route.id) { e.preventDefault(); go(listHash()); }
        break;
      default: break;
    }
  });

  // ---------- chat: the round button at the bottom right ----------
  // One ongoing thread with the coordinating agent session (tools/career.py chat, GET/POST /chat). A message is stored on
  // the server, posted to the session and copied to the selected WhatsApp destination when notifications are enabled; replies come back here on the next poll.
  // The workspace owns the read cursor, shared by every paired web/phone client.
  const CHAT_POLL_OPEN = 4000, CHAT_POLL_CLOSED = 30000;
  const C = { messages: [], pending: [], last: 0, loaded: false, open: false, sending: false, error: null, timer: null,
    seen: 0, readRevision: 0, readTarget: null, renderedTarget: null, threadToken: null, polling: false, reading: false, generation: 0 };
  const chatReady = () => {
    if (C.context !== S.token) {
      C.context = S.token; C.generation++; C.messages = []; C.pending = []; C.last = 0; C.loaded = false;
      C.seen = 0; C.readRevision = 0; C.readTarget = null; C.renderedTarget = null; C.threadToken = null;
      C.polling = false; C.reading = false; C.notifications = null;
    }
    return !!S.token && !S.authRefused;
  };
  const chatCurrent = (context, generation) => C.context === context && S.token === context && C.generation === generation;
  const chatUnread = () => C.messages.filter((m) => m.from === 'agent' && m.n > C.seen).length;

  function chatReadState(value, reset = false) {
    if (!Number.isSafeInteger(value?.read_through) || value.read_through < 0 ||
        !Number.isSafeInteger(value.read_revision) || value.read_revision < 0) throw new Error('Reload the conversation to read its shared unread state.');
    if (value.read_revision > C.readRevision || value.read_revision === C.readRevision && (reset || value.read_through >= C.seen)) {
      C.seen = value.read_through; C.readRevision = value.read_revision;
    }
  }

  async function chatMarkRead() {
    const target = C.renderedTarget;
    if (!C.open || !C.loaded || C.error || document.visibilityState !== 'visible' || C.reading ||
        !target || target.through <= C.seen || !C.messages.some(m => m.from === 'agent' && m.n === target.through)) return;
    const context = C.context, generation = C.generation;
    C.reading = true;
    let accepted = false;
    try {
      const receipt = await api('/chat/read', {method: 'POST', body: {...target, by: BY}});
      if (!chatCurrent(context, generation)) return;
      if (C.renderedTarget?.through === target.through && C.renderedTarget?.seen === target.seen) chatReadState(receipt);
      accepted = true;
    } catch (error) {
      if (chatCurrent(context, generation)) C.error = error.message;
    } finally {
      if (chatCurrent(context, generation)) {
        C.reading = false; chatChrome();
        if (accepted && C.renderedTarget !== target) chatMarkRead();
      }
    }
  }

  function chatBuild() {
    const fab = h('button', { type: 'button', class: 'chat-fab', id: 'chat-fab', 'aria-label': 'Ask your agent', title: 'Ask your agent',
      'aria-expanded': 'false', 'aria-controls': 'chat-panel', hidden: true }, icon('bubble'), h('span', { class: 'chat-badge', id: 'chat-badge', hidden: true }));
    const ta = h('textarea', { rows: 1, placeholder: 'Message', 'aria-label': 'Message', id: 'chat-input', maxlength: 4000 });
    const send = h('button', { type: 'button', class: 'btn primary chat-send', id: 'chat-send', disabled: true }, 'Send');
    const panel = h('section', { class: 'chat-panel', id: 'chat-panel', role: 'dialog', 'aria-label': 'Ask your agent', hidden: true },
      h('header', { class: 'chat-head' },
        h('div', { class: 'chat-title' }, h('div', { class: 't' }, 'Ask your agent'),
          h('div', { class: 's' }, 'Goes to your agent. WhatsApp copies, when on, go to your selected destination.')),
        h('button', { type: 'button', class: 'icon-btn', id: 'chat-close', 'aria-label': 'Close chat', title: 'Close (Esc)' }, icon('x'))),
      h('div', { class: 'chat-body', id: 'chat-body', 'aria-live': 'polite' }),
      h('div', { class: 'chat-attach', id: 'chat-attach', hidden: true }),
      h('div', { class: 'chat-off', id: 'chat-off', role: 'status', hidden: true },
        h('strong', {id: 'chat-off-title'}, 'Chat is off in this review copy.'), h('span', {id: 'chat-off-text'}, ' Messages stay here and are not sent to any agent.')),
      h('div', { class: 'chat-foot' },
        h('button', { type: 'button', class: 'icon-btn chat-attach-btn', id: 'chat-attach-btn', title: 'Attach job', 'aria-label': 'Attach job',
          'aria-expanded': 'false', onclick: () => chatAttachToggle() }, icon('link')),
        ta, send));
    const backdrop = h('div', {class: 'chat-backdrop', hidden: true, id: 'chat-backdrop', onclick: () => chatToggle(false)});
    panel.setAttribute('aria-modal', 'true');
    document.body.append(backdrop, fab, panel);
    let layoutFrame = null;
    const placeBubble = () => {
      if (layoutFrame != null) return;
      layoutFrame = requestAnimationFrame(() => {
        layoutFrame = null;
        const tabs = $('.tabs').getBoundingClientRect(), own = fab.getBoundingClientRect();
        let top = WIDE.matches ? innerHeight - 68 : tabs.top - 56;
        const actions = [...document.querySelectorAll('.actionbar, .deck-actions, .job-selection, .company-send, .ready-section > button')]
          .filter(node => node.offsetHeight).map(node => node.getBoundingClientRect()).sort((a, b) => b.top - a.top);
        for (const rect of actions) {
          if (rect.left < own.right && rect.right > own.left && rect.top < top + 44 && rect.bottom > top) top = rect.top - 56;
        }
        fab.style.setProperty('--chat-bottom', `${Math.max(0, innerHeight - Math.max(12, top) - 44)}px`);
      });
    };
    new MutationObserver(placeBubble).observe($('#main'), {childList: true, subtree: true});
    addEventListener('resize', placeBubble); placeBubble();
    let moved = false, pointer = null, stopped;
    try { fab.dataset.side = localStorage.getItem('careerapp.chatSide') === 'left' ? 'left' : 'right'; } catch { fab.dataset.side = 'right'; }
    fab.addEventListener('pointerdown', event => {
      pointer = {x: event.clientX, y: event.clientY}; moved = false; fab.setPointerCapture(event.pointerId);
    });
    fab.addEventListener('pointermove', event => {
      if (!pointer || Math.hypot(event.clientX - pointer.x, event.clientY - pointer.y) < 8) return;
      moved = true; fab.dataset.side = event.clientX < innerWidth / 2 ? 'left' : 'right';
    });
    const endDrag = () => { pointer = null; if (moved) try { localStorage.setItem('careerapp.chatSide', fab.dataset.side); } catch { /* optional position */ } };
    fab.addEventListener('pointerup', endDrag); fab.addEventListener('pointercancel', endDrag);
    fab.addEventListener('click', () => { if (!moved) chatToggle(!C.open); moved = false; });
    const positions = new WeakMap(); let windowY = scrollY;
    document.addEventListener('scroll', event => {
      placeBubble();
      const target = event.target;
      if (C.open || (target instanceof Element && target.closest('#chat-panel'))) return;
      const y = target === document ? scrollY : target.scrollTop;
      const before = target === document ? windowY : positions.get(target) || 0;
      if (target === document) windowY = y; else positions.set(target, y);
      fab.classList.toggle('scroll-hidden', y > before + 2);
      clearTimeout(stopped); stopped = setTimeout(() => fab.classList.remove('scroll-hidden'), 400);
    }, {capture: true, passive: true});
    const head = $('.chat-head', panel); let swipe = null;
    head.addEventListener('pointerdown', event => { swipe = event.clientY; });
    head.addEventListener('pointerup', event => { if (swipe != null && event.clientY - swipe > 65) chatToggle(false); swipe = null; });
    head.addEventListener('touchstart', event => { swipe = event.touches[0].clientY; }, {passive: true});
    head.addEventListener('touchend', event => { if (swipe != null && event.changedTouches[0].clientY - swipe > 65) chatToggle(false); swipe = null; });
    $('#chat-close', panel).addEventListener('click', () => chatToggle(false));
    const grow = () => { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, 140) + 'px'; };
    ta.addEventListener('input', () => { send.disabled = C.sending || !ta.value.trim(); grow(); });
    ta.addEventListener('keydown', (e) => {
      if (sendKey(e)) { e.preventDefault(); if (!send.disabled) chatSend(); }
    });
    send.addEventListener('click', () => chatSend());
    panel.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); chatToggle(false); }
      if (e.key === 'Tab') {
        const nodes = [...panel.querySelectorAll('button, textarea, input, a[href]')].filter(node => !node.disabled && node.offsetParent);
        const first = nodes[0], last = nodes.at(-1);
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
      }
    });
  }

  // "Attach job": put a posting's ref (the same line as Copy ref) into the message without copying.
  function chatAttachToggle(force) {
    const box = $('#chat-attach'), btn = $('#chat-attach-btn');
    const open = force != null ? force : box.hidden;
    box.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    if (!open) return;
    const search = h('input', { class: 'text', type: 'search', placeholder: 'Company or title', 'aria-label': 'Find a job' });
    const list = h('div', { class: 'chat-attach-list' });
    const rank = (p) => (waitsOnUser(p) ? 0 : ACTION_OF(p) ? 1 : p.application ? 2 : ['approved', 'tailored'].includes(p.status) ? 3 : 4);
    const fill = () => {
      const q = search.value.trim().toLowerCase();
      const rows = S.postings.filter((p) => p.status !== 'variant' && (!q || `${p.company} ${p.title}`.toLowerCase().includes(q)))
        .sort((a, b) => rank(a) - rank(b) || cmp(a.company, b.company)).slice(0, 25);
      list.replaceChildren(...(rows.length ? rows.map((p) => h('button', { type: 'button', class: 'chat-attach-row', onclick: () => {
        const ta = $('#chat-input');
        const ref = jobRef(p);
        ta.value = ta.value.trim() ? `${ta.value.replace(/\s+$/, '')}\n${ref}\n` : `${ref}\n`;
        ta.dispatchEvent(new Event('input'));
        chatAttachToggle(false);
        ta.focus();
      } }, h('span', { class: 't' }, p.title), h('span', { class: 's' }, p.company))) : [h('div', { class: 'small muted' }, 'No match.')]));
    };
    search.addEventListener('input', fill);
    search.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); chatAttachToggle(false); } });
    box.replaceChildren(search, list);
    fill();
    setTimeout(() => search.focus(), 0);
  }

  function chatChrome() {
    const fab = $('#chat-fab');
    if (!fab) return;
    const ready = chatReady();
    fab.hidden = !ready;
    if (!ready && C.open) chatToggle(false);
    const n = C.open ? 0 : chatUnread();
    const badge = $('#chat-badge');
    badge.hidden = !n;
    badge.textContent = String(n);
    fab.setAttribute('aria-label', n ? `Ask your agent, ${n} new ${n === 1 ? 'reply' : 'replies'}` : 'Ask your agent');
  }

  function chatToggle(open) {
    C.open = open;
    const panel = $('#chat-panel'), fab = $('#chat-fab');
    panel.hidden = !open;
    fab.setAttribute('aria-expanded', String(open));
    fab.classList.toggle('open', open);
    document.body.classList.toggle('chat-open', open);
    $('#chat-backdrop').hidden = !open;
    // On a phone the panel is modal over the dimmed screen; on a wide screen it is a side sheet beside the content.
    $('#main').inert = open && !WIDE.matches;
    $('.topbar').inert = open && !WIDE.matches;
    if (open) {
      const q = S.qById.get(S.route.id);
      C.postingContext = S.byId.has(S.route.id) ? S.route.id : q?.posting_id || q?.applies_to?.posting_id || null;
      const p = S.byId.get(C.postingContext);
      $('.chat-title .s').textContent = p ? `${p.company} · ${p.title}` :
        ({today: 'Home', inbox: 'Jobs', questions: 'Questions', applied: 'Applied', settings: 'Settings'})[S.route.tab] || 'Your job search';
      chatRender(true);
      chatPoll();
      setTimeout(() => $('#chat-input').focus(), 0);
    } else if (panel.contains(document.activeElement)) {
      fab.focus();
    }
    chatSchedule();
    chatChrome();
  }

  function chatSchedule() {
    clearTimeout(C.timer);
    C.timer = setTimeout(async () => {
      if (document.visibilityState === 'visible') await chatPoll();
      chatSchedule();
    }, C.open ? CHAT_POLL_OPEN : CHAT_POLL_CLOSED);
  }

  // A message already shown is replaced by its newer copy, so its delivery state stays current.
  function chatMerge(list) {
    const have = new Set(C.messages.map((m) => m.n));
    let added = false;
    for (const m of Array.isArray(list) ? list : []) {
      if (!m || typeof m.n !== 'number') continue;
      if (have.has(m.n)) {
        const i = C.messages.findIndex((x) => x.n === m.n);
        if (JSON.stringify(C.messages[i]) !== JSON.stringify(m)) { C.messages[i] = m; added = true; }
        continue;
      }
      C.messages.push(m);
      have.add(m.n);
      added = true;
    }
    if (added) C.messages.sort((a, b) => a.n - b.n);
    C.last = C.messages.length ? C.messages[C.messages.length - 1].n : 0;
    return added;
  }

  async function chatPoll() {
    if (!chatReady() || C.polling || S.blockedUntil > Date.now()) return;
    const context = C.context, generation = C.generation;
    C.polling = true;
    try {
      const r = await api('/chat/page?since=' + C.last + (C.threadToken ? '&known=' + encodeURIComponent(C.threadToken) : ''));
      if (!chatCurrent(context, generation)) return;
      if (!r || !Array.isArray(r.messages) || !Number.isSafeInteger(r.last) || r.last < 0 ||
          typeof r.reset !== 'boolean' || !/^[a-f0-9]{64}$/.test(r.thread_token || '') ||
          !Number.isSafeInteger(r.read_target?.through) || r.read_target.through < 0 || r.read_target.through > r.last ||
          !Number.isSafeInteger(r.read_through) || r.read_through < 0 || r.read_through > r.read_target.through ||
          !/^[a-f0-9]{64}$/.test(r.read_target?.seen || '')) throw new Error('Reload the conversation to read its shared unread state.');
      if (r.reset) { C.messages = []; C.renderedTarget = null; }
      const added = chatMerge(r.messages);
      chatReadState(r, r.reset);
      C.threadToken = r.thread_token; C.readTarget = r.read_target;
      C.loaded = true;
      C.error = null;
      try {
        const notifications = await api('/notifications');
        if (chatCurrent(context, generation)) C.notifications = notifications;
      } catch { /* additional notification diagnostics. */ }
      if (!chatCurrent(context, generation)) return;
      if (added || r.reset || C.open) chatRender(added || r.reset);
    } catch (e) {
      if (!chatCurrent(context, generation)) return;
      C.error = e.message;
      if (C.open) chatRender(false);
    } finally {
      if (chatCurrent(context, generation)) C.polling = false;
    }
    if (chatCurrent(context, generation)) chatChrome();
  }

  // A sent message joins the thread at once as "Sending"; the stored copy replaces it with its delivery state.
  // If the server never stored it, the bubble stays with the reason and a way to send it again.
  async function chatSend(again) {
    const ta = $('#chat-input'), btn = $('#chat-send');
    const local = again || { local: true, from: 'user', text: ta.value.trim(), posting_id: C.postingContext || null };
    if (!local.text || C.sending) return;
    if (!again) { C.pending.push(local); ta.value = ''; ta.style.height = 'auto'; }
    Object.assign(local, { at: new Date().toISOString(), failed: null, after: C.last });
    C.sending = true;
    btn.disabled = true;
    chatRender(true);
    try {
      const m = await api('/chat', { method: 'POST', body: { text: local.text, by: BY, ...(local.posting_id ? {posting_id: local.posting_id} : {}) } });
      C.pending = C.pending.filter((p) => p !== local);
      chatMerge([m]);
      C.error = null;
    } catch (e) {
      local.failed = e.message;
    } finally {
      C.sending = false;
      btn.disabled = !ta.value.trim();
      chatRender(true);
      ta.focus();
    }
  }

  async function chatRetry(m) {
    if (C.sending) return;
    C.sending = true;
    m.delivery_state = 'sending';
    chatRender(false);
    try {
      chatMerge([await api('/chat/retry', { method: 'POST', body: { n: m.n, by: BY } })]);
    } catch (e) {
      m.delivery_state = 'not_sent';
      toast(e.message, 'error');
    } finally {
      C.sending = false;
      chatRender(false);
    }
  }

  // Plain words for why a message did not reach the agent.
  const CHAT_REASONS = {
    OFFLINE: 'your agent could not be reached.',
    DEPENDENCY_UNAVAILABLE: 'your agent could not be reached.',
    DEPENDENCY_MISSING: 'the tool that passes messages to your agent is not installed on this computer.',
    DEPENDENCY_REFUSED: 'your agent app turned the message down.',
    COORDINATOR_DELIVERY: 'your agent did not confirm it got the message.',
    BAD_RECEIPT: 'your agent did not confirm it got the message.',
  };
  function chatStatus(m) {
    if (m.from !== 'user') return null;
    const line = (cls, ...kids) => h('div', { class: 'chat-status ' + cls, role: cls === 'failed' ? 'alert' : null }, ...kids);
    const again = (onclick) => h('button', { type: 'button', class: 'btn small', onclick }, 'Try again');
    const error = m.delivery_error && typeof m.delivery_error === 'object' ? m.delivery_error : m.delivery_error ? { error: String(m.delivery_error) } : null;
    // In a review copy nothing is ever sent, so any earlier failure there reads the same way.
    if (error?.code === 'REVIEW_COPY' || error && S.context?.review_copy === true && !S.context?.chat_live) return line('off', 'Not sent to any agent. Chat is off in this review copy.');
    if (m.local) return m.failed ? line('failed', h('span', null, 'Not sent: ' + m.failed), again(() => chatSend(m))) : line('sending', 'Sending…');
    if (m.delivery_state === 'sending') return line('sending', 'Sending…');
    if (error) {
      if (error.role || /^ROLE_/.test(error.code || '')) {
        const role = friendly(error.role || 'coordinator');
        return line('failed', h('span', null, `Not delivered: the ${role} agent, which reads chat, is not set up yet.`),
          h('a', { href: '#/settings/agents', onclick: () => chatToggle(false) }, 'Set it up in Settings > Agents'), again(() => chatRetry(m)));
      }
      return line('failed', h('span', null, 'Not delivered: ' + (CHAT_REASONS[error.code] || error.error || 'something went wrong.')), again(() => chatRetry(m)));
    }
    if (m.delivery?.via === 'session') return line('delivered', 'Delivered to ' + (m.delivery.name ? `the ${m.delivery.name} session` : 'the review session'));
    if (m.delivery || m.delivery_state === 'delivered') return line('delivered', 'Delivered to your agent');
    return null;
  }

  function chatWhen(at) {
    const d = at ? new Date(at) : null;
    if (!d || Number.isNaN(d.getTime())) return '';
    return (Date.now() - d.getTime() < 20 * 3600 * 1000 ? fmtTime : fmtStamp).format(d);
  }

  function chatRender(scroll) {
    const body = $('#chat-body');
    if (!body || !C.open) return;
    const off = S.context?.review_copy === true;
    $('#chat-off').hidden = !off;
    // A review copy whose chat reaches the lead's session says that only chat is live.
    $('#chat-off-title').textContent = S.context?.chat_live ? 'Only chat is live in this review copy.' : 'Chat is off in this review copy.';
    $('#chat-off-text').textContent = S.context?.chat_live ? ' Messages go to the review session and replies come back here. Websites, agents and sending stay paused.'
      : ' Messages stay here and are not sent to any agent.';
    $('#chat-input').placeholder = off && !S.context?.chat_live ? 'Message (stays in this copy)' : 'Message';
    const nearEnd = body.scrollHeight - body.scrollTop - body.clientHeight < 80;
    const kids = [];
    if (!C.loaded && !C.error) kids.push(h('div', { class: 'chat-empty' }, 'Loading…'));
    else if (!C.messages.length && !C.pending.length) {
      kids.push(h('div', { class: 'chat-empty' }, h('div', { class: 'big' }, 'Ask anything'),
        'Questions, changes, or something that looks wrong. Your agent replies here.'));
    }
    // A message being sent shows until the server's stored copy arrives, by reply or by poll.
    const waiting = C.pending.filter((p) => !C.messages.some((m) => m.from === 'user' && m.n > p.after && m.text === p.text));
    for (const m of [...C.messages, ...waiting]) {
      const mine = m.from === 'user';
      kids.push(h('div', { class: `turn ${mine ? 'user' : 'ask latest'}${m.local ? ' local' : ''}`, 'data-n': m.n ?? '' },
        h('div', { class: 'bubble' }, markdown(m.text || '')),
        chatStatus(m),
        h('div', { class: 'turn-meta' }, [mine ? 'You' : 'Agent', chatWhen(m.at)].filter(Boolean).join(' · '))));
    }
    if (C.error) kids.push(h('div', { class: 'warn-line small' }, icon('alert'), C.error));
    body.replaceChildren(...kids);
    C.renderedTarget = C.readTarget;
    if (scroll || nearEnd) body.scrollTop = body.scrollHeight;
    chatMarkRead();
  }

  // ---------- guided setup ----------
  function setupTitle(id) {
    const titles = {intake_resume: 'Start with your CV', intake_roles: 'What work are you looking for?', intake_companies: 'Companies you have in mind',
      tour_offer: 'Try one job?', tour_job: 'Your first application', tour_result: 'How did it go?', continue_setup: 'Make it yours'};
    return SETUP.plan?.ordered_steps?.find(step => step.id === id)?.title || titles[id] || friendly(String(id || 'Complete'));
  }
  function invalidateSetupProposal() {
    SETUP.proposal = null;
    $('.setup-proposal', SETUP.node)?.replaceChildren();
  }
  async function loadSetup() {
    if (SETUP.busy) return;
    SETUP.busy = true; SETUP.error = ''; drawSetup();
    try { SETUP.plan = await api('/onboarding'); invalidateSetupProposal(); await loadCvStatus(); }
    catch (error) { SETUP.error = error.message; }
    SETUP.busy = false; drawSetup();
  }
  function renderSetup(main) {
    if (!SETUP.node) SETUP.node = h('section', {class: 'single stack setup-page', 'aria-label': 'Job Search setup'});
    if (main.firstElementChild !== SETUP.node) main.replaceChildren(SETUP.node);
    S.view = 'setup';
    if (!SETUP.plan && !SETUP.busy) loadSetup();
    else if (!SETUP.node.childNodes.length) drawSetup();
  }
  function structuredSetup(field, input, read, saveDraft) {
    const root = h('section', {class: 'setup-field'}), editor = h('div', {class: 'stack'});
    const message = h('p', {class: 'small warn-line'});
    let value = {};
    const sync = () => { input.value = JSON.stringify(value); saveDraft(); message.textContent = ''; };
    const paint = () => {
      try { value = input.value.trim() ? read() : {}; } catch (error) { message.textContent = error.message; return; }
      editor.replaceChildren();
      if (field.type === 'roles') {
        for (const name of ['coordinator', 'run-agent', 'worker', 'drafter', 'reviewer', 'curator']) {
          const chosen = value[name] || {};
          const group = h('fieldset', {class: 'info-group'}, h('legend', null, friendly(name)));
          for (const [key, label] of [['app', 'App'], ['model', 'Model'], ['reasoning_effort', 'Reasoning effort'], ['count', 'Count (0 turns this role off)']]) {
            const control = h('input', {type: key === 'count' ? 'number' : 'text', min: key === 'count' ? 0 : null,
              'aria-label': `${name} ${label}`, value: chosen[key] ?? '', placeholder: 'Choose explicitly'});
            control.addEventListener('input', () => {
              value[name] ||= {}; value[name][key] = key === 'count' && control.value.trim() ? Number(control.value) : control.value;
              const confirmation = group.querySelector('input[type=checkbox]'); confirmation.checked = false; value[name].confirmed = false; sync();
            });
            group.append(h('label', {class: 'settings-field'}, label, control));
          }
          const confirmation = h('input', {type: 'checkbox', checked: chosen.confirmed === true});
          confirmation.addEventListener('change', () => { value[name] ||= {}; value[name].confirmed = confirmation.checked; sync(); });
          group.append(h('label', {class: 'hstack small'}, confirmation, 'I confirm these choices.')); editor.append(group);
        }
      } else {
        editor.append(objectFields(value, sync));
        const name = h('input', {placeholder: 'Detail name', 'aria-label': `${field.name} detail name`});
        const type = h('select', {'aria-label': 'Kind of detail'}, [['text', 'Text'], ['list', 'List'], ['boolean', 'Yes or no'], ['number', 'Number']]
          .map(([id, label]) => h('option', {value: id}, label)));
        const content = h('textarea', {rows: 2, placeholder: 'Value (one per line for a list)', 'aria-label': `${field.name} detail value`});
        const add = h('button', {type: 'button', class: 'btn small', onclick: () => {
          const key = name.value.trim();
          if (!/^[a-z][a-z0-9_]*$/.test(key) || ['constructor', 'prototype'].includes(key) || Object.hasOwn(value, key)) {
            message.textContent = 'Use a new name made of lowercase letters and underscores.'; return;
          }
          let next = content.value;
          if (type.value === 'list') next = next.split('\n').map(s => s.trim()).filter(Boolean);
          if (type.value === 'number') { next = Number(next); if (!content.value.trim() || !Number.isFinite(next)) { message.textContent = 'Enter a number.'; return; } }
          if (type.value === 'boolean') {
            if (!/^(yes|no)$/i.test(next.trim())) { message.textContent = 'Type Yes or No.'; return; }
            next = next.trim().toLowerCase() === 'yes';
          }
          value[key] = next; sync(); paint();
        }}, 'Add detail');
        editor.append(h('details', {open: !Object.keys(value).length}, h('summary', null, 'Add a detail'),
          h('div', {class: 'stack setup-add-detail'}, name, type, content, add)));
        editor.append(h('button', {type: 'button', class: 'btn link small', onclick: () => { value = {}; sync(); paint(); }}, 'Leave these details empty'));
      }
    };
    input.addEventListener('input', paint);
    root.append(h('span', null, field.prompt), editor, message,
      h('button', {type: 'button', class: 'btn link small', onclick: () => {
        chatToggle(true); $('#chat-input').value = `Help me prepare ${setupTitle(SETUP.plan.next_step)}: ${field.prompt}`;
        $('#chat-input').dispatchEvent(new Event('input'));
      }}, 'Ask your agent to help'),
      h('details', {class: 'setup-import'}, h('summary', null, 'Import structured details'),
        h('p', {class: 'small muted'}, 'You can paste a complete JSON object here instead of using the fields above.'), input));
    paint(); return root;
  }
  function setupField(field, step) {
    const key = step + ':' + field.name;
    const saved = SETUP.plan.saved_answers?.[step]?.[field.name] ??
      (step === 'profile' && field.name === 'facts' ? S.context?.profile : undefined);
    const structured = ['object', 'roles', 'texts'].includes(field.type);
    const initial = SETUP.drafts.has(key) ? SETUP.drafts.get(key) : saved === undefined ? '' :
      field.type === 'texts' ? saved.join('\n') : structured ? JSON.stringify(saved, null, 2) : String(saved);
    let input;
    if (field.type === 'boolean' || Array.isArray(field.choices)) {
      const options = field.type === 'boolean' ? [[true, 'Yes'], [false, 'No']] : field.choices.map(value => [value, value]);
      input = h('select', {'data-setup-field': field.name, 'aria-label': field.prompt},
        h('option', {value: ''}, 'Choose an answer'), options.map(([value, label]) => h('option', {value: String(value)}, String(label))));
      input.value = initial;
    } else {
      input = h(structured || field.type === 'string' ? 'textarea' : 'input', {
        'data-setup-field': field.name, 'data-setup-type': field.type, 'aria-label': field.prompt, value: initial,
        rows: structured ? '8' : '3', autocomplete: 'off', spellcheck: structured ? 'false' : null,
        placeholder: structured ? (field.type === 'texts' ? 'One per line; leave empty for none' : 'JSON object with your choices') :
          field.type === 'optional_positive_integer' ? 'Leave empty for no target' : '' });
      input.value = initial;
    }
    const parsed = h('pre', {class: 'setup-json-preview', 'aria-live': 'polite'});
    function read() {
      const raw = input.value;
      if (field.type === 'boolean') {
        if (!['true', 'false'].includes(raw)) throw Error('Choose an answer: ' + field.prompt);
        return raw === 'true';
      }
      if (field.type === 'texts') return raw.split('\n').map(line => line.trim()).filter(Boolean);
      if (structured) {
        let value;
        try { value = JSON.parse(raw); } catch { throw Error('Enter valid JSON for ' + field.name + '.'); }
        if (field.type === 'texts' ? !Array.isArray(value) || value.some(item => typeof item !== 'string' || !item.trim()) :
          value === null || Array.isArray(value) || typeof value !== 'object') throw Error('Check the JSON type for ' + field.name + '.');
        return value;
      }
      if (['positive_integer', 'optional_positive_integer'].includes(field.type)) {
        if (field.type === 'optional_positive_integer' && (!raw.trim() || raw.trim() === 'null')) return null;
        const value = Number(raw);
        if (!raw.trim() || !Number.isSafeInteger(value) || value < 1) throw Error('Enter a positive whole number for ' + field.name + '.');
        return value;
      }
      if (!['text', 'string'].includes(field.type)) throw Error('This setup field needs a newer client: ' + field.type);
      if (field.type === 'text' && !raw.trim()) throw Error('Answer: ' + field.prompt);
      return raw;
    }
    function showJSON() {
      if (!structured || field.type === 'texts' || !input.value.trim()) { parsed.textContent = ''; return; }
      try { parsed.textContent = JSON.stringify(read(), null, 2); }
      catch (error) { parsed.textContent = error.message; }
    }
    input.addEventListener('input', () => {
      SETUP.drafts.set(key, input.value); invalidateSetupProposal(); showJSON();
    });
    input.addEventListener('change', () => { SETUP.drafts.set(key, input.value); invalidateSetupProposal(); });
    showJSON();
    if (['object', 'roles'].includes(field.type)) return {read, node: structuredSetup(field, input, read, () => {
      SETUP.drafts.set(key, input.value); invalidateSetupProposal();
    })};
    return {read, node: h('label', {class: 'setup-field'}, h('span', null, field.prompt), input,
      field.recommendation !== undefined ? h('span', {class: 'small muted'}, 'Recommendation: ' + field.recommendation + '. Choose your answer explicitly.') : null,
      field.type === 'texts' ? h('span', {class: 'small muted'}, 'One per line.') : null)};
  }
  // ---------- CV in setup: read facts from the CV, and an optional LaTeX version ----------
  const CV = {status: null, files: null, chosen: null, progress: '', error: ''};
  const FACT_LABELS = {full_name: 'Full name', first_name: 'First name', last_name: 'Last name', email: 'Email', phone: 'Phone',
    linkedin: 'LinkedIn', github: 'GitHub', website: 'Website', display: 'Location', school: 'School', degree: 'Degree',
    field: 'Field of study', start: 'Started', end: 'Finished', gpa: 'Grade', gpa_scale: 'Grade out of', in_progress: 'Still studying',
    title: 'Job title', employer: 'Employer', current: 'Current job'};
  const FACT_GROUPS = {name: 'Name', contact: 'Contact', location: 'Location', education: 'Education', work_history: 'Work'};
  function factGroup(path) {
    const [top, index] = path.split('.');
    return (FACT_GROUPS[top] || friendly(top)) + (/^\d+$/.test(index || '') ? ' ' + (Number(index) + 1) : '');
  }
  function factText(value) {
    if (value && typeof value === 'object' && 'value' in value) value = value.value;
    if (value === true) return 'Yes';
    if (value === false) return 'No';
    if (value === null || value === undefined) return 'Not set';
    return typeof value === 'object' ? JSON.stringify(value) : String(value);
  }
  async function loadCvStatus() {
    try { CV.status = await api('/cv-setup/status', {method: 'POST', body: {}}); }
    catch (error) { CV.status = null; CV.error = error.message; }
  }
  async function loadCvFiles() {
    try { CV.files = (await api('/cv-setup/candidates', {method: 'POST', body: {}})).files; }
    catch { CV.files = []; }
    drawSetup();
  }
  async function uploadCv(file) {
    if (!file) return;
    CV.error = ''; CV.progress = 'Uploading ' + file.name + '…'; drawSetup();
    try {
      const r = await fetch(API + '/cv-setup/upload', {method: 'POST', body: file, headers: {
        Authorization: 'Bearer ' + S.token, 'Content-Type': 'application/octet-stream', 'X-File-Name': encodeURIComponent(file.name)}});
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw Error(data.error || 'The upload did not finish.');
      CV.chosen = {path: data.path, name: data.name};
    } catch (error) { CV.error = error.message; }
    CV.progress = ''; drawSetup();
  }
  // Save the CV answer, keep a copy of the CV, then read it (and convert it when asked).
  async function saveCv(plan, values) {
    SETUP.busy = true; SETUP.error = ''; CV.error = ''; invalidateSetupProposal();
    const step = (text) => { CV.progress = text; drawSetup(); };
    try {
      step('Saving your answers…');
      // The CV form stays up, showing progress, until reading finishes; the next step comes after.
      const view = await api('/onboarding/answer', {method: 'POST', body: {revision: plan.revision, step_id: 'intake_resume', values}});
      // Keep a copy of the chosen CV in the folder: reading and confirming its facts work on that copy.
      const preview = await api('/onboarding/proposal?revision=' + view.revision + '&step=intake_resume');
      await api('/onboarding/configure', {method: 'POST', body: {revision: preview.revision, digest: preview.digest, steps: ['intake_resume'], by: BY}});
    } catch (error) {
      SETUP.error = error.message; CV.progress = '';
      try { SETUP.plan = await api('/onboarding'); } catch { /* keep the last plan */ }
      SETUP.busy = false; drawSetup(); return;
    }
    try {
      step('Reading your CV…');
      const tools = await api('/cv-setup/tools', {method: 'POST', body: {discover: true}});
      const extraction = await api('/cv-setup/extract', {method: 'POST', body: {tools_id: tools.id}});
      await api('/cv-setup/read', {method: 'POST', body: {extraction_id: extraction.id}});
      if (values.convert_latex) {
        step('Making the LaTeX version of your CV…');
        try { await api('/cv-setup/convert', {method: 'POST', body: {extraction_id: extraction.id, tools_id: tools.id}}); }
        catch (error) { CV.error = 'The LaTeX version was not made: ' + error.message; }
      }
    } catch (error) { CV.error = error.message; }
    CV.progress = ''; CV.chosen = null; SETUP.drafts.delete('intake_resume:resume');
    await loadCvStatus();
    try { SETUP.plan = await api('/onboarding'); } catch { /* keep the last plan */ }
    SETUP.busy = false; drawSetup();
  }
  function cvIntakeForm(plan) {
    const fields = Object.fromEntries(plan.questions.map(field => [field.name, field]));
    const choices = ['update_resume', 'convert_latex', 'all_upfront'].filter(name => fields[name]).map(name => ({name, ...setupField(fields[name], 'intake_resume')}));
    const saved = plan.saved_answers?.intake_resume?.resume;
    const chosen = CV.chosen || (saved ? {path: saved, name: saved.split('/').pop()} : null);
    const picker = h('input', {type: 'file', accept: '.pdf,.docx,.tex,.txt,.md', 'aria-label': 'Upload your CV',
      onchange: () => uploadCv(picker.files[0])});
    const typed = h('input', {type: 'text', 'data-setup-field': 'resume', 'aria-label': 'Path to your CV', autocomplete: 'off',
      placeholder: 'For example ~/Documents/cv.pdf', value: SETUP.drafts.get('intake_resume:resume') || '',
      oninput: () => SETUP.drafts.set('intake_resume:resume', typed.value)});
    const list = h('select', {'aria-label': 'A CV already in your folder', onfocus: () => { if (!CV.files) loadCvFiles(); },
      onchange: () => { const row = (CV.files || []).find(f => f.path === list.value); if (row) { CV.chosen = {path: row.path, name: row.name}; drawSetup(); } }},
      h('option', {value: ''}, CV.files ? 'Choose a file' : 'Show files in your folder'),
      (CV.files || []).map(f => h('option', {value: f.path}, f.relative.replace(/^resume\//, ''))));
    const form = h('form', {'data-setup-step': 'intake_resume', onsubmit: async event => {
      event.preventDefault(); if (SETUP.busy) return;
      try {
        const path = typed.value.trim() || chosen?.path;
        if (!path) throw Error('Upload your CV or choose one from your folder.');
        const values = {resume: path, ...Object.fromEntries(choices.map(c => [c.name, c.read()]))};
        await saveCv(plan, values);
      } catch (failure) { SETUP.error = failure.message; drawSetup(); }
    }}, h('h2', null, setupTitle('intake_resume')),
      h('p', {class: 'small muted'}, 'A PDF, Word (.docx), LaTeX (.tex) or text file. We read it to fill in your profile; you confirm each detail before anything is saved to it.'),
      h('label', {class: 'setup-field'}, h('span', null, 'Upload your CV'), picker),
      h('label', {class: 'setup-field'}, h('span', null, 'Or choose one already in your folder'), list),
      h('details', {class: 'setup-import'}, h('summary', null, 'Or type its path'), typed),
      h('p', {class: 'cv-chosen', role: 'status'}, chosen ? 'Your CV: ' + chosen.name : 'No CV chosen yet.'),
      choices.map(c => c.node),
      fields.convert_latex ? h('p', {class: 'small muted'}, 'LaTeX turns your CV into a plain-text source you or your agent can edit and rebuild. Your original stays as it is. Keeping your CV as it is works too.') : null,
      CV.progress ? h('p', {role: 'status', class: 'cv-progress'}, CV.progress) : null,
      h('button', {type: 'submit', class: 'btn primary setup-save', disabled: SETUP.busy || !!CV.progress}, 'Save and read my CV'));
    return form;
  }
  function cvCard() {
    const receipts = CV.status?.receipts || {};
    const facts = receipts.suggestion?.result?.proposals || [];
    const conversion = receipts.conversion?.result;
    const missing = receipts.tools?.result?.missing || [];
    if (!receipts.extraction && !conversion && !CV.error && !missing.length) return null;
    const source = CV.status?.source?.selected_path?.split('/').pop()?.replace(/^[0-9a-f]{64}-/, '');
    const fresh = facts.filter(row => !row.matches_current).length;
    return h('section', {class: 'card cv-card', 'aria-label': 'Your CV'}, h('h2', null, 'Your CV'),
      source ? h('p', null, source) : null,
      receipts.extraction ? h('p', {class: 'small'}, facts.length
        ? `Read ${facts.length} details from your CV${fresh < facts.length ? `, ${fresh} of them new or different from your profile` : ''}. You confirm them at Profile facts; nothing is saved to your profile before that.`
        : 'Your CV was read, but no common details were recognised. You can enter them at Profile facts.') : null,
      missing.map(row => h('p', {class: 'warn-line small'}, `For ${row.neededFor}: ${row.install}`)),
      CV.error ? h('p', {class: 'warn-line small', role: 'alert'}, CV.error) : null,
      conversion ? h('div', null, h('h3', null, 'LaTeX version'),
        h('p', {class: 'small muted'}, `Made from your CV${conversion.pages ? ` (${conversion.pages} pages)` : ''}. Check it against your original before using it.`),
        materialRow({id: 'cv-latex'}, 'LaTeX source', conversion.tex.relative), materialRow({id: 'cv-latex'}, 'PDF built from it', conversion.pdf.relative)) : null);
  }
  function cvProfileRows(suggestion) {
    const rows = suggestion.result.proposals;
    const boxes = new Map();
    const row = proposal => {
      const box = h('input', {type: 'checkbox', checked: !proposal.current_present, 'data-fact-path': proposal.path});
      boxes.set(proposal.path, box);
      const field = proposal.path.split('.').pop();
      return h('label', {class: 'cv-fact'}, box, h('span', null,
        h('strong', null, (FACT_LABELS[field] || friendly(field)) + ': '), factText(proposal.value),
        proposal.current_present && !proposal.matches_current ? h('span', {class: 'small muted'}, ' · Saved now: ' + factText(proposal.current_value)) : null,
        h('span', {class: 'small muted cv-quote'}, 'From your CV: “' + proposal.evidence[0].quote + '”')));
    };
    const groups = new Map();
    for (const proposal of rows.filter(r => !r.matches_current)) {
      const name = factGroup(proposal.path);
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(proposal);
    }
    const same = rows.filter(r => r.matches_current);
    const node = h('section', {class: 'setup-field cv-facts'}, h('h3', null, 'From your CV'),
      h('p', {class: 'small muted'}, 'Tick the details to save to your profile. Details that would replace what is saved now start unticked.'),
      [...groups].map(([name, items]) => h('fieldset', {class: 'info-group'}, h('legend', null, name), items.map(row))),
      same.length ? h('details', null, h('summary', null, `Already in your profile (${same.length})`),
        h('ul', {class: 'small'}, same.map(r => h('li', null, factGroup(r.path) + ' · ' + (FACT_LABELS[r.path.split('.').pop()] || r.path) + ': ' + factText(r.value))))) : null);
    return {node, accepted: () => [...boxes].filter(([, box]) => box.checked).map(([path]) => path)};
  }
  function cvProfileForm(plan, suggestion) {
    const facts = cvProfileRows(suggestion);
    const field = plan.questions.find(q => q.name === 'facts');
    const key = 'profile:facts';
    if (!SETUP.drafts.has(key)) SETUP.drafts.set(key, '{}');
    const extra = setupField({...field, prompt: 'Anything else to add or correct? Work permission, visa or sponsorship facts go here where relevant.'}, 'profile');
    const form = h('form', {'data-setup-step': 'profile', onsubmit: async event => {
      event.preventDefault(); if (SETUP.busy) return;
      try {
        const accepted = facts.accepted();
        const body = {revision: plan.revision, step_id: 'profile', values: {facts: extra.read()}, by: BY};
        if (accepted.length) body.cv_documents = {suggestion_id: suggestion.id, accepted_paths: accepted, seen: {suggestion: suggestion.seen}};
        SETUP.busy = true; SETUP.error = ''; invalidateSetupProposal(); drawSetup();
        SETUP.plan = await api('/onboarding/answer', {method: 'POST', body});
        SETUP.drafts.delete(key); SETUP.receipt = null;
      } catch (failure) { SETUP.error = failure.message; }
      SETUP.busy = false; drawSetup();
    }}, h('h2', null, setupTitle('profile')), facts.node, extra.node,
      h('button', {type: 'submit', class: 'btn primary setup-save', disabled: SETUP.busy}, 'Confirm these details and continue'));
    return form;
  }

  function drawSetup() {
    if (!SETUP.node) return;
    const plan = SETUP.plan;
    SETUP.node.dataset.revision = String(plan?.revision ?? '');
    const error = h('p', {class: 'error setup-error', role: 'alert'}, SETUP.error);
    const proposalArea = h('section', {class: 'setup-proposal', 'aria-label': 'Setup changes to apply'});
    const out = [pageTitle('Set up Job Search', 'A few choices to get started. You can make it yours as you go.'),
      h('button', {type: 'button', class: 'btn setup-reload', disabled: SETUP.busy, onclick: loadSetup}, 'Reload saved setup'), error];
    if (plan) {
      const index = plan.ordered_steps.findIndex(step => step.id === plan.next_step);
      out.push(h('p', {class: 'small setup-revision'}, index >= 0 ? `Step ${index + 1} of 11 · ${setupTitle(plan.next_step)}` : setupTitle(plan.next_step)),
        h('details', {class: 'setup-map'}, h('summary', null, 'Your setup'), h('ol', null, plan.ordered_steps.map(step =>
          h('li', {'aria-current': step.id === plan.next_step ? 'step' : null}, `${Object.hasOwn(plan.saved_answers, step.id) ? '✓ ' : ''}${step.title}`)))));
      const card = cvCard();
      if (card) out.push(card);
      const suggestion = CV.status?.receipts?.suggestion;
      if (plan.next_step === 'intake_resume') out.push(cvIntakeForm(plan));
      else if (plan.next_step === 'profile' && suggestion && !suggestion.stale) out.push(cvProfileForm(plan, suggestion));
      else if (plan.next_step) {
        const step = plan.next_step;
        const controls = plan.questions.map(field => ({field, ...setupField(field, step)}));
        const form = h('form', {'data-setup-step': step, onsubmit: async event => {
          event.preventDefault(); if (SETUP.busy) return;
          try {
            const values = Object.fromEntries(controls.map(control => [control.field.name, control.read()]));
            SETUP.busy = true; SETUP.error = ''; invalidateSetupProposal();
            for (const control of form.elements) control.disabled = true;
            const next = await api('/onboarding/answer', {method: 'POST', body: {revision: plan.revision, step_id: step, values}});
            for (const control of controls) SETUP.drafts.delete(step + ':' + control.field.name);
            SETUP.plan = next; SETUP.receipt = null;
          } catch (failure) { SETUP.error = failure.message; }
          SETUP.busy = false; drawSetup();
        }}, h('h2', null, setupTitle(step)), controls.map(control => control.node),
        h('button', {type: 'submit', class: 'btn primary setup-save', disabled: SETUP.busy}, 'Save answers and continue'));
        out.push(form);
      } else out.push(h('p', null, 'The interview is complete. Review and Apply any remaining saved choices.'));
      if (plan.tour?.requested || ['tour_offer', 'tour_job', 'tour_result'].includes(plan.next_step)) out.push(h('section', {class: 'card'},
        h('h2', null, 'Try one application'), h('p', null, 'Save and apply your choices, then choose a job. You will see the filled application before you send it.'),
        h('a', {href: '#/jobs', class: 'btn setup-today'}, 'Choose a job')));
      const mode = h('select', {'aria-label': 'Requested review mode'}, h('option', {value: ''}, 'Choose a review mode'),
        h('option', {value: 'two_tap'}, 'Two taps: fill, then review and submit'), h('option', {value: 'one_tap'}, 'One tap: apply as previewed'));
      const learningInput = h('input', {'aria-label': 'Requested learning window', placeholder: 'Choose a positive whole number', inputmode: 'numeric'});
      async function preference(operation, value) {
        if (SETUP.busy) return;
        if (operation === 'review-mode' ? !value : !value.trim() || !Number.isSafeInteger(Number(value)) || Number(value) < 1) {
          error.textContent = 'Choose the requested preference explicitly.'; return;
        }
        SETUP.busy = true; SETUP.error = ''; SETUP.receipt = null; invalidateSetupProposal(); drawSetup();
        try {
          SETUP.plan = await api('/onboarding/' + operation, {method: 'POST', body: {
            revision: plan.revision, by: BY, ...(operation === 'review-mode' ? {mode: value} : {window: Number(value)})} });
          SETUP.receipt = SETUP.plan.configuration;
        }
        catch (failure) { SETUP.error = failure.message; }
        SETUP.busy = false; drawSetup();
      }
      out.push(h('details', {class: 'card'}, h('summary', null, 'Review preferences'),
        h('p', null, `Current choice: ${plan.review_mode}; learning window: ${plan.learning_window}. Explicit preference changes apply immediately.`),
        plan.offer_one_tap ? h('p', null, 'Your saved learning observations support offering one tap. Choose it explicitly if you want to switch.') : null,
        h('label', {class: 'setup-field'}, 'Review mode', mode), h('button', {type: 'button', class: 'btn setup-mode', disabled: SETUP.busy,
          onclick: () => preference('review-mode', mode.value)}, 'Apply requested review mode'),
        h('label', {class: 'setup-field'}, 'Learning window', learningInput), h('button', {type: 'button', class: 'btn setup-window', disabled: SETUP.busy,
          onclick: () => preference('learning-window', learningInput.value)}, 'Apply requested learning window')));
      out.push(h('button', {type: 'button', class: 'btn setup-preview', disabled: SETUP.busy, onclick: async () => {
        if (SETUP.busy) return;
        SETUP.busy = true; SETUP.error = ''; invalidateSetupProposal(); drawSetup();
        try { SETUP.proposal = await api('/onboarding/proposal?revision=' + encodeURIComponent(plan.revision)); }
        catch (failure) { SETUP.error = failure.message; }
        SETUP.busy = false; drawSetup();
      }}, 'Preview saved changes'));
      out.push(proposalArea);
      if (SETUP.proposal) {
        const shown = SETUP.proposal;
        proposalArea.append(h('h2', null, 'Review saved changes'), h('div', {class: 'setup-choices'}, factsView(shown.choices)),
          h('details', null, h('summary', null, 'Files to update'), h('ul', null, shown.changes.map(change => h('li', null, change.path, h('span', {class: 'small'},
            ` · ${change.before_sha256 ? 'Replace' : 'Create'}`))))),
          h('h3', null, 'Pending work'), h('ul', {class: 'setup-pending'}, shown.pending.length ? shown.pending.map(item => h('li', null, item.message || item.code)) : h('li', null, 'None')),
          h('button', {type: 'button', class: 'btn primary setup-apply', disabled: SETUP.busy || !shown.steps.length, onclick: async () => {
            if (SETUP.busy || SETUP.proposal !== shown) return;
            SETUP.busy = true; SETUP.error = ''; SETUP.receipt = null; drawSetup();
            try {
              SETUP.receipt = await api('/onboarding/configure', {method: 'POST', body: {revision: shown.revision, digest: shown.digest, by: BY}});
              SETUP.proposal = null;
            } catch (failure) { SETUP.error = failure.message; SETUP.proposal = null; }
            SETUP.busy = false; drawSetup();
          }}, 'Apply saved setup'));
      }
      if (SETUP.receipt) out.push(h('section', {class: 'card setup-applied', role: 'status'},
        h('h2', null, 'Setup applied'), h('p', null, `Applied revision ${SETUP.receipt.revision}: ${SETUP.receipt.applied_steps.map(setupTitle).join(', ') || 'no new changes'}.`),
        SETUP.receipt.pending.map(item => h('p', null, item.message || item.code))));
      out.push(h('details', {class: 'card'}, h('summary', null, 'Saved interview answers'), factsView(plan.saved_answers)));
    } else if (SETUP.busy) out.push(h('p', {role: 'status'}, 'Loading setup…'));
    SETUP.node.replaceChildren(...out);
  }

  // ---------- boot ----------
  function boot() {
    for (const [id, name] of [['today', 'home'], ['inbox', 'briefcase'], ['questions', 'question'], ['applied', 'plane'], ['settings', 'gear']]) {
      $(`[data-tab="${id}"] .tab-icon`).replaceChildren(icon(name));
    }
    $('#btn-refresh').append(icon('refresh'));
    $('#btn-keys').append(icon('keyboard'));
    $('#btn-pair').append(icon('gear'));
    $('#btn-refresh').addEventListener('click', () => refreshAll({ announce: true }));
    $('#btn-keys').addEventListener('click', showKeys);
    for (const event of ['input', 'change']) document.addEventListener(event, e => {
      dirtyPreferences(e.target.closest?.('form.settings-card'));
    });
    // Every link off this site opens in a new tab (the phone shell hands it to the system browser), wherever it was
    // drawn: a posting's link, a link inside a description, markdown or chat, Gmail, Settings or sign-in pages.
    document.addEventListener('click', event => {
      const link = event.target.closest?.('a[href]');
      if (!link || !/^https?:$|^mailto:$/.test(link.protocol) || link.origin === location.origin) return;
      if (!link.target) link.target = '_blank';
      if (!/noopener/.test(link.rel)) link.rel = (link.rel + ' noopener noreferrer').trim();
    }, true);
    chatBuild();
    chatSchedule();
    window.addEventListener('hashchange', () => render());
    WIDE.addEventListener('change', () => render({ data: true, detail: true }));
    // Stay current without a manual refresh: on return to the tab, and every two minutes while it is visible.
    // Stopped while hidden: checkFresh and chatPoll return at once. Coming back looks straight away.
    const back = () => { if (document.visibilityState === 'visible') { checkFresh(); chatPoll(); } else reloadForBuild(); };
    document.addEventListener('visibilitychange', back);
    window.addEventListener('focus', back);
    window.addEventListener('pageshow', (e) => { if (e.persisted) back(); });
    setInterval(() => checkFresh(), POLL_MS);
    // A dialog closing or a text box losing focus is when held-back work can land.
    $('#dialog').addEventListener('close', () => setTimeout(settle, 0));
    $('#viewer').addEventListener('close', () => setTimeout(settle, 0));
    document.addEventListener('focusout', () => setTimeout(settle, 0));
    document.addEventListener('pointerdown', () => { S.pointerDown = true; }, true);
    for (const end of ['pointerup', 'pointercancel']) document.addEventListener(end, () => { S.pointerDown = false; setTimeout(settle, 60); }, true);
    const opening = location.hash.match(/^#\/open\/([A-Za-z0-9_-]+)$/);
    if (opening) return openWithCode(opening[1]);
    if (S.token) { render(); refreshAll(); return; }
    render();
  }

  // Dismiss lives in the question detail; wire it from a delegated listener so the result card stays simple.
  document.addEventListener('click', (e) => {
    const b = e.target instanceof Element && e.target.closest('[data-dismiss]');
    if (!b) return;
    const q = S.qById.get(b.getAttribute('data-dismiss'));
    if (q) dismissQuestion(q);
  });

  async function openWithCode(code) {
    history.replaceState(null, '', location.pathname + '#/today');
    try {
      const res = await fetch('/web/open', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                             body: JSON.stringify({ code }) });
      const data = res.ok ? await res.json() : null;
      if (data && data.token) {
        S.token = data.token;
        S.authRefused = false;
        if (!saveToken(data.token)) toast('This browser blocks local storage; the pairing lasts until the tab closes.', 'error');
      } else {
        toast('This link has expired. Run career open again.', 'error');
      }
    } catch {
      toast('Could not reach your agent server.', 'error');
    }
    render();
    if (S.token) refreshAll();
  }

  boot();
})();
