#!/usr/bin/env node
// Public competition feeds and curated entries.
import { readFileSync, writeFileSync, appendFileSync, existsSync, mkdirSync, readdirSync, renameSync, statSync, rmSync, copyFileSync } from 'fs';
import { dirname, resolve, join } from 'path';
import { fileURLToPath } from 'url';
import { createHash } from 'crypto';
import { execFileSync } from 'child_process';
import { tmpdir, homedir } from 'os';
import { publicFetch } from './public-feed.mjs';
import yaml from 'js-yaml';

const HERE = dirname(fileURLToPath(import.meta.url));
const WORKSPACE = resolve(process.env.CAREER_HOME || resolve(homedir(), '.devdroid/career'));
const PYTHON = process.env.CAREER_PYTHON || resolve(WORKSPACE, '.venv/bin/python');
const CONFIG_PATH = resolve(WORKSPACE, 'competitions.yml');
const DATA_DIR = resolve(WORKSPACE, 'data');
const POSTINGS = resolve(DATA_DIR, 'postings');
const MEDIA = resolve(POSTINGS, 'media');
const STATE_PATH = resolve(DATA_DIR, 'competitions-state.json');
const SCAN_HISTORY_PATH = resolve(DATA_DIR, 'scan-history.tsv');
const PIPELINE_PATH = resolve(DATA_DIR, 'pipeline.md');

const UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0 Safari/537.36';
const FETCH_TIMEOUT_MS = 20_000;
const CONCURRENCY = 6;
const CADENCE_DAYS = { daily: 1, weekly: 7, monthly: 30, yearly: 365 };
const SUMMARY_LABEL = 'AI-generated summary, written by the career, not by the organizer';
const ORG_LABEL = 'Organizer info: AI-researched, verify before quoting';
const MODEL = 'curated';
// Hosts whose favicon / og:image is the platform's, not the organizer's.
const PLATFORM_HOSTS = ['luma.com', 'lu.ma', 'devpost.com', 'sites.google.com', 'github.com', 'github.io', 'codabench.org',
  'eval.ai', 'docs.google.com', 'forms.gle', 'openreview.net', 'easychair.org', 'eventbrite.com', 'kaggle.com'];

// ── small helpers ───────────────────────────────────────────────────

const args = process.argv.slice(2);
const flag = (f) => args.includes(f);
const opt = (f) => { const i = args.indexOf(f); return i !== -1 ? args[i + 1] : null; };
const DRY = flag('--dry-run');
const TODAY = opt('--today') || new Date().toISOString().slice(0, 10);
const NOW = new Date().toISOString().replace(/\.\d+Z$/, 'Z');

const lc = (s) => String(s || '').toLowerCase();
const clean = (s) => String(s || '').replace(/\s+/g, ' ').trim();
const noDash = (s) => (s == null ? s : String(s).replace(/—/g, ', ').replace(/–/g, '-'));
function iso(v) {
  if (!v) return null;
  if (v instanceof Date) return isNaN(v) ? null : v.toISOString().slice(0, 10);
  const m = String(v).match(/^(\d{4}-\d{2}-\d{2})/);
  return m ? m[1] : null;
}
function dayInTz(ts, tz) {
  if (!ts) return null;
  const d = new Date(ts);
  if (isNaN(d)) return null;
  try { return new Intl.DateTimeFormat('en-CA', { timeZone: tz || 'America/Los_Angeles', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d); }
  catch { return d.toISOString().slice(0, 10); }
}
function daysBetween(a, b) { return Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000); }
function slug(s, max = 60) {
  return lc(noDash(s)).normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '').slice(0, max).replace(/-+$/, '');
}
function normUrl(u) {
  if (!u) return '';
  let s = String(u).trim().toLowerCase().replace(/^https?:\/\//, '').replace(/^www\./, '').replace(/^lu\.ma\//, 'luma.com/');
  s = s.replace(/[?#].*$/, '').replace(/\/+$/, '');
  return s;
}
const sha1 = (s) => createHash('sha1').update(s).digest('hex').slice(0, 16);
function stripTags(html) {
  return clean(String(html || '').replace(/<script[\s\S]*?<\/script>/gi, ' ').replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&#(\d+);/g, (_, n) => String.fromCharCode(+n)));
}
const fmtDay = (d) => new Date(d + 'T12:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
function span(a, b) {
  if (!a) return null;
  if (!b || a === b) return fmtDay(a);
  const [ya, ma] = a.split('-'), [yb, mb] = b.split('-');
  const A = new Date(a + 'T12:00:00Z'), B = new Date(b + 'T12:00:00Z');
  const mon = (d) => d.toLocaleDateString('en-US', { month: 'short', timeZone: 'UTC' });
  if (ya === yb && ma === mb) return `${mon(A)} ${A.getUTCDate()}-${B.getUTCDate()}, ${ya}`;
  if (ya === yb) return `${mon(A)} ${A.getUTCDate()} to ${mon(B)} ${B.getUTCDate()}, ${ya}`;
  return `${fmtDay(a)} to ${fmtDay(b)}`;
}

async function fetchRaw(url, init = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    return await publicFetch(url, { redirect: 'follow', ...init, headers: { 'User-Agent': UA, Accept: '*/*', ...(init.headers || {}) }, signal: controller.signal });
  } finally { clearTimeout(timer); }
}
async function fetchText(url) {
  const res = await fetchRaw(url, { headers: { Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8' } });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return await res.text();
}
async function fetchJson(url) {
  const res = await fetchRaw(url, { headers: { Accept: 'application/json' } });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return await res.json();
}
async function parallel(tasks, limit = CONCURRENCY) {
  let i = 0;
  const out = new Array(tasks.length);
  const run = async () => { while (i < tasks.length) { const k = i++; out[k] = await tasks[k](); } };
  await Promise.all(Array.from({ length: Math.min(limit, tasks.length) }, run));
  return out;
}

// ── config + filters ────────────────────────────────────────────────

const config = yaml.load(readFileSync(CONFIG_PATH, 'utf-8'));
const P = config.profile || {};
const kw = (xs) => (xs || []).map((x) => lc(x));
const STRONG = kw(P.domain_strong), SOFT = kw(P.domain_soft), AGENT = kw(P.domain_agent), COMPETITIVE = kw(P.competitive);
const NOT_COMPETITIVE = kw(P.not_competitive), PLACES = kw(P.places_keep);
const hit = (text, words) => { const t = ` ${lc(text)} `; return words.find((w) => t.includes(w)) || null; };
// Prefix match at a word start ("robot" hits "robotics"); words of 4 letters or fewer must match whole ("cup" is not "Cupertino").
const esc = (w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const wordHit = (text, words) => words.find((w) => new RegExp(`(^|[^a-z0-9])${esc(w)}${w.length <= 4 ? '([^a-z0-9]|$)' : ''}`, 'i').test(text)) || null;

const EXCLUDE_TITLES = kw(P.exclude_titles);
function classify(title, desc) {
  if (hit(title, EXCLUDE_TITLES)) return { competitive: false, inDomain: false, fit: 'off-target', why: null };
  desc = String(desc || '').replace(/robotic process automation|\brpa\b/gi, ' ');
  const t = `${title} ${desc}`;
  const strongT = wordHit(title, STRONG), strong = strongT || wordHit(t, STRONG);
  const soft = wordHit(title, SOFT), agent = wordHit(title, AGENT);
  const comp = wordHit(title, COMPETITIVE) || wordHit(desc || '', ['hackathon', 'competition', 'challenge', 'prizes', 'judging', 'judged']);
  const social = !wordHit(title, ['hackathon', 'hack', 'challenge', 'competition']) && hit(title, NOT_COMPETITIVE);
  const inDomain = !!(strong || soft || agent);
  const fit = strongT && wordHit(title, ['robot', 'robotic', 'humanoid', 'manipulat', 'embodied', 'physical ai', 'sim2real', 'sim-to-real', 'lerobot', 'isaac']) ? 'direct' : inDomain ? 'adjacent' : 'off-target';
  const why = strongT ? `title: ${strongT}` : strong ? `description: ${strong}` : soft ? `title: ${soft}` : agent ? `title: ${agent}` : null;
  return { competitive: !!comp && !social, inDomain, fit, why };
}
function placeOk(where, online) {
  if (online) return true;
  const w = lc(where);
  if (!w) return true;                                 // unknown: let it through, flagged by the report
  return PLACES.some((p) => w.includes(p));
}
function eligibilityFlags(text) {
  const out = [];
  for (const r of P.eligibility_flags || []) if (r.match.some((m) => lc(text).includes(lc(m)))) out.push(r.flag);
  return out;
}
const ORG_ALIASES = [['NASA', /^NASA\b/], ['DARPA', /^DARPA\b/], ['NIST', /^NIST\b/], ['NVIDIA', /^NVIDIA\b/], ['IEEE RAS', /^IEEE[- ]RAS\b|^IEEE RAS\b/],
  ['RoboCup', /^RoboCup\b/], ['Founders Inc', /^Founders,? Inc/], ['Cornell EmPRISE Lab', /^Cornell EmPRISE/]];
function orgShort(organizer, override) {
  if (override) return override;
  const o = clean(noDash(organizer));
  for (const [name, re] of ORG_ALIASES) if (re.test(o)) return name;
  let s = o.split(/\s+\(|\s+with\s+|\s+and\s+|\s+x\s+|\s+×\s+|,\s+(?!Inc)|\s+\/\s+(?=[A-Z][a-z])/)[0];
  s = s.replace(/\s+(workshop organizers|organizers|team|organizing committee)$/i, '').trim();
  return s || o || 'Unknown organizer';
}

// ── fuzzy dedupe ────────────────────────────────────────────────────
// Same event, two listings: distinctive name tokens overlap >= 0.6 (overlap coefficient) and a main date within 3 days.
const STOP = new Set(['the', 'a', 'an', 'of', 'at', 'in', 'on', 'for', 'and', 'with', 'by', 'x', 'to', 'hackathon', 'hack', 'challenge',
  'competition', 'contest', '2026', '2027', 'sf', 'san', 'francisco', 'ai', 'phase', '1', '2', 'edition', 'annual']);
const toks = (s) => new Set(lc(noDash(s)).replace(/[^a-z0-9]+/g, ' ').split(' ').filter((w) => w && !STOP.has(w)));
function sameEvent(a, b) {
  const A = toks(a.name), B = toks(b.name);
  if (A.size < 1 || B.size < 1) return false;
  const common = [...A].filter((w) => B.has(w)).length;
  if (common / Math.min(A.size, B.size) < 0.6 || common < Math.min(2, Math.min(A.size, B.size))) return false;
  const da = [a.dates?.submission_deadline, a.dates?.event_start, a.dates?.event_end].filter(Boolean);
  const db = [b.dates?.submission_deadline, b.dates?.event_start, b.dates?.event_end].filter(Boolean);
  if (!da.length || !db.length) return false;
  return da.some((x) => db.some((y) => Math.abs(daysBetween(x, y)) <= 3));
}
function fuzzyFind(item, touched, comps) {
  for (const [file, t] of touched) if (sameEvent(item, { name: t.rec.title, dates: t.rec.competition?.dates })) return { file, rec: t.rec };
  for (const r of comps) if (!touched.has(r.file) && sameEvent(item, { name: r.rec.title, dates: r.rec.competition?.dates })) return r;
  return null;
}

// ── records ─────────────────────────────────────────────────────────

function loadRecords() {
  const recs = [];
  if (!existsSync(POSTINGS)) return recs;
  for (const f of readdirSync(POSTINGS)) {
    if (!f.endsWith('.json')) continue;
    try { recs.push({ file: join(POSTINGS, f), rec: JSON.parse(readFileSync(join(POSTINGS, f), 'utf-8')) }); } catch { /* skip bad file */ }
  }
  return recs;
}
function writeJson(path, obj) {
  const tmp = `${path}.${process.pid}.tmp`;
  writeFileSync(tmp, JSON.stringify(obj, null, 2) + '\n', 'utf-8');
  renameSync(tmp, path);
}
function loadState() {
  try { return JSON.parse(readFileSync(STATE_PATH, 'utf-8')); } catch { return { feeds: {}, pages: {} }; }
}

// The next date to act on: the earliest of registration close, submission, event start, event end that is today or later.
const DATE_ORDER = [['registration_deadline', 'registration closes'], ['submission_deadline', 'submission due'],
  ['event_start', 'event starts'], ['event_end', 'event ends']];
function nextDeadline(dates) {
  const all = DATE_ORDER.map(([k, label]) => ({ key: k, label, date: dates[k] })).filter((x) => x.date);
  const future = all.filter((x) => x.date >= TODAY).sort((a, b) => a.date.localeCompare(b.date));
  if (future.length) return { ...future[0], passed: false };
  const last = all.sort((a, b) => b.date.localeCompare(a.date))[0];
  return last ? { ...last, passed: true } : null;
}
function deadlineNote(dates, next) {
  const parts = [];
  if (next) parts.push(`${next.passed ? 'last date' : 'next'}: ${next.label} ${next.date}`);
  if (dates.registration_opens && dates.registration_opens >= TODAY) parts.push(`registration opens ${dates.registration_opens}`);
  for (const [k, label] of DATE_ORDER) if (dates[k] && (!next || k !== next.key)) parts.push(`${label} ${dates[k]}`);
  if (dates.date_note) parts.push(clean(dates.date_note));
  return noDash(parts.join('; ')) || null;
}

function itemFromCurated(c) {
  const d = c.dates || {};
  const dates = {
    registration_opens: iso(d.registration_opens), registration_deadline: iso(d.registration_deadline),
    submission_deadline: iso(d.submission_deadline), event_start: iso(d.event_start), event_end: iso(d.event_end),
    date_note: d.date_note || null,
  };
  return {
    curated: true, ymlId: c.id, name: c.name, organizer: c.organizer, org: c.org || null, url: c.url, links: c.links || {},
    group: c.group, feed: c.feed || null, venue: c.venue || null, location: c.location || null, online: c.online ?? null, dates,
    prize: c.prize || null, travel_support: c.travel_support || null, team_size: c.team_size != null ? String(c.team_size) : null,
    eligibility: c.eligibility || null, f1_note: c.f1_note || null, topics: c.topics || [], fit: c.fit || null,
    fit_reason: c.fit_reason || null, status_now: c.status_now || null, summary: c.summary || null, sources: c.sources || [],
    match: c.match || [], description: null, source: 'competitions-yml',
    tier: c.tier || null, program: c.program || null, edition_cadence: c.cadence || null, edition: c.edition || null,
    edition_status: c.edition_status || null, direct_entry: c.direct_entry || null,
    next_expected: c.next_expected ? { date: iso(c.next_expected.date), approx: !!c.next_expected.approx, what: c.next_expected.what || null, basis: c.next_expected.basis || null } : null,
    keys: [`yml:${c.id}`, ...(c.url ? [`url:${normUrl(c.url)}`] : []), ...(c.match || []).map((m) => (/^[a-z]+:/.test(m) && !/^https?:/.test(m) ? m : `url:${normUrl(m)}`))],
  };
}

function recordFromItem(item, existing) {
  const org = orgShort(item.organizer, item.org);
  // Between editions (or ended) the dates describe the last edition: history, not something to act on.
  const dormant = ['between-editions', 'ended'].includes(item.edition_status);
  const next = dormant ? null : nextDeadline(item.dates);
  const rec = existing ? JSON.parse(JSON.stringify(existing)) : {};
  const history = rec.history || [];
  const prevComp = rec.competition || {};
  const id = rec.id || `${slug(org, 40)}--${slug(item.name, 70)}--${TODAY.replace(/-/g, '')}`;

  const competition = {
    ...prevComp,
    organizer: noDash(item.organizer),
    group: item.group || prevComp.group || null,
    feed: item.feed || prevComp.feed || null,
    venue: noDash(item.venue) ?? prevComp.venue ?? null,
    location: noDash(item.location) ?? prevComp.location ?? null,
    online: item.online ?? prevComp.online ?? null,
    dates: item.dates,
    next_deadline: next ? { date: next.date, label: next.label, passed: next.passed } : null,
    prize: noDash(item.prize) ?? prevComp.prize ?? null,
    travel_support: noDash(item.travel_support) ?? prevComp.travel_support ?? null,
    team_size: item.team_size ?? prevComp.team_size ?? null,
    eligibility: item.eligibility ?? prevComp.eligibility ?? null,
    f1_note: noDash(item.f1_note) ?? prevComp.f1_note ?? null,
    topics: item.topics?.length ? item.topics : prevComp.topics || [],
    status_now: item.status_now || prevComp.status_now || null,
    tier: item.tier ?? prevComp.tier ?? null,
    program: item.program ?? prevComp.program ?? null,
    edition: item.edition ?? prevComp.edition ?? null,
    edition_cadence: item.edition_cadence ?? prevComp.edition_cadence ?? null,
    edition_status: item.edition_status ?? prevComp.edition_status ?? null,
    next_expected: item.next_expected !== undefined ? item.next_expected : prevComp.next_expected ?? null,
    direct_entry: item.direct_entry ?? prevComp.direct_entry ?? null,
    fit_guess: item.curated ? undefined : item.fit,
    fit_why: item.curated ? undefined : (item.fit_reason || prevComp.fit_why || null),
    links: { ...(prevComp.links || {}), ...(item.links || {}) },
    sources: [...new Set([...(prevComp.sources || []), ...(item.sources || [])])],
    keys: [...new Set([...(prevComp.keys || []), ...item.keys])],
    page: prevComp.page || null,
  };
  if (item.curated) { delete competition.fit_guess; delete competition.fit_why; }

  const eligibilityText = [item.eligibility, item.f1_note].filter(Boolean).join(' ');
  const posting = {
    ...(rec.posting || {}),
    fetched_at: NOW,
    term: 'Competition',
    duration: span(item.dates.event_start, item.dates.event_end) || (item.dates.submission_deadline ? `submissions due ${fmtDay(item.dates.submission_deadline)}` : null),
    posted_on: null,
    deadline: next ? next.date : null,
    deadline_note: noDash([deadlineNote(dormant ? {} : item.dates, next),
      item.next_expected?.what ? `waiting for: ${item.next_expected.what}${item.next_expected.date ? ` ${item.next_expected.approx ? 'about ' : ''}${item.next_expected.date}` : ''}` : null,
      dormant && item.edition ? `last edition: ${item.edition}` : null].filter(Boolean).join('; ')) || null,
    degree: null,
    description: item.description ?? rec.posting?.description ?? null,
    work_authorization: item.eligibility || null,
    pay: noDash(item.prize) || null,
    team: item.team_size ? `Team size: ${item.team_size}` : null,
    apply_url: item.links?.register || item.url,
    apply_ats: 'competition',
  };

  let summary = rec.summary_ai || null;
  if (item.summary) {
    const flags = [];
    if (item.direct_entry) flags.push(`direct entry: ${noDash(item.direct_entry)}`);
    if (item.f1_note) flags.push(`F-1: ${noDash(clean(item.f1_note)).split(/(?<=\.)\s/)[0]}`);
    for (const f of eligibilityFlags(eligibilityText)) if (!flags.some((x) => x.startsWith(f.slice(0, 12)))) flags.push(f);
    if (item.online === false && item.location) flags.push(`on-site: ${noDash(item.location)}`);
    if (item.online === true) flags.push('can enter without travel');
    if (item.prize && /\$\s?\d/.test(item.prize)) flags.push('cash prize: taxable for a nonresident');
    if (dormant) flags.push(item.edition_status === 'ended' ? 'lineage ended' : `between editions${item.next_expected?.date ? `, next expected ${item.next_expected.approx ? 'about ' : ''}${item.next_expected.date}` : ''}`);
    else if (!next || next.passed) flags.push('all stated dates have passed');
    const fitReasons = [noDash(item.fit_reason), item.tier ? `tier: ${item.tier}` : null, ...(item.topics || []).slice(0, 3).map((t) => `topic: ${t}`)].filter(Boolean);
    if (!summary || summary.text !== noDash(item.summary) || summary.fit !== item.fit || JSON.stringify(summary.flags) !== JSON.stringify(flags) || JSON.stringify(summary.fit_reasons) !== JSON.stringify(fitReasons)) {
      summary = {
        label: SUMMARY_LABEL,
        text: noDash(item.summary),
        fit: item.fit || 'adjacent',
        fit_reasons: fitReasons,
        flags,
        model: MODEL,
        generated_at: summary && summary.text === noDash(item.summary) ? summary.generated_at : NOW,
      };
    }
  }

  const companyInfo = {
    label: ORG_LABEL,
    what_they_do: rec.company_info?.what_they_do ?? null,
    robotics_work: rec.company_info?.robotics_work ?? null,
    careers_url: item.url,
    sources: competition.sources,
    researched_at: rec.company_info?.researched_at ?? (item.curated ? NOW : null),
    logo: rec.company_info?.logo ?? null,
    images: rec.company_info?.images ?? [],
  };

  // Status: never moves backward. A competition whose last date passed before the user ruled on it becomes `ended`
  // (not `closed`: both apps file `closed` under "Applied"; an unknown status lands in "Other").
  let status = rec.status || (summary ? 'enriched' : 'new');
  if (status === 'new' && summary) status = 'enriched';
  // Entry is over once the submission deadline passes; only someone who entered still cares about the event dates.
  const entryClosed = !dormant && !!item.dates.submission_deadline && item.dates.submission_deadline < TODAY;
  const finished = !dormant && ((next && next.passed) || entryClosed);
  // Lineages between editions are `watching` (apps: "Other"); a watched lineage whose next edition opens moves to review.
  if (item.edition_status === 'between-editions' && ['new', 'enriched'].includes(status)) {
    if (status !== 'watching') history.push({ at: NOW, event: `watching: between editions${item.next_expected?.what ? `, waiting for ${item.next_expected.what}` : ''}` });
    status = 'watching';
  } else if (item.edition_status === 'ended' && ['new', 'enriched', 'watching'].includes(status)) {
    status = 'ended';
    history.push({ at: NOW, event: 'ended: lineage ended, no successor announced' });
  } else if (['open', 'announced'].includes(item.edition_status) && status === 'watching') {
    status = summary ? 'enriched' : 'new';
    history.push({ at: NOW, event: `next edition ${item.edition_status}: back to review` });
  }
  if (finished && ['new', 'enriched', 'approved'].includes(status) && item.next_expected?.date) {
    status = 'watching';
    history.push({ at: NOW, event: `watching: this edition's entry closed, next expected ${item.next_expected.date}` });
  } else if (finished && ['new', 'enriched', 'approved'].includes(status)) {
    status = 'ended';
    history.push({ at: NOW, event: entryClosed ? `ended: submission deadline ${item.dates.submission_deadline} passed` : `ended: last stated date ${next.date} passed` });
  }

  if (!existing) history.push({ at: NOW, event: `found by scan_competitions.mjs (${item.source}${item.feed ? `, feed ${item.feed}` : ''})` });
  else {
    const before = JSON.stringify(prevComp.dates || {}), after = JSON.stringify(item.dates);
    if (before !== after) history.push({ at: NOW, event: `dates changed: ${before} -> ${after}` });
  }

  const out = {
    id, kind: 'competition', company: org, title: noDash(item.name), url: item.url,
    location: noDash(item.online ? (item.location || 'Online') : item.location) || null,
    source: rec.source || item.source, first_seen: rec.first_seen || TODAY, status,
    posting, competition, summary_ai: summary, company_info: companyInfo,
  };
  for (const k of ['urgency', 'materials', 'ruling', 'submission', 'variants', 'variant_of']) if (rec[k] !== undefined) out[k] = rec[k];
  if (!out.ruling) out.ruling = { decision: null, reason: null, decided_at: null, by: null };
  out.history = history;
  if (!out.summary_ai) delete out.summary_ai;
  return out;
}

// ── feed adapters → {items:[...], leads:[...], note} ────────────────
// item: {name, organizer, url, location, online, dates{...}, prize, team_size, eligibility, topics, description,
//        keys[], source, feed, group, logo_url, image_url}

function lumaText(node) {
  if (!node) return '';
  if (typeof node === 'string') return node;
  if (Array.isArray(node)) return node.map(lumaText).join(' ');
  return [node.text || '', lumaText(node.content)].join(node.type === 'paragraph' ? '\n' : ' ');
}
async function lumaEntries(feed) {
  const out = [];
  let url = feed.api, pages = 0;
  const maxPages = feed.max_pages || (feed.method === 'luma-discover' ? 4 : 2);
  while (url && pages < maxPages) {
    const d = await fetchJson(url);
    out.push(...(d.entries || []));
    pages++;
    url = d.has_more && d.next_cursor ? `${feed.api}&pagination_cursor=${encodeURIComponent(d.next_cursor)}` : null;
  }
  return out;
}
async function adaptLuma(feed) {
  const entries = await lumaEntries(feed);
  const cands = [];
  for (const e of entries) {
    const ev = e.event || {};
    if (!ev.name || !ev.start_at) continue;
    const pre = classify(ev.name, '');
    if (!pre.competitive) continue;
    const geo = ev.geo_address_info || {};
    const online = ev.location_type === 'online';
    const where = online ? 'Online' : (geo.city_state || geo.full_address || geo.city || null);
    if (!placeOk(where, online)) continue;
    if (dayInTz(ev.end_at || ev.start_at, ev.timezone) < TODAY) continue;
    cands.push({ e, ev, where, online });
  }
  const items = await parallel(cands.map(({ e, ev, where, online }) => async () => {
    let desc = '';
    try { const d = await fetchJson(`https://api.lu.ma/event/get?event_api_id=${ev.api_id}`); desc = clean(lumaText(d.description_mirror)); } catch { /* name only */ }
    const c = classify(ev.name, desc);
    if (!c.competitive || !c.inDomain) return null;
    const url = /^https?:/.test(ev.url) ? ev.url : `https://luma.com/${ev.url}`;
    const cal = e.calendar || {};
    const host = (e.hosts || [])[0]?.name;
    const start = dayInTz(ev.start_at, ev.timezone), end = dayInTz(ev.end_at || ev.start_at, ev.timezone);
    return {
      name: ev.name, organizer: (cal.name && !/personal/i.test(cal.name) ? cal.name : null) || host || feed.organizer || 'Luma host',
      url, location: where, online, group: feed.group, feed: feed.id, source: 'luma-api',
      dates: { registration_opens: null, registration_deadline: null, submission_deadline: end, event_start: start, event_end: end, date_note: `Luma: starts ${ev.start_at} (${ev.timezone || 'tz?'})` },
      prize: null, team_size: null, eligibility: null, topics: ['hackathon'], description: desc.slice(0, 6000) || null,
      fit: c.fit, fit_reason: c.why, keys: [`luma:${ev.api_id}`, `url:${normUrl(url)}`],
      logo_url: cal.avatar_url || null, image_url: ev.social_image_url || ev.cover_url || null,
    };
  }), 4);
  return { items: items.filter(Boolean), leads: [], note: `${entries.length} events, ${cands.length} competitive in place` };
}

function parseDevpostDates(s) {
  // "Sep 01 - Oct 23, 2026" | "Jul 18, 2026 - Jan 14, 2027" | "Oct 11 - 21, 2026" | "Oct 24, 2026"
  const M = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 };
  const parts = String(s || '').split(/\s+-\s+/);
  const parse = (p, fallback) => {
    const m = p.match(/^(?:([A-Za-z]{3})[a-z]*\s+)?(\d{1,2})(?:,\s*(\d{4}))?$/);
    if (!m) return null;
    return { mon: m[1] ? M[lc(m[1])] : fallback?.mon, day: +m[2], year: m[3] ? +m[3] : fallback?.year };
  };
  const right = parse(parts[parts.length - 1].trim());
  if (!right) return {};
  const left = parts.length > 1 ? parse(parts[0].trim(), right) : right;
  if (left && right.mon == null) right.mon = left.mon;
  if (left && !left.year) left.year = left.mon > right.mon ? right.year - 1 : right.year;
  const f = (x) => (x && x.year && x.mon ? `${x.year}-${String(x.mon).padStart(2, '0')}-${String(x.day).padStart(2, '0')}` : null);
  return { start: f(left), end: f(right) };
}
async function adaptDevpost(feed) {
  const items = [], seen = new Set();
  let total = 0;
  for (let page = 1; page <= (feed.max_pages || 3); page++) {
    const d = await fetchJson(`${feed.api}${feed.api.includes('?') ? '&' : '?'}page=${page}`);
    const hs = d.hackathons || [];
    total += hs.length;
    for (const h of hs) {
      if (seen.has(h.id)) continue;
      seen.add(h.id);
      const loc = h.displayed_location?.location || '';
      const online = h.displayed_location?.icon === 'globe' || /^online$/i.test(loc);
      if (!placeOk(loc, online)) continue;
      const themes = (h.themes || []).map((t) => t.name).join(', ');
      const c = classify(h.title, `${themes} ${h.organization_name || ''}`);
      if (!c.inDomain) continue;
      const { start, end } = parseDevpostDates(h.submission_period_dates);
      if (end && end < TODAY) continue;
      const prize = stripTags(h.prize_amount);
      items.push({
        name: h.title, organizer: h.organization_name || 'Devpost host', url: h.url, location: online ? 'Online' : loc, online,
        group: feed.group, feed: feed.id, source: 'devpost-api',
        dates: { registration_opens: null, registration_deadline: null, submission_deadline: end, event_start: start, event_end: end, date_note: `Devpost submission period: ${h.submission_period_dates}` },
        prize: /[1-9]/.test(prize) ? prize : null, team_size: null, eligibility: null, topics: ['hackathon', ...(h.themes || []).map((t) => lc(t.name))],
        description: themes ? `Devpost themes: ${themes}` : null, fit: c.fit, fit_reason: c.why,
        keys: [`devpost:${h.id}`, `url:${normUrl(h.url)}`], logo_url: h.thumbnail_url ? (h.thumbnail_url.startsWith('//') ? 'https:' + h.thumbnail_url : h.thumbnail_url) : null, image_url: null,
      });
    }
    if (hs.length < (d.meta?.per_page || 9) || total >= (d.meta?.total_count || 0)) break;
  }
  return { items, leads: [], note: `${total} hackathons listed` };
}

async function adaptAgiHouse(feed) {
  const d = await fetchJson(feed.api);
  const items = [];
  for (const e of d.events || []) {
    if (e.status !== 'published' || e.privacy !== 'public' || !e.startTime) continue;
    const tz = e.timezone || 'America/Los_Angeles';
    const start = dayInTz(e.startTime, tz), end = dayInTz(e.endTime || e.startTime, tz);
    if (end < TODAY) continue;
    const c = classify(e.title, e.type === 'hackathon' ? 'hackathon' : '');
    if (!(c.competitive || e.type === 'hackathon') || !c.inDomain) continue;
    const online = !!e.location?.isVirtual;
    const where = online ? 'Online' : [e.location?.name, e.location?.address, e.location?.city].filter(Boolean).join(', ');
    const url = `https://www.agihouse.org/events/${e.slug}`;
    items.push({
      name: e.title, organizer: 'AGI House', url, location: where, online, group: feed.group, feed: feed.id, source: 'agihouse-api',
      dates: { registration_opens: null, registration_deadline: null, submission_deadline: end, event_start: start, event_end: end, date_note: `AGI House: ${e.startTime} to ${e.endTime || '?'} (${tz})` },
      prize: null, team_size: null, eligibility: null, topics: ['hackathon'], description: null, fit: c.fit, fit_reason: c.why,
      keys: [`agihouse:${e.slug}`, `url:${normUrl(url)}`], logo_url: null, image_url: e.coverImageUrl || null,
    });
  }
  return { items, leads: [], note: `${(d.events || []).length} events` };
}

async function adaptLdJsonEvents(feed) {
  const html = await fetchText(feed.url);
  const items = [];
  let n = 0;
  for (const m of html.matchAll(/<script[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/gi)) {
    let d;
    try { d = JSON.parse(m[1]); } catch { continue; }
    const list = d['@type'] === 'ItemList' ? (d.itemListElement || []).map((x) => x.item || x) : [];
    for (const e of list) {
      n++;
      const types = [].concat(e['@type'] || []);
      const start = iso(e.startDate), end = iso(e.endDate) || start;
      if (!start || end < TODAY) continue;
      const c = classify(e.name || '', `${types.includes('Hackathon') ? 'hackathon ' : ''}${e.description || ''}`);
      if (!(c.competitive || types.includes('Hackathon')) || !c.inDomain) continue;
      const online = /Online/.test(e.eventAttendanceMode || '');
      const where = online ? 'Online' : (e.location?.name || e.location?.address?.addressLocality || null);
      if (!placeOk(where, online)) continue;
      const orgs = [].concat(e.organizer || []).map((o) => o.name).filter(Boolean);
      items.push({
        name: e.name, organizer: orgs.join(' and ') || feed.organizer, url: e.url, location: where, online, group: feed.group, feed: feed.id,
        source: 'ldjson-events', dates: { registration_opens: null, registration_deadline: null, submission_deadline: end, event_start: start, event_end: end, date_note: `${feed.name}: starts ${e.startDate}` },
        prize: null, team_size: null, eligibility: null, topics: ['hackathon'], description: e.description ? clean(e.description) : null,
        fit: c.fit, fit_reason: c.why, keys: [`url:${normUrl(e.url)}`], logo_url: null, image_url: typeof e.image === 'string' ? e.image : null,
      });
    }
  }
  return { items, leads: [], note: `${n} events listed` };
}

async function adaptEvalAi(feed) {
  const d = await fetchJson(feed.api);
  const items = [];
  for (const r of d.results || []) {
    const end = iso(r.end_date), start = iso(r.start_date);
    if (!end || end < TODAY || +end.slice(0, 4) >= 2090) continue;       // perpetual leaderboards are not competitions
    const desc = stripTags(r.description).slice(0, 4000);
    const c = classify(`${r.title} challenge`, desc);
    if (!wordHit(`${r.title} ${desc}`, STRONG)) continue;
    const url = `https://eval.ai/web/challenges/challenge-page/${r.id}/overview`;
    items.push({
      name: r.title, organizer: r.creator?.team_name || 'EvalAI host', url, location: 'Online', online: true, group: feed.group, feed: feed.id, source: 'evalai-api',
      dates: { registration_opens: start, registration_deadline: null, submission_deadline: end, event_start: null, event_end: null, date_note: `EvalAI: ${r.start_date} to ${r.end_date}` },
      prize: null, team_size: null, eligibility: null, topics: ['benchmark'], description: desc || null, fit: c.fit, fit_reason: c.why,
      keys: [`evalai:${r.id}`, `url:${normUrl(url)}`], logo_url: r.image || null, image_url: null,
    });
  }
  return { items, leads: [], note: `${(d.results || []).length} challenges` };
}

async function adaptCodabench(feed) {
  const queries = [feed.api, ...((feed.queries || []).map((q) => `https://www.codabench.org/api/competitions/public/?search=${encodeURIComponent(q)}`))];
  const seen = new Set(), cands = [];
  for (const q of queries) {
    const d = await fetchJson(q);
    for (const r of d.results || []) {
      if (seen.has(r.id)) continue;
      seen.add(r.id);
      if (daysBetween(iso(r.created_when) || '2000-01-01', TODAY) > 365) continue;
      if (!wordHit(`${r.title} ${stripTags(r.description)}`, STRONG)) continue;
      cands.push(r);
    }
  }
  const items = await parallel(cands.map((r) => async () => {
    const d = await fetchJson(`https://www.codabench.org/api/competitions/${r.id}/`);
    const ends = (d.phases || []).map((p) => iso(p.end)).filter(Boolean).sort();
    const starts = (d.phases || []).map((p) => iso(p.start)).filter(Boolean).sort();
    const end = ends[ends.length - 1];
    if (!end || end < TODAY) return null;
    const desc = stripTags(d.description).slice(0, 4000);
    const c = classify(`${r.title} challenge`, desc);
    const url = `https://www.codabench.org/competitions/${r.id}/`;
    return {
      name: r.title, organizer: r.owner_display_name || 'Codabench host', url, location: 'Online', online: true, group: feed.group, feed: feed.id, source: 'codabench-api',
      dates: { registration_opens: starts[0] || null, registration_deadline: null, submission_deadline: ends.find((e) => e >= TODAY) || end, event_start: null, event_end: null, date_note: `Codabench phases: ${(d.phases || []).map((p) => `${p.name} ${iso(p.start)} to ${iso(p.end)}`).join('; ')}` },
      prize: d.reward ? clean(d.reward) : null, team_size: null, eligibility: null, topics: ['benchmark'], description: desc || null,
      fit: c.fit, fit_reason: c.why, keys: [`codabench:${r.id}`, `url:${normUrl(url)}`], logo_url: d.logo || null, image_url: null,
    };
  }), 3);
  return { items: items.filter(Boolean), leads: [], note: `${seen.size} competitions matched the searches` };
}

// Lead adapters: {leads:[{url,title,org,where,date}], fingerprint}
function leadOk(feed, title, text = '') {
  const words = feed.keywords?.length ? kw(feed.keywords) : COMPETITIVE;
  if (!wordHit(`${title} ${text}`, words)) return false;
  const general = ['discourse', 'wp-json'].includes(feed.adapter) || feed.method === 'rss' || !['conference', 'benchmark', 'industry'].includes(feed.group);
  if (feed.domain_specific === true || !general) return true;
  return !!(wordHit(`${title} ${text}`, STRONG) || wordHit(title, SOFT) || wordHit(title, AGENT));
}
function anchors(html, base) {
  const out = new Map();
  for (const m of html.matchAll(/<a\s[^>]*href\s*=\s*["']([^"'#][^"']*)["'][^>]*>([\s\S]*?)<\/a>/gi)) {
    const text = stripTags(m[2]);
    if (text.length < 6 || text.length > 160) continue;
    let u;
    try { u = new URL(m[1].replace(/&amp;/g, '&'), base).toString(); } catch { continue; }
    if (!/^https?:/.test(u)) continue;
    if (!out.has(u)) out.set(u, text);
  }
  return [...out].map(([url, title]) => ({ url, title }));
}
async function adaptHtml(feed, html) {
  html = html ?? await fetchText(feed.url);
  const text = stripTags(html);
  const leads = anchors(html, feed.url).filter((a) => leadOk(feed, a.title, a.url))
    .map((a) => ({ url: a.url, title: a.title, org: feed.organizer, where: '-', date: null }));
  return { items: [], leads, fingerprint: sha1(text), note: `${leads.length} competition-like links` };
}
async function adaptRss(feed) {
  const xml = await fetchText(feed.api || feed.url);
  const leads = [];
  const blocks = [...xml.matchAll(/<item\b[\s\S]*?<\/item>/gi), ...xml.matchAll(/<entry\b[\s\S]*?<\/entry>/gi)].map((m) => m[0]);
  for (const b of blocks) {
    const title = stripTags((b.match(/<title[^>]*>([\s\S]*?)<\/title>/i) || [])[1]?.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/, '$1'));
    const link = clean((b.match(/<link>([\s\S]*?)<\/link>/i) || [])[1] || (b.match(/<link[^>]*href="([^"]+)"/i) || [])[1]);
    const date = iso(new Date((b.match(/<(?:pubDate|updated|published)>([\s\S]*?)<\//i) || [])[1] || NaN));
    const desc = stripTags((b.match(/<description>([\s\S]*?)<\/description>/i) || [])[1]?.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/, '$1')).slice(0, 600);
    if (!title || !link) continue;
    if (date && daysBetween(date, TODAY) > 60) continue;
    if (leadOk(feed, title, desc)) leads.push({ url: link, title, org: feed.organizer, where: '-', date });
  }
  return { items: [], leads, note: `${blocks.length} entries` };
}
async function adaptDiscourse(feed) {
  const d = await fetchJson(feed.api);
  const base = new URL(feed.api).origin;
  const topics = d.topic_list?.topics || d.topics || [];
  const leads = [];
  for (const t of topics) {
    const date = iso(t.created_at || t.last_posted_at);
    if (date && daysBetween(date, TODAY) > 60) continue;
    if (!leadOk(feed, t.title || t.fancy_title || '', (t.tags || []).join(' '))) continue;
    leads.push({ url: `${base}/t/${t.slug}/${t.id}`, title: t.title || t.fancy_title, org: feed.organizer, where: '-', date });
  }
  return { items: [], leads, note: `${topics.length} topics` };
}
async function adaptWpJson(feed) {
  const d = await fetchJson(feed.api);
  const leads = [];
  for (const p of Array.isArray(d) ? d : []) {
    const title = stripTags(p.title?.rendered || p.title);
    const date = iso(p.date);
    if (date && daysBetween(date, TODAY) > 60) continue;
    if (leadOk(feed, title)) leads.push({ url: p.link, title, org: feed.organizer, where: '-', date });
  }
  return { items: [], leads, note: `${Array.isArray(d) ? d.length : 0} posts` };
}
async function adaptGithubRepo(feed) {
  const d = await fetchJson(feed.api);
  const list = Array.isArray(d) ? d : [];
  const leads = [];
  const words = ['phase', 'challenge', 'competition', 'registration', 'qualif', '2027', 'final', 'round'];
  for (const x of list) {
    if (x.sha && x.commit) {
      const msg = clean(x.commit.message).slice(0, 140);
      if (wordHit(msg, words)) leads.push({ url: x.html_url, title: `${feed.name}: ${msg}`, org: feed.organizer, where: 'GitHub', date: iso(x.commit.author?.date) });
    } else if (x.name) {
      leads.push({ url: `${feed.url}/tree/${encodeURIComponent(x.name)}`, title: `${feed.name}: branch ${x.name}`, org: feed.organizer, where: 'GitHub', date: null });
    }
  }
  return { items: [], leads, fingerprint: sha1(JSON.stringify(list.map((x) => x.sha || x.name))), note: `${list.length} entries` };
}
const GH_CORE = ['robot', 'robotic', 'humanoid', 'embodied', 'sim2real', 'sim-to-real', 'grasp', 'dexterous', 'bimanual', 'isaac', 'mujoco',
  'gazebo', 'ros 2', 'ros2', 'lerobot', 'rover', 'drone', 'uav', 'quadruped', 'manipulator', 'robot manipulation'];
const GH_EXCLUDE = /\b(ftc|frc|vex|vexu|first tech|first robotics|first global|micro ?mouse|sumo|fll|wro|intern(ship)?|homework|assignment|course|enpm\d*|full version|game|dom manipulation|javascript|typescript|sql|excel|website|team management|portfolio)\b/i;
async function adaptGithubSearch(feed) {
  const since = new Date(Date.parse(TODAY) - (feed.since_days || 45) * 86_400_000).toISOString().slice(0, 10);
  const leads = [], seen = new Set();
  const queries = feed.queries || (feed.api ? [] : []);
  let n = 0;
  for (const q of queries) {
    const query = q.replace('{since}', since);
    const out = await fetchJson('https://api.github.com/search/repositories?' + new URLSearchParams({q:query,sort:'updated',per_page:'20'}));
    for (const r of out.items || []) {
      n++;
      if (seen.has(r.html_url) || r.fork) continue;
      seen.add(r.html_url);
      const text = `${r.full_name.replace(/[-_/]/g, ' ')} ${r.description || ''} ${(r.topics || []).join(' ')}`;
      if (!wordHit(text, GH_CORE)) continue;
      if (!wordHit(text, ['challenge', 'competition', 'contest', 'hackathon', 'cup', 'league'])) continue;
      if (GH_EXCLUDE.test(text)) continue;
      const official = /official|toolkit|starter|baseline|devkit|dev kit|submission|submit|leaderboard|participants|organi[sz]er/i.test(text);
      const named = /(challenge|competition|contest|cup)\s*'?20(26|27)|20(26|27)\s*(challenge|competition|contest)|(icra|iros|corl|rss|neurips|cvpr|humanoids)\s*'?(20)?2[67]/i.test(text);
      const orgLike = /challenge|contest|competition|cup|20(26|27)/i.test(r.owner?.login || '');
      if (!(official || named || orgLike || r.stargazers_count >= 10)) continue;
      leads.push({ url: r.html_url, title: `${r.full_name}: ${clean(r.description || '').slice(0, 110)}`, org: r.owner?.login || 'GitHub', where: 'GitHub', date: iso(r.created_at) });
    }
  }
  return { items: [], leads, note: `${queries.length} queries, ${n} hits` };
}
async function adaptPlaywright(feed) {
  if (!flag('--playwright')) return { skipped: 'needs --playwright' };
  return { skipped: 'Use a public JSON, RSS or HTML competition feed.' };
}

async function scanFeed(feed) {
  switch (feed.method) {
    case 'luma-calendar': case 'luma-discover': return adaptLuma(feed);
    case 'devpost': return adaptDevpost(feed);
    case 'rss': return adaptRss(feed);
    case 'github-search': return adaptGithubSearch(feed);
    case 'playwright': return adaptPlaywright(feed);
    case 'manual': return { manual: true };
    case 'json-api':
      switch (feed.adapter) {
        case 'evalai': return adaptEvalAi(feed);
        case 'codabench': return adaptCodabench(feed);
        case 'discourse': return adaptDiscourse(feed);
        case 'wp-json': return adaptWpJson(feed);
        case 'agihouse': return adaptAgiHouse(feed);
        case 'github-repo': return adaptGithubRepo(feed);
        default: return { skipped: `no adapter for json-api ${feed.adapter || ''}` };
      }
    case 'html': return feed.adapter === 'ldjson-events' ? adaptLdJsonEvents(feed) : adaptHtml(feed);
    default: return { skipped: `unknown method ${feed.method}` };
  }
}

// ── media: organizer logo + event banner, via Pillow ──

const WORK = join(tmpdir(), `scan-competitions-${process.pid}`);
async function download(url) {
  if (/avatars-default|default-avatar|pfavico\.ico/i.test(url)) throw new Error('placeholder image');
  // Wikimedia asks for a descriptive User-Agent; everyone else gets the browser one.
  const wm = /wikimedia\.org/.test(url) ? { 'User-Agent': 'Career/1.0 (personal job-hunt tool; logo fetch)' } : {};
  const res = await fetchRaw(url, { headers: { Accept: 'image/*,*/*', ...wm } });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const type = res.headers.get('content-type') || '';
  if (/svg/.test(type) || (!type.startsWith('image/') && /\.svg(\?|$)/i.test(res.url))) throw new Error('svg');
  const buf = Buffer.from(await res.arrayBuffer());
  if (buf.length < 200) throw new Error('tiny');
  mkdirSync(WORK, { recursive: true });
  const p = join(WORK, sha1(url));
  writeFileSync(p, buf);
  return p;
}
function imageDimensions(p) {
  return JSON.parse(execFileSync(PYTHON, [resolve(HERE, 'media.py'), 'dims', p], {encoding:'utf-8'}));
}
function toPng(src, dest, max = 512) {
  return execFileSync(PYTHON, [resolve(HERE, 'media.py'), 'png', src, dest, String(max)], {encoding:'utf-8'}).trim();
}
function toJpeg(src, dest) {
  return execFileSync(PYTHON, [resolve(HERE, 'media.py'), 'jpeg', src, dest], {encoding:'utf-8'}).trim() === 'true';
}
function isPlatform(u) { try { const h = new URL(u).hostname; return PLATFORM_HOSTS.some((p) => h === p || h.endsWith('.' + p)); } catch { return true; } }
function pageIcons(html, base) {
  const icons = [], og = [];
  for (const m of html.matchAll(/<link\s[^>]*>/gi)) {
    const tag = m[0];
    const rel = lc((tag.match(/rel=["']([^"']+)["']/i) || [])[1]);
    const href = (tag.match(/href=["']([^"']+)["']/i) || [])[1];
    if (!href || !/icon/.test(rel)) continue;
    const size = +((tag.match(/sizes=["'](\d+)x/i) || [])[1] || (/apple-touch/.test(rel) ? 180 : 32));
    try { icons.push({ url: new URL(href.replace(/&amp;/g, '&'), base).toString(), size }); } catch { /* skip */ }
  }
  for (const m of html.matchAll(/<meta\s[^>]*(?:property|name)=["'](?:og:image|twitter:image)["'][^>]*>/gi)) {
    const c = (m[0].match(/content=["']([^"']+)["']/i) || [])[1];
    if (c) try { og.push(new URL(c.replace(/&amp;/g, '&'), base).toString()); } catch { /* skip */ }
  }
  icons.sort((a, b) => b.size - a.size);
  return { icons: icons.map((i) => i.url), og };
}

const LOGOS = new Map();   // logo file -> logo block fetched in this run, shared by the organizer's other records
async function ensureMedia(rec, item, pageHtml) {
  const changes = [];
  const info = rec.company_info;
  const orgSlug = slug(rec.company, 50) || 'unknown';
  const logoRel = `media/_companies/${orgSlug}/logo.png`;
  const logoAbs = join(POSTINGS, logoRel);
  if (!info.logo && LOGOS.has(logoRel)) { info.logo = { ...LOGOS.get(logoRel) }; changes.push('logo (shared)'); }
  if (!info.logo) {
    if (existsSync(logoAbs)) {
      let meta = null;
      for (const { rec: r } of loadRecords.cache || []) if (r.company_info?.logo?.file === logoRel) { meta = r.company_info.logo; break; }
      info.logo = meta || { file: logoRel, source_url: null, background: 'any' };
      changes.push('logo (shared)');
    } else {
      const cands = [];
      const brand = (P.org_logos || {})[rec.company], site = (P.org_sites || {})[rec.company];
      if (brand) cands.push(brand);
      if (site) { try { cands.push(...pageIcons(await fetchText(site), site).icons); } catch { /* next */ } }
      if (item.logo_url) cands.push(item.logo_url);
      if (!brand && !site && pageHtml && item.url && !isPlatform(item.url)) cands.push(...pageIcons(pageHtml, item.url).icons);
      if (!brand && !site && item.url && !isPlatform(item.url)) cands.push(`https://www.google.com/s2/favicons?domain=${new URL(item.url).hostname}&sz=256`);
      for (const u of cands) {
        try {
          const p = await download(u);
          const { w, h } = imageDimensions(p);
          if (Math.min(w, h) < 64 || Math.max(w, h) < 96 || (!brand && (w / h > 2.5 || h / w > 2.5))) continue;
          const background = DRY ? 'any' : toPng(p, logoAbs);
          info.logo = { file: logoRel, source_url: u, background };
          LOGOS.set(logoRel, info.logo);
          changes.push('logo');
          break;
        } catch { /* next candidate */ }
      }
    }
  }
  if (!(info.images || []).length) {
    const cands = [];
    if (item.image_url) cands.push(item.image_url);
    if (pageHtml && item.url && !isPlatform(item.url)) cands.push(...pageIcons(pageHtml, item.url).og);
    for (const u of cands) {
      if (info.logo?.source_url === u) continue;
      try {
        const p = await download(u);
        const { w, h } = imageDimensions(p);
        if (w < 400 || h < 200) continue;
        const rel = `media/${rec.id}/01-banner.jpg`;
        if (!DRY && !toJpeg(p, join(POSTINGS, rel))) continue;
        info.images = [{ file: rel, caption: `Banner for ${rec.title}, from the official event page`, source_url: u,
          source: isPlatform(item.url || '') ? 'event listing' : 'event page', relevance: 'the edition this record is about (its own banner, not a stock image)' }];
        changes.push('banner');
        break;
      } catch { /* next */ }
    }
  }
  return changes;
}

// ── writers: scan-history + pipeline leads ───────────────────────────

function seenUrls() {
  const seen = new Set();
  if (existsSync(SCAN_HISTORY_PATH)) for (const line of readFileSync(SCAN_HISTORY_PATH, 'utf-8').split('\n').slice(1)) { const u = line.split('\t')[0]; if (u) seen.add(normUrl(u)); }
  if (existsSync(PIPELINE_PATH)) for (const m of readFileSync(PIPELINE_PATH, 'utf-8').matchAll(/https?:\/\/[^\s|)>\]]+/g)) seen.add(normUrl(m[0]));
  return seen;
}
function appendHistory(rows) {
  if (!rows.length) return;
  if (!existsSync(SCAN_HISTORY_PATH)) writeFileSync(SCAN_HISTORY_PATH, 'url\tfirst_seen\tsource\ttitle\tcompany\tstatus\n', 'utf-8');
  const safe = (s) => clean(noDash(s)).replace(/\t/g, ' ');
  appendFileSync(SCAN_HISTORY_PATH, rows.map((r) => `${r.url}\t${TODAY}\t${r.source}\t${safe(r.title)}\t${safe(r.company)}\t${r.status}`).join('\n') + '\n', 'utf-8');
}
function appendLeads(leads) {
  if (!leads.length) return;
  if (!existsSync(PIPELINE_PATH)) writeFileSync(PIPELINE_PATH, '# Pipeline\n\n## Pending\n\n## Processed\n', 'utf-8');
  let text = readFileSync(PIPELINE_PATH, 'utf-8');
  const marker = '## Competition leads';
  if (!text.includes(marker)) {
    const block = `${marker}\n\nFrom tools/scan_competitions.mjs: links that look like a new competition on a watched page or feed. Promote one into\ncompetitions.yml (with dates and a summary) to give it a record, or tick it off.\n\n`;
    const at = text.indexOf('## Processed');
    text = at === -1 ? text + '\n' + block : text.slice(0, at) + block + text.slice(at);
  }
  const bar = (s) => clean(noDash(s)).replace(/\|/g, '/');
  const lines = leads.map((l) => `- [ ] ${l.url} | ${bar(l.org)} | ${bar(l.title)} | ${bar(l.where || '-')} | ${TODAY} | competition-lead ${l.feed}`).join('\n') + '\n';
  const start = text.indexOf(marker) + marker.length;
  const nextH = text.indexOf('\n## ', start);
  const insertAt = nextH === -1 ? text.length : nextH + 1;
  text = text.slice(0, insertAt) + lines + (nextH === -1 ? '' : '\n') + text.slice(insertAt);
  writeFileSync(PIPELINE_PATH, text.replace(/\n{3,}/g, '\n\n'), 'utf-8');
}

// ── main ─────────────────────────────────────────────────────────────

async function main() {
  const state = loadState();
  state.feeds ||= {}; state.pages ||= {};
  const onlyFeed = opt('--feed');
  const loaded = loadRecords();
  loadRecords.cache = loaded;
  const comps = loaded.filter(({ rec }) => rec.kind === 'competition');
  const byKey = new Map();
  for (const r of comps) for (const k of r.rec.competition?.keys || []) byKey.set(k, r);

  // 1. curated
  const items = [];
  const curated = (config.competitions || []).filter((c) => c.fit !== 'off-target' && c.record !== false);
  for (const c of curated) items.push(itemFromCurated(c));

  // 2. feeds
  const feedRows = [], allLeads = [], manual = [];
  const feeds = (config.feeds || []).filter((f) => !onlyFeed || f.id.includes(onlyFeed));
  if (!flag('--curated-only')) {
    await parallel(feeds.map((feed) => async () => {
      const st = state.feeds[feed.id] || {};
      const due = flag('--all') || !!onlyFeed || !st.last_scanned || daysBetween(st.last_scanned, TODAY) >= Math.max(1, (CADENCE_DAYS[feed.cadence] || 7) - 1);
      const row = { feed: feed.id, method: feed.method + (feed.adapter ? `/${feed.adapter}` : ''), due: due ? 'yes' : `next ${st.last_scanned}+${feed.cadence}`, items: 0, leads: 0, note: '' };
      feedRows.push(row);
      if (!due) return;
      try {
        const r = await scanFeed(feed);
        if (r.manual) { manual.push(feed); row.note = 'manual: check by hand'; st.last_scanned = TODAY; state.feeds[feed.id] = st; return; }
        if (r.skipped) { row.note = r.skipped; return; }
        items.push(...r.items);
        row.items = r.items.length;
        row.note = r.note || '';
        if (r.fingerprint) {
          if (st.fingerprint && st.fingerprint !== r.fingerprint) row.note += '; page changed';
          st.fingerprint = r.fingerprint;
        }
        const baseline = !st.last_scanned && r.items.length === 0 && ['html', 'playwright', 'json-api', 'rss'].includes(feed.method) && feed.adapter !== 'discourse';
        const prevSeen = new Set(st.seen || []);
        const fresh = r.leads.filter((l) => !prevSeen.has(normUrl(l.url)));
        st.seen = [...new Set([...(st.seen || []), ...r.leads.map((l) => normUrl(l.url))])].slice(-3000);
        if (baseline && fresh.length) row.note += `; baseline (${fresh.length} links marked seen)`;
        else for (const l of fresh) allLeads.push({ ...l, feed: feed.id });
        st.last_scanned = TODAY;
        st.last_ok = TODAY;
        state.feeds[feed.id] = st;
      } catch (e) {
        row.note = `error: ${e.message}`;
        st.last_error = `${TODAY} ${e.message}`;
        state.feeds[feed.id] = st;
      }
    }), CONCURRENCY);
  }

  // 3. upsert records (curated first so an auto item merges into its curated twin)
  const touched = new Map();   // file -> {rec, item, isNew}
  const auto = items.filter((i) => !i.curated);
  for (const item of [...items.filter((i) => i.curated), ...auto]) {
    const found = item.keys.map((k) => byKey.get(k)).find(Boolean) || fuzzyFind(item, touched, comps);
    let existing = found ? (touched.get(found.file)?.rec || found.rec) : null;
    if (existing && !item.curated && existing.source === 'competitions-yml') {
      // An auto item for a curated competition: only add its keys/links; curated text and dates win.
      existing = { ...existing, competition: { ...existing.competition, keys: [...new Set([...existing.competition.keys, ...item.keys])] } };
      touched.set(found.file, { rec: existing, item: touched.get(found.file)?.item || item, isNew: touched.get(found.file)?.isNew || false });
      continue;
    }
    const rec = recordFromItem(item, existing);
    if (!found) {   // same organizer + name first seen the same day (a recurring event): suffix the event date
      const base = rec.id;
      for (let n = 2; touched.has(join(POSTINGS, `${rec.id}.json`)) || existsSync(join(POSTINGS, `${rec.id}.json`)); n++) {
        rec.id = `${base}-${(item.dates.event_start || item.dates.submission_deadline || String(n)).replace(/-/g, '')}${n > 2 ? `-${n}` : ''}`;
      }
    }
    const file = found?.file || join(POSTINGS, `${rec.id}.json`);
    const t = { rec, item, isNew: touched.has(file) ? touched.get(file).isNew : !found };
    touched.set(file, t);
    for (const k of rec.competition.keys) byKey.set(k, { file, rec });
  }
  // 3b. records no feed or curated entry produced today: refresh their next deadline only.
  for (const { file, rec } of comps) {
    if (touched.has(file)) continue;
    const c = rec.competition || {};
    const item = { ...c, curated: false, name: rec.title, url: rec.url, organizer: c.organizer, org: rec.company, dates: c.dates || {}, keys: c.keys || [], source: rec.source, summary: null, fit: c.fit_guess, description: rec.posting?.description ?? null };
    const updated = recordFromItem(item, rec);
    touched.set(file, { rec: updated, item, isNew: false, refreshOnly: true });
  }

  // 4. page checks (curated) + media
  const work = [...touched.entries()];
  await parallel(work.map(([file, t]) => async () => {
    if (t.refreshOnly && flag('--no-media')) return;
    let html = null;
    if (t.item.curated || (!flag('--no-media') && !t.rec.company_info?.logo)) {
      try {
        const res = await fetchRaw(t.rec.url, { headers: { Accept: 'text/html' } });
        html = res.ok ? await res.text() : null;
        const page = { status: res.status, checked_at: NOW, hash: html ? sha1(stripTags(html)) : null };
        const prev = t.rec.competition.page;
        if (prev?.hash && page.hash && prev.hash !== page.hash) { page.changed_at = TODAY; t.changed = true; } else if (prev?.changed_at) page.changed_at = prev.changed_at;
        t.rec.competition.page = page;
      } catch (e) {
        t.rec.competition.page = { status: 'error', error: e.message, checked_at: NOW, hash: t.rec.competition.page?.hash || null };
      }
    }
    if (!flag('--no-media') && !['ended', 'closed', 'skipped'].includes(t.rec.status)) {
      try { t.media = await ensureMedia(t.rec, t.item, html); } catch (e) { t.media = [`media error ${e.message}`]; }
    }
  }), 4);

  // 5. write
  const seen = seenUrls();
  const historyRows = [];
  const freshLeads = allLeads.filter((l) => { const n = normUrl(l.url); if (seen.has(n) || byKey.has(`url:${n}`)) return false; seen.add(n); return true; });
  let written = 0;
  for (const [file, t] of touched) {
    const before = existsSync(file) ? readFileSync(file, 'utf-8') : null;
    const after = JSON.stringify(t.rec, null, 2) + '\n';
    const strip = (s) => s && s.replace(/"(fetched_at|checked_at|generated_at)": "[^"]*"/g, '');
    if (before && strip(before) === strip(after)) continue;
    t.wrote = true;
    if (!DRY) { mkdirSync(dirname(file), { recursive: true }); writeJson(file, t.rec); }
    written++;
    if (t.isNew && !seen.has(normUrl(t.rec.url))) {
      historyRows.push({ url: t.rec.url, source: t.rec.source.startsWith('competitions') ? t.rec.source : `competitions-${t.rec.source}`, title: t.rec.title, company: t.rec.company, status: 'added' });
      seen.add(normUrl(t.rec.url));
    }
  }
  for (const l of freshLeads) historyRows.push({ url: l.url, source: `competitions-lead-${l.feed}`, title: l.title, company: l.org, status: 'lead' });
  if (!DRY) {
    appendHistory(historyRows);
    appendLeads(freshLeads);
    state.routine = P.routine || 'weekly';
    state.last_run = TODAY;
    writeFileSync(STATE_PATH, JSON.stringify(state, null, 2) + '\n', 'utf-8');
    try { execFileSync(PYTHON, [resolve(HERE, 'urgency.py')], { stdio: 'ignore', timeout: 120_000 }); }
    catch { try { execFileSync('python3', [resolve(HERE, 'urgency.py')], { stdio: 'ignore' }); } catch { console.error('urgency.py failed; run it by hand'); } }
  }
  try { rmSync(WORK, { recursive: true, force: true }); } catch { /* nothing to clean */ }


  // 6. report
  console.log(`## Competitions scan ${TODAY}${DRY ? ' (dry run)' : ''}\n`);
  const scanned = feedRows.filter((r) => r.due === 'yes');
  console.log(`Feeds: ${scanned.length} scanned, ${feedRows.length - scanned.length} not due. Records written: ${written}. New leads: ${freshLeads.length}.\n`);
  if (scanned.length) {
    console.log('| Feed | Method | Items | Note |');
    console.log('|---|---|---:|---|');
    for (const r of scanned.sort((a, b) => a.feed.localeCompare(b.feed))) console.log(`| ${r.feed} | ${r.method} | ${r.items} | ${r.note.replace(/\|/g, '/')} |`);
  }
  const live = [...touched.values()].filter((t) => !['ended', 'closed', 'skipped', 'variant', 'watching'].includes(t.rec.status));
  live.sort((a, b) => (a.rec.posting.deadline || '9999').localeCompare(b.rec.posting.deadline || '9999'));
  console.log('\n### Open and upcoming competitions\n');
  console.log('| Next deadline | Competition | Organizer | Where | Fit | New | Media |');
  console.log('|---|---|---|---|---|:-:|---|');
  for (const t of live) {
    const nd = t.rec.competition.next_deadline;
    const fit = t.rec.summary_ai?.fit || (t.rec.competition.fit_guess ? `${t.rec.competition.fit_guess}? (${t.rec.competition.fit_why || 'auto'})` : '-');
    console.log(`| ${nd ? `${nd.date} ${nd.label}` : '-'} | ${t.rec.title.replace(/\|/g, '/')} | ${t.rec.company} | ${(t.rec.location || '-').replace(/\|/g, '/')} | ${fit} | ${t.isNew ? 'new' : ''} | ${(t.media || []).join(', ')} |`);
  }
  const watching = [...touched.values()].filter((t) => t.rec.status === 'watching')
    .sort((a, b) => (a.rec.competition.next_expected?.date || '9999').localeCompare(b.rec.competition.next_expected?.date || '9999'));
  if (watching.length) {
    console.log(`\n### Watching between editions (${watching.length})\n`);
    console.log('| Next expected | Competition | Organizer | Tier | Waiting for | Fit |');
    console.log('|---|---|---|---|---|---|');
    for (const t of watching) {
      const ne = t.rec.competition.next_expected || {};
      console.log(`| ${ne.date ? `${ne.approx ? '~' : ''}${ne.date}` : 'unknown'} | ${t.rec.title.replace(/\|/g, '/')} | ${t.rec.company} | ${t.rec.competition.tier || '-'} | ${(ne.what || '-').replace(/\|/g, '/')} | ${t.rec.summary_ai?.fit || '-'} |`);
    }
  }
  const ended = [...touched.values()].filter((t) => t.rec.status === 'ended' && t.wrote);
  if (ended.length) console.log(`\nEnded (last date passed): ${ended.map((t) => t.rec.title).join('; ')}`);
  const changed = [...touched.values()].filter((t) => t.changed);
  if (changed.length) console.log(`\nOfficial page changed since last scan: ${changed.map((t) => `${t.rec.title} (${t.rec.url})`).join('; ')}`);
  if (freshLeads.length) {
    console.log(`\n### New leads (${freshLeads.length}), added to data/pipeline.md "## Competition leads"\n`);
    console.log('| Feed | Title | URL |');
    console.log('|---|---|---|');
    for (const l of freshLeads) console.log(`| ${l.feed} | ${clean(l.title).replace(/\|/g, '/').slice(0, 120)} | ${l.url} |`);
  }
  if (manual.length) console.log(`\nCheck by hand (no machine-readable page): ${manual.map((f) => `${f.name} ${f.url}`).join('; ')}`);
  if (feedRows.some(row => row.note.startsWith('error:'))) throw new Error('One or more competition feeds failed; see feed errors.');
}

export { main };
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main().catch((err) => { console.error('Fatal:', err.stack || err.message); process.exitCode = 1; });
