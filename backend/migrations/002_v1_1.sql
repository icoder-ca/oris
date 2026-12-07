-- Oris backend schema, v1.1 additions. Run AFTER 001_init.sql.
--
-- Paste the whole file into the Supabase SQL editor and run it once. It is
-- safe to run again (IF NOT EXISTS / CREATE OR REPLACE). 001 is not changed.
--
-- Adds the free "tap to clarify" allowance (PROTOCOL.md, v1.1): 3 in total,
-- tracked per user AND per install, and the larger "used" figure wins, so
-- signing out or reinstalling never refills it. Same rule as the welcome
-- seconds in oris_balance. Paid users are not counted here.
--
-- Mirrors app/store/memory.py: clarify_free_remaining(), use_free_clarify().

-- One row per free clarification. Like the ledger, a row outlives its user:
-- user_id is nulled when the user is deleted or merged, the install hash stays.
create table if not exists public.clarify_uses (
    id           bigint generated always as identity primary key,
    user_id      uuid references public.users (id) on delete set null,
    install_hash text not null,
    created_at   timestamptz not null default now()
);
create index if not exists clarify_uses_user_idx on public.clarify_uses (user_id);
create index if not exists clarify_uses_install_idx on public.clarify_uses (install_hash);

-- Free clarifications left for (user, install): p_limit - max(used by the
-- user, used by the install), never below 0.
create or replace function public.oris_clarify_free_remaining(
    p_user_id      uuid,
    p_install_hash text,
    p_limit        integer
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_user    bigint;
    v_install bigint;
begin
    if not exists (select 1 from users u where u.id = p_user_id) then
        raise exception 'user_not_found';
    end if;
    select count(*) into v_user from clarify_uses c where c.user_id = p_user_id;
    select count(*) into v_install from clarify_uses c where c.install_hash = p_install_hash;
    return to_jsonb(greatest(0, p_limit - greatest(v_user, v_install))::integer);
end
$$;

-- Atomically spend one free clarification. Locks the user row and the
-- install (as oris_debit does), so two requests at once cannot both take the
-- last one. Returns {"used": true, "remaining": n} or, when none was left,
-- {"used": false, "remaining": 0} and writes nothing.
create or replace function public.oris_use_free_clarify(
    p_user_id      uuid,
    p_install_hash text,
    p_limit        integer,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now  timestamptz := coalesce(p_now, now());
    v_left integer;
begin
    perform 1 from users u where u.id = p_user_id for no key update;
    if not found then
        raise exception 'user_not_found';
    end if;
    if coalesce(p_install_hash, '') = '' then
        raise exception 'install_hash required';
    end if;
    perform pg_advisory_xact_lock(hashtextextended('oris:install:' || p_install_hash, 0));

    v_left := (oris_clarify_free_remaining(p_user_id, p_install_hash, p_limit) #>> '{}')::integer;
    if v_left <= 0 then
        return jsonb_build_object('used', false, 'remaining', 0);
    end if;
    insert into clarify_uses (user_id, install_hash, created_at)
    values (p_user_id, p_install_hash, v_now);
    return jsonb_build_object('used', true, 'remaining', v_left - 1);
end
$$;

-- ============================================================ lock it down
-- Same as 001: RLS with no policies, nothing for anon/authenticated, the
-- functions callable by the service role only.

alter table public.clarify_uses enable row level security;

do $$
declare
    v_role text;
    v_fn   regprocedure;
begin
    foreach v_role in array array['anon', 'authenticated'] loop
        if exists (select 1 from pg_roles where rolname = v_role) then
            execute format('revoke all on table public.clarify_uses from %I', v_role);
        end if;
    end loop;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        execute 'grant all on table public.clarify_uses to service_role';
        -- clarify_uses.id is an identity column backed by a sequence
        execute 'grant usage, select on all sequences in schema public to service_role';
    end if;

    for v_fn in
        select p.oid::regprocedure
        from pg_proc p
        where p.pronamespace = 'public'::regnamespace
          and p.proname in ('oris_clarify_free_remaining', 'oris_use_free_clarify')
    loop
        execute format('revoke all on function %s from public', v_fn);
        foreach v_role in array array['anon', 'authenticated'] loop
            if exists (select 1 from pg_roles where rolname = v_role) then
                execute format('revoke all on function %s from %I', v_fn, v_role);
            end if;
        end loop;
        if exists (select 1 from pg_roles where rolname = 'service_role') then
            execute format('grant execute on function %s to service_role', v_fn);
        end if;
    end loop;
end
$$;

-- PostgREST caches the schema; tell it about the new functions.
notify pgrst, 'reload schema';
