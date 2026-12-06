(base = document) => {
  // Selectors are local to one root. Only an explicit host segment crosses it.
  const fail = (code, message) => { const error = new Error(message); error.code = code; throw error; };
  const root = el => el.getRootNode();
  const parent = el => el.parentElement || root(el).host || null;
  const closest = (el, selector) => {
    for (let node = el; node; node = parent(node)) if (node.matches?.(selector)) return node;
    return null;
  };
  const contains = (container, el) => {
    for (let node = el; node; node = parent(node)) if (node === container) return true;
    return false;
  };
  const all = (selector, scope = base) => {
    const found = [];
    const visit = current => {
      if (current.shadowRoot) visit(current.shadowRoot);
      for (const el of current.querySelectorAll('*')) {
        if (el.matches(selector)) found.push(el);
        if (el.shadowRoot) visit(el.shadowRoot);
      }
    };
    visit(scope);
    return found;
  };
  const one = (scope, selector) => {
    if (typeof selector !== 'string' || !selector.trim()) fail('ROOT_LOCATOR', 'A nonempty root-local selector is required.');
    let matches;
    try { matches = scope.querySelectorAll(selector); }
    catch (_) { fail('ROOT_LOCATOR', 'Invalid root-local CSS selector.'); }
    if (matches.length !== 1) fail('ROOT_AMBIGUOUS', 'Each locator segment must match exactly one element.');
    return matches[0];
  };
  const resolve = (locator, scope = base) => {
    if (typeof locator === 'string') return one(scope, locator);
    if (!locator || !Array.isArray(locator.roots) || typeof locator.selector !== 'string' ||
        Object.keys(locator).some(key => !['roots', 'selector'].includes(key))) fail('ROOT_LOCATOR', 'Use explicit shadow host segments and a leaf selector.');
    for (const segment of locator.roots) {
      const host = one(scope, segment);
      // No iframe/document or closed-root fallback is permitted.
      if (!host.shadowRoot || host.shadowRoot.mode !== 'open') fail('ROOT_INACCESSIBLE', 'The selected host has no accessible open shadow root.');
      scope = host.shadowRoot;
    }
    return one(scope, locator.selector);
  };
  const localSelector = (el, scope) => {
    if (el.id) {
      const candidate = el.localName + '#' + CSS.escape(el.id);
      if (scope.querySelectorAll(candidate).length === 1) return candidate;
    }
    const parts = [];
    for (let node = el; node && node !== scope; node = node.parentElement) {
      const peers = Array.from(node.parentNode.children).filter(peer => peer.localName === node.localName);
      parts.unshift(`${node.localName}:nth-of-type(${peers.indexOf(node) + 1})`);
    }
    const selector = parts.join(' > ');
    if (one(scope, selector) !== el) fail('ROOT_LOCATOR', 'Cannot describe this element exactly.');
    return selector;
  };
  const locator = el => {
    if (!el?.isConnected) fail('ROOT_LOCATOR', 'Only connected elements have a stable root path.');
    const leaf = localSelector(el, root(el)), roots = [];
    let scope = root(el);
    while (scope !== base) {
      const host = scope.host;
      if (!host || host.shadowRoot !== scope || scope.mode !== 'open') fail('ROOT_INACCESSIBLE', 'The element is outside the selected open document roots.');
      roots.unshift(localSelector(host, root(host)));
      scope = root(host);
    }
    const result = {roots, selector: leaf};
    if (resolve(result) !== el) fail('ROOT_LOCATOR', 'The root path did not resolve to its element.');
    return result;
  };
  const fieldAttribute = (el, attribute, strict=true) => {
    if (!el?.matches('input,select,textarea')) return '';
    const scope=root(el), form=el.form;
    let value=null;
    // Ancestor metadata belongs to one native control in the same root/form.
    // A label, a neighbouring field or an outer component is not a key source.
    for(let node=el;node && node!==form && node!==el.ownerDocument.body && root(node)===scope;node=node.parentElement) {
      if(!node.hasAttribute(attribute))continue;
      if(node!==el && node.closest('form')!==form) {
        if(strict)fail('NATIVE_KEY_AMBIGUOUS','Ancestor field metadata belongs to another native form.');
        return null;
      }
      const controls=node===el?[el]:Array.from(node.querySelectorAll('input,select,textarea')).filter(control=>control.type!=='hidden');
      if(controls.length!==1 || controls[0]!==el) {
        if(strict)fail('NATIVE_KEY_AMBIGUOUS','Field metadata must own exactly one native control.');
        return null;
      }
      const candidate=node.getAttribute(attribute);
      if(value!==null && candidate!==value) {
        if(strict)fail('NATIVE_KEY_AMBIGUOUS','Nested field metadata disagrees about the native key.');
        return null;
      }
      value=candidate;
    }
    return value===null?'':value;
  };
  const textLimit = el => {
    if (!(el?.tagName==='TEXTAREA' || el?.tagName==='INPUT' &&
        ['text','email','tel','url','search'].includes(el.type))) fail('FIELD_CONTRACT','Text limits require a native plaintext control.');
    const present=el.hasAttribute('maxlength'), raw=el.getAttribute('maxlength'), property=el.maxLength;
    if (typeof present!=='boolean' || (present ? typeof raw!=='string' : raw!==null) ||
        !Number.isSafeInteger(property)) fail('FIELD_CONTRACT','The native text-limit observation is malformed.');
    return {version:1,maxlength:{present,raw,property}};
  };
  return {all, locator, resolve, parent, closest, contains, root, fieldAttribute, textLimit};
}
