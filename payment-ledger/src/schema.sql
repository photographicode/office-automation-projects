-- Double-entry ledger for posted insurance payments. Money is whole cents (bigint). Postgres SQL, run in PGlite.
-- The rules live in the database on purpose: code can have bugs, a constraint still refuses the bad row.

create table account (
  code text primary key,
  name text not null
);
insert into account (code, name) values
  ('1010', 'Bank deposits'),
  ('1200', 'Insurance receivable'),
  ('1210', 'Patient receivable'),
  ('4900', 'Contractual write-offs');

create table journal_entry (
  id bigint generated always as identity primary key,
  statement_id text not null,
  kind text not null default 'posting' check (kind in ('posting', 'reversal')),
  content_hash text not null,
  posted_on date not null,
  memo text not null default '',
  unique (statement_id, kind)
);

create table journal_line (
  id bigint generated always as identity primary key,
  entry_id bigint not null references journal_entry (id),
  account_code text not null references account (code),
  debit_cents bigint not null default 0 check (debit_cents >= 0),
  credit_cents bigint not null default 0 check (credit_cents >= 0),
  check (debit_cents = 0 or credit_cents = 0),
  check (debit_cents + credit_cents > 0)
);
create index journal_line_entry on journal_line (entry_id);

create table posting_log (
  id bigint generated always as identity primary key,
  statement_id text not null,
  outcome text not null check (outcome in ('posted', 'duplicate', 'conflict', 'refused', 'reversed')),
  detail text not null default ''
);

-- Every entry must balance and have at least two lines. Checked when the transaction commits,
-- so lines can be inserted one at a time inside it.
create function check_entry_balanced() returns trigger language plpgsql as $$
declare d bigint; c bigint; n int;
begin
  select coalesce(sum(debit_cents), 0), coalesce(sum(credit_cents), 0), count(*)
    into d, c, n from journal_line where entry_id = new.entry_id;
  if n < 2 then raise exception 'entry % needs at least two lines', new.entry_id; end if;
  if d <> c then raise exception 'entry % is out of balance: debits % cents, credits % cents', new.entry_id, d, c; end if;
  return null;
end $$;
create constraint trigger journal_line_balanced after insert on journal_line
  deferrable initially deferred for each row execute function check_entry_balanced();

-- An entry with no lines at all would never fire the trigger above, so check it from the entry side too.
create function check_entry_has_lines() returns trigger language plpgsql as $$
begin
  if not exists (select 1 from journal_line where entry_id = new.id) then
    raise exception 'entry % has no lines', new.id;
  end if;
  return null;
end $$;
create constraint trigger journal_entry_has_lines after insert on journal_entry
  deferrable initially deferred for each row execute function check_entry_has_lines();

-- The ledger only grows. A mistake is corrected with a reversing entry, never by editing history.
create function forbid_change() returns trigger language plpgsql as $$
begin
  raise exception '% on % is not allowed: the ledger only grows, post a reversal instead', tg_op, tg_table_name;
end $$;
create trigger journal_entry_frozen before update or delete on journal_entry for each row execute function forbid_change();
create trigger journal_line_frozen before update or delete on journal_line for each row execute function forbid_change();
create trigger posting_log_frozen before update or delete on posting_log for each row execute function forbid_change();
create trigger journal_entry_no_truncate before truncate on journal_entry for each statement execute function forbid_change();
create trigger journal_line_no_truncate before truncate on journal_line for each statement execute function forbid_change();
create trigger posting_log_no_truncate before truncate on posting_log for each statement execute function forbid_change();

-- A reversal needs a posting to undo.
create function check_reversal_target() returns trigger language plpgsql as $$
begin
  if new.kind = 'reversal' and not exists (
    select 1 from journal_entry where statement_id = new.statement_id and kind = 'posting') then
    raise exception 'no posting to reverse for statement %', new.statement_id;
  end if;
  return new;
end $$;
create trigger journal_entry_reversal_target before insert on journal_entry
  for each row execute function check_reversal_target();

create view trial_balance as
  select a.code, a.name,
         coalesce(sum(l.debit_cents), 0)::bigint as debit_cents,
         coalesce(sum(l.credit_cents), 0)::bigint as credit_cents,
         coalesce(sum(l.debit_cents - l.credit_cents), 0)::bigint as net_cents
  from account a left join journal_line l on l.account_code = a.code
  group by a.code, a.name;

-- Net cash into the bank per statement (a reversal brings it back to zero).
create view cash_by_statement as
  select e.statement_id, coalesce(sum(l.debit_cents - l.credit_cents), 0)::bigint as cash_cents
  from journal_entry e left join journal_line l on l.entry_id = e.id and l.account_code = '1010'
  group by e.statement_id;
