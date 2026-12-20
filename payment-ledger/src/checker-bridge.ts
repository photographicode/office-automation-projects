// Reads the statements the checker app let through (auto_ok) or a person approved. Nothing waiting or rejected comes out.
import type { DatabaseSync } from 'node:sqlite';
import type { Doc } from '../../checker-app/src/app.ts';
import type { Statement } from './ledger.ts';

// The checker does not store a service or deposit date, so the caller says which date each statement is posted on.
export function approvedStatements(checker: DatabaseSync, dateOf: (id: string) => string): Statement[] {
  const rows = checker.prepare(`select id, extracted from documents where status in ('auto_ok', 'approved') and extracted is not null order by id`).all() as { id: string; extracted: string }[];
  return rows.map((r) => ({ id: r.id, date: dateOf(r.id), doc: JSON.parse(r.extracted) as Doc }));
}
