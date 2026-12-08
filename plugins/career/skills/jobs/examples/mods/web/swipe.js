// Swipe mode for Jobs: one new job at a time, as a card with the posting page's own content
// (Role, Location, Start, Pay; Open link before Full description; The job; Required) and Skip / Apply.
// Swiping left or right moves between cards. Skip and Apply are the base's own buttons: Apply opens the
// usual preview and nothing is sent until you tap it there.
// Install: copy swipe.json and swipe.js into <career home>/mods/web/. Delete both to remove it.
CareerMod.register({api_version: 3, hooks: {
  layout({DATA}) {
    const fresh = DATA.postings.filter(posting => posting.status === 'new' || posting.status === 'enriched')
      .sort((a, b) => String(b.first_seen).localeCompare(String(a.first_seen)));
    return [{id: 'swipe', tab: 'jobs', placement: 'view', title: 'Swipe', blocks: [
      {type: 'deck', posting_ids: fresh.map(posting => posting.id), empty: 'No new jobs right now.'}]}];
  }
}});
