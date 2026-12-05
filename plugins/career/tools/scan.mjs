#!/usr/bin/env node
// Public company-feed scanner. External notices: ../THIRD_PARTY_NOTICES.md.
import { readFileSync, writeFileSync, appendFileSync, existsSync, mkdirSync } from 'fs';
import { dirname, resolve } from 'path';
import { fileURLToPath, pathToFileURL } from 'url';
import { createHash } from 'crypto';
import { homedir } from 'os';
import { spawnSync } from 'child_process';
import { publicFetch } from './public-feed.mjs';
import { payFields } from './pay.mjs';
import yaml from 'js-yaml';

const HERE = dirname(fileURLToPath(import.meta.url));
let WORKSPACE = resolve(process.env.CAREER_HOME || resolve(homedir(), '.devdroid/career'));
let COMPANIES_PATH = resolve(WORKSPACE, 'companies.yml');
let DATA_DIR = resolve(WORKSPACE, 'data');
let SCAN_HISTORY_PATH = resolve(DATA_DIR, 'scan-history.tsv');
let PIPELINE_PATH = resolve(DATA_DIR, 'pipeline.md');
let TRACKER_PATH = resolve(WORKSPACE, 'data', 'applications', 'TRACKER.md');

let SETTINGS_PATH = resolve(WORKSPACE, 'settings.json');
function runtimePaths(requireWriter, workspace = process.env.CAREER_HOME) {
  const args = [resolve(HERE, 'runtime.py'), requireWriter ? '--require-writer' : '--workspace-paths'];
  if (workspace) args.push(workspace);
  const result = spawnSync(process.env.CAREER_PYTHON || 'python3', args, {encoding:'utf8', timeout:10000});
  let data;
  try { data = JSON.parse(result.status === 0 ? result.stdout : result.stderr); } catch {}
  if (result.error || result.status !== 0 || !data?.ok || typeof data.workspace !== 'string' || typeof data.applications !== 'string') {
    throw Object.assign(new Error(data?.error || 'Python storage policy could not verify this workspace; scan refused.'), {code:data?.code || 'WORKSPACE_GUARD'});
  }
  return data;
}
function selectWorkspace(requireWriter) {
  const paths = runtimePaths(requireWriter);
  WORKSPACE = paths.workspace;
  COMPANIES_PATH = resolve(WORKSPACE, 'companies.yml');
  DATA_DIR = resolve(WORKSPACE, 'data');
  SCAN_HISTORY_PATH = resolve(DATA_DIR, 'scan-history.tsv');
  PIPELINE_PATH = resolve(DATA_DIR, 'pipeline.md');
  TRACKER_PATH = resolve(paths.applications, 'TRACKER.md');
  SETTINGS_PATH = resolve(WORKSPACE, 'settings.json');
}
const requireWriter = () => runtimePaths(true, WORKSPACE);
const settings = () => existsSync(SETTINGS_PATH) ? JSON.parse(readFileSync(SETTINGS_PATH, 'utf8')) : {};
const defaults = JSON.parse(readFileSync(resolve(HERE, 'defaults.json'), 'utf8'));
const scanSettings = () => ({...defaults.scan, ...settings().scan});

function detectApi(company) {
  if (company.adapter) return {adapter:company.adapter};
  if (typeof company.feed_recipe === 'string') {
    const path = resolve(WORKSPACE, company.feed_recipe);
    if (!path.startsWith(WORKSPACE + '/')) throw new Error('Feed recipes belong in your workspace');
    return yaml.load(readFileSync(path, 'utf8'));
  }
  return company.feed_recipe || company.feed || null;
}
export function readAdapter(company, invoke = spawnSync) {
  const args = [resolve(HERE, 'site_adapters.py'), '--site', company.adapter];
  if (company.adapter_company) args.push('--company', company.adapter_company);
  if (company.adapter_application) args.push('--application', company.adapter_application);
  args.push('search', ...(company.search_arguments || []));
  const result = invoke(process.env.CAREER_PYTHON || 'python3', args, {encoding:'utf8'});
  let envelope;
  try { envelope = JSON.parse(result.status === 0 ? result.stdout : result.stderr); } catch {}
  if (result.error || result.status !== 0) throw Object.assign(new Error(envelope?.error || 'Site adapter search refused'), {code:envelope?.code || 'ADAPTER_SEARCH'});
  const receipt = envelope?.result;
  const jobs = receipt?.ok === true ? receipt.data : receipt;
  if (!Array.isArray(jobs) || jobs.some(job => !job || typeof job.title !== 'string' || typeof job.url !== 'string'))
    throw Object.assign(new Error('Site search must return posting title and URL rows'), {code:'ADAPTER_SEARCH_FORMAT'});
  return jobs;
}
export function countryFromLocation(location, rules = scanSettings().countries) {
  const matches = rules.filter(([,pattern]) => new RegExp(pattern, 'i').test(location || ''));
  return matches.length === 1 ? matches[0][0] : null;
}

export function htmlToText(html) {
  if (!html) return null;
  const entities = s => s.replace(/&(#x[0-9a-f]+|#\d+|amp|lt|gt|quot|apos|nbsp);/gi, (_, e) =>
    e[0] === '#' ? String.fromCodePoint(e[1].toLowerCase() === 'x' ? parseInt(e.slice(2), 16) : +e.slice(1))
      : ({amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' '})[e.toLowerCase()]);
  let text = /&lt;[a-z/]/i.test(html) ? entities(html) : html;
  text = text.replace(/<(br|\/p|\/div|\/li|\/h[1-6])[^>]*>/gi, '\n').replace(/<li[^>]*>/gi, '- ').replace(/<[^>]+>/g, '');
  return entities(text).replace(/[ \t]+/g, ' ').replace(/ *\n */g, '\n').replace(/\n{3,}/g, '\n\n').trim() || null;
}

async function fetchJson(url, init) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), scanSettings().fetch_timeout_ms);
  try {
    const res = await publicFetch(url, {...init, signal: controller.signal});
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } finally { clearTimeout(timer); }
}
const at = (obj, path) => String(path || '').split('.').filter(Boolean).reduce((v, k) => v?.[k], obj);
export function parseCustom(json, recipe) {
  const rows = at(json, recipe.items);
  const paths = recipe.fields || {title:recipe.title, url:recipe.link, location:recipe.location};
  if (!Array.isArray(rows) || !paths.title || !paths.url) throw new Error('Feed recipe needs an array and title/url paths');
  return rows.map(row => Object.fromEntries(Object.entries(paths).map(([key,path]) => {
    const value = at(row, path);
    return [key, key === 'description' && recipe.description_html ? htmlToText(value) : value ?? null];
  })));
}
export async function readFeed(recipe) {
  if (!recipe?.url || recipe.needs_mapping) throw new Error('Write a feed recipe for this company in your workspace');
  const jobs = [], paging = recipe.pagination;
  const size = paging?.size || scanSettings().page_size;
  const maxPages = paging?.max_pages || scanSettings().max_pages;
  let cursor = paging?.start ?? 0;
  for (let page = 0; page < (paging ? maxPages : 1); page++) {
    const url = new URL(recipe.url);
    const body = structuredClone(recipe.body);
    if (paging?.parameter) {
      if (paging.in === 'body') {
        if (!body || typeof body !== 'object') throw new Error('Pagination requires an object body');
        body[paging.parameter] = cursor;
      } else url.searchParams.set(paging.parameter, cursor);
    }
    const json = await fetchJson(url.href, {method:recipe.method || 'GET', headers:recipe.headers,
      ...(body === undefined ? {} : {body:JSON.stringify(body)})});
    let rows;
    if (recipe.parser) {
      const path = resolve(WORKSPACE, recipe.parser);
      if (!path.startsWith(WORKSPACE + '/')) throw new Error('Feed parsers belong in your workspace');
      rows = await (await import(pathToFileURL(path).href)).default(json, recipe);
      if (!Array.isArray(rows)) throw new Error('A feed parser must return named posting objects');
    } else rows = parseCustom(json, recipe);
    for (const row of rows) {
      if (!row.title || !row.url) throw new Error('Unreadable feed row: title and URL are required');
      row.url = new URL(row.url, recipe.base_url || recipe.url).href;
      jobs.push(row);
    }
    if (!paging || !rows.length || (paging.total && jobs.length >= at(json,paging.total)) || (!paging.next && rows.length < size)) return jobs;
    const next = paging.next ? at(json,paging.next) : cursor + (paging.increment || size);
    if (next == null || next === cursor) return jobs;
    cursor = next;
  }
  throw new Error('Feed page limit reached; no partial scan was saved');
}

// ── Title filter ────────────────────────────────────────────────────
// positive: at least one must appear (the intern-ness terms)
// negative: none may appear
// domain:   optional — reported as a boost flag, not required, so "Engineering Intern" still surfaces

function buildTitleFilter(f, allTitles) {
  const lower = (xs) => (xs || []).map(k => String(k).toLowerCase());
  const positive = lower(f?.positive), negative = lower(f?.negative), domain = lower(f?.domain);
  return (title, requireDomain = false) => {
    const t = title.toLowerCase();
    const domainHit = domain.some(k => t.includes(k));
    if (allTitles) return { pass: true, domainHit };
    const pos = positive.length === 0 || positive.some(k => t.includes(k));
    const neg = negative.some(k => t.includes(k));
    return { pass: pos && !neg && (!requireDomain || domainHit), domainHit };
  };
}

// ── Location filter ─────────────────────────────────────────────────
// Drop postings whose location names an excluded place. Multi-site ("3 Locations") and empty
// locations pass with a "?" flag — the row may still be a US posting.

function buildLocationFilter(f) {
  const exclude = (f?.exclude || []).map(k => String(k).toLowerCase());
  return (location) => {
    const l = (location || '').toLowerCase();
    if (!l || /^\d+ locations$/.test(l)) return { pass: true, unknown: true };
    return { pass: !exclude.some(k => l.includes(k)), unknown: /\+\d+ locations$/.test(l) };
  };
}

// ── Variants ────────────────────────────────────────────────────────
// One role is often posted once per degree track (PhD / BS-MS), per term (intern / co-op,
// Summer / Spring) or per site. Strip those tokens from the title; same company + same key
// → the later one is a variant of the first (see data/postings/SCHEMA.md "Variants").

function variantKey(company, title) {
  const tokens = new RegExp(scanSettings().variant_tokens, 'g');
  const t = title.toLowerCase().replace(tokens,' ').replace(/[-–—:,()\[\]/]+/g,' ').replace(tokens,' ').replace(/\s+/g,' ').trim();
  return `${company.toLowerCase()}::${t}`;
}

// ── Dedup ───────────────────────────────────────────────────────────

function loadSeenUrls() {
  const seen = new Set();
  if (existsSync(SCAN_HISTORY_PATH)) {
    for (const line of readFileSync(SCAN_HISTORY_PATH, 'utf-8').split('\n').slice(1)) {
      const url = line.split('\t')[0];
      if (url) seen.add(url);
    }
  }
  for (const p of [PIPELINE_PATH, TRACKER_PATH]) {
    if (!existsSync(p)) continue;
    for (const m of readFileSync(p, 'utf-8').matchAll(/https?:\/\/[^\s|)>\]]+/g)) seen.add(m[0]);
  }
  return seen;
}

// ── Writers ─────────────────────────────────────────────────────────

function appendToPipeline(offers, date) {
  requireWriter();
  mkdirSync(DATA_DIR, { recursive: true });
  if (!existsSync(PIPELINE_PATH)) {
    writeFileSync(PIPELINE_PATH, '# Pipeline\n\nNew postings from scans, waiting for a ruling (apply / skip + reason).\n\n## Pending\n\n## Processed\n', 'utf-8');
  }
  let text = readFileSync(PIPELINE_PATH, 'utf-8');
  const marker = '## Pending';
  const idx = text.indexOf(marker);
  const after = idx + marker.length;
  const next = text.indexOf('\n## ', after);
  const insertAt = next === -1 ? text.length : next;
  const block = '\n' + offers.map(o =>
    `- [ ] ${o.url} | ${o.company} | ${o.title} | ${o.location || '—'} | ${date}${o.domainHit ? ' | domain' : ''}${o.variantOf ? ` | variant-of ${o.variantOf}` : ''}`
  ).join('\n') + '\n';
  text = text.slice(0, insertAt) + block + text.slice(insertAt);
  writeFileSync(PIPELINE_PATH, text, 'utf-8');
}

function appendToScanHistory(offers, date) {
  requireWriter();
  mkdirSync(DATA_DIR, { recursive: true });
  if (!existsSync(SCAN_HISTORY_PATH)) {
    writeFileSync(SCAN_HISTORY_PATH, 'url\tfirst_seen\tsource\ttitle\tcompany\tstatus\n', 'utf-8');
  }
  appendFileSync(SCAN_HISTORY_PATH, offers.map(o =>
    `${o.url}\t${date}\t${o.source}\t${o.title}\t${o.company}\tadded`).join('\n') + '\n', 'utf-8');
}

async function parallel(tasks, limit) {
  let i = 0;
  const run = async () => { while (i < tasks.length) await tasks[i++](); };
  await Promise.all(Array.from({ length: Math.min(limit, tasks.length) }, run));
}

// ── Main ────────────────────────────────────────────────────────────

async function main() {
  const args = process.argv.slice(2);
  if (args.includes('--help') || args.includes('-h')) {
    console.log('Usage: node tools/scan.mjs [--dry-run] [--all-titles] [--company NAME]\nScans the public feeds of enabled companies in companies.yml and writes new postings to the inbox.');
    return;
  }
  const dryRun = args.includes('--dry-run');
  selectWorkspace(!dryRun);
  const allTitles = args.includes('--all-titles');
  const ci = args.indexOf('--company');
  const only = ci !== -1 ? args[ci + 1]?.toLowerCase() : null;

  const config = yaml.load(readFileSync(COMPANIES_PATH, 'utf-8'));
  const companies = config.companies || [];
  const titleFilter = buildTitleFilter(config.title_filter, allTitles);
  const locationFilter = buildLocationFilter(config.location_filter);

  const targets = companies
    .filter(c => c.enabled !== false)
    .filter(c => !only || c.name.toLowerCase().includes(only))
    .map(c => ({ ...c, _api: detectApi(c) }));
  const noApi = targets.filter(c => !c._api).map(c => c.name);
  const scanned = targets.filter(c => c._api);
  if (!scanned.length && targets.length) throw new Error('No configured target has a supported public feed; classify it first.');

  const seen = loadSeenUrls();
  const date = new Date().toISOString().slice(0, 10);
  const rows = [];     // per-company summary
  const offers = [];   // new, filtered, deduped
  const firstByKey = new Map();   // variantKey → first offer url seen (this scan + history)
  if (existsSync(SCAN_HISTORY_PATH)) {
    for (const line of readFileSync(SCAN_HISTORY_PATH, 'utf-8').split('\n').slice(1)) {
      const [url, , , title, company] = line.split('\t');
      if (url && title && company) { const k = variantKey(company, title); if (!firstByKey.has(k)) firstByKey.set(k, url); }
    }
  }

  await parallel(scanned.map(c => async () => {
    const api = c._api;
    const row = { company: c.name, feed: c.feed_recipe, found: 0, matched: 0, abroad: 0, added: 0, error: '' };
    try {
      const jobs = api.adapter ? readAdapter(c) : await readFeed(api);
      row.found = jobs.length;
      for (const j of jobs) {
        const { pass, domainHit } = titleFilter(j.title, c.require_domain === true);
        if (!pass) continue;
        row.matched++;
        const loc = locationFilter(j.location);
        if (!loc.pass) { row.abroad++; continue; }
        if (seen.has(j.url)) { if (!dryRun) backfillPosting(j); continue; }
        seen.add(j.url);
        row.added++;
        const k = variantKey(c.name, j.title);
        const variantOf = firstByKey.has(k) ? firstByKey.get(k) : null;
        if (!variantOf) firstByKey.set(k, j.url);
        offers.push({...j, country:j.country || c.country || countryFromLocation(j.location), company:c.name,
          login:c.login, site:c.login, adapter:c.adapter, adapter_company:c.adapter_company, job_key:j.job_key || j.url,
          domainHit, locUnknown:loc.unknown, variantOf, source:'company-feed'});
      }
    } catch (e) {
      row.error = e.message;
    }
    rows.push(row);
  }), scanSettings().concurrency);

  if (!dryRun && offers.length) {
    savePostings(offers, date);
    appendToPipeline(offers, date);
    appendToScanHistory(offers, date);
  }

  rows.sort((a, b) => a.company.localeCompare(b.company));
  console.log(`## Scan ${date}${dryRun ? ' (dry run)' : ''}${allTitles ? ' — all titles' : ''}\n`);
  console.log('| Company | Feed | Jobs on board | Title matches | Abroad (dropped) | New | Error |');
  console.log('|---|---|---:|---:|---:|---:|---|');
  for (const r of rows) console.log(`| ${r.company} | ${r.feed || "recipe"} | ${r.found} | ${r.matched} | ${r.abroad} | ${r.added} | ${r.error} |`);
  if (noApi.length) console.log(`\nNo feed recipe configured: ${noApi.join(', ')}`);

  if (offers.length) {
    console.log(`\n### New postings (${offers.length})\n`);
    console.log('| Company | Title | Location | Domain | Variant | URL |');
    console.log('|---|---|---|:-:|:-:|---|');
    for (const o of offers.sort((a, b) => a.company.localeCompare(b.company) || a.title.localeCompare(b.title))) {
      console.log(`| ${o.company} | ${o.title} | ${o.location || '—'}${o.locUnknown ? ' ?' : ''} | ${o.domainHit ? '✓' : ''} | ${o.variantOf ? '↳' : ''} | ${o.url} |`);
    }
    if (!dryRun) console.log(`\nSaved to ${PIPELINE_PATH} and ${SCAN_HISTORY_PATH}`);
  } else {
    console.log('\nNo new postings.');
  }
  if (rows.some(row => row.error)) throw new Error('One or more company feeds failed; see the scan table.');
}

export { detectApi, main };
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(err => { console.error('Fatal:', err.message); process.exitCode = 1; });
}

// A posting saved before its feed details were kept gains them on the next scan; nothing else changes.
function backfillPosting(job) {
  const path = resolve(DATA_DIR, 'postings', 'job-' + createHash('sha256').update(job.url).digest('hex').slice(0, 24) + '.json');
  if (!existsSync(path)) return;
  const rec = JSON.parse(readFileSync(path, 'utf-8'));
  const posting = rec.posting || {};
  let changed = false;
  for (const key of ['description', 'posted_on', 'updated_on', 'pay']) {
    if (posting[key] == null && job[key]) { posting[key] = job[key]; changed = true; }
  }
  const pay = payFields(posting, settings().pay);
  if (JSON.stringify(posting.pay_normalized) !== JSON.stringify(pay.pay_normalized) || posting.pay !== pay.pay) {
    Object.assign(posting, pay); changed = true;
  }
  if (changed) {
    requireWriter();
    writeFileSync(path, JSON.stringify({...rec, posting}, null, 2) + '\n', {mode: 0o600});
  }
}

function savePostings(offers, date) {
  requireWriter();
  const postings = resolve(DATA_DIR, 'postings');
  mkdirSync(postings, {recursive: true});
  for (const offer of offers) {
    const id = 'job-' + createHash('sha256').update(offer.url).digest('hex').slice(0, 24);
    const path = resolve(postings, id + '.json');
    if (existsSync(path)) continue;
    const rec = {id, kind: 'job', company: offer.company, title: offer.title, url: offer.url,
      status: 'new', login:offer.login || null, site:offer.login || null, adapter:offer.adapter || null, adapter_company:offer.adapter_company || null, job_key:offer.job_key, country:offer.country || null, source: offer.source, first_seen: date, location: offer.location,
      posting: {apply_url: offer.url, description: offer.description || null, posted_on: offer.posted_on || null, updated_on: offer.updated_on || null, pay: offer.pay || null}, variant_of: offer.variantOf || null, ruling: {decision: null}, history: []};
    Object.assign(rec.posting, payFields(rec.posting, settings().pay));
    writeFileSync(path, JSON.stringify(rec, null, 2) + '\n', {flag:'wx', mode:0o600});
  }
}
