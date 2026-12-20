// The same ledger rules on a real PostgreSQL server (version 18.7, started from the embedded-postgres package into a temp folder),
// plus what PGlite cannot show: many connections at once, a login that is not the table owner, and a server restart.
// Set SKIP_SERVER=1 to skip this file (it needs about 30 seconds to start the server).
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import EmbeddedPostgres from 'embedded-postgres';
import pg from 'pg';
import { createServer, connect as connectTcp, type AddressInfo } from 'node:net';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { randomBytes } from 'node:crypto';
import { ensureSchema, postStatement, reverseStatement, trialBalance, type Db, type Statement } from '../src/ledger.ts';
import { pgDb } from '../src/pg-db.ts';
import { scenarios, byHand, count, net, outcomes, key, toDoc, HAND_NET, ZERO_NET } from './scenarios.ts';

const skip = process.env.SKIP_SERVER ? 'SKIP_SERVER is set' : false;
const freePort = () => new Promise<number>((res) => { const s = createServer(); s.listen(0, '127.0.0.1', () => { const p = (s.address() as AddressInfo).port; s.close(() => res(p)); }); });

const user = 'ledger_admin', password = randomBytes(12).toString('hex'); // test-only login for a throwaway local server
let dir = '', port = 0, server: EmbeddedPostgres, admin: pg.Pool, serial = 0, version = '';
let pools: pg.Pool[] = [];

const connect = (database: string, login = user, pass = password, max = 25) => {
  const pool = new pg.Pool({ host: '127.0.0.1', port, user: login, password: pass, database, max });
  pools.push(pool);
  return pool;
};
async function openNamed(): Promise<{ db: Db; name: string }> {
  const name = `ledger_${++serial}`;
  await admin.query(`create database ${name}`);
  const db = pgDb(connect(name));
  await ensureSchema(db);
  return { db, name };
}
const open = async () => (await openNamed()).db;
const endAll = async () => { await Promise.all(pools.map((p) => p.end())); pools = []; };

// embedded-postgres rejects with a bare `undefined` when a step fails; naming the step makes the failure readable.
const step = async <T>(what: string, fn: () => Promise<T>): Promise<T> => {
  try { return await fn(); } catch (e) { throw e instanceof Error ? e : new Error(`${what} failed: ${String(e)}`); }
};
// stop() can return while the old server is still shutting down; starting a new one on the same port then fails.
const waitUntilPortIsFree = async (seconds = 60) => {
  const answers = () => new Promise<boolean>((res) => { const s = connectTcp(port, '127.0.0.1'); s.once('connect', () => { s.destroy(); res(true); }); s.once('error', () => res(false)); });
  for (let i = 0; i < seconds * 4; i++) { if (!(await answers())) return; await new Promise((r) => setTimeout(r, 250)); }
  throw new Error(`port ${port} still answers after ${seconds} s`);
};
const newServer = () => new EmbeddedPostgres({ databaseDir: dir, user, password, port, persistent: true, onLog: () => {}, onError: () => {} });

before(async () => {
  if (skip) return;
  dir = mkdtempSync(join(tmpdir(), 'ledger-pg-'));
  port = await freePort();
  server = newServer();
  await step('initialise', () => server.initialise());
  await step('start', () => server.start());
  admin = connect('postgres');
  version = (await admin.query('select version()')).rows[0].version;
});

after(async () => {
  if (skip) return;
  try { await endAll(); await step('final stop', () => server.stop()); } finally { rmSync(dir, { recursive: true, force: true }); }
});

if (skip) test('real PostgreSQL server tests', { skip }, () => {});
else {
  test('it really is PostgreSQL 18, not PGlite', () => { assert.match(version, /^PostgreSQL 18\.\d+ on x86_64-windows/); });

  scenarios('PostgreSQL 18', open);

  const fromKey = (n: number): Statement[] => key.filter((k) => k.error === 'none').slice(0, n).map((k) => ({ id: k.id, date: k.date, doc: toDoc(k) }));

  test('real concurrency: 20 deliveries of one statement at the same moment, exactly one posts', async () => {
    const db = await open();
    const results = await Promise.all(Array.from({ length: 20 }, () => postStatement(db, structuredClone(byHand))));
    assert.equal(results.filter((r) => r.outcome === 'posted').length, 1);
    assert.equal(results.filter((r) => r.outcome === 'duplicate').length, 19);
    assert.equal(await count(db, 'journal_entry'), 1);
    assert.equal(await count(db, 'journal_line'), 4);
    assert.equal((await outcomes(db, 'HAND-1')).length, 20);
    assert.deepEqual(await net(db), HAND_NET);
  });

  test('real concurrency: 40 different statements at once all post and the books balance', async () => {
    const db = await open();
    const batch = fromKey(40);
    const results = await Promise.all(batch.map((s) => postStatement(db, s)));
    assert.deepEqual(results.map((r) => r.outcome), Array(40).fill('posted'));
    const tb = await trialBalance(db);
    assert.equal(tb.reduce((a, r) => a + r.debit, 0), tb.reduce((a, r) => a + r.credit, 0));
    assert.equal(tb.find((r) => r.code === '1010')!.net, batch.reduce((a, s) => a + s.doc.total_paid, 0));
    assert.equal(await count(db, 'journal_entry'), 40);
  });

  test('real concurrency: one id, two different versions, ten of each at once: one wins, ten conflict', async () => {
    const db = await open();
    const b = structuredClone(byHand);
    b.doc.lines[0] = { ...b.doc.lines[0], paid: 5000, patient: 2000 };
    b.doc.total_paid = 5000; b.doc.total_patient = 2000; b.doc.deposit = 5000;
    const sends = [...Array(10).fill(byHand), ...Array(10).fill(b)].map((s) => postStatement(db, structuredClone(s)));
    const results = await Promise.all(sends);
    const tally = (o: string) => results.filter((r) => r.outcome === o).length;
    assert.deepEqual([tally('posted'), tally('duplicate'), tally('conflict')], [1, 9, 10]);
    assert.equal(await count(db, 'journal_entry'), 1);
    const winner = (await net(db))['1010'];
    assert.ok(winner === 5600 || winner === 5000, `cash is ${winner}`);
  });

  test('real concurrency: posting and reversing at the same moment never leaves a half state', async () => {
    const db = await open();
    const [p, r] = await Promise.all([postStatement(db, byHand), reverseStatement(db, 'HAND-1', '2026-12-02', 'race')]);
    const finalNet = await net(db);
    if (p.outcome === 'posted' && r.outcome === 'reversed') assert.deepEqual(finalNet, ZERO_NET);
    else { assert.equal(r.outcome, 'refused'); assert.deepEqual(finalNet, HAND_NET); } // reversal ran first, found nothing to undo
    assert.equal(await count(db, 'journal_entry'), r.outcome === 'reversed' ? 2 : 1);
  });

  test('a login that does not own the tables can post and read, but cannot switch the rules off', async () => {
    const { db, name } = await openNamed();
    const pw = randomBytes(12).toString('hex');
    await admin.query(`create role ledger_app login password '${pw}'`);
    const owner = connect(name);
    await owner.query('grant select, insert on all tables in schema public to ledger_app; grant usage on all sequences in schema public to ledger_app');
    const app = pgDb(connect(name, 'ledger_app', pw));
    assert.equal((await postStatement(app, byHand)).outcome, 'posted');
    assert.deepEqual(await net(app), HAND_NET);
    const refused: [string, RegExp][] = [
      ['alter table journal_line disable trigger all', /must be owner/],
      ['alter table journal_entry disable trigger journal_entry_frozen', /must be owner/],
      ['drop trigger journal_line_frozen on journal_line', /must be owner/],
      ['drop table journal_line cascade', /must be owner/],
      ['delete from journal_line', /permission denied/],
      ['update journal_entry set memo = \'x\'', /permission denied/],
      ['truncate journal_line', /permission denied/],
    ];
    for (const [sql, why] of refused) await assert.rejects(app.exec(sql), why, sql);
    assert.equal(await count(db, 'journal_line'), 4);
  });

  test('rows survive a full server restart (last on purpose: it restarts the shared server)', async () => {
    const { db, name } = await openNamed();
    await postStatement(db, byHand);
    await endAll();
    await step('stop before restart', () => server.stop());
    await waitUntilPortIsFree();
    server = newServer(); // a stopped instance cannot be started again, a new one on the same data folder can
    await step('start after restart', () => server.start());
    admin = connect('postgres');
    const again = pgDb(connect(name));
    assert.equal(await count(again, 'journal_line'), 4);
    assert.deepEqual(await net(again), HAND_NET);
    assert.equal((await postStatement(again, byHand)).outcome, 'duplicate');
  });
}
