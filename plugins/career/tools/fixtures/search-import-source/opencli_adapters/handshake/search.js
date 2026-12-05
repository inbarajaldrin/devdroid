// Reference: /opt/homebrew/lib/node_modules/@jackwener/opencli/clis/indeed/search.js (opencli 1.8.7) — template.
// Reference: Handshake's own JobSearchQuery (POST /hs/graphql), recorded 2026-10-19 from the signed-in `jobs` bridge.
/**
 * Handshake student job search, through the signed-in browser (Browser Bridge profile `jobs`).
 *
 * Strategy note (opencli-adapter-author step 6):
 *   Strategy: COOKIE (replay the page's GraphQL call with the session cookies + CSRF token),
 *             falling back to INTERCEPT (load the search page and read the JobSearchQuery response it receives)
 *   Contract: internal-unstable — the `jobSearch` field of POST https://<school>.joinhandshake.com/hs/graphql
 *   Evidence: verified 2026-10-19, signed in as an ASU student. The page sends
 *     {operationName: "JobSearchQuery", variables: {first: 25, after: base64("<offset>"),
 *      input: {filter: {query}, sort: {direction: "ASC", field: "RELEVANCE"}, channel: "NL_SEARCH_CHANNEL"}}}
 *     with headers x-csrf-token (meta[name=csrf-token]) and apollographql-client-name "consumer".
 *     A trimmed query on the same field (parse.js SEARCH_QUERY) is accepted and also returns
 *     jobApplySetting { applyType externalUrl }, which the search page itself does not request.
 *   Side effects: none on the replay path (it stands on /settings). The fallback loads /job-search, which,
 *     like any visit, marks the first result as viewed.
 */

import { cli, Strategy } from '@jackwener/opencli/registry';
import { AuthRequiredError, EmptyResultError, CommandExecutionError } from '@jackwener/opencli/errors';
import {
    SEARCH_COLUMNS, SEARCH_QUERY, schoolOrigin, requireQuery, requireLimit, looksSignedOut,
    searchVariables, parseJobSearch, standOnOrigin, graphql,
} from './utils.js';

const PAGE_SIZE = 25;

function signedOut(origin, where) {
    return new AuthRequiredError(new URL(origin).host,
        `Handshake is not signed in (${where}). Run \`session.py login handshake\` and finish ASU SSO + Duo`);
}

/** Replay: one POST per page of 25 until `limit` rows. Returns rows or throws. */
async function replay(page, origin, query, limit) {
    const here = await standOnOrigin(page, origin);
    if (looksSignedOut(here?.href, here?.title)) throw signedOut(origin, `landed on ${here?.href}`);
    const rows = [];
    for (let offset = 0; rows.length < limit; offset += PAGE_SIZE) {
        const env = await graphql(page, 'HarnessJobSearch', searchVariables(query, offset, PAGE_SIZE), SEARCH_QUERY);
        if (env?.status === 401 || env?.status === 403) throw signedOut(origin, `GraphQL HTTP ${env.status}`);
        if (env?.status !== 200) throw new Error(`GraphQL HTTP ${env?.status}: ${String(env?.text ?? '').slice(0, 200)}`);
        const { total, rows: got } = parseJobSearch(env.text);
        const fresh = got.filter((r) => !rows.some((x) => x.id === r.id));
        rows.push(...fresh);
        if (got.length < PAGE_SIZE || fresh.length === 0 || (total != null && offset + PAGE_SIZE >= total)) break;
    }
    return rows.slice(0, limit);
}

/** Fallback: load the search page and parse the JobSearchQuery response it receives (first page only). */
async function fromPage(page, origin, query) {
    if (!(await page.startNetworkCapture?.('/hs/graphql'))) return [];
    const params = new URLSearchParams({ query, page: '1', per_page: String(PAGE_SIZE) });
    await page.goto(`${origin}/job-search?${params.toString()}`);
    for (let i = 0; i < 12; i++) {
        await page.wait(1.5);
        for (const e of (await page.readNetworkCapture()) ?? []) {
            if (!/"operationName"\s*:\s*"JobSearchQuery"/.test(String(e?.requestBodyPreview ?? ''))) continue;
            if (!e.responsePreview || e.responseBodyTruncated) continue;
            try { return parseJobSearch(e.responsePreview).rows; } catch { /* keep polling */ }
        }
    }
    return [];
}

cli({
    site: 'handshake',
    name: 'search',
    access: 'read',
    description: 'Handshake job search for a signed-in student (school subdomain, default asu)',
    domain: 'asu.joinhandshake.com',
    strategy: Strategy.COOKIE,
    browser: true,
    navigateBefore: false,
    args: [
        { name: 'query', positional: true, required: true, help: 'Job keywords, e.g. "robot learning"' },
        { name: 'school', type: 'string', default: 'asu', help: 'School subdomain on joinhandshake.com (default asu)' },
        { name: 'limit', type: 'int', default: 25, help: 'Max rows (1-50)' },
    ],
    columns: SEARCH_COLUMNS,
    func: async (page, kwargs) => {
        const query = requireQuery(kwargs.query);
        const limit = requireLimit(kwargs.limit);
        const origin = schoolOrigin(kwargs.school);

        let rows = [];
        let via = 'graphql';
        let replayError = null;
        try {
            rows = await replay(page, origin, query, limit);
        } catch (e) {
            if (e instanceof AuthRequiredError) throw e;
            replayError = e;
        }
        if (replayError) {
            via = 'page';
            try {
                rows = await fromPage(page, origin, query);
            } catch (e) {
                throw new CommandExecutionError(`Handshake search failed: replay (${replayError?.message ?? replayError}); page read (${e?.message ?? e})`,
                    'Run `session.py intercept handshake` and re-pin parse.js to the recorded JobSearchQuery.');
            }
            if (rows.length === 0) {
                throw new CommandExecutionError(`Handshake search failed: replay (${replayError?.message ?? replayError}); the search page returned no JobSearchQuery body`,
                    'Run `session.py intercept handshake` and re-pin parse.js to the recorded JobSearchQuery.');
            }
        }
        if (rows.length === 0) {
            throw new EmptyResultError('handshake search', `No Handshake jobs for "${query}".`);
        }
        return rows.slice(0, limit).map((r, i) => ({ rank: i + 1, ...r, via }));
    },
});
