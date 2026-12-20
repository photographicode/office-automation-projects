import { test } from 'node:test';
import assert from 'node:assert/strict';
import { startPortal } from '../portal/server.mjs';
import { runAgent } from '../agent.mjs';

const withPortal = async (opts, n) => {
  const p = await startPortal(opts);
  try { return await runAgent({ baseUrl: p.url, n }); } finally { p.close(); }
};

test('normal layout: every member read right, through 503 errors and expired sessions', async () => {
  const s = await withPortal({ flakyEvery: 7, sessionLimit: 25 }, 40);
  assert.equal(s.members, 40);
  assert.equal(s.read_all, 40);
  assert.equal(s.wrong_values, 0);
  assert.equal(s.needs_person, 0);
  assert.ok(s.retries > 0, 'the portal should have failed at least once');
  assert.ok(s.relogins > 0, 'the session should have expired at least once');
});

test('changed layout: reads what it can match, sends the rest to a person, guesses nothing', async () => {
  const s = await withPortal({ drift: true, flakyEvery: 0, sessionLimit: 1000 }, 20);
  assert.equal(s.via_labels, 20);
  assert.equal(s.wrong_values, 0);
  assert.equal(s.read_all, 0, 'one label ("Recall visits") cannot be matched, so no member is complete');
  assert.equal(s.needs_person, 20);
  assert.ok(s.log.every((l) => l.includes('cleanings_per_year')));
});

test('portal that never recovers: gives up politely, does not crash', async () => {
  const s = await withPortal({ flakyEvery: 1, sessionLimit: 1000 }, 3);
  assert.equal(s.read_all, 0);
  assert.equal(s.needs_person, 3);
  assert.equal(s.retries, 12);
});
