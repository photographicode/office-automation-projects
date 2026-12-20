// The ledger rules, written once and run against every database engine we support (see ledger.test.ts and server.test.ts).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { postStatement, reverseStatement, trialBalance, reconcileAgainstSource, validate, type Db, type Statement } from '../src/ledger.ts';
import { approvedStatements } from '../src/checker-bridge.ts';
import { openDb, processDocument, decide, queue, type Doc } from '../../checker-app/src/app.ts';

export type KeyRow = { id: string; date: string; error: string; lines: Doc['lines']; total_paid: number; total_patient: number; total_writeoff: number; deposit: number };
const data = new URL('../../data/', import.meta.url);
export const key: KeyRow[] = readFileSync(new URL('eob_key.jsonl', data), 'utf8').trim().split('\n').map((l) => JSON.parse(l));
export const toDoc = (k: KeyRow): Doc => ({
  lines: k.lines.map((l) => ({ code: l.code, tooth: l.tooth, billed: l.billed, allowed: l.allowed, writeoff: l.writeoff, paid: l.paid, patient: l.patient })),
  total_paid: k.total_paid, total_patient: k.total_patient, total_writeoff: k.total_writeoff, deposit: k.deposit,
});

// One statement worked out by hand: billed 100.00, insurer allows 70.00 (write-off 30.00), insurer pays 56.00, patient owes 14.00.
export const byHand: Statement = {
  id: 'HAND-1', date: '2026-12-01',
  doc: { lines: [{ code: 'D2391', tooth: 3, billed: 10000, allowed: 7000, writeoff: 3000, paid: 5600, patient: 1400 }], total_paid: 5600, total_patient: 1400, total_writeoff: 3000, deposit: 5600 },
};
export const HAND_NET = { '1010': 5600, '1200': -10000, '1210': 1400, '4900': 3000 };
export const ZERO_NET = { '1010': 0, '1200': 0, '1210': 0, '4900': 0 };

export const count = async (db: Db, table: string) => Number((await db.query<{ c: string }>(`select count(*)::int as c from ${table}`)).rows[0].c);
export const outcomes = async (db: Db, id: string) => (await db.query<{ outcome: string }>('select outcome from posting_log where statement_id = $1 order by id', [id])).rows.map((r) => r.outcome);
export const net = async (db: Db) => Object.fromEntries((await trialBalance(db)).map((r) => [r.code, r.net]));

export function scenarios(label: string, open: () => Promise<Db>) {
  const t = (name: string, fn: () => Promise<void>) => test(`${label}: ${name}`, fn);

  t('a statement worked out by hand posts the expected entry', async () => {
    const db = await open();
    assert.deepEqual(await postStatement(db, byHand), { outcome: 'posted', reasons: [] });
    // Debits: bank 5600, patient 1400, write-off 3000. Credit: insurance receivable 10000.
    assert.deepEqual(await net(db), HAND_NET);
    assert.equal(await count(db, 'journal_entry'), 1);
    assert.equal(await count(db, 'journal_line'), 4);
  });

  t('the same statement delivered again changes nothing', async () => {
    const db = await open();
    await postStatement(db, byHand);
    const again = await postStatement(db, structuredClone(byHand));
    assert.equal(again.outcome, 'duplicate');
    assert.equal(await count(db, 'journal_entry'), 1);
    assert.equal(await count(db, 'journal_line'), 4);
    assert.deepEqual(await outcomes(db, 'HAND-1'), ['posted', 'duplicate']);
  });

  t('the same id with different content is a conflict, not a second posting', async () => {
    const db = await open();
    await postStatement(db, byHand);
    const changed = structuredClone(byHand);
    changed.doc.lines[0] = { ...changed.doc.lines[0], paid: 5000, patient: 2000 };
    changed.doc.total_paid = 5000; changed.doc.total_patient = 2000; changed.doc.deposit = 5000;
    assert.deepEqual(validate(changed), []); // it is a valid statement, only different
    assert.equal((await postStatement(db, changed)).outcome, 'conflict');
    assert.deepEqual(await net(db), HAND_NET);
  });

  t('two deliveries at once: one posts, one is a duplicate', async () => {
    const db = await open();
    const [a, b] = await Promise.all([postStatement(db, byHand), postStatement(db, byHand)]);
    assert.deepEqual([a.outcome, b.outcome].sort(), ['duplicate', 'posted']);
    assert.equal(await count(db, 'journal_entry'), 1);
  });

  t('the database itself refuses an out-of-balance entry and an entry with no lines', async () => {
    const db = await open();
    const entry = (id: string) => `insert into journal_entry (statement_id, content_hash, posted_on) values ('${id}', 'h', '2026-12-01')`;
    const line = (id: string, acct: string, d: number, c: number) =>
      `insert into journal_line (entry_id, account_code, debit_cents, credit_cents) select id, '${acct}', ${d}, ${c} from journal_entry where statement_id = '${id}'`;
    await assert.rejects(db.transaction(async (tx) => { await tx.exec(entry('X')); await tx.exec(line('X', '1010', 100, 0)); }), /at least two lines/);
    await assert.rejects(db.transaction(async (tx) => { await tx.exec(entry('X')); await tx.exec(line('X', '1010', 100, 0)); await tx.exec(line('X', '1200', 0, 99)); }), /out of balance: debits 100 cents, credits 99 cents/);
    await assert.rejects(db.transaction(async (tx) => { await tx.exec(entry('X')); }), /has no lines/);
    assert.equal(await count(db, 'journal_entry'), 0);
    assert.equal(await count(db, 'journal_line'), 0);
    // a line that is zero, or both a debit and a credit, is refused by a column rule
    await assert.rejects(db.transaction(async (tx) => { await tx.exec(entry('Y')); await tx.exec(line('Y', '1010', 0, 0)); }), /check constraint/);
    await assert.rejects(db.transaction(async (tx) => { await tx.exec(entry('Y')); await tx.exec(line('Y', '1010', 5, 5)); }), /check constraint/);
  });

  t('a crash half-way through writing an entry leaves nothing behind', async () => {
    const db = await open();
    const res = await postStatement(db, byHand, { afterLine: (n) => { if (n === 2) throw new Error('simulated crash'); } });
    assert.equal(res.outcome, 'refused');
    assert.match(res.reasons[0], /simulated crash/);
    assert.equal(await count(db, 'journal_entry'), 0);
    assert.equal(await count(db, 'journal_line'), 0);
    assert.deepEqual(await outcomes(db, 'HAND-1'), ['refused']);
    assert.equal((await postStatement(db, byHand)).outcome, 'posted'); // the same statement posts normally afterwards
  });

  t('posted rows cannot be edited, deleted or truncated', async () => {
    const db = await open();
    await postStatement(db, byHand);
    const attempts = ['update journal_line set debit_cents = 1', 'delete from journal_line', 'update journal_entry set posted_on = now()', 'delete from journal_entry',
      'truncate journal_line', `update posting_log set outcome = 'posted'`, 'delete from posting_log'];
    for (const sql of attempts) await assert.rejects(db.exec(sql), /only grows/, sql);
    assert.equal(await count(db, 'journal_line'), 4);
  });

  t('a reversal cancels a posting, keeps the original, and can only happen once', async () => {
    const db = await open();
    await postStatement(db, byHand);
    assert.equal((await reverseStatement(db, 'HAND-1', '2026-12-02', 'wrong patient')).outcome, 'reversed');
    assert.deepEqual(await net(db), ZERO_NET);
    assert.equal(await count(db, 'journal_entry'), 2);
    assert.equal(await count(db, 'journal_line'), 8);
    assert.equal((await reverseStatement(db, 'HAND-1', '2026-12-03', 'again')).outcome, 'refused');
    assert.equal((await reverseStatement(db, 'NOPE', '2026-12-03', 'x')).outcome, 'refused');
    assert.equal(await count(db, 'journal_entry'), 2);
    assert.equal((await postStatement(db, byHand)).outcome, 'duplicate'); // a late redelivery does not bring it back
    assert.deepEqual(await net(db), ZERO_NET);
  });

  t('bad input is refused, logged, and writes nothing', async () => {
    const db = await open();
    const cases: [string, (s: Statement) => void, RegExp][] = [
      ['fractional cents', (s) => { s.doc.lines[0].paid = 56.5; }, /whole number of cents/],
      ['negative amount', (s) => { s.doc.lines[0].patient = -1; }, /whole number of cents/],
      ['bad date', (s) => { s.date = '2026-13-45'; }, /not YYYY-MM-DD/],
      ['no lines', (s) => { s.doc.lines = []; }, /no lines/],
      ['deposit differs from total paid', (s) => { s.doc.deposit = 5500; }, /deposit/i],
      ['line does not add up', (s) => { s.doc.lines[0].allowed = 7100; }, /.+/],
    ];
    for (const [name, mutate, expect] of cases) {
      const s = structuredClone(byHand);
      s.id = `BAD-${name}`;
      mutate(s);
      const res = await postStatement(db, s);
      assert.equal(res.outcome, 'refused', name);
      assert.match(res.reasons.join(' | '), expect, name);
      assert.deepEqual(await outcomes(db, s.id), ['refused'], name);
    }
    assert.equal(await count(db, 'journal_entry'), 0);
  });

  t('whole pipeline: 200 statements through the checker, then the ledger', async () => {
    const checker = openDb();
    for (const k of key) {
      const text = readFileSync(new URL(`eob/${k.id}.txt`, data), 'utf8');
      await processDocument(checker, k.id, text, async () => toDoc(k)); // the answer key stands in for the model
    }
    const flagged = queue(checker).map((q) => q.id);
    const date = new Map(key.map((k) => [k.id, k.date]));
    const clean = key.filter((k) => k.error === 'none');
    assert.equal(flagged.length, 55);
    assert.equal(clean.length, 145);

    // 1. Only what the checker let through is offered to the ledger, and all of it posts.
    const db = await open();
    const offered = approvedStatements(checker, (id) => date.get(id)!);
    assert.equal(offered.length, 145);
    assert.ok(offered.every((s) => !flagged.includes(s.id)));
    for (const s of offered) assert.equal((await postStatement(db, s)).outcome, 'posted', s.id);
    const tb = await trialBalance(db);
    assert.equal(tb.reduce((a, r) => a + r.debit, 0), tb.reduce((a, r) => a + r.credit, 0));
    const expected = (f: (k: KeyRow) => number) => clean.reduce((a, k) => a + f(k), 0);
    const byCode = Object.fromEntries(tb.map((r) => [r.code, r.net]));
    assert.equal(byCode['1010'], expected((k) => k.total_paid));
    assert.equal(byCode['1210'], expected((k) => k.total_patient));
    assert.equal(byCode['4900'], expected((k) => k.total_writeoff));
    assert.equal(byCode['1200'], -expected((k) => k.lines.reduce((a, l) => a + l.billed, 0)));
    assert.deepEqual(await reconcileAgainstSource(db, offered), { missing: [], differs: [], orphans: [], reversed: [] });

    // 2. Redelivering everything changes nothing.
    for (const s of offered) assert.equal((await postStatement(db, s)).outcome, 'duplicate');
    assert.equal(await count(db, 'journal_entry'), 145);

    // 3. A careless person approves all 55 flagged statements. The ledger still refuses every one of them.
    for (const id of flagged) decide(checker, id, 'approved', 'approved by mistake');
    const afterMistake = approvedStatements(checker, (id) => date.get(id)!);
    assert.equal(afterMistake.length, 200);
    const results = [];
    for (const s of afterMistake) results.push(await postStatement(db, s));
    assert.equal(results.filter((r) => r.outcome === 'duplicate').length, 145);
    assert.equal(results.filter((r) => r.outcome === 'refused').length, 55);
    assert.equal(await count(db, 'journal_entry'), 145);
    const rec = await reconcileAgainstSource(db, afterMistake);
    assert.equal(rec.missing.length, 55); // approved at the source but not in the ledger: the report says so
    assert.deepEqual(rec.differs, []);
    assert.deepEqual(rec.orphans, []);
    assert.equal((await trialBalance(db)).reduce((a, r) => a + r.net, 0), 0);
  });
}
