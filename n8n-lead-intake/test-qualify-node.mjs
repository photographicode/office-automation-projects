// Unit test for the "Check answer, draft, save" step. It pulls the code out of the workflow file and runs it
// with pretend inputs, so the failure paths (model down, nonsense answer) are tested without a model running.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const wf = JSON.parse(readFileSync(new URL('./lead-intake.workflow.json', import.meta.url), 'utf8'));
const code = wf.nodes.find((n) => n.name === 'Check answer, draft, save').parameters.jsCode;
const lead = { name: 'Asha Menon', email: 'asha@example.com', phone: '', message: 'Need a site by Diwali', source: 'web', received_at: '2026-12-20T00:00:00.000Z' };

function run(modelOutput) {
  const written = [];
  const fakeFs = { appendFileSync: (file, text) => written.push([file, text]) };
  const step = new Function('$', '$json', 'require', code);
  const [{ json }] = step(() => ({ first: () => ({ json: { lead } }) }), modelOutput, () => fakeFs);
  return { row: json, written };
}
const answer = (o) => ({ message: { content: JSON.stringify(o) } });

test('good answer is kept and saved as one line', () => {
  const { row, written } = run(answer({ score: 'hot', reason: 'deadline', next_step: 'Call today' }));
  assert.equal(row.score, 'hot');
  assert.equal(written.length, 1);
  assert.equal(JSON.parse(written[0][1]).email, 'asha@example.com');
});

test('a score outside hot/warm/cold is not trusted', () => {
  assert.equal(run(answer({ score: 'maybe', reason: 'x', next_step: 'y' })).row.score, 'needs_human');
});

test('answer that is not JSON goes to a person', () => {
  assert.equal(run({ message: { content: 'Sure! Here is my opinion...' } }).row.score, 'needs_human');
});

test('model down (no message at all) goes to a person', () => {
  const { row } = run({ error: { message: 'connect ECONNREFUSED 127.0.0.1:11434' } });
  assert.equal(row.score, 'needs_human');
  assert.match(row.next_step, /Read the message yourself/);
});

test('morning report counts only the last 24 hours and lists hot and needs-a-person leads', () => {
  const reportCode = wf.nodes.find((n) => n.name === 'Write daily report').parameters.jsCode;
  const now = Date.now(), iso = (h) => new Date(now - h * 3600000).toISOString();
  const rows = [
    { name: 'A', email: 'a@example.com', score: 'hot', next_step: 'Call', received_at: iso(1) },
    { name: 'B', email: 'b@example.com', score: 'cold', next_step: 'Skip', received_at: iso(2) },
    { name: 'C', email: 'c@example.com', score: 'needs_human', next_step: 'Read it', received_at: iso(3) },
    { name: 'Old', email: 'o@example.com', score: 'hot', next_step: 'Call', received_at: iso(30) },
  ];
  let report = '';
  const fakeFs = { existsSync: () => true, readFileSync: () => rows.map((r) => JSON.stringify(r)).join('\n'), writeFileSync: (f, t) => (report = t) };
  const [{ json }] = new Function('require', reportCode)(() => fakeFs);
  assert.deepEqual(json, { total: 4, last24h: 3 });
  assert.match(report, /3 leads\. hot 1, warm 0, cold 1, needs a person 1/);
  assert.match(report, /A <a@example\.com> \(hot\)/);
  assert.doesNotMatch(report, /Old/);
});

test('every draft says a person reviews it, and a cold lead gets the polite version', () => {
  const hot = run(answer({ score: 'hot', reason: 'r', next_step: 'n' })).row.draft;
  const cold = run(answer({ score: 'cold', reason: 'r', next_step: 'n' })).row.draft;
  assert.match(hot, /a person reviews and sends this/);
  assert.match(cold, /may not be the right fit/);
});
