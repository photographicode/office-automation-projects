// Sends 8 made-up leads to the running workflow and checks each answer.
// Usage: node test-leads.mjs [webhook-url]   (default is the n8n production URL)
const url = process.argv[2] ?? 'http://127.0.0.1:5678/webhook/lead';

const leads = [
  { name: 'Asha Menon', email: 'asha@example.com', message: 'We need a new website for our bakery before Diwali. Budget is around 80,000 rupees.', want: 'hot' },
  { name: 'Ravi Kumar', email: 'ravi@example.com', message: 'Looking at options for a small site, maybe next year. What do you charge?', want: 'warm' },
  { name: 'Spam Bot', email: 'win@example.com', message: 'CONGRATULATIONS you won a free cruise, click here now', want: 'cold' },
  { name: 'Meera Iyer', email: 'meera@example.com', message: 'Our clinic wants online booking live by 15 January. Can you start this month?', want: 'hot' },
  { name: 'Tom', email: 'tom@example', message: 'hello there friend', want: 400 },
  { name: '', email: 'x@example.com', message: 'no name given', want: 400 },
  { name: 'Priya Shah', email: 'priya@example.com', message: '', want: 400 },
  { name: 'Dev Patel', email: 'dev@example.com', message: 'Just browsing, nothing specific right now.', want: 'cold' },
];

let ok = 0, judged = 0, agreed = 0;
for (const l of leads) {
  const { want, ...body } = l;
  let got, score;
  try {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    got = r.status; score = (await r.json()).score;
  } catch (e) { got = 'no answer: ' + e.message; }
  // The score is a judgement call, so a pass means: bad input gets a 400, good input gets a 200 with a valid score.
  // The score is printed next to the one I expected so a person can see where the model disagrees.
  const pass = typeof want === 'number' ? got === want : got === 200 && ['hot', 'warm', 'cold', 'needs_human'].includes(score);
  if (pass) ok++;
  if (typeof want === 'string' && got === 200) { judged++; agreed += score === want; }
  console.log(`${pass ? 'PASS' : 'FAIL'}  ${String(body.name || '(no name)').padEnd(12)} http=${got} score=${score ?? '-'}  (expected ${want})`);
}
console.log(`${ok}/${leads.length} passed. The model's score matched what I expected on ${agreed} of ${judged} (a judgement call, not a pass/fail).`);
process.exit(ok === leads.length ? 0 : 1);
