CareerMod.register({api_version: 2, hooks: {
  grouping({DATA}) {
    const locations = [...new Set(DATA.postings.map(posting => posting.location || 'Unspecified'))];
    return locations.map((location, index) => ({id: 'location-' + index, label: 'My region: ' + location,
      posting_ids: DATA.postings.filter(posting => (posting.location || 'Unspecified') === location).map(posting => posting.id)}));
  },
  wording() { return {'listings.search': 'Search my opportunities', 'listings.review': 'My shortlist candidates'}; },
  style() { return {color: '#123456', backgroundColor: '#eeeeff', fontSize: 17, padding: 12, gap: 8}; },
  async layout({DATA, ACTIONS}) {
    let network = 'blocked';
    try { await fetch('/web/api/postings'); network = 'unexpected'; } catch {}
    const isolated = typeof document === 'undefined' && typeof localStorage === 'undefined' &&
      !Object.hasOwn(DATA, 'token') && Object.isFrozen(DATA) && Object.isFrozen(DATA.postings) &&
      DATA.postings.every(Object.isFrozen) && !Object.values(ACTIONS).some(value => typeof value === 'function');
    return [{id: 'focus', tab: 'today', title: 'My workbench', blocks: [
      {type: 'text', text: 'Worker network ' + network + '; isolated: ' + isolated},
      {type: 'text', text: '<script>literal user wording</script>'},
      {type: 'row', children: DATA.postings.map(posting => ({type: 'action', name: 'posting.approve', id: posting.id}))},
      {type: 'stack', children: DATA.postings.map(posting => ({type: 'posting', id: posting.id}))},
      ...DATA.postings.slice(0, 1).map(posting => ({type: 'materials', id: posting.id}))
    ]}, {id: 'custom', tab: 'mod/focus', title: 'User-arranged view', blocks: DATA.postings.map(posting =>
      ({type: 'action', name: 'posting.preview', id: posting.id}))}];
  }
}});
