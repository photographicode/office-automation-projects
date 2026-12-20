// Triage for the review queue. Plain rules, no model. Turns "what is wrong" into "who looks at it first, and what to do".
// The denial remarks come from the fictional statements (for example "CARC 119 annual maximum reached").

export type Priority = 'high' | 'medium' | 'low';
export type Triage = { priority: Priority; actions: string[] };

const RANK: Record<Priority, number> = { high: 0, medium: 1, low: 2 };
export const byPriority = (a: Priority, b: Priority) => RANK[a] - RANK[b];

// First match wins for each reason. Money that does not match the bank deposit goes first.
const REASON_RULES: [RegExp, Priority, string][] = [
  [/deposit != total paid/, 'high', 'Bank deposit differs from the amount the insurer says it paid. Do not post. Ask the payer which number is right.'],
  [/duplicate line/, 'high', 'Same service appears twice. Possible double payment. Ask the payer for a corrected statement.'],
  [/allowed != paid \+ patient/, 'medium', 'Insurer paid plus patient share does not equal the allowed amount. Ask for a corrected statement.'],
  [/billed != allowed \+ writeoff/, 'medium', 'Billed does not equal allowed plus write-off. Check the fee schedule.'],
  [/total (paid|patient|write-off) != sum of lines/, 'medium', 'A printed total does not match its lines. Post line by line and flag the payer.'],
  [/extraction failed/, 'medium', 'Could not be read automatically. Read it by hand.'],
];

// What to do with a denied line, by the remark printed on it. Anything not listed goes to a person as "unknown".
const DENIAL_RULES: [RegExp, Priority, string][] = [
  [/annual maximum reached/i, 'low', 'Plan maximum used up. Move the balance to the patient. No appeal.'],
  [/frequency limit exceeded/i, 'medium', 'Frequency limit. Check the patient history for an earlier claim of the same service. Appeal only if that one was not paid.'],
  [/not a covered service/i, 'medium', 'Not covered. Check the procedure code. Appeal with notes only if the code was entered wrong.'],
];

export type Denial = { code: string; remark: string };

/** Reads every "CARC <code> <text>" remark in a statement. Text only, no model. */
export function denials(text: string): Denial[] {
  // The compact statement style prints the tooth after the remark ("...reached  T29"), so cut that off.
  return [...text.matchAll(/CARC\s+(\S+)\s+([^|\n]*)/g)].map((m) => ({ code: m[1], remark: m[2].replace(/\s{2,}T\d+\s*$/, '').trim() }));
}

export function triage(reasons: string[], text: string): Triage {
  const actions: string[] = [];
  let priority: Priority = 'low';
  const raise = (p: Priority) => { if (RANK[p] < RANK[priority]) priority = p; };
  for (const r of reasons) {
    const rule = REASON_RULES.find(([re]) => re.test(r));
    if (rule) { raise(rule[1]); if (!actions.includes(rule[2])) actions.push(rule[2]); }
    else { raise('medium'); actions.push(`Unrecognised problem: ${r}. Look at it by hand.`); }
  }
  for (const d of denials(text)) {
    const rule = DENIAL_RULES.find(([re]) => re.test(d.remark));
    const action = rule ? rule[2] : `Denial code ${d.code} (${d.remark}) is not in the rules. Look at it by hand.`;
    raise(rule ? rule[1] : 'medium');
    if (!actions.includes(action)) actions.push(action);
  }
  return { priority, actions };
}
