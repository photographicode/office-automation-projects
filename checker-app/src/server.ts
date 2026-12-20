// Review screen for the payment-posting checker. Local only (127.0.0.1). Synthetic documents only.
// npm start                -> http://127.0.0.1:5180
// npm run demo -- 10       -> read the first 10 synthetic EOBs with the local model, then start the screen
import { createServer } from 'node:http';
import { readFileSync, readdirSync } from 'node:fs';
import { openDb, processDocument, queue, followUps, decide, ollamaExtractor, esc } from './app.ts';

const db = openDb(process.env.CHECKER_DB ?? 'checker.db');
const dataDir = new URL('../../data/eob/', import.meta.url);
const model = process.env.CHECKER_MODEL ?? 'qwen3:8b';

const load = Number(process.argv[2] ?? 0);
if (load > 0) {
  const extract = ollamaExtractor(model);
  for (const f of readdirSync(dataDir).sort().slice(0, load)) {
    const r = await processDocument(db, f.replace('.txt', ''), readFileSync(new URL(f, dataDir), 'utf8'), extract);
    console.log(f, r.status, r.reasons.join('; '));
  }
}

const page = (body: string) => `<!doctype html><meta charset="utf-8"><title>Payment-posting checker</title>
<style>body{font:16px system-ui;max-width:860px;margin:2rem auto;padding:0 1rem}pre{background:#f4f4f4;padding:1rem;overflow:auto}
.note{color:#555}button{margin-right:.5rem;padding:.4rem .9rem}</style>
<h1>Payment-posting checker</h1><p class="note">Self-initiated portfolio project. Synthetic documents only. Not client work.</p>${body}`;

const HOSTS = new Set(['127.0.0.1:5180', 'localhost:5180']);
createServer((req, res) => {
  const send = (code: number, html: string) => { res.writeHead(code, { 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': "frame-ancestors 'none'" }); res.end(page(html)); };
  let url: URL;
  try { url = new URL(req.url ?? '/', 'http://127.0.0.1'); } catch { return send(400, '<p>Bad request.</p>'); }
  // The review screen changes decisions, so a page on another site must not be able to post to it.
  if (req.method === 'POST') {
    const origin = req.headers.origin;
    if (!HOSTS.has(req.headers.host ?? '') || (origin !== undefined && !HOSTS.has(origin.replace(/^https?:\/\//, '')))) return send(403, '<p>Refused: request came from another site.</p>');
  }
  const m = url.pathname.match(/^\/doc\/([A-Za-z0-9-]+)(\/decide)?$/);
  if (req.method === 'GET' && url.pathname === '/') {
    const q = queue(db), f = followUps(db);
    return send(200, `<h2>Waiting for a person (${q.length})</h2><ul>${q.map((d) => `<li><b>${d.triage.priority}</b> <a href="/doc/${esc(d.id)}">${esc(d.id)}</a>: ${esc(d.reasons.join('; '))}<br><small>${esc(d.triage.actions.join(' '))}</small></li>`).join('') || '<li>Nothing waiting.</li>'}</ul>
      <h2>Add up fine, but a line was denied (${f.length})</h2><ul>${f.map((d) => `<li><a href="/doc/${esc(d.id)}">${esc(d.id)}</a>: ${esc(d.triage.actions.join(' '))}</li>`).join('') || '<li>None.</li>'}</ul>`);
  }
  if (req.method === 'GET' && m && !m[2]) {
    const row = db.prepare('SELECT * FROM documents WHERE id = ?').get(m[1]) as any;
    if (!row) return send(404, '<p>Not found.</p>');
    const form = row.status === 'needs_review'
      ? `<form method="post" action="/doc/${esc(row.id)}/decide"><p><input name="note" placeholder="note" size="50"></p>
         <button name="decision" value="approved">Approve</button><button name="decision" value="rejected">Reject</button></form>` : '';
    return send(200, `<p><a href="/">Back</a></p><h2>${esc(row.id)}: ${esc(row.status)}</h2><p>${esc(JSON.parse(row.reasons).join('; ') || 'No problems found.')}</p>
      <h3>Document</h3><pre>${esc(row.text)}</pre><h3>What the model read (cents)</h3><pre>${esc(row.extracted ?? 'none')}</pre>${form}`);
  }
  if (req.method === 'POST' && m && m[2]) {
    let body = ''; req.on('data', (c) => (body += c));
    req.on('end', () => {
      try {
        const p = new URLSearchParams(body);
        decide(db, m[1], p.get('decision') as 'approved' | 'rejected', (p.get('note') ?? '').slice(0, 300));
        res.writeHead(303, { Location: '/' }); res.end();
      } catch (e) { send(400, `<p>${esc((e as Error).message)}</p><p><a href="/">Back</a></p>`); }
    });
    return;
  }
  send(404, '<p>Not found.</p>');
}).listen(5180, '127.0.0.1', () => console.log('review screen: http://127.0.0.1:5180'));
