const WORKDAY_PAGE=20;
const WORKDAY_MAX_PAGES=15;
function detectApi(c) {
  const url = c.careers_url || '';
  const ats = (c.ats || '').toLowerCase();

  if (ats === 'workday' && c.workday?.host && c.workday?.tenant && c.workday?.site) {
    return { type: 'workday', ...c.workday };
  }

  const slug =
    c.board ||
    url.match(/job-boards(?:\.eu)?\.greenhouse\.io\/([^/?#]+)/)?.[1] ||
    url.match(/boards\.greenhouse\.io\/([^/?#]+)/)?.[1] ||
    url.match(/jobs\.ashbyhq\.com\/([^/?#]+)/)?.[1] ||
    url.match(/jobs\.lever\.co\/([^/?#]+)/)?.[1] ||
    url.match(/apply\.workable\.com\/([^/?#]+)/)?.[1];
  if (!slug) return null;

  const type =
    ats ||
    (url.includes('greenhouse.io') ? 'greenhouse' : url.includes('ashbyhq.com') ? 'ashby' : url.includes('lever.co') ? 'lever' : url.includes('workable.com') ? 'workable' : '');

  switch (type) {
    case 'greenhouse': return { type, url: `https://boards-api.greenhouse.io/v1/boards/${slug}/jobs` };
    case 'ashby':      return { type, url: `https://api.ashbyhq.com/posting-api/job-board/${slug}?includeCompensation=true` };
    case 'lever':      return { type, url: `https://api.lever.co/v0/postings/${slug}?mode=json` };
    case 'gem':        return { type, url: `https://api.gem.com/job_board/v0/${slug}/job_posts/` };
    case 'workable':   return { type, url: `https://apply.workable.com/api/v1/widget/accounts/${slug}` };
    default:           return null;
  }
}
const PARSERS={
  greenhouse: (json) => (json.jobs || []).map(j => ({
    title: j.title || '', url: j.absolute_url || '', location: j.location?.name || '',
  })),
  ashby: (json) => (json.jobs || []).map(j => ({
    title: j.title || '', url: j.jobUrl || '', location: j.location || '',
  })),
  lever: (json) => (Array.isArray(json) ? json : []).map(j => ({
    title: j.text || '', url: j.hostedUrl || j.applyUrl || '', location: j.categories?.location || '',
  })),
  // Workable lists one row per location of the same job (same url); keep the first.
  workable: (json) => (json.jobs || []).filter((j, i, all) => all.findIndex(k => k.url === j.url) === i).map(j => ({
    title: j.title || '', url: j.url || j.shortlink || '', location: [j.city, j.state, j.country].filter(Boolean).join(', '),
  })),
  // Gem (api.gem.com) is Greenhouse-shaped; accept either key name.
  gem: (json) => (json.jobs || json.job_posts || (Array.isArray(json) ? json : [])).map(j => ({
    title: j.title || '', url: j.absolute_url || j.url || '', location: j.location?.name || j.location || '',
  })),
};
async function fetchWorkday({ host, tenant, site, searchText = '' }) {
  const api = `https://${host}/wday/cxs/${tenant}/${site}/jobs`;
  const jobs = [];
  for (let page = 0; page < WORKDAY_MAX_PAGES; page++) {
    const body = JSON.stringify({ appliedFacets: {}, limit: WORKDAY_PAGE, offset: page * WORKDAY_PAGE, searchText });
    const json = await fetchJson(api, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body,
    });
    const posts = json.jobPostings || [];
    for (const j of posts) {
      // "/job/US-WA-Seattle/Title_JR123" — the path names the primary site even when
      // locationsText only says "2 Locations".
      const primary = (j.externalPath || '').match(/\/job\/([^/]+)\//)?.[1]?.replace(/-/g, ' ') || '';
      const loc = j.locationsText || '';
      jobs.push({
        title: j.title || '',
        url: `https://${host}/en-US/${site}${j.externalPath || ''}`,
        location: /^\d+ locations$/i.test(loc) && primary ? `${primary} +${loc}` : loc || primary,
      });
    }
    if (posts.length < WORKDAY_PAGE || jobs.length >= (json.total || Infinity)) break;
  }
  return jobs;
}
function workdaySearchTerms(c, titleConfig) {
  const own = c.workday?.searchText_fulltime;
  const terms = own ? [].concat(own) : titleConfig?.workday_search || [''];
  return terms.map(String);
}
throw new Error("Source scanner must never execute");
