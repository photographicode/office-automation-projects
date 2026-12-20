// Runs the 200 made-up statements through the checker and then the ledger, and prints what happened.
// The answer key stands in for the AI model here, so the demo needs no model and gives the same output every time.
import { readFileSync } from 'node:fs';
import { openDb, processDocument, queue, decide, type Doc } from '../../checker-app/src/app.ts';
import { openLedger, postStatement, trialBalance, reconcileAgainstSource } from './ledger.ts';
import { approvedStatements } from './checker-bridge.ts';

const data = new URL('../../data/', import.meta.url);
const key = readFileSync(new URL('eob_key.jsonl', data), 'utf8').trim().split('\n').map((l) => JSON.parse(l));
const usd = (c: number) => (c / 100).toLocaleString('en-US', { style: 'currency', currency: 'USD' });

const checker = openDb();
for (const k of key) {
  const doc: Doc = { lines: k.lines, total_paid: k.total_paid, total_patient: k.total_patient, total_writeoff: k.total_writeoff, deposit: k.deposit };
  await processDocument(checker, k.id, readFileSync(new URL(`eob/${k.id}.txt`, data), 'utf8'), async () => doc);
}
const waiting = queue(checker);
console.log(`Checker: ${key.length} statements read, ${key.length - waiting.length} passed, ${waiting.length} waiting for a person.`);

const date = new Map(key.map((k) => [k.id, k.date as string]));
const db = await openLedger();
const first = approvedStatements(checker, (id) => date.get(id)!);
for (const s of first) await postStatement(db, s);
console.log(`Ledger: ${first.length} statements posted.`);

for (const q of waiting) decide(checker, q.id, 'approved', 'approved by mistake (demo)');
const all = approvedStatements(checker, (id) => date.get(id)!);
const tally: Record<string, number> = {};
for (const s of all) { const r = await postStatement(db, s); tally[r.outcome] = (tally[r.outcome] ?? 0) + 1; }
console.log(`Then someone approves the ${waiting.length} flagged ones by mistake and everything is sent again:`, tally);

console.log('Trial balance:');
for (const r of await trialBalance(db)) console.log(`  ${r.code} ${r.name.padEnd(24)} debits ${usd(r.debit).padStart(12)}  credits ${usd(r.credit).padStart(12)}`);
const rec = await reconcileAgainstSource(db, all);
console.log(`Reconciliation against what was approved: ${rec.missing.length} approved but not in the ledger, ${rec.differs.length} with a different amount, ${rec.orphans.length} in the ledger but never approved.`);
