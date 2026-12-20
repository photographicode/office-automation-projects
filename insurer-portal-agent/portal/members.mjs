// Made-up members for the fake insurer portal. One member per synthetic plan summary in data/plan_key.jsonl.
// Names, ids and birth dates are generated from the row number. None of them are real people.
import { readFileSync } from 'node:fs';

const FIRST = ['Riley', 'Sam', 'Asha', 'Noor', 'Kai', 'Mina', 'Omar', 'Lena', 'Jules', 'Tara'];
const LAST = ['Nguyen', 'Kowalski', 'Menon', 'Haddad', 'Okafor', 'Silva', 'Brandt', 'Iyer', 'Moreau', 'Park'];

const plans = readFileSync(new URL('../../data/plan_key.jsonl', import.meta.url), 'utf8')
  .split('\n').filter(Boolean).map((l) => JSON.parse(l));

const dobFor = (i) => new Date(Date.UTC(1965, 0, 1) + i * 37 * 86400000).toISOString().slice(0, 10);

export const members = plans.map((plan, i) => ({
  memberId: `M-${String(i + 1).padStart(4, '0')}`,
  dob: dobFor(i),
  name: `${FIRST[i % FIRST.length]} ${LAST[(i * 3) % LAST.length]}`,
  plan, // the true benefits: used by the portal to draw its page and by the tests to mark the agent
}));
