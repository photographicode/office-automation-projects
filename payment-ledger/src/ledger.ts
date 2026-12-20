// Posts approved insurance statements into the double-entry ledger (see schema.sql).
// The checks here are a second line of defence. The balance, append-only and idempotency rules also live in the database.
import { PGlite } from '@electric-sql/pglite';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { reconcile, type Doc } from '../../checker-app/src/app.ts';

export type Statement = { id: string; date: string; doc: Doc };
export type Outcome = 'posted' | 'duplicate' | 'conflict' | 'refused' | 'reversed';
export type Result = { outcome: Outcome; reasons: string[] };
// Test hook: lets a test stop the program part-way through writing an entry, to prove nothing half-written is kept.
export type Hooks = { afterLine?: (written: number) => void };

const CASH = '1010', INS_AR = '1200', PAT_AR = '1210', WRITEOFF = '4900';

// The little the ledger needs from a database. PGlite fits it as it is; src/pg-db.ts wraps a real PostgreSQL connection pool.
export type Tx = { query<T = any>(sql: string, params?: unknown[]): Promise<{ rows: T[] }>; exec(sql: string): Promise<unknown> };
export type Db = Tx & { transaction<T>(fn: (tx: Tx) => Promise<T>): Promise<T> };

export async function ensureSchema(db: Db): Promise<void> {
  const exists = await db.query<{ t: string | null }>(`select to_regclass('journal_entry') as t`);
  if (!exists.rows[0].t) await db.exec(readFileSync(new URL('./schema.sql', import.meta.url), 'utf8'));
}

export async function openLedger(dataDir?: string): Promise<PGlite> {
  const db = dataDir ? new PGlite(dataDir) : new PGlite();
  await ensureSchema(db);
  return db;
}

const isCents = (n: unknown): n is number => typeof n === 'number' && Number.isSafeInteger(n) && n >= 0;

export function validate(s: Statement): string[] {
  const bad: string[] = [];
  if (typeof s.id !== 'string' || !s.id.trim()) bad.push('statement id is missing');
  if (typeof s.date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(s.date) || Number.isNaN(Date.parse(s.date))) bad.push(`date "${s.date}" is not YYYY-MM-DD`);
  const d = s.doc;
  if (!d || !Array.isArray(d.lines) || d.lines.length === 0) { bad.push('statement has no lines'); return bad; }
  for (const k of ['total_paid', 'total_patient', 'total_writeoff', 'deposit'] as const) if (!isCents(d[k])) bad.push(`${k} is not a whole number of cents`);
  d.lines.forEach((l, i) => {
    for (const k of ['billed', 'allowed', 'writeoff', 'paid', 'patient'] as const) if (!isCents(l[k])) bad.push(`line ${i + 1}: ${k} is not a whole number of cents`);
  });
  if (bad.length) return bad;
  return reconcile(d); // the same arithmetic check the review queue uses
}

// Same statement content gives the same hash, however the fields happen to be ordered or what extra fields ride along.
export function contentHash(s: Statement): string {
  const d = s.doc;
  const core = { id: s.id, date: s.date, deposit: d.deposit, total_paid: d.total_paid, total_patient: d.total_patient, total_writeoff: d.total_writeoff,
    lines: d.lines.map((l) => [l.code, l.tooth, l.billed, l.allowed, l.writeoff, l.paid, l.patient]) };
  return createHash('sha256').update(JSON.stringify(core)).digest('hex');
}

// Cash in from the insurer, the patient's share and the write-off are debited; what was billed to insurance is credited.
export function entryLines(d: Doc): { account: string; debit: number; credit: number }[] {
  const billed = d.lines.reduce((sum, l) => sum + l.billed, 0);
  return [
    { account: CASH, debit: d.total_paid, credit: 0 },
    { account: PAT_AR, debit: d.total_patient, credit: 0 },
    { account: WRITEOFF, debit: d.total_writeoff, credit: 0 },
    { account: INS_AR, debit: 0, credit: billed },
  ].filter((l) => l.debit + l.credit > 0);
}

async function log(db: Db, id: string, outcome: Outcome, detail: string) {
  await db.query('insert into posting_log (statement_id, outcome, detail) values ($1, $2, $3)', [id, outcome, detail]);
}

export async function postStatement(db: Db, s: Statement, hooks: Hooks = {}): Promise<Result> {
  const problems = validate(s);
  if (problems.length) {
    await log(db, String(s.id), 'refused', problems.join('; '));
    return { outcome: 'refused', reasons: problems };
  }
  const hash = contentHash(s);
  try {
    const res = await db.transaction(async (tx): Promise<Result> => {
      const ins = await tx.query<{ id: string }>(
        `insert into journal_entry (statement_id, kind, content_hash, posted_on, memo) values ($1, 'posting', $2, $3, $4)
         on conflict (statement_id, kind) do nothing returning id`, [s.id, hash, s.date, `statement ${s.id}`]);
      if (ins.rows.length === 0) {
        const old = await tx.query<{ content_hash: string }>(`select content_hash from journal_entry where statement_id = $1 and kind = 'posting'`, [s.id]);
        return old.rows[0].content_hash === hash
          ? { outcome: 'duplicate', reasons: ['already posted with identical content'] }
          : { outcome: 'conflict', reasons: ['this id was posted before with different content; nothing changed'] };
      }
      let written = 0;
      for (const l of entryLines(s.doc)) {
        await tx.query('insert into journal_line (entry_id, account_code, debit_cents, credit_cents) values ($1, $2, $3, $4)', [ins.rows[0].id, l.account, l.debit, l.credit]);
        hooks.afterLine?.(++written);
      }
      await tx.query(`insert into posting_log (statement_id, outcome, detail) values ($1, 'posted', $2)`, [s.id, `${written} lines`]);
      return { outcome: 'posted', reasons: [] };
    });
    if (res.outcome !== 'posted') await log(db, s.id, res.outcome, res.reasons.join('; '));
    return res;
  } catch (e) {
    // The transaction rolled back, so nothing from this statement is in the ledger.
    const why = e instanceof Error ? e.message : String(e);
    await log(db, s.id, 'refused', why);
    return { outcome: 'refused', reasons: [why] };
  }
}

// Undoes a posting by adding the mirror-image entry. The original rows stay.
export async function reverseStatement(db: Db, id: string, date: string, reason: string): Promise<Result> {
  try {
    const res = await db.transaction(async (tx): Promise<Result> => {
      const orig = await tx.query<{ id: string; content_hash: string }>(`select id, content_hash from journal_entry where statement_id = $1 and kind = 'posting'`, [id]);
      if (orig.rows.length === 0) return { outcome: 'refused', reasons: [`no posting found for ${id}`] };
      const rev = await tx.query<{ id: string }>(
        `insert into journal_entry (statement_id, kind, content_hash, posted_on, memo) values ($1, 'reversal', $2, $3, $4)
         on conflict (statement_id, kind) do nothing returning id`, [id, orig.rows[0].content_hash, date, `reversal: ${reason}`]);
      if (rev.rows.length === 0) return { outcome: 'refused', reasons: [`${id} is already reversed`] };
      await tx.query(
        `insert into journal_line (entry_id, account_code, debit_cents, credit_cents)
         select $1, account_code, credit_cents, debit_cents from journal_line where entry_id = $2 order by id`, [rev.rows[0].id, orig.rows[0].id]);
      await tx.query(`insert into posting_log (statement_id, outcome, detail) values ($1, 'reversed', $2)`, [id, reason]);
      return { outcome: 'reversed', reasons: [] };
    });
    if (res.outcome === 'refused') await log(db, id, 'refused', res.reasons.join('; '));
    return res;
  } catch (e) {
    const why = e instanceof Error ? e.message : String(e);
    await log(db, id, 'refused', why);
    return { outcome: 'refused', reasons: [why] };
  }
}

export type TrialRow = { code: string; name: string; debit: number; credit: number; net: number };
export async function trialBalance(db: Db): Promise<TrialRow[]> {
  const r = await db.query<{ code: string; name: string; debit_cents: string; credit_cents: string; net_cents: string }>('select * from trial_balance order by code');
  return r.rows.map((x) => ({ code: x.code, name: x.name, debit: Number(x.debit_cents), credit: Number(x.credit_cents), net: Number(x.net_cents) }));
}

export type Reconciliation = { missing: string[]; differs: string[]; orphans: string[]; reversed: string[] };
// Compares the ledger with what the source says was approved: nothing missing, no amount different, nothing posted that was not approved.
export async function reconcileAgainstSource(db: Db, source: Statement[]): Promise<Reconciliation> {
  const cash = new Map((await db.query<{ statement_id: string; cash_cents: string }>('select * from cash_by_statement')).rows.map((r) => [r.statement_id, Number(r.cash_cents)]));
  const reversed = new Set((await db.query<{ statement_id: string }>(`select statement_id from journal_entry where kind = 'reversal'`)).rows.map((r) => r.statement_id));
  const out: Reconciliation = { missing: [], differs: [], orphans: [], reversed: [] };
  const known = new Set<string>();
  for (const s of source) {
    known.add(s.id);
    if (!cash.has(s.id)) out.missing.push(s.id);
    else if (reversed.has(s.id)) out.reversed.push(s.id);
    else if (cash.get(s.id) !== s.doc.deposit) out.differs.push(s.id);
  }
  for (const id of cash.keys()) if (!known.has(id)) out.orphans.push(id);
  return out;
}
