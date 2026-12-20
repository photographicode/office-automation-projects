import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { reconcile, missingFromSource, processDocument, queue, followUps, decide, openDb, esc, type Doc, type Extractor } from '../src/app.ts';
import { denials, triage } from '../src/triage.ts';

const textOf = (id: string) => readFileSync(new URL(`../../data/eob/${id}.txt`, import.meta.url), 'utf8');

// Answer key written by data/gen_synthetic.py (synthetic, 200 documents, ~28% with one planted error).
const keys: (Doc & { id: string; error: string })[] = readFileSync(new URL('../../data/eob_key.jsonl', import.meta.url), 'utf8')
  .split('\n').filter(Boolean).map((l) => JSON.parse(l));

test('reconcile flags exactly the documents with a planted error (200 synthetic docs)', () => {
  assert.equal(keys.length, 200);
  for (const k of keys) assert.equal(reconcile(k).length > 0, k.error !== 'none', `${k.id} (${k.error})`);
});

test('reconcile names each kind of planted error', () => {
  const byType = (t: string) => keys.find((k) => k.error === t)!;
  assert.match(reconcile(byType('line_math')).join(), /allowed != paid \+ patient/);
  assert.match(reconcile(byType('total_mismatch')).join(), /total paid != sum of lines/);
  assert.match(reconcile(byType('duplicate_line')).join(), /duplicate line/);
  assert.match(reconcile(byType('deposit_mismatch')).join(), /deposit != total paid/);
});

const returning = (k: Doc): Extractor => async () => k;

test('clean document is auto_ok, flawed document waits for a person', async () => {
  const db = openDb();
  const clean = keys.find((k) => k.error === 'none')!, bad = keys.find((k) => k.error !== 'none')!;
  assert.equal((await processDocument(db, clean.id, textOf(clean.id), returning(clean))).status, 'auto_ok');
  assert.equal((await processDocument(db, bad.id, textOf(bad.id), returning(bad))).status, 'needs_review');
  assert.deepEqual(queue(db).map((q) => q.id), [bad.id]);
});

test('every amount in the answer key is printed in its document, on all 200', () => {
  for (const k of keys) assert.deepEqual(missingFromSource(k, textOf(k.id)), [], k.id);
});

test('a self-consistent invented figure is caught by the source check, and a cut-off text too', async () => {
  const clean = keys.find((k) => k.error === 'none')!;
  const l = clean.lines[0];
  const forged: Doc = { ...clean, lines: [{ ...l, billed: l.billed + 100, allowed: l.allowed + 100, paid: l.paid + 100 }, ...clean.lines.slice(1)],
    total_paid: clean.total_paid + 100, deposit: clean.deposit + 100 };
  assert.deepEqual(reconcile(forged), [], 'the forgery adds up, so arithmetic alone cannot see it');
  const db = openDb();
  const r = await processDocument(db, 'F-1', textOf(clean.id), returning(forged));
  assert.equal(r.status, 'needs_review');
  assert.match(r.reasons.join(' '), /is not printed in the document/);
  const cut = await processDocument(db, 'F-2', textOf(clean.id).slice(0, 120), returning(clean));
  assert.equal(cut.status, 'needs_review');
});

test('an empty or number-less extraction is never auto_ok', async () => {
  const clean = keys.find((k) => k.error === 'none')!;
  const empty: Doc = { lines: [], total_paid: 0, total_patient: 0, total_writeoff: 0, deposit: 0 };
  assert.match(reconcile(empty).join(' '), /no claim lines found/);
  const nan: Doc = { ...clean, total_paid: NaN };
  assert.match(reconcile(nan).join(' '), /missing or is not a whole number/);
  const db = openDb();
  assert.equal((await processDocument(db, 'E-1', textOf(clean.id), returning(empty))).status, 'needs_review');
});

test('reading a document again never resets a decision a person already made', async () => {
  const db = openDb();
  const bad = keys.find((k) => k.error !== 'none')!;
  await processDocument(db, bad.id, textOf(bad.id), returning(bad));
  decide(db, bad.id, 'approved', 'checked by hand');
  const again = await processDocument(db, bad.id, textOf(bad.id), async () => { throw new Error('model offline'); });
  assert.equal(again.status, 'approved');
  const row = db.prepare('SELECT status, extracted, decision_note FROM documents WHERE id = ?').get(bad.id) as any;
  assert.equal(row.status, 'approved');
  assert.equal(row.decision_note, 'checked by hand');
  assert.ok(row.extracted, 'the good extraction is kept after a later model failure');
});

test('a failed extraction is never auto-approved', async () => {
  const db = openDb();
  const r = await processDocument(db, 'X-1', 'text', async () => { throw new Error('model offline'); });
  assert.equal(r.status, 'needs_review');
  assert.match(r.reasons[0], /extraction failed: model offline/);
});

test('a person can approve or reject, once, and only what is waiting', async () => {
  const db = openDb();
  const bad = keys.find((k) => k.error !== 'none')!;
  await processDocument(db, bad.id, textOf(bad.id), returning(bad));
  decide(db, bad.id, 'rejected', 'planted error confirmed');
  assert.equal((db.prepare('SELECT decision_note AS n FROM documents WHERE id = ?').get(bad.id) as any).n, 'planted error confirmed');
  assert.equal(queue(db).length, 0);
  assert.throws(() => decide(db, bad.id, 'approved'), /not waiting for review/);
  assert.throws(() => decide(db, 'nope', 'approved'), /not waiting for review/);
  assert.throws(() => decide(db, bad.id, 'maybe' as never), /approved or rejected/);
});

test('denial remarks read from the text match the answer key on all 200 documents', () => {
  let total = 0;
  for (const k of keys) {
    const want = (k as any).lines.filter((l: any) => l.remark).map((l: any) => l.remark.replace(/^CARC\s+/, ''));
    const got = denials(textOf(k.id)).map((d) => `${d.code} ${d.remark}`);
    assert.deepEqual(got, want, k.id);
    total += got.length;
  }
  assert.ok(total > 0, 'the data should contain denied lines');
});

test('triage: bank deposit and duplicate problems come first, a plan-maximum denial is low', () => {
  const dep = keys.find((k) => k.error === 'deposit_mismatch')!;
  const math = keys.find((k) => k.error === 'line_math')!;
  assert.equal(triage(reconcile(dep), textOf(dep.id)).priority, 'high');
  assert.equal(triage(reconcile(keys.find((k) => k.error === 'duplicate_line')!), '').priority, 'high');
  assert.equal(triage(reconcile(math), '').priority, 'medium');
  assert.equal(triage([], 'x | CARC 119 annual maximum reached').priority, 'low');
  assert.match(triage([], 'x | CARC 999 something new').actions[0], /not in the rules/);
  assert.equal(triage(['something odd'], '').priority, 'medium');
});

test('queue puts the most urgent first; clean statements with denials become follow-ups', async () => {
  const db = openDb();
  const pick = (e: string) => keys.find((k) => k.error === e)!;
  const withDenial = keys.find((k) => k.error === 'none' && textOf(k.id).includes('CARC'))!;
  for (const k of [pick('line_math'), pick('deposit_mismatch'), withDenial]) await processDocument(db, k.id, textOf(k.id), returning(k));
  const q = queue(db);
  assert.deepEqual(q.map((x) => x.triage.priority), ['high', 'medium']);
  assert.equal(q[0].id, pick('deposit_mismatch').id);
  assert.deepEqual(followUps(db).map((f) => f.id), [withDenial.id]);
});

test('review page text is HTML-escaped', () => {
  assert.equal(esc('<script>alert("x")</script> & \'q\''), '&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; &#39;q&#39;');
});
