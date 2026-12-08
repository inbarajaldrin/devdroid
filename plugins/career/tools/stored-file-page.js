(core, observed, binding, dom) => {
  'use strict';
  // Projection only. The caller validates the observer source and later binds
  // selected server assets to verified local bytes in this same DOM transaction.
  const fail = reason => { throw Object.assign(new Error(reason), {code: 'STORED_FILE_PROJECTION'}); };
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const shape = (value, required, optional = []) => object(value) &&
    required.every(key => Object.hasOwn(value, key)) &&
    Object.keys(value).every(key => required.includes(key) || optional.includes(key));
  const text = value => typeof value === 'string' && !!value.trim();
  const locator = value => shape(value, ['roots', 'selector']) &&
    Array.isArray(value.roots) && value.roots.every(text) && text(value.selector);
  const clone = value => structuredClone(value);
  if (!object(core) || !Array.isArray(core.fields) || !Array.isArray(core.unknown) || !Array.isArray(core.unreadable) ||
      !shape(binding, ['version', 'enabled', 'material_role', 'name', 'observer_sha256']) || binding.version !== 1 ||
      typeof binding.enabled !== 'boolean' || !['resume', 'portfolio', 'cover_letter'].includes(binding.material_role) ||
      !text(binding.name) || typeof binding.observer_sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(binding.observer_sha256))
    fail('Supply native inventory and an explicit version-one material binding.');
  if (!binding.enabled) return clone(core);
  if (!dom || ['resolve', 'contains', 'root', 'all', 'parent', 'closest'].some(key => typeof dom[key] !== 'function') ||
      !shape(observed, ['scope', 'url', 'surface', 'cards', 'truncated'], ['upload', 'challenge', 'signed_out']) ||
      observed.scope !== 'dialog' || observed.url !== core.url || observed.truncated !== false ||
      ['challenge', 'signed_out'].some(key => Object.hasOwn(observed, key) && observed[key] !== false) ||
      Object.hasOwn(observed, 'upload') && observed.upload !== null ||
      !shape(observed.surface, ['kind', 'locator', 'form']) || observed.surface.kind !== 'dialog' ||
      !locator(observed.surface.locator) || !(observed.surface.form === null || locator(observed.surface.form)) ||
      !Array.isArray(observed.cards) || !observed.cards.length || observed.cards.length > 1000)
    fail('Use the complete current dialog observation.');
  const resolve = value => { try { return dom.resolve(value); } catch { return null; } };
  const surface = resolve(observed.surface.locator), document = surface?.ownerDocument;
  const visible = element => {
    if (!element?.isConnected || !element.getClientRects().length) return false;
    for (let node = element; node; node = dom.parent(node)) {
      const style = getComputedStyle(node);
      if (node.hidden || node.inert || node.getAttribute('aria-hidden') === 'true' ||
          style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) return false;
    }
    return true;
  };
  if (!surface || document?.location?.href !== observed.url || !visible(surface) ||
      !(surface.tagName === 'DIALOG' ? surface.open === true : surface.getAttribute('role') === 'dialog'))
    fail('The observed application dialog is absent or changed.');
  const root = dom.root(surface);
  const owned = element => !!element && element.isConnected && element.ownerDocument === document && dom.root(element) === root;
  const form = observed.surface.form === null ? null : resolve(observed.surface.form);
  if (form !== null && (!owned(form) || form.tagName !== 'FORM') || observed.surface.form !== null && form === null)
    fail('The observed native form is absent or changed.');
  const controls = new Set(), containers = new Set(), ids = new Set(), selected = [];
  let groupName;
  for (const card of observed.cards) {
    if (!shape(card, ['id', 'name', 'when', 'selected', 'ref', 'control', 'container']) ||
        !(card.id === null || text(card.id)) || !text(card.name) ||
        !(card.when === null || typeof card.when === 'string') || typeof card.selected !== 'boolean' ||
        !shape(card.control, ['locator', 'tag', 'type']) || card.control.tag !== 'input' || card.control.type !== 'radio' ||
        !locator(card.control.locator) || !locator(card.container) ||
        !shape(card.ref, ['selector', 'tag']) || !text(card.ref.selector) || !['input', 'label'].includes(card.ref.tag))
      fail('Every stored card needs its exact native radio, container and current reference.');
    const control = resolve(card.control.locator), container = resolve(card.container), ref = resolve(card.ref.selector);
    if (!owned(control) || !owned(container) || !owned(ref) || controls.has(control) || containers.has(container) ||
        control.tagName !== 'INPUT' || control.type !== 'radio' || !text(control.name) ||
        groupName !== undefined && control.name !== groupName || control.form !== form || control.closest('form') !== form ||
        control.checked !== card.selected || !dom.contains(surface, container) || !dom.contains(container, control) ||
        !dom.contains(surface, ref) || !dom.contains(container, ref) || !visible(container) ||
        !(visible(ref) || card.ref.tag === 'input' && Array.from(ref.labels || []).some(visible)) ||
        ref.localName !== card.ref.tag || (card.ref.tag === 'label' ? ref.control !== control : ref !== control) ||
        (container.getAttribute('data-file-id') || null) !== card.id ||
        card.id !== null && ids.has(card.id))
      fail('Stored cards do not match one owned native radio group.');
    if (card.selected && (control.disabled || control.matches(':disabled') || dom.closest(control, '[aria-disabled=true]')))
      fail('The selected stored-file control is disabled.');
    groupName = control.name;
    controls.add(control); containers.add(container);
    if (card.id !== null) ids.add(card.id);
    if (card.selected) selected.push(card);
  }
  const complete = dom.all('input').filter(input => input.type === 'radio' && dom.root(input) === root &&
    input.form === form && input.name === groupName);
  if (selected.length > 1 || complete.length !== controls.size || complete.some(control => !controls.has(control)))
    fail('The observation must cover the entire native radio group.');
  const consumed = selector => controls.has(resolve(selector));
  const native = core.fields.filter(field => consumed(field.selector));
  if (native.some(field => field.type !== 'radio') || core.fields.some(field => resolve(field.selector) === surface))
    fail('The material proxy conflicts with another native field.');
  const remaining = core.fields.filter(field => !consumed(field.selector));
  if (remaining.some(field => field.name === binding.name)) fail('The explicit material label is ambiguous.');
  const field = {
    name: binding.name, selector: clone(observed.surface.locator), type: 'file',
    material_role: binding.material_role, value: selected[0]?.name || '',
    upload_native: false, write: {command: 'upload'}, compare: {mode: 'exact'},
    required: native.some(field => !!field.required) || complete.some(control => control.required),
    human_only: native.some(field => !!field.human_only),
    saved_file: {version: 1, material_role: binding.material_role,
      observer_sha256: binding.observer_sha256, observation: clone(observed)}
  };
  // Free-form native context can contain preceding cards and change with their
  // order. Retain only a shared native section proved by its own outside legend.
  const group = complete[0].closest('fieldset'), section = native[0]?.section;
  const legend = group?.querySelector(':scope > legend');
  if (owned(group) && dom.contains(surface, group) && visible(legend) &&
      complete.every(control => control.closest('fieldset') === group) &&
      [...containers].every(container => !dom.contains(container, legend)) &&
      text(section) && native.every(field => field.section === section) &&
      (legend.innerText || legend.textContent || '').replace(/\s+/g, ' ').trim() === section) {
    field.section = section;
    field.context = section;
    if (native.every(field => field.visible_name === section)) field.visible_name = section;
  }
  // Only exact native radio selectors are accounted. A container is never an
  // alias for all of its descendants, even when it is this field's selector.
  const removed = core.unknown.filter(item => consumed(item.selector));
  const unknown = core.unknown.filter(item => !consumed(item.selector));
  const explained = reason => removed.some(item => item.reason === reason) &&
    !unknown.some(item => item.reason === reason) &&
    !remaining.some(field => field.unreadable === reason || field.unreadable?.includes?.(reason));
  const handled = clone(core.handled_selectors || []);
  const aliases = [...observed.cards.map(card => card.control.locator), ...native.map(field => field.selector),
    ...removed.map(item => item.selector)];
  for (const selector of aliases) {
    const element = resolve(selector);
    if (!handled.some(item => item.field === binding.name && resolve(item.selector) === element &&
        JSON.stringify(item.selector) === JSON.stringify(selector))) handled.push({selector: clone(selector), field: binding.name});
  }
  return {...clone(core), fields: [...clone(remaining), field], unknown: clone(unknown),
    unreadable: core.unreadable.filter(reason => !explained(reason)), handled_selectors: handled,
    safety_fields: clone(core.safety_fields || core.fields), safety_controls: clone(core.safety_controls || core.controls || [])};
}
