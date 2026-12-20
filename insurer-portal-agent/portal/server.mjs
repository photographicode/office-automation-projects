// A fictional insurer's member portal, made only to test a browser agent. Not a real insurer. Local only (127.0.0.1).
// It misbehaves on purpose: sessions expire, some requests fail with 503, and with drift on the page layout changes.
//   node portal/server.mjs            -> http://127.0.0.1:5190   (login: office / demo-password, a made-up pair)
import { createServer } from 'node:http';
import { randomBytes } from 'node:crypto';
import { members } from './members.mjs';

const usd = (cents) => '$' + (cents / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const shell = (body) => `<!doctype html><meta charset="utf-8"><title>Maple Benefits Online (fictional)</title><h1>Maple Benefits Online</h1><p>Fictional portal for software testing.</p>${body}`;

// Normal layout: every value carries a data-field name. Drifted layout: new words, no data-field, and one label nobody would guess.
const NORMAL = (p) => `<table id="benefits">${[
  ['plan_type', 'Plan type', p.plan_type], ['annual_max', 'Annual maximum', usd(p.annual_max)], ['used', 'Used this year', usd(p.used)],
  ['deductible', 'Deductible', usd(p.deductible)], ['deductible_met', 'Deductible met', p.deductible_met ? 'Yes' : 'No'],
  ['preventive_pct', 'Preventive', p.preventive_pct + '%'], ['basic_pct', 'Basic', p.basic_pct + '%'], ['major_pct', 'Major', p.major_pct + '%'],
  ['cleanings_per_year', 'Cleanings per year', p.cleanings_per_year], ['waiting_major_months', 'Waiting period, major', p.waiting_major_months + ' months'],
].map(([f, l, v]) => `<tr><th>${l}</th><td data-field="${f}">${esc(v)}</td></tr>`).join('')}</table>`;

const DRIFT = (p) => [
  ['Type of plan', p.plan_type], ['Yearly benefit limit', usd(p.annual_max)], ['Benefit spent so far', usd(p.used)],
  ['Calendar-year deductible', usd(p.deductible)], ['Deductible satisfied?', p.deductible_met ? 'Yes' : 'No'],
  ['Preventive care covered at', p.preventive_pct + '%'], ['Basic care covered at', p.basic_pct + '%'], ['Major care covered at', p.major_pct + '%'],
  ['Recall visits', p.cleanings_per_year], ['Wait before major work', p.waiting_major_months + ' months'],
].map(([l, v]) => `<div class="card"><span class="lbl">${l}</span> <b>${esc(v)}</b></div>`).join('');

export function startPortal({ port = 0, drift = false, sessionLimit = 25, flakyEvery = 7 } = {}) {
  const sessions = new Map(); let lookups = 0;
  const server = createServer((req, res) => {
    const send = (code, html, headers = {}) => { res.writeHead(code, { 'Content-Type': 'text/html; charset=utf-8', ...headers }); res.end(html); };
    const redirect = (to, headers = {}) => { res.writeHead(303, { Location: to, ...headers }); res.end(); };
    const sid = /sid=(\w+)/.exec(req.headers.cookie ?? '')?.[1];
    const url = new URL(req.url, 'http://127.0.0.1');
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      const form = new URLSearchParams(body);
      if (url.pathname === '/login') {
        if (req.method === 'POST') {
          if (form.get('user') !== 'office' || form.get('pass') !== 'demo-password') return send(401, shell('<p id="error">Wrong user or password.</p>'));
          const id = randomBytes(8).toString('hex'); sessions.set(id, 0);
          return redirect('/eligibility', { 'Set-Cookie': `sid=${id}; Path=/; HttpOnly` });
        }
        return send(200, shell(`${url.searchParams.get('expired') ? '<p id="expired">Your session timed out.</p>' : ''}<form method="post"><input name="user"><input name="pass" type="password"><button id="login">Sign in</button></form>`));
      }
      // Everything below needs a live session, and each page view uses one of its allowed requests.
      const used = sessions.has(sid) ? sessions.get(sid) + 1 : null;
      if (used === null) return redirect('/login');
      if (used > sessionLimit) { sessions.delete(sid); return redirect('/login?expired=1'); }
      sessions.set(sid, used);
      if (url.pathname === '/eligibility' && req.method === 'GET') {
        return send(200, shell('<form method="post"><input name="member_id" id="member_id"><input name="dob" id="dob"><button id="go">Check</button></form>'));
      }
      if (url.pathname === '/eligibility' && req.method === 'POST') {
        lookups++;
        if (flakyEvery && lookups % flakyEvery === 0) return send(503, shell('<p id="down">Service temporarily unavailable. Try again.</p>'));
        const m = members.find((x) => x.memberId === form.get('member_id') && x.dob === form.get('dob'));
        if (!m) return send(200, shell('<p id="not-found">No member found.</p>'));
        return send(200, shell(`<h2>${esc(m.name)}</h2>${drift ? DRIFT(m.plan) : NORMAL(m.plan)}`));
      }
      send(404, shell('<p>Not found.</p>'));
    });
  });
  return new Promise((ok) => server.listen(port, '127.0.0.1', () => ok({ server, url: `http://127.0.0.1:${server.address().port}`, close: () => server.close() })));
}

if (import.meta.url === `file:///${process.argv[1].replaceAll('\\', '/')}`) {
  const { url } = await startPortal({ port: 5190, drift: process.argv.includes('--drift') });
  console.log('portal running at', url);
}
