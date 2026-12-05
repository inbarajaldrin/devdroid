(core, observation) => {
  // Site references are observations, never permission to execute an action.
  const fail = message => { const error = new Error(message); error.code = 'SITE_STATE_UNREADABLE'; throw error; };
  if (!core || !Array.isArray(core.fields) || !observation || typeof observation.platform !== 'string' ||
      !observation.platform.trim() || !observation.state || typeof observation.state !== 'object' ||
      observation.fields !== undefined && !Array.isArray(observation.fields)) fail('Supply native fields and an explicit site observation.');
  const dom = (__DOM_ROOTS__)(document);
  const structured = __STRUCTURED_FIELDS__;
  const prompt = __PROMPT_READER__;
  const observedFields = observation.fields ?? (Array.isArray(observation.state) ? observation.state : []);
  const redact = value => value && typeof value === 'object' && !Array.isArray(value) &&
    (value.type === 'password' || /\b(?:password|passphrase|passcode|otp|totp|captcha|one[- ]time(?: code)?|verification code)\b/i.test([value.label, value.name, value.autocomplete].join(' ')))
    ? {...value, value: ''} : value;
  const page = {...core, fields: core.fields.map(field => ({...field})),
    site_state: Array.isArray(observation.state) ? observation.state.map(redact) : observation.state,
    site_fields: observedFields.map(redact),
    handled_selectors: [...(core.handled_selectors || [])], unknown: [...(core.unknown || [])],
    unreadable: [...(core.unreadable || [])], errors: [...(core.errors || [])],
    safety_fields: core.safety_fields || core.fields, safety_controls: core.safety_controls || core.controls || []};
  const text = el => (el?.innerText || el?.textContent || '').replace(/\s+/g, ' ').trim();
  const visible = el => {
    if (!el?.getClientRects().length) return false;
    for (let node = el; node; node = dom.parent(node)) {
      const style = getComputedStyle(node);
      if (node.hidden || node.inert || node.getAttribute('aria-hidden') === 'true' ||
          style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) return false;
    }
    return true;
  };
  const resolve = selector => { try { return dom.resolve(selector); } catch { return null; } };
  const selector = el => {
    if (dom.root(el) === document && el.id && document.querySelectorAll('#' + CSS.escape(el.id)).length === 1) return '#' + CSS.escape(el.id);
    const locator = dom.locator(el);
    return locator.roots.length ? locator : locator.selector;
  };
  const same = (a, b) => {
    const left = resolve(a), right = resolve(b);
    return !!left && left === right;
  };
  const reference = ref => {
    if (!ref) return null;
    if (typeof ref === 'string' || Array.isArray(ref.roots)) return resolve(ref);
    if (typeof ref.sel !== 'string' || ref.nth !== null && ref.nth !== undefined && (!Number.isInteger(ref.nth) || ref.nth < 0)) return null;
    let nodes;
    try { nodes = document.querySelectorAll(ref.sel); } catch { return null; }
    const el = ref.nth == null ? nodes.length === 1 ? nodes[0] : null : nodes[ref.nth];
    if (!el) return null;
    const facts = ref.facts || {};
    if (facts.tag && facts.tag !== el.localName || facts.type != null && facts.type !== el.getAttribute('type') ||
        facts.role != null && facts.role !== el.getAttribute('role') ||
        facts.aid && facts.aid !== el.id && facts.aid !== el.getAttribute('data-automation-id')) return null;
    return el;
  };
  const native = el => core.fields.filter(field => same(field.selector, selector(el)) ||
    field.write?.parts?.some(part => same(part.selector, selector(el))));
  const problem = (field, reason) => {
    const message = 'Site field unreadable: ' + (field.label || field.id || field.widget || 'unnamed') + ' (' + reason + ')';
    page.unreadable.push(message);
    page.unknown.push({selector: null, reason: message, code: 'SITE_STATE_UNREADABLE'});
  };
  const account = (elements, field) => {
    const owned = new Set(elements);
    const covered = value => { const el = resolve(value); return !!el && owned.has(el); };
    const removed = page.unknown.filter(item => covered(item.selector));
    page.unknown = page.unknown.filter(item => !covered(item.selector));
    page.unreadable = page.unreadable.filter(reason => !removed.some(item => item.reason === reason) ||
      page.unknown.some(item => item.reason === reason));
    for (const el of elements) {
      const aliases = [selector(el), ...(core.fields || []).filter(f => covered(f.selector)).map(f => f.selector),
        ...(core.unknown || []).filter(item => resolve(item.selector) === el).map(item => item.selector)];
      for (const value of aliases) if (!page.handled_selectors.some(item => item.field === field.name && same(item.selector, value)))
        page.handled_selectors.push({selector: value, field: field.name});
    }
    field.human_only ||= core.fields.some(f => covered(f.selector) && f.human_only);
    page.fields = page.fields.filter(f => !covered(f.selector));
    page.fields.push(field);
  };
  const stopped = el => native(el).some(field => field.human_only) ||
    el.matches('input[type=password],[autocomplete=one-time-code],[autocomplete=current-password],[autocomplete=new-password]');
  const rows = page.site_fields;
  for (const field of rows) {
    if (!field || typeof field !== 'object') { problem({}, 'invalid observation'); continue; }
    // SmartRecruiters reports root-local IDs without a root path. The native
    // reader owns those paths; an ID alone cannot choose between shadow roots.
    if (observation.platform === 'smartrecruiters') {
      if (field.visible === false || field.type === 'hidden') continue;
      const matches = dom.all('input,select,textarea').filter(el => el.id === (field.id || '') && el.localName === field.tag);
      if (!matches.some(el => native(el).length)) problem(field, 'no native root-scoped field');
      continue;
    }
    if (field.visible === false) continue;
    if (typeof field.label !== 'string' || !field.label.trim()) { problem(field, 'missing question label'); continue; }
    const refs = field.refs || {};
    if (field.widget === 'date') {
      const units = ['month', 'day', 'year'].filter(unit => refs[unit]);
      const parts = units.map(unit => reference(refs[unit]));
      if (!units.includes('month') || !units.includes('year') || parts.some(el => !el || !visible(el)) || new Set(parts).size !== parts.length) {
        problem(field, 'missing or ambiguous date parts'); continue;
      }
      const existing = core.fields.find(f => f.type === 'date-parts' && f.write.parts.length === parts.length &&
        f.write.parts.every(part => parts.includes(resolve(part.selector))));
      if (existing) continue;
      const automation = {month: 'dateSectionMonth-input', day: 'dateSectionDay-input', year: 'dateSectionYear-input'};
      if (!units.every((unit, index) => parts[index].getAttribute('data-automation-id') === automation[unit])) {
        problem(field, 'date unit reference disagrees with its control'); continue;
      }
      // Unit identity comes from the observed Workday refs, calendar validity
      // and the complete native write contract come from the shared reader.
      const result = structured({queryAll: dom.all, visible, selector, humanOnly: stopped,
        label: el => parts.includes(el) ? units[parts.indexOf(el)] : text(el)});
      const found = result.fields.find(f => f.write.parts.length === parts.length && f.write.parts.every(part => parts.includes(resolve(part.selector))));
      if (!found) { problem(field, 'date has no bounded labelled group'); continue; }
      found.name = found.visible_name = field.label.trim();
      found.required ||= !!field.required;
      account([...parts, resolve(found.selector)], found);
      continue;
    }
    if (field.widget === 'multiselect' && refs.search) {
      const search = reference(refs.search);
      const binding = (Array.isArray(observation.prompt_bindings) ? observation.prompt_bindings : []).find(item => item && reference(item.search) === search);
      const root = binding && reference(binding.root);
      if (!search || !root || !Array.isArray(binding.chips) || !Array.isArray(binding.options) || !Array.isArray(binding.path)) {
        problem(field, 'prompt needs observed ownership, chips and branch path'); continue;
      }
      if ([...binding.chips, ...binding.options].some(item => !item || typeof item !== 'object')) {
        problem(field, 'invalid prompt chip or option observation'); continue;
      }
      const result = prompt({root, search, popup: reference(binding.popup), visible, selector,
        label: el => el === root ? field.label : el.getAttribute('aria-label') || text(el), humanOnly: stopped,
        chips: binding.chips.map(item => ({...item, element: reference(item.ref)})),
        options: binding.options.map(item => ({...item, element: reference(item.ref)})),
        path: binding.path, commit: binding.commit ?? null, ownershipEvidence: binding.ownership_evidence || '',
        noResults: reference(binding.no_results), context: field.section || ''});
      if (!result.field) { for (const item of result.unknown) problem(field, item.reason); continue; }
      result.field.required ||= !!field.required;
      account(result.handled, result.field);
      continue;
    }
    const refsToRead = ['input', 'box', 'file', 'button'].filter(key => refs[key]).map(key => reference(refs[key]));
    const options = Array.isArray(field.options) ? field.options : [];
    if (['radio', 'checkbox_group'].includes(field.widget)) refsToRead.push(...options.map(option => reference(option?.ref)));
    if (!refsToRead.length || refsToRead.some(el => !el)) { problem(field, 'missing or ambiguous selector reference'); continue; }
    const matches = [...new Set(refsToRead.flatMap(native))];
    if (matches.length !== 1) { problem(field, 'no single native field contract'); continue; }
    const raw = matches[0];
    const supported = {text: ['text','email','tel','number','url','search','date','month','time','datetime-local','week','password'],
      textarea: ['textarea'], checkbox: ['checkbox'], file: ['file'], select: ['select'], radio: ['radio'],
      checkbox_group: ['multiselect'], typeahead: ['combobox'], dropdown: ['combobox'], combobox: ['combobox']}[field.widget];
    if (!supported?.includes(raw.type) || ['typeahead','dropdown','combobox'].includes(field.widget) && !raw.choice) {
      problem(field, 'widget lacks a grounded native write contract'); continue;
    }
    // Already-readable native fields retain their labels, value, upload digest,
    // option identity, query catalogue and comparison rules without rebuilding.
    const target = page.fields.find(f => same(f.selector, raw.selector));
    if (target) target.required ||= !!field.required;
  }
  const state = observation.state;
  if (!Array.isArray(state)) {
    if (Array.isArray(state.errors)) page.errors.push(...state.errors.filter(value => typeof value === 'string'));
    page.challenge ||= state.captcha_visible === true;
    page.busy ||= state.loading === true || state.location_busy === true || state.resume?.working === true;
    if (state.crashed === true) page.unreadable.push('Site reader reported a crashed application page');
    if (state.resume?.failure === true || state.resume?.oversize === true) page.errors.push('Resume upload failed');
    if (typeof state.step === 'string' && state.step.trim()) page.step = {id: core.url + '#' + state.step, label: state.step};
  }
  const repeated = new Set(page.fields.filter((field, index, fields) => fields.some((other, j) => j !== index && field.name === other.name)).map(field => field.name));
  for (const field of page.fields) if (repeated.has(field.name) && field.section) {
    const previous = field.name;
    field.name = field.section + ' / ' + field.name;
    const root = resolve(field.selector);
    page.handled_selectors = page.handled_selectors.map(item => item.field === previous && root &&
      dom.contains(root, resolve(item.selector)) ? {...item, field: field.name} : item);
  }
  const duplicateNames = page.fields.filter((field, index, fields) => fields.some((other, j) => j !== index && field.name === other.name));
  if (duplicateNames.length) page.unreadable.push('Site fields need distinct question names: ' + [...new Set(duplicateNames.map(f => f.name))].join('; '));
  page.errors = [...new Set(page.errors)];
  page.unreadable = [...new Set(page.unreadable)];
  return page;
}
