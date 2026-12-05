// Reference: Handshake's own student GraphQL calls, recorded 2026-10-19 from the signed-in `jobs` bridge
//   (POST https://asu.joinhandshake.com/hs/graphql). JobSearchQuery (search page) and GetExtendedJobDetails
//   (job page, fragment JobDetails_JobControls_ApplyButton_Job → jobApplySetting) supplied the field names below.
//
// Pure module: no imports, no browser. utils.js re-exports it for the adapters, and
// tools/test_session.py runs it under node against a saved GraphQL body.

const JOB_FIELDS = `
      id title createdAt applyStart expirationDate duration startDate endDate
      remote onSite hybrid workLocationType workStudy
      jobType { name behaviorIdentifier }
      employmentType { name behaviorIdentifier }
      locations { displayName name city state country }
      salaryRange { min max currency paySchedule { behaviorIdentifier friendlyName } }
      salaryType { behaviorIdentifier name }
      employer { id name }
      studentScreen { acceptsCptCandidates acceptsOptCandidates acceptsOptCptCandidates workAuthRequired workAuthNotDisclosed willingToSponsorCandidate }
      jobApplySetting { applyType externalApplyType externalUrl }`;

/** Search: the same `jobSearch` field the page's JobSearchQuery reads, trimmed to the fields we print. */
export const SEARCH_QUERY = `query HarnessJobSearch($first: Int, $after: String, $input: JobSearchInput) {
  jobSearch(first: $first, after: $after, input: $input) {
    totalCount
    edges { node { id job {${JOB_FIELDS}
    } } }
  }
}`;

/** Detail: the fields above plus the description and the full apply setting the "Apply externally" button uses. */
export const JOB_QUERY = `query HarnessJob($id: ID!) {
  job(id: $id) {${JOB_FIELDS}
      description
      jobApplySetting { applyType externalApplyType externalUrl additionalInstructions }
  }
}`;

/** Variables the search page itself sends (page N of 25 → after = base64(String(25 * (N - 1)))). */
export function searchVariables(query, offset, first) {
    return {
        first,
        after: btoa(String(offset)),
        input: { filter: { query }, sort: { direction: 'ASC', field: 'RELEVANCE' }, channel: 'NL_SEARCH_CHANNEL' },
    };
}

const clean = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
const day = (v) => { const m = String(v ?? '').match(/^(\d{4}-\d{2}-\d{2})/); return m ? m[1] : ''; };

function money(cents, kilo) {
    const v = Number(cents) / 100;
    if (!Number.isFinite(v)) return '';
    if (kilo) return `${+(v / 1000).toFixed(1)}K`;
    if (v >= 1000) return Math.round(v).toLocaleString('en-US');
    return Number.isInteger(v) ? String(v) : v.toFixed(2);
}

export function formatPay(job) {
    if (job?.salaryType?.behaviorIdentifier === 'UNPAID') return 'unpaid';
    const r = job?.salaryRange;
    if (!r || (r.min == null && r.max == null)) return '';
    const f = `${r.paySchedule?.behaviorIdentifier ?? ''} ${r.paySchedule?.friendlyName ?? ''}`.toLowerCase();
    const unit = /hour/.test(f) ? '/hr' : /annual|year/.test(f) ? '/yr' : /month/.test(f) ? '/mo' : /week/.test(f) ? '/wk' : '';
    const sym = !r.currency || r.currency === 'USD' ? '$' : `${r.currency} `;
    const kilo = unit === '/yr' && Math.max(Number(r.min) || 0, Number(r.max) || 0) >= 100000;   // both ends in K
    const lo = r.min != null ? money(r.min, kilo) : '';
    const hi = r.max != null ? money(r.max, kilo) : '';
    const span = lo && hi && lo !== hi ? `${lo}-${hi}` : lo || hi;
    return `${sym}${span}${unit}`;
}

export function formatEmployment(job) {
    const parts = [job?.jobType?.name, job?.employmentType?.name].map(clean).filter(Boolean);
    if (job?.workStudy) parts.push('Work study');
    return parts.join(' · ');
}

export function formatTerm(job) {
    const s = day(job?.startDate), e = day(job?.endDate);
    return s && e ? `${s} to ${e}` : s ? `from ${s}` : e ? `until ${e}` : '';
}

export function formatLocations(job) {
    const names = [];
    for (const l of job?.locations ?? []) {
        const n = clean(l?.displayName || l?.name || [l?.city, l?.state].filter(Boolean).join(', '));
        if (n && !names.includes(n)) names.push(n);
    }
    if (job?.remote && !names.some((n) => /remote/i.test(n))) names.unshift('Remote');
    return names.join('; ');
}

/** The "at a glance" work-authorization lines Handshake renders from the employer's student screen. */
export function workAuthLines(job) {
    const s = job?.studentScreen;
    if (!s) return [];
    const out = [];
    if (s.workAuthNotDisclosed) out.push('Work authorization requirement not disclosed');
    else out.push(s.workAuthRequired ? 'US work authorization required' : 'US work authorization not required');
    const opt = s.acceptsOptCptCandidates || s.acceptsOptCandidates;
    const cpt = s.acceptsOptCptCandidates || s.acceptsCptCandidates;
    if (opt && cpt) out.push('Open to candidates with OPT/CPT');
    else if (opt) out.push('Open to candidates with OPT');
    else if (cpt) out.push('Open to candidates with CPT');
    if (s.willingToSponsorCandidate) out.push('Willing to sponsor');
    return out;
}

/**
 * applyType EXTERNAL → "external" (the Apply button only links out); HANDSHAKE and HANDSHAKE_AND_EXTERNAL →
 * "handshake" (an application is submitted inside Handshake; the second also links the employer's page). "" if unknown.
 */
export function applyType(job) {
    const t = String(job?.jobApplySetting?.applyType ?? '').toUpperCase();
    if (!t) return '';
    return t === 'EXTERNAL' ? 'external' : 'handshake';
}

export const jobUrl = (id) => `https://app.joinhandshake.com/jobs/${id}`;

/** One Handshake GraphQL `Job` → the clean row both commands print. */
export function jobRow(job) {
    const id = String(job?.id ?? '');
    const at = applyType(job);
    return {
        id,
        title: clean(job?.title),
        company: clean(job?.employer?.name),
        location: formatLocations(job),
        pay: formatPay(job),
        employment_type: formatEmployment(job),
        term: formatTerm(job),
        posted: day(job?.applyStart || job?.createdAt),
        apply_by: day(job?.expirationDate),
        apply_type: at,
        external_url: String(job?.jobApplySetting?.externalUrl ?? ''),
        work_auth: workAuthLines(job).join('; '),
        url: id ? jobUrl(id) : '',
    };
}

/** A jobSearch response (ours or the page's own JobSearchQuery) → { total, rows } (deduped by job id). */
export function parseJobSearch(body) {
    const d = typeof body === 'string' ? JSON.parse(body) : body;
    if (d?.errors?.length && !d?.data?.jobSearch) {
        throw new Error(`GraphQL: ${d.errors.map((e) => e?.message).filter(Boolean).join('; ').slice(0, 300)}`);
    }
    const js = d?.data?.jobSearch;
    if (!js) throw new Error('GraphQL: response has no data.jobSearch');
    const seen = new Set();
    const rows = [];
    for (const e of js.edges ?? []) {
        const job = e?.node?.job;
        if (!job?.id || seen.has(String(job.id))) continue;
        seen.add(String(job.id));
        rows.push(jobRow(job));
    }
    return { total: js.totalCount ?? null, rows };
}

/** Description HTML → plain text with paragraph and list breaks kept. */
export function htmlToText(html) {
    const ent = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', rsquo: '’', lsquo: '‘', rdquo: '”', ldquo: '“', ndash: '–', mdash: '—', hellip: '…', bull: '•' };
    return String(html ?? '')
        .replace(/<\s*br\s*\/?>/gi, '\n')
        .replace(/<\s*li[^>]*>/gi, '\n- ')
        .replace(/<\/\s*li\s*>/gi, '')
        .replace(/<\/\s*(p|div|h[1-6]|ul|ol|tr)\s*>/gi, '\n')
        .replace(/<[^>]+>/g, '')
        .replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, c) => c[0] === '#'
            ? String.fromCodePoint(c[1].toLowerCase() === 'x' ? parseInt(c.slice(2), 16) : parseInt(c.slice(1), 10))
            : ent[c.toLowerCase()] ?? m)
        .replace(/[ \t\r\f\v]+/g, ' ')
        .replace(/ *\n */g, '\n')
        .replace(/\n{3,}/g, '\n\n')
        .trim();
}

/** A `job(id)` response → the search row plus description and the full apply setting. */
export function parseJob(body) {
    const d = typeof body === 'string' ? JSON.parse(body) : body;
    const job = d?.data?.job;
    if (!job) {
        const why = (d?.errors ?? []).map((e) => e?.message).filter(Boolean).join('; ');
        throw new Error(why ? `GraphQL: ${why.slice(0, 300)}` : 'GraphQL: response has no data.job');
    }
    const s = job.jobApplySetting ?? {};
    return {
        ...jobRow(job),
        external_apply_type: clean(s.externalApplyType),
        apply_instructions: clean(s.additionalInstructions),
        description: htmlToText(job.description),
    };
}
