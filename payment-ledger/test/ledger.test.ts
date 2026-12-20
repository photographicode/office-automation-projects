// The ledger rules on PGlite (Postgres compiled to WebAssembly, in memory). The same rules run on a real server in server.test.ts.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { openLedger, postStatement } from '../src/ledger.ts';
import { scenarios, byHand, count } from './scenarios.ts';

scenarios('PGlite', () => openLedger());

test('PGlite: a ledger saved to disk keeps its rows and still spots duplicates after reopening', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'ledger-'));
  try {
    const first = await openLedger(dir);
    await postStatement(first, byHand);
    await first.close();
    const second = await openLedger(dir);
    assert.equal(await count(second, 'journal_line'), 4);
    assert.equal((await postStatement(second, byHand)).outcome, 'duplicate');
    await second.close();
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
