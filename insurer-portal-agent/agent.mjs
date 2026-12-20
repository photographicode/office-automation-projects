// Browser agent for the fictional insurer portal. It logs in, looks up each member, reads the benefits and
// writes down what it found. Plain code does the reading. When the page changes shape it falls back to
// matching labels, and anything it cannot match goes to a person: it never fills a gap with a guess.
import { chromium } from 'playwright-core';
import { members } from './portal/members.mjs';

const FIELDS = ['plan_type', 'annual_max', 'used', 'deductible', 'deductible_met', 'preventive_pct', 'basic_pct', 'major_pct', 'cleanings_per_year', 'waiting_major_months'];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Turns the text a page shows into the form the answer key uses (money in cents, percents as numbers).
function toValue(field, text) {
  const t = text.trim();
  if (field === 'plan_type') return t;
  if (field === 'deductible_met') return /^yes/i.test(t);
  if (['annual_max', 'used', 'deductible'].includes(field)) return Math.round(parseFloat(t.replace(/[$,]/g, '')) * 100);
  return parseInt(t, 10);
}

// Label rules for the fallback. Order matters: "spent / used" must be checked before "limit / maximum".
const LABEL_RULES = [
  ['used', /used|spent/i], ['annual_max', /(annual|yearly).*(max|limit)|benefit limit/i], ['deductible_met', /deductible.*(met|satisf)/i],
  ['deductible', /deductible/i], ['preventive_pct', /preventive/i], ['basic_pct', /basic/i], ['major_pct', /major.*(covered|%)|^major$/i],
  ['cleanings_per_year', /cleaning/i], ['waiting_major_months', /wait/i], ['plan_type', /plan type|type of plan/i],
];

async function readPage(page) {
  const found = {};
  for (const f of FIELDS) {
    const el = await page.$(`[data-field="${f}"]`);
    if (el) found[f] = toValue(f, await el.innerText());
  }
  if (Object.keys(found).length === FIELDS.length) return { found, how: 'selectors' };
  // Fallback: pair each visible label with the value beside it.
  const pairs = await page.$$eval('.card', (cards) => cards.map((c) => [c.querySelector('.lbl')?.textContent ?? '', c.querySelector('b')?.textContent ?? '']));
  for (const [label, value] of pairs) {
    const rule = LABEL_RULES.find(([f, re]) => re.test(label));
    if (rule && !(rule[0] in found)) found[rule[0]] = toValue(rule[0], value);
  }
  return { found, how: 'labels' };
}

export async function runAgent({ baseUrl, n = 20, headless = true }) {
  const browser = await chromium.launch({ channel: 'chrome', headless });
  const page = await browser.newPage();
  const stats = { members: 0, read_all: 0, needs_person: 0, wrong_values: 0, retries: 0, relogins: 0, not_found: 0, via_selectors: 0, via_labels: 0, secs: 0, log: [] };
  const t0 = Date.now();
  const login = async () => {
    await page.goto(`${baseUrl}/login`);
    await page.fill('input[name=user]', 'office'); await page.fill('input[name=pass]', 'demo-password');
    await Promise.all([page.waitForURL('**/eligibility'), page.click('#login')]);
  };
  try {
    await login();
    for (const m of members.slice(0, n)) {
      stats.members++;
      let outcome = null;
      for (let attempt = 1; attempt <= 4 && !outcome; attempt++) {
        await page.goto(`${baseUrl}/eligibility`);
        if (page.url().includes('/login')) { stats.relogins++; await login(); continue; }
        await page.fill('#member_id', m.memberId); await page.fill('#dob', m.dob);
        const [resp] = await Promise.all([page.waitForNavigation({ waitUntil: 'domcontentloaded' }), page.click('#go')]);
        if (page.url().includes('/login')) { stats.relogins++; await login(); continue; }
        if (resp.status() === 503) { stats.retries++; await sleep(150 * attempt); continue; }
        if (await page.$('#not-found')) { outcome = 'not_found'; break; }
        outcome = await readPage(page);
      }
      if (outcome === null) { stats.needs_person++; stats.log.push(`${m.memberId}: gave up after 4 tries, sent to a person`); continue; }
      if (outcome === 'not_found') { stats.not_found++; stats.needs_person++; stats.log.push(`${m.memberId}: portal says no such member, sent to a person`); continue; }
      const { found, how } = outcome;
      const missing = FIELDS.filter((f) => !(f in found));
      // Every value we did read is checked against the key, so a wrong guess would show up here.
      stats.wrong_values += Object.entries(found).filter(([f, v]) => v !== m.plan[f]).length;
      how === 'selectors' ? stats.via_selectors++ : stats.via_labels++;
      if (missing.length) { stats.needs_person++; stats.log.push(`${m.memberId}: could not find ${missing.join(', ')}, sent to a person`); } else stats.read_all++;
    }
  } finally { await browser.close(); }
  stats.secs = +((Date.now() - t0) / 1000).toFixed(1);
  return stats;
}

if (import.meta.url === `file:///${process.argv[1].replaceAll('\\', '/')}`) {
  const { startPortal } = await import('./portal/server.mjs');
  const drift = process.argv.includes('--drift');
  const n = Number(process.argv.find((a) => /^--n=/.test(a))?.slice(4) ?? 30);
  const portal = await startPortal({ drift });
  const s = await runAgent({ baseUrl: portal.url, n });
  portal.close();
  const { log, ...rest } = s;
  console.log(JSON.stringify({ drift, ...rest }, null, 2)); log.slice(0, 5).forEach((l) => console.log(' ', l));
}
