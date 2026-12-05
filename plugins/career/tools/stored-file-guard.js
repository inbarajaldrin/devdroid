(approved, observed, dom) => {
  'use strict';
  // The caller owns descriptor provenance, receipt/byte/request validation and
  // the surrounding DOM transaction. This predicate only compares selection.
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const shape = (value, required, optional = []) => object(value) &&
    required.every(key => Object.hasOwn(value, key)) &&
    Object.keys(value).every(key => required.includes(key) || optional.includes(key));
  const text = value => typeof value === 'string' && !!value.trim();
  const locator = value => shape(value, ['roots', 'selector']) && Array.isArray(value.roots) &&
    value.roots.every(text) && text(value.selector);
  const surface = value => shape(value, ['kind', 'locator', 'form']) && value.kind === 'dialog' &&
    locator(value.locator) && (value.form === null || locator(value.form));
  const ref = value => shape(value, ['selector', 'tag']) && text(value.selector) && ['input', 'label'].includes(value.tag);
  const asset = value => shape(value, ['id', 'name', 'when']) && text(value.id) && text(value.name) &&
    (value.when === null || typeof value.when === 'string');
  const same = (left, right) => {
    if (left === right) return true;
    if (!left || !right || typeof left !== 'object' || typeof right !== 'object' || Array.isArray(left) !== Array.isArray(right)) return false;
    const keys = Object.keys(left).sort(), other = Object.keys(right).sort();
    return keys.length === other.length && keys.every((key, index) => key === other[index] && same(left[key], right[key]));
  };
  try {
    if (!shape(approved, ['asset', 'scope', 'url', 'surface', 'control', 'container', 'ref']) ||
        !shape(observed, ['scope', 'url', 'surface', 'cards', 'truncated'], ['upload', 'challenge', 'signed_out']) ||
        ['challenge', 'signed_out'].some(key => Object.hasOwn(observed, key) && observed[key] !== false) ||
        !asset(approved.asset) || approved.scope !== 'dialog' || observed.scope !== 'dialog' ||
        !text(approved.url) || observed.url !== approved.url || observed.truncated !== false ||
        !surface(approved.surface) || !surface(observed.surface) || !same(approved.surface, observed.surface) ||
        !locator(approved.control) || !locator(approved.container) || !ref(approved.ref) ||
        !Array.isArray(observed.cards) || !observed.cards.length || observed.cards.length > 1000 ||
        !dom || ['resolve', 'contains', 'root'].some(key => typeof dom[key] !== 'function')) return false;

    const dialog = dom.resolve(approved.surface.locator), document = dialog.ownerDocument;
    if (!dialog.isConnected || !document || document.location?.href !== approved.url ||
        !(dialog.tagName === 'DIALOG' ? dialog.open === true : dialog.getAttribute('role') === 'dialog')) return false;
    const root = dom.root(dialog);
    const owned = element => !!element && element.isConnected === true && element.ownerDocument === document && dom.root(element) === root;
    const form = approved.surface.form === null ? null : dom.resolve(approved.surface.form);
    if (form !== null && (!owned(form) || form.tagName !== 'FORM')) return false;

    const ids = new Set(), controls = new Set(), containers = new Set(), selected = [];
    for (const card of observed.cards) {
      if (!object(card) || !Object.hasOwn(card, 'id') || !text(card.name) ||
          !Object.hasOwn(card, 'when') || !(card.when === null || typeof card.when === 'string') ||
          typeof card.selected !== 'boolean' || !(card.id === null || text(card.id)) ||
          !shape(card.control, ['locator', 'tag', 'type']) || card.control.tag !== 'input' || card.control.type !== 'radio' ||
          !locator(card.control.locator) || !locator(card.container)) return false;
      if (card.id !== null) {
        if (ids.has(card.id)) return false;
        ids.add(card.id);
      }
      const control = dom.resolve(card.control.locator), container = dom.resolve(card.container);
      if (!owned(control) || !owned(container) || controls.has(control) || containers.has(container) ||
          control.tagName !== 'INPUT' || control.type !== 'radio' || control.checked !== card.selected ||
          !dom.contains(dialog, container) || !dom.contains(container, control) ||
          control.form !== form || control.closest('form') !== form ||
          (container.getAttribute('data-file-id') || null) !== card.id) return false;
      controls.add(control); containers.add(container);
      if (card.selected) selected.push({card, control, container});
    }
    if (selected.length !== 1) return false;
    const {card, control, container} = selected[0];
    if (!same({id: card.id, name: card.name, when: card.when}, approved.asset) ||
        !same(card.control.locator, approved.control) || !same(card.container, approved.container) ||
        !ref(card.ref) || !same(card.ref, approved.ref) ||
        dom.resolve(approved.control) !== control || dom.resolve(approved.container) !== container ||
        control.disabled || control.matches(':disabled') || control.closest('[inert],[aria-disabled=true]')) return false;

    // Legacy click/check refs are document-local; they never pierce shadow roots.
    const target = dom.resolve(approved.ref.selector);
    if (!owned(target) || target.tagName.toLowerCase() !== approved.ref.tag || !dom.contains(dialog, target) ||
        target.closest('[inert],[aria-disabled=true]')) return false;
    if (approved.ref.tag === 'label' ? target.control !== control : target !== control) return false;
    return true;
  } catch {
    return false;
  }
}
