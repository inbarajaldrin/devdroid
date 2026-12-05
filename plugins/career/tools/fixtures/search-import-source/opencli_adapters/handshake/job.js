// Reference: /opt/homebrew/lib/node_modules/@jackwener/opencli/clis/indeed/job.js (opencli 1.8.7) — template.
// Reference: Handshake's GetBasicJobDetails / GetExtendedJobDetails (POST /hs/graphql), recorded 2026-10-19.
/**
 * Handshake job detail.
 *
 * Signed in: replays `job(id)` on /hs/graphql (parse.js JOB_QUERY) from a neutral signed-in page, so the
 *   job is not marked as viewed. jobApplySetting is what the job page's "Apply externally" button reads:
 *   applyType EXTERNAL plus externalUrl is its destination, resolved here without clicking or submitting.
 * Signed out: falls back to the PUBLIC preview app.joinhandshake.com/jobs/<id>/share_preview, whose
 *   markup was verified 2026-10-19 (h1.card-heading-title, .card-heading-subtitle, JobSharePreview props).
 *
 * Strategy: COOKIE (GraphQL replay) / DOM_STATE (share_preview: server-rendered HTML + knockout props JSON)
 * Contract: internal-unstable (GraphQL), visible-ui (preview)
 */

import { cli, Strategy } from '@jackwener/opencli/registry';
import { EmptyResultError, CommandExecutionError } from '@jackwener/opencli/errors';
import {
    JOB_COLUMNS, JOB_QUERY, PUBLIC_ORIGIN, schoolOrigin, requireJobId, looksSignedOut, jobUrl, parseJob,
    standOnOrigin, graphql,
} from './utils.js';

const PREVIEW_JS = `(() => {
  const txt = el => (el?.innerText || el?.textContent || '').replace(/\\s+/g, ' ').trim();
  const comp = document.querySelector('[data-component-id="JobSharePreview"]');
  let locs = [];
  try { locs = JSON.parse(comp?.getAttribute('data-knockout-props') || '{}').location_names || []; } catch (e) {}
  const content = document.querySelector('.preview-card .card-content') || document.querySelector('.preview-card');
  const desc = (content?.innerText || '').split('\\n').map(s => s.trim()).filter(l => l && !/^(share|tweet|email)$/i.test(l)).join('\\n');
  const auth = desc.split('\\n').filter(l => /(sponsor|work authori[sz]ation|visa|citizen|green card|CPT|OPT|U\\.S\\. person|security clearance)/i.test(l)).slice(0, 6).join(' / ');
  return { href: location.href, title: document.title || '', jobTitle: txt(document.querySelector('h1.card-heading-title')),
           company: txt(document.querySelector('.card-heading-subtitle')), location: locs.join('; '), auth, desc };
})()`;

cli({
    site: 'handshake',
    name: 'job',
    aliases: ['detail', 'view'],
    access: 'read',
    description: 'Read a Handshake job posting by id or URL (student page when signed in, public preview otherwise)',
    domain: 'asu.joinhandshake.com',
    strategy: Strategy.COOKIE,
    browser: true,
    navigateBefore: false,
    args: [
        { name: 'id', positional: true, required: true, help: 'Job id or URL, e.g. 10000000 or https://app.joinhandshake.com/jobs/10000000' },
        { name: 'school', type: 'string', default: 'asu', help: 'School subdomain (default asu)' },
        { name: 'public', type: 'bool', default: false, help: 'Skip the student page and read the public preview only' },
    ],
    columns: JOB_COLUMNS,
    func: async (page, kwargs) => {
        const id = requireJobId(kwargs.id);
        const origin = schoolOrigin(kwargs.school);
        let studentError = '';
        if (!kwargs.public) {
            try {
                const here = await standOnOrigin(page, origin);
                if (looksSignedOut(here?.href, here?.title)) throw new Error(`not signed in (landed on ${here?.href})`);
                const env = await graphql(page, 'HarnessJob', { id }, JOB_QUERY);
                if (env?.status !== 200) throw new Error(`GraphQL HTTP ${env?.status}`);
                const row = parseJob(env.text);
                if (row.title) return [{ ...row, access: 'student' }];
                throw new Error('job has no title');
            } catch (e) {
                studentError = String(e?.message ?? e);
            }
        }
        await page.goto(`${PUBLIC_ORIGIN}/jobs/${id}/share_preview`);
        await page.wait(3);
        let d;
        try { d = await page.evaluate(PREVIEW_JS); } catch (e) {
            throw new CommandExecutionError(`Failed to read the Handshake preview page: ${e?.message ?? e}`, 'Retry once the page has loaded.');
        }
        if (!d?.jobTitle) {
            throw new EmptyResultError('handshake job', `No Handshake job found for id ${id}${studentError ? ` (student path: ${studentError})` : ''}`);
        }
        return [{
            id, title: d.jobTitle, company: d.company || '', location: d.location || '', pay: '', employment_type: '',
            term: '', posted: '', apply_by: '', apply_type: '', external_url: '', external_apply_type: '',
            apply_instructions: 'sign in to Handshake to apply', work_auth: d.auth || '', description: d.desc || '',
            url: jobUrl(id), access: 'public-preview',
        }];
    },
});
