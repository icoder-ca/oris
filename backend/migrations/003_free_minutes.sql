-- Oris 003: the free minutes, hardened.
--
-- New rule: 30 minutes once, then (from the next 00:00 UTC) 5 minutes a day.
-- Mirrors app/metering.py; MemoryStore is the reference implementation.
--
-- The one-time minutes are used up per user, per install AND per Apple
-- account. The Apple account is kept as a hash on the ledger, so deleting the
-- account and signing up again, on any phone, does not start them over.
-- install_access holds what Apple's DeviceCheck said about each install, plus
-- blocks, which also follow the hash.
--
-- Also: the Trip Pass is sold by the month, so its 3 hours are per billing
-- month (they used to refill every 7 days).
--
-- Run after 002_v1_1.sql and before deploying the matching server. Safe to
-- run twice. The previous server keeps working against it.

alter table public.usage_ledger add column if not exists subject_hash text;
create index if not exists usage_ledger_subject_idx
    on public.usage_ledger (subject_hash, bucket, created_at) where subject_hash is not null;

-- One row per install that was checked or blocked.
create table if not exists public.install_access (
    install_hash  text primary key,
    state         text        not null check (state in ('granted', 'spent', 'unverified', 'blocked')),
    subject_hash  text,
    note          text,
    updated_at    timestamptz not null default now()
);
create index if not exists install_access_subject_idx on public.install_access (subject_hash);

create table if not exists public.blocked_subjects (
    subject_hash  text primary key,
    reason        text,
    created_at    timestamptz not null default now()
);

-- Why people leave. No user id, on purpose: the person is gone.
create table if not exists public.deletion_reasons (
    id                bigint generated always as identity primary key,
    reason            text,
    comment           text,
    plan              text,
    account_age_days  integer,
    created_at        timestamptz not null default now()
);

-- Apple's refresh token, kept only to revoke it when the account is deleted.
create table if not exists public.apple_tokens (
    user_id        uuid primary key references public.users (id) on delete cascade,
    refresh_token  text        not null,
    updated_at     timestamptz not null default now()
);

-- Same value as hash_subject() in app/models.py.
create or replace function public.oris_subject_hash(p_apple_sub text)
returns text
language sql
immutable
set search_path = public, pg_temp
as $$
    select encode(sha256(convert_to('oris:subject:' || p_apple_sub, 'UTF8')), 'hex')
$$;

-- ok | no_trial (no welcome seconds) | blocked (no free seconds at all)
create or replace function public.oris_access(p_install_hash text, p_subject_hash text)
returns text
language sql
stable
set search_path = public, pg_temp
as $$
    select case
        when exists (select 1 from blocked_subjects b where b.subject_hash = p_subject_hash)
          or exists (select 1 from install_access a
                     where a.install_hash = p_install_hash and a.state = 'blocked') then 'blocked'
        when exists (select 1 from install_access a
                     where a.install_hash = p_install_hash and a.state in ('spent', 'unverified')) then 'no_trial'
        else 'ok'
    end
$$;

-- Debited seconds: the largest of by user, by install, by Apple account.
-- p_bucket null = every bucket; p_since null = all time.
create or replace function public.oris_used(
    p_bucket       text,
    p_since        timestamptz,
    p_user_id      uuid,
    p_install_hash text,
    p_subject_hash text
)
returns bigint
language sql
stable
set search_path = public, pg_temp
as $$
    select greatest(
        coalesce((select sum(l.seconds) from usage_ledger l
            where l.kind = 'debit' and (p_bucket is null or l.bucket = p_bucket)
              and (p_since is null or l.created_at >= p_since) and l.user_id = p_user_id), 0),
        coalesce((select sum(l.seconds) from usage_ledger l
            where l.kind = 'debit' and (p_bucket is null or l.bucket = p_bucket)
              and (p_since is null or l.created_at >= p_since) and l.install_hash = p_install_hash), 0),
        coalesce((select sum(l.seconds) from usage_ledger l
            where l.kind = 'debit' and (p_bucket is null or l.bucket = p_bucket)
              and (p_since is null or l.created_at >= p_since) and l.subject_hash = p_subject_hash), 0)
    )::bigint
$$;

create or replace function public.oris_balance(
    p_user_id      uuid,
    p_install_hash text,
    p_welcome      integer,
    p_daily        integer,
    p_plan         integer,
    p_trip         integer,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now             timestamptz := coalesce(p_now, now());
    -- 00:00 UTC of the current day, whatever the session TimeZone is
    v_today           timestamptz := date_trunc('day', v_now at time zone 'UTC') at time zone 'UTC';
    v_ent             entitlements%rowtype;
    v_subject         text;
    v_access          text;
    v_daily_used      bigint;
    v_welcome_used    bigint;
    v_welcome_today   integer;
    v_granted         bigint;
    v_bonus_spent     bigint;
    v_daily_rem       integer;
    v_welcome_rem     integer;
    v_bonus_rem       integer;
    v_used_today      integer;
    v_anchor          timestamp;   -- purchase instant as UTC wall time
    v_now_utc         timestamp;
    v_k               integer;
    v_start           timestamptz;
    v_end             timestamptz;
    v_allowance       integer;
    v_plan_used       bigint;
    v_plan_rem        integer;
begin
    select oris_subject_hash(u.apple_sub) into v_subject from users u where u.id = p_user_id;
    if not found then
        raise exception 'user_not_found';
    end if;
    v_access := oris_access(p_install_hash, v_subject);

    -- used = the largest of: by this user, on this install, by this Apple account
    v_daily_used    := oris_used('daily', v_today, p_user_id, p_install_hash, v_subject);
    v_welcome_used  := oris_used('welcome', null, p_user_id, p_install_hash, v_subject);
    v_welcome_today := oris_used('welcome', v_today, p_user_id, p_install_hash, v_subject);
    v_used_today    := oris_used(null, v_today, p_user_id, p_install_hash, v_subject);

    -- bonus: grants minus bonus debits, per user, never expires
    select coalesce(sum(l.seconds), 0) into v_granted from usage_ledger l
        where l.kind = 'grant' and l.bucket = 'bonus' and l.user_id = p_user_id;
    select coalesce(sum(l.seconds), 0) into v_bonus_spent from usage_ledger l
        where l.kind = 'debit' and l.bucket = 'bonus' and l.user_id = p_user_id;

    v_welcome_rem := greatest(0, p_welcome - v_welcome_used)::integer;
    if v_access <> 'ok' then
        v_welcome_rem := 0;
    end if;
    -- the daily seconds start once the welcome is gone, from the next 00:00 UTC
    v_daily_rem := greatest(0, p_daily - v_daily_used)::integer;
    if v_welcome_rem > 0 or v_welcome_today > 0 or v_access = 'blocked' then
        v_daily_rem := 0;
    end if;
    v_bonus_rem := greatest(0, v_granted - v_bonus_spent)::integer;
    if v_access = 'blocked' then
        v_bonus_rem := 0;
    end if;

    -- the live entitlement: not revoked, and not past expiry or still in grace
    select e.* into v_ent
    from entitlements e
    where e.user_id = p_user_id
      and e.revoked_at is null
      and (e.expires_at > v_now
           or (e.grace_expires_at is not null and e.grace_expires_at > v_now))
    order by case e.plan when 'annual' then 3 when 'monthly' then 2 when 'trip' then 1 else 0 end desc,
             e.expires_at desc,
             e.original_transaction_id collate "C" desc
    limit 1;

    if not found then
        return jsonb_build_object(
            'plan', 'free',
            'entitlement_id', null,
            'period', 'day',
            'period_start', v_today,
            'resets_at', v_today + interval '24 hours',
            'allowance_seconds', case when v_welcome_rem > 0 then p_welcome else p_daily end,
            'plan_remaining', 0,
            'daily_remaining', v_daily_rem,
            'welcome_remaining', v_welcome_rem,
            'bonus_remaining', v_bonus_rem,
            'used_today', v_used_today,
            'welcome_today', v_welcome_today,
            'access', v_access,
            'remaining', v_daily_rem + v_welcome_rem + v_bonus_rem);
    end if;

    -- billing months anchored on the purchase instant, always computed
    -- from the anchor so that Jan 31 gives Feb 28, Mar 31, Apr 30...
    v_anchor  := v_ent.purchase_date at time zone 'UTC';
    v_now_utc := v_now at time zone 'UTC';
    v_k := (extract(year from v_now_utc)::integer - extract(year from v_anchor)::integer) * 12
         + (extract(month from v_now_utc)::integer - extract(month from v_anchor)::integer);
    if v_anchor + make_interval(months => v_k) > v_now_utc then
        v_k := v_k - 1;
    end if;
    v_k := greatest(v_k, 0);
    v_start := (v_anchor + make_interval(months => v_k)) at time zone 'UTC';
    v_end   := (v_anchor + make_interval(months => v_k + 1)) at time zone 'UTC';
    v_allowance := case when v_ent.plan = 'trip' then p_trip else p_plan end;

    -- plan usage is per entitlement, not per user
    select coalesce(sum(l.seconds), 0) into v_plan_used from usage_ledger l
        where l.kind = 'debit' and l.bucket = 'plan'
          and l.entitlement_id = v_ent.original_transaction_id
          and l.created_at >= v_start;
    v_plan_rem := greatest(0, v_allowance - v_plan_used)::integer;

    return jsonb_build_object(
        'plan', v_ent.plan,
        'entitlement_id', v_ent.original_transaction_id,
        'period', 'month',
        'period_start', v_start,
        'resets_at', v_end,
        'allowance_seconds', v_allowance,
        'plan_remaining', v_plan_rem,
        'daily_remaining', v_daily_rem,
        'welcome_remaining', v_welcome_rem,
        'bonus_remaining', v_bonus_rem,
        'used_today', v_used_today,
        'welcome_today', v_welcome_today,
        'access', v_access,
        'remaining', v_plan_rem + v_bonus_rem);
end
$$;

-- As 001, with the new spend order (free: welcome, daily, bonus) and the
-- Apple account written on every row.
create or replace function public.oris_debit(
    p_user_id         uuid,
    p_install_hash    text,
    p_seconds         integer,
    p_idempotency_key text,
    p_welcome         integer,
    p_daily           integer,
    p_plan            integer,
    p_trip            integer,
    p_now             timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now     timestamptz := coalesce(p_now, now());
    v_subject text;
    v_before  jsonb;
    v_order   text[];
    v_bucket  text;
    v_left    integer;
    v_take    integer;
    v_debited integer := 0;
    v_by      jsonb := '{}'::jsonb;
begin
    if p_seconds is null or p_seconds < 0 then
        raise exception 'seconds must be >= 0';
    end if;
    if coalesce(p_idempotency_key, '') = '' then
        raise exception 'idempotency_key required';
    end if;

    select oris_subject_hash(u.apple_sub) into v_subject
        from users u where u.id = p_user_id for no key update;
    if not found then
        raise exception 'user_not_found';
    end if;
    if p_install_hash is not null then
        perform pg_advisory_xact_lock(hashtextextended('oris:install:' || p_install_hash, 0));
    end if;

    if exists (select 1 from usage_ledger l
               where l.kind = 'debit' and l.idempotency_key = p_idempotency_key) then
        select coalesce(jsonb_object_agg(b.bucket, b.s), '{}'::jsonb), coalesce(sum(b.s), 0)::integer
            into v_by, v_debited
        from (select l.bucket, sum(l.seconds)::integer as s
              from usage_ledger l
              where l.kind = 'debit' and l.idempotency_key = p_idempotency_key and l.seconds > 0
              group by l.bucket) b;
        return jsonb_build_object(
            'debited', v_debited,
            'replayed', true,
            'by_bucket', v_by,
            'balance', oris_balance(p_user_id, p_install_hash, p_welcome, p_daily, p_plan, p_trip, v_now));
    end if;

    v_before := oris_balance(p_user_id, p_install_hash, p_welcome, p_daily, p_plan, p_trip, v_now);
    if (v_before ->> 'plan') = 'free' then
        v_order := array['welcome', 'daily', 'bonus'];
    else
        v_order := array['plan', 'bonus'];
    end if;

    v_left := p_seconds;
    foreach v_bucket in array v_order loop
        exit when v_left <= 0;
        v_take := least(v_left, (v_before ->> (v_bucket || '_remaining'))::integer);
        if v_take > 0 then
            insert into usage_ledger
                (user_id, install_hash, kind, bucket, seconds, entitlement_id, idempotency_key, reason, created_at, subject_hash)
            values
                (p_user_id, p_install_hash, 'debit', v_bucket, v_take,
                 case when v_bucket = 'plan' then v_before ->> 'entitlement_id' end,
                 p_idempotency_key, 'interpret', v_now, v_subject);
            v_by := v_by || jsonb_build_object(v_bucket, v_take);
            v_debited := v_debited + v_take;
            v_left := v_left - v_take;
        end if;
    end loop;

    if v_debited = 0 then
        insert into usage_ledger
            (user_id, install_hash, kind, bucket, seconds, entitlement_id, idempotency_key, reason, created_at, subject_hash)
        values
            (p_user_id, p_install_hash, 'debit', v_order[array_upper(v_order, 1)], 0,
             null, p_idempotency_key, 'interpret', v_now, v_subject);
    end if;

    return jsonb_build_object(
        'debited', v_debited,
        'replayed', false,
        'by_bucket', v_by,
        'balance', oris_balance(p_user_id, p_install_hash, p_welcome, p_daily, p_plan, p_trip, v_now));
end
$$;

-- ======================================================= device check results

create or replace function public.oris_install_access(p_install_hash text)
returns jsonb
language sql
stable
set search_path = public, pg_temp
as $$
    select to_jsonb(a.state) from install_access a where a.install_hash = p_install_hash
$$;

create or replace function public.oris_set_install_access(
    p_install_hash text,
    p_state        text,
    p_subject_hash text,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
begin
    insert into install_access (install_hash, state, subject_hash, updated_at)
    values (p_install_hash, p_state, p_subject_hash, coalesce(p_now, now()))
    on conflict (install_hash) do update
        set state = excluded.state, subject_hash = excluded.subject_hash, updated_at = excluded.updated_at
        where install_access.state <> 'blocked';
    return to_jsonb(true);
end
$$;

create or replace function public.oris_subject_had_trial(p_subject_hash text)
returns jsonb
language sql
stable
set search_path = public, pg_temp
as $$
    select to_jsonb(exists (select 1 from install_access a
        where a.subject_hash = p_subject_hash and a.state = 'granted'))
$$;

-- Cut someone off free minutes for good, from the SQL editor:
--   select oris_block_user('<user id>', 'farming free minutes');
-- Blocks their Apple account and every install they used. Paid time still works.
create or replace function public.oris_block_user(
    p_user_id uuid,
    p_reason  text,
    p_now     timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now     timestamptz := coalesce(p_now, now());
    v_subject text;
    v_count   integer;
begin
    select oris_subject_hash(u.apple_sub) into v_subject from users u where u.id = p_user_id;
    if not found then
        raise exception 'user_not_found';
    end if;
    insert into install_access (install_hash, state, subject_hash, note, updated_at)
    select i.install_hash, 'blocked', v_subject, p_reason, v_now
    from (
        select l.install_hash from usage_ledger l
            where l.install_hash is not null and (l.user_id = p_user_id or l.subject_hash = v_subject)
        union
        select t.install_hash from refresh_tokens t where t.user_id = p_user_id
        union
        select a.install_hash from install_access a where a.subject_hash = v_subject
    ) i
    on conflict (install_hash) do update
        set state = 'blocked', subject_hash = excluded.subject_hash, note = excluded.note,
            updated_at = excluded.updated_at;
    get diagnostics v_count = row_count;
    if v_subject is not null then
        insert into blocked_subjects (subject_hash, reason, created_at)
        values (v_subject, p_reason, v_now)
        on conflict (subject_hash) do update set reason = excluded.reason;
        v_count := v_count + 1;
    end if;
    return to_jsonb(v_count);
end
$$;

-- =========================================================== leaving, properly

create or replace function public.oris_add_deletion_reason(
    p_reason           text,
    p_comment          text,
    p_plan             text,
    p_account_age_days integer,
    p_now              timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
begin
    insert into deletion_reasons (reason, comment, plan, account_age_days, created_at)
    values (p_reason, p_comment, p_plan, p_account_age_days, coalesce(p_now, now()));
    return to_jsonb(true);
end
$$;

create or replace function public.oris_save_apple_token(p_user_id uuid, p_refresh_token text)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
begin
    insert into apple_tokens (user_id, refresh_token)
    select u.id, p_refresh_token from users u where u.id = p_user_id
    on conflict (user_id) do update set refresh_token = excluded.refresh_token, updated_at = now();
    return to_jsonb(true);
end
$$;

create or replace function public.oris_apple_token(p_user_id uuid)
returns jsonb
language sql
stable
set search_path = public, pg_temp
as $$
    select to_jsonb(t.refresh_token) from apple_tokens t where t.user_id = p_user_id
$$;

-- ============================================================ lock it down
-- Same as 001: RLS with no policies, nothing for anon/authenticated, the
-- functions callable by the service role only.

alter table public.install_access   enable row level security;
alter table public.blocked_subjects enable row level security;
alter table public.deletion_reasons enable row level security;
alter table public.apple_tokens     enable row level security;

do $$
declare
    v_role text;
    v_tbl  text;
    v_fn   regprocedure;
begin
    foreach v_tbl in array array['install_access', 'blocked_subjects', 'deletion_reasons', 'apple_tokens'] loop
        foreach v_role in array array['anon', 'authenticated'] loop
            if exists (select 1 from pg_roles where rolname = v_role) then
                execute format('revoke all on table public.%I from %I', v_tbl, v_role);
            end if;
        end loop;
        if exists (select 1 from pg_roles where rolname = 'service_role') then
            execute format('grant all on table public.%I to service_role', v_tbl);
        end if;
    end loop;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        execute 'grant usage, select on all sequences in schema public to service_role';
    end if;

    for v_fn in
        select p.oid::regprocedure
        from pg_proc p
        where p.pronamespace = 'public'::regnamespace and p.proname like 'oris\_%'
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
