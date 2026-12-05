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
  return {all, locator, resolve, parent, closest, contains, root};
}
