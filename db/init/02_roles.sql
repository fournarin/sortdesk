-- The agent reads ref, ops and mart only. Evals may also read truth.
do $$ begin
  create role agent_ro login password 'agent_ro';
exception when duplicate_object then null; end $$;
do $$ begin
  create role eval_ro login password 'eval_ro';
exception when duplicate_object then null; end $$;

grant usage on schema ref, ops, mart to agent_ro, eval_ro;
grant usage on schema truth to eval_ro;
grant select on all tables in schema ref, ops, mart to agent_ro, eval_ro;
grant select on all tables in schema truth to eval_ro;
alter default privileges in schema ref, ops, mart grant select on tables to agent_ro, eval_ro;
alter default privileges in schema truth grant select on tables to eval_ro;

alter role agent_ro set statement_timeout = '15s';
alter role agent_ro set default_transaction_read_only = on;
