// Payment-posting checker core. Self-initiated portfolio project. Not client work. Synthetic documents only.
// A model reads a fictional Explanation of Benefits; plain code checks the arithmetic; anything doubtful goes to a person.
import { DatabaseSync } from 'node:sqlite';
import { triage, byPriority, type Triage } from './triage.ts';

export type Line = { code: string; tooth: number | null; billed: number; allowed: number; writeoff: number; paid: number; patient: number };
export type Doc = { lines: Line[]; total_paid: number; total_patient: number; total_writeoff: number; deposit: number };
export type Extractor = (text: string) => Promise<Doc>;
export type Status = 'auto_ok' | 'needs_review' | 'approved' | 'rejected';

/** Plain-code check (no AI). Money is in integer cents. An empty list means every number adds up. */
export function reconcile(doc: Doc): string[] {
  const problems: string[] = [];
  if (doc.lines.length === 0) problems.push('no claim lines found');
  const nums = [doc.total_paid, doc.total_patient, doc.total_writeoff, doc.deposit, ...doc.lines.flatMap((l) => [l.billed, l.allowed, l.writeoff, l.paid, l.patient])];
  if (!nums.every(Number.isSafeInteger)) problems.push('a number is missing or is not a whole number of cents');
  doc.lines.forEach((l, i) => {
    if (l.billed !== l.allowed + l.writeoff) problems.push(`line ${i + 1}: billed != allowed + writeoff`);
    if (l.allowed !== l.paid + l.patient) problems.push(`line ${i + 1}: allowed != paid + patient`);
  });
  const sigs = doc.lines.map((l) => `${l.code}|${l.tooth ?? ''}|${l.billed}`);
  if (new Set(sigs).size !== sigs.length) problems.push('duplicate line');
  const sum = (f: (l: Line) => number) => doc.lines.reduce((a, l) => a + f(l), 0);
  if (doc.total_paid !== sum((l) => l.paid)) problems.push('total paid != sum of lines');
  if (doc.total_patient !== sum((l) => l.patient)) problems.push('total patient != sum of lines');
  if (doc.total_writeoff !== sum((l) => l.writeoff)) problems.push('total write-off != sum of lines');
  if (doc.deposit !== doc.total_paid) problems.push('deposit != total paid');
  return problems;
}

/** Every amount the model reports must be printed in the source text. Catches invented figures and text cut off by the model's input limit. */
export function missingFromSource(doc: Doc, text: string): string[] {
  const printed = new Set((text.match(/\$-?\d[\d,]*\.\d{2}/g) ?? []).map((s) => Math.round(Number(s.slice(1).replace(/,/g, '')) * 100)));
  const reported = [doc.total_paid, doc.total_patient, doc.total_writeoff, doc.deposit, ...doc.lines.flatMap((l) => [l.billed, l.allowed, l.writeoff, l.paid, l.patient])];
  const missing = [...new Set(reported.filter((c) => Number.isSafeInteger(c) && !printed.has(c)))];
  return missing.map((c) => `amount ${(c / 100).toFixed(2)} is not printed in the document`);
}

const NUM = { type: 'number' };
const SCHEMA = {
  type: 'object',
  properties: {
    lines: { type: 'array', items: { type: 'object', properties: { code: { type: 'string' }, tooth: { type: ['integer', 'null'] }, billed: NUM, allowed: NUM, writeoff: NUM, paid: NUM, patient: NUM }, required: ['code', 'billed', 'allowed', 'writeoff', 'paid', 'patient'] } },
    total_paid: NUM, total_patient: NUM, total_writeoff: NUM, deposit: NUM,
  },
  required: ['lines', 'total_paid', 'total_patient', 'total_writeoff', 'deposit'],
};
const PROMPT = 'Extract every claim line from this fictional dental Explanation of Benefits. Copy the numbers exactly as printed, in dollars (e.g. 113.78). Keep line order. "tooth" is null if none/0. Totals and the EFT deposit come from the printed totals, not from your own sums. Do not fix or recompute anything. Reply with JSON only.\n\n';
// null, '' and text must not turn into 0: they become NaN, which reconcile() reports as a missing number.
const toCents = (x: unknown) => Math.round((typeof x === 'number' ? x : typeof x === 'string' && x.trim() !== '' ? Number(x) : NaN) * 100);

/** Local model through Ollama, forced to the JSON schema. Throws if the model answers nonsense. */
export function ollamaExtractor(model = 'qwen3:8b', base = 'http://127.0.0.1:11434'): Extractor {
  return async (text) => {
    const r = await fetch(`${base}/api/chat`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model, stream: false, think: false, format: SCHEMA, options: { temperature: 0, num_ctx: 4096 }, messages: [{ role: 'user', content: PROMPT + text }] }),
    });
    if (!r.ok) throw new Error(`model server HTTP ${r.status}`);
    const o = JSON.parse((await r.json()).message.content);
    return {
      lines: o.lines.map((l: any) => ({ code: String(l.code), tooth: l.tooth || null, billed: toCents(l.billed), allowed: toCents(l.allowed), writeoff: toCents(l.writeoff), paid: toCents(l.paid), patient: toCents(l.patient) })),
      total_paid: toCents(o.total_paid), total_patient: toCents(o.total_patient), total_writeoff: toCents(o.total_writeoff), deposit: toCents(o.deposit),
    };
  };
}

export function openDb(path = ':memory:'): DatabaseSync {
  const db = new DatabaseSync(path);
  db.exec(`CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, text TEXT NOT NULL, status TEXT NOT NULL, reasons TEXT NOT NULL,
    extracted TEXT, decision_note TEXT, updated_at TEXT NOT NULL, triage TEXT NOT NULL DEFAULT '{"priority":"low","actions":[]}')`);
  return db;
}

/** Extract, check, store. Never auto-approves anything doubtful: a failed extraction also goes to a person. */
export async function processDocument(db: DatabaseSync, id: string, text: string, extract: Extractor): Promise<{ status: Status; reasons: string[]; triage: Triage }> {
  let status: Status; let reasons: string[]; let extracted: Doc | null = null;
  try {
    extracted = await extract(text);
    reasons = [...reconcile(extracted), ...missingFromSource(extracted, text)];
    status = reasons.length ? 'needs_review' : 'auto_ok';
  } catch (e) {
    reasons = [`extraction failed: ${(e as Error).message.slice(0, 120)}`];
    status = 'needs_review';
  }
  const tri = triage(reasons, text);
  db.prepare(`INSERT INTO documents (id, text, status, reasons, extracted, updated_at, triage) VALUES (?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(id) DO UPDATE SET text = excluded.text, status = excluded.status, reasons = excluded.reasons, extracted = excluded.extracted, updated_at = excluded.updated_at, triage = excluded.triage
    WHERE documents.status IN ('auto_ok', 'needs_review')`)
    .run(id, text, status, JSON.stringify(reasons), extracted ? JSON.stringify(extracted) : null, new Date().toISOString(), JSON.stringify(tri));
  // A decision a person already made is never reset by reading the document again.
  const kept = db.prepare('SELECT status, reasons, triage FROM documents WHERE id = ?').get(id) as { status: Status; reasons: string; triage: string };
  return { status: kept.status, reasons: JSON.parse(kept.reasons), triage: JSON.parse(kept.triage) as Triage };
}

/** Documents waiting for a person, most urgent first (then by id). */
export function queue(db: DatabaseSync): { id: string; reasons: string[]; triage: Triage }[] {
  return (db.prepare(`SELECT id, reasons, triage FROM documents WHERE status = 'needs_review'`).all() as any[])
    .map((r) => ({ id: r.id, reasons: JSON.parse(r.reasons), triage: JSON.parse(r.triage) as Triage }))
    .sort((a, b) => byPriority(a.triage.priority, b.triage.priority) || a.id.localeCompare(b.id));
}

/** Statements that add up but contain a denied line: no review needed, but somebody has follow-up work. */
export function followUps(db: DatabaseSync): { id: string; triage: Triage }[] {
  return (db.prepare(`SELECT id, triage FROM documents WHERE status = 'auto_ok'`).all() as any[])
    .map((r) => ({ id: r.id, triage: JSON.parse(r.triage) as Triage })).filter((r) => r.triage.actions.length > 0);
}

export function decide(db: DatabaseSync, id: string, decision: 'approved' | 'rejected', note = ''): void {
  if (decision !== 'approved' && decision !== 'rejected') throw new Error('decision must be approved or rejected');
  const r = db.prepare(`UPDATE documents SET status = ?, decision_note = ?, updated_at = ? WHERE id = ? AND status = 'needs_review'`).run(decision, note, new Date().toISOString(), id);
  if (Number(r.changes) !== 1) throw new Error('document is not waiting for review');
}

export const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);
