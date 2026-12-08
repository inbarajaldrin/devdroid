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
  // A site reference to a <label> (drawn radios and checkboxes) means the control it labels; an option
  // control belongs to the native field that lists it among its option selectors.
  const native = ref => {
    const el = ref?.localName === 'label' && ref.control ? ref.control : ref;
    return core.fields.filter(field => same(field.selector, selector(el)) ||
      field.write?.parts?.some(part => same(part.selector, selector(el))) ||
      Object.values(field.option_selectors || {}).some(option => same(option, selector(el))));
  };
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
    const menuBindings = Array.isArray(observation.menu_bindings) ? observation.menu_bindings : [];
    const menuMatches = refs.button ? menuBindings.filter(item => item && reference(item.button) === reference(refs.button)) : [];
    if (menuMatches.length) {
      const binding=menuMatches[0], button=reference(refs.button), root=reference(binding.root), label=reference(binding.label);
      const popup=binding.popup?reference(binding.popup):null, owner=binding.owner, display=binding.display;
      const nativeForm=button && dom.closest(button,'form');
      const exact=ref=>ref && (typeof ref==='string' || ref.nth==null);
      const available=el=>el && visible(el) && !el.matches(':disabled') && !dom.closest(el,'[inert],[aria-disabled=true]');
      const action=el=>available(el) && el.matches('button') && el.type==='button' && !el.hasAttribute('formaction');
      const roleItem=el=>['menuitem','menuitemradio','option'].includes(el.getAttribute('role'));
      const sensitive=el=>stopped(el) || /\b(?:password|passphrase|passcode|captcha|authenticator|otp|totp|2fa|mfa|one[- ]time|verification code|security question)\b/i.test(
        [text(el),el.getAttribute('aria-label'),el.getAttribute('autocomplete'),el.id].join(' '));
      if (menuMatches.length!==1 || rows.filter(row=>reference(row?.refs?.button)===button).length!==1 ||
          field.widget!=='select' || ![refs.button,binding.root,binding.label,...(binding.popup?[binding.popup]:[])].every(exact) ||
          !root || !label || !button || root.matches('form,body,html') || dom.root(root)!==document || dom.root(button)!==document ||
          !nativeForm || !dom.contains(nativeForm,root) ||
          !dom.contains(root,button) || !dom.contains(root,label) || !available(root) || !action(button) ||
          !owner || typeof owner.attribute!=='string' || !/^(?:aria-controls|data-[a-z0-9-]+)$/.test(owner.attribute) ||
          typeof owner.value!=='string' || !owner.value || button.getAttribute(owner.attribute)!==owner.value ||
          dom.all('button').filter(el=>el.getAttribute(owner.attribute)===owner.value).length!==1 ||
          !display || typeof display.raw_text!=='string' || typeof display.value!=='string' ||
          text(button)!==display.raw_text || field.value!==display.value ||
          (display.value!==display.raw_text && !(display.value==='' && display.empty_text===display.raw_text)) ||
          !Array.isArray(binding.items)) {
        problem(field,'button-menu needs exact native ownership and a non-submitting button'); continue;
      }
      const matchingPopups=dom.all('[id]').filter(el=>el.id===owner.value);
      const nativeMembers=dom.all('input,select,textarea',root);
      if (nativeMembers.some(el=>!el.matches('select') || el.getAttribute('aria-hidden')!=='true' || visible(el) || el.options.length) ||
          dom.all('button,a[href]',root).some(el=>el!==button)) {
        problem(field,'button-menu root contains another native field or action'); continue;
      }
      if (matchingPopups.length>(popup?1:0) || popup && (matchingPopups[0]!==popup || dom.root(popup)!==document ||
          dom.contains(popup,root) || !['menu','listbox'].includes(popup.getAttribute('role')))) {
        problem(field,'ambiguous button-menu popup ownership'); continue;
      }
      const opened=!!popup && visible(popup), live=[];
      let invalid=false;
      for (const item of binding.items) {
        const el=reference(item?.ref);
        if (!item || !exact(item.ref) || !popup || !el || !dom.contains(popup,el) || !roleItem(el) || !action(el) ||
            text(el)!==item.text || !item.text || dom.all('input,select,textarea,a[href],button',el).length) { invalid=true; break; }
        live.push({label:item.text,selector:selector(el),key:el.id || '',enabled:true});
      }
      const allItems=popup?dom.all('[role=menuitem],[role=menuitemradio],[role=option]',popup):[];
      const shown=allItems.filter(visible);
      if (invalid || popup && dom.all('button,input,select,textarea,a[href]',popup).some(el=>!allItems.includes(el)) ||
          (!opened && live.length) || opened && (shown.length!==live.length ||
          shown.some(el=>!live.some(item=>resolve(item.selector)===el))) ||
          new Set(live.map(item=>item.label)).size!==live.length || new Set(live.map(item=>item.selector)).size!==live.length) {
        problem(field,'button-menu items need complete unique native button identities'); continue;
      }
      const menu={root_selector:selector(root),button_selector:selector(button),label_selector:selector(label),
        form_selector:selector(nativeForm),popup_id:owner.value,owner:{attribute:owner.attribute,value:owner.value},label_text:text(label),empty_text:display.empty_text};
      const cached=observation.choice_catalog?.[selector(button)];
      const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
      const stored=Array.isArray(cached?.options)?cached.options:[];
      const cachedValid=cached?.kind==='button-menu' && cached.label===field.label && equal(cached.menu,menu) && !!popup &&
        stored.length===allItems.length && stored.length>0 && new Set(stored.map(item=>item.label)).size===stored.length &&
        stored.every((item,index)=>resolve(item.selector)===allItems[index] && text(allItems[index])===item.label &&
          allItems[index].matches('button') && allItems[index].type==='button' && !allItems[index].disabled &&
          !allItems[index].hasAttribute('formaction'));
      const options=opened?live:cachedValid?stored:[];
      const found={name:field.label,visible_name:field.label,id:button.id || '',selector:selector(button),
        form:dom.closest(button,'form')?selector(dom.closest(button,'form')):null,type:'select',
        required:!!field.required || root.getAttribute('aria-required')==='true' || button.getAttribute('aria-required')==='true',
        value:display.value,options:options.map(item=>item.label),context:field.section || '',
        human_only:sensitive(button) || sensitive(label) || sensitive(root) || allItems.some(sensitive),
        write:{command:'inspect-choice'},compare:{mode:'exact'},
        choice:{kind:'button-menu',label:field.label,open_selector:selector(button),requires_search:false,
          expanded:opened,live,loading:!![root,popup].filter(Boolean).find(el=>el.getAttribute('aria-busy')==='true'),
          ready:opened,inspected:cachedValid,menu,display:{raw_text:display.raw_text,empty_text:display.empty_text}}};
      found.choice_identity={kind:'button-menu',menu};
      if (typeof found.selector!=='string' || options.some(item=>typeof item.selector!=='string')) {
        problem(field,'rooted button-menu actions are not supported'); continue;
      }
      // Only these exact observed nodes are accounted. Descendant fields and
      // unrelated unknowns keep their own native contracts and safety inventory.
      account([root,label,button,...(popup?[popup]:[]),...allItems],found);
      continue;
    }
    if (field.widget === 'date') {
      const units = ['month', 'day', 'year'].filter(unit => refs[unit]);
      const parts = units.map(unit => reference(refs[unit]));
      // A year on its own (Workday's education years) is one native text box under the site's label.
      if (units.length === 1 && units[0] === 'year') {
        const year = parts[0], owners = year && visible(year) && year.getAttribute('data-automation-id') === 'dateSectionYear-input' ? native(year) : [];
        if (owners.length !== 1 || !['text', 'number', 'tel'].includes(owners[0].type) || !['fill', 'type'].includes(owners[0].write?.command)) {
          problem(field, 'year needs one native text box'); continue;
        }
        account([year], {...owners[0], name: field.label.trim(), visible_name: field.label.trim(), section: field.section || owners[0].section || '',
          required: !!owners[0].required || !!field.required});
        continue;
      }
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
      if (typeof field.section === 'string' && field.section.trim()) found.section = field.section.trim();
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
        path: binding.path, commit: binding.commit ?? null, searchTrigger: binding.search_trigger ?? null, ownershipEvidence: binding.ownership_evidence || '',
        noResults: reference(binding.no_results), context: field.section || ''});
      if (!result.field) { for (const item of result.unknown) problem(field, item.reason); continue; }
      result.field.required ||= !!field.required;
      if (typeof field.section === 'string' && field.section.trim()) result.field.section = field.section.trim();
      account(result.handled, result.field);
      continue;
    }
    const refsToRead = ['input', 'box', 'file', 'button'].filter(key => refs[key]).map(key => reference(refs[key]));
    const options = Array.isArray(field.options) ? field.options : [];
    if (['radio', 'checkbox_group'].includes(field.widget)) refsToRead.push(...options.map(option => reference(option?.ref)));
    if (!refsToRead.length || refsToRead.some(el => !el)) { problem(field, 'missing or ambiguous selector reference'); continue; }
    const matches = [...new Set(refsToRead.flatMap(native))];
    // A site question that groups separate native checkboxes (Workday's disability boxes: one legend, no shared
    // name) is one multi-select of exactly those boxes. Each box keeps its own native check/uncheck write.
    if (field.widget === 'checkbox_group' && matches.length > 1 && matches.length === options.length &&
        matches.every(raw => raw.type === 'checkbox' && raw.write?.command === 'check' && typeof raw.selector === 'string')) {
      const boxes = options.map(option => reference(option?.ref)), labels = options.map(option => typeof option?.text === 'string' ? option.text.trim() : '');
      const owners = boxes.map(box => native(box));
      if (owners.some(found => found.length !== 1) || new Set(owners.map(found => found[0])).size !== boxes.length ||
          labels.some(label => !label) || new Set(labels).size !== labels.length) { problem(field, 'checkbox group needs one named native box per option'); continue; }
      const members = owners.map(found => found[0]);
      const found = {name: field.label.trim(), visible_name: field.label.trim(), id: '', selector: members[0].selector, form: members[0].form,
        type: 'multiselect', required: !!field.required || members.some(raw => raw.required), context: field.section || field.label.trim(), section: field.section || '',
        options: labels, option_selectors: Object.fromEntries(labels.map((label, index) => [label, members[index].selector])),
        value: labels.filter((label, index) => members[index].value === 'Yes').join('; '),
        human_only: members.some(raw => raw.human_only), write: {command: 'toggle-options'}, compare: {mode: 'exact'}};
      account(boxes, found);
      continue;
    }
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
    // A native control the page leaves unnamed takes the site's question label; a named one keeps its own.
    if (target && !String(target.name || '').trim()) target.name = target.visible_name = field.label.trim();
    // A site section (a repeated block such as "Education 2") names otherwise identical questions apart.
    if (target && typeof field.section === 'string' && field.section.trim() && !target.section) target.section = field.section.trim();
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
