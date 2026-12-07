-- Oris backend schema, v1.
--
-- Paste the whole file into the SQL editor of a NEW, empty Supabase project
-- and run it once. It is safe to run again (tables use IF NOT EXISTS,
-- functions use CREATE OR REPLACE).
--
-- Design notes
--   * Only the backend talks to these tables, with the service-role key.
--     RLS is enabled on every table with NO policies, table privileges are
--     revoked from anon/authenticated, and EXECUTE on every oris_* function
--     is revoked from PUBLIC/anon/authenticated (see the end of the file).
--   * Every function mirrors a method of app/store/memory.py (the reference
--     implementation, which uses app/metering.py). Same spend order, same
--     UTC day boundary, same max(user, install) rule. Change both together.
--   * Every function takes p_now. NULL means "use the database clock";
--     tests pass a fixed instant.
--   * All day/month arithmetic is done in UTC explicitly, so the database
--     TimeZone setting does not matter.
--   * usage_ledger is append-only. A trigger rejects DELETE and any UPDATE
--     other than changing user_id (account deletion / merge).

-- ============================================================== tables

create table if not exists public.users (
    id             uuid primary key default gen_random_uuid(),
    is_anonymous   boolean     not null default true,
    apple_sub      text        unique,
    email          text,
    name           text,
    referral_code  text        not null unique,
    created_at     timestamptz not null default now(),
    updated_at     timestamptz not null default now()
);

-- install_hash = sha256("oris:install:" + lowercase install uuid), computed by
-- the backend. The raw install id is a device credential and is never stored.
create table if not exists public.installs (
    install_hash   text primary key,
    anon_user_id   uuid references public.users (id) on delete set null,
    platform       text,
    app_version    text,
    created_at     timestamptz not null default now(),
    last_seen_at   timestamptz not null default now()
);
create index if not exists installs_anon_user_idx on public.installs (anon_user_id);

-- token_hash = sha256 of the opaque refresh token.
create table if not exists public.refresh_tokens (
    token_hash     text primary key,
    user_id        uuid        not null references public.users (id) on delete cascade,
    install_hash   text        not null,
    family_id      uuid        not null,
    created_at     timestamptz not null default now(),
    expires_at     timestamptz not null,
    used_at        timestamptz,
    revoked_at     timestamptz
);
create index if not exists refresh_tokens_family_idx on public.refresh_tokens (family_id);
create index if not exists refresh_tokens_user_idx on public.refresh_tokens (user_id);

-- One debit request (idempotency key "<stream_id>:<tick>") may take from more
-- than one bucket, so it can write one row per bucket; uniqueness is therefore
-- on (idempotency_key, bucket). plan rows carry the entitlement they were
-- charged to, so a subscription moved between accounts is never refilled.
create table if not exists public.usage_ledger (
    id               bigint generated always as identity primary key,
    user_id          uuid references public.users (id) on delete set null,
    install_hash     text,
    kind             text        not null check (kind in ('debit', 'grant')),
    bucket           text        not null check (bucket in ('daily', 'welcome', 'plan', 'bonus')),
    seconds          integer     not null check (seconds >= 0),
    entitlement_id   text,
    idempotency_key  text        not null,
    reason           text,
    created_at       timestamptz not null default now(),
    constraint usage_ledger_idempotency_key unique (idempotency_key, bucket),
    constraint usage_ledger_grants_are_bonus check (kind = 'debit' or bucket = 'bonus')
);
create index if not exists usage_ledger_user_idx
    on public.usage_ledger (user_id, bucket, created_at);
create index if not exists usage_ledger_install_idx
    on public.usage_ledger (install_hash, bucket, created_at);
create index if not exists usage_ledger_entitlement_idx
    on public.usage_ledger (entitlement_id, created_at) where entitlement_id is not null;

create table if not exists public.entitlements (
    original_transaction_id  text primary key,
    user_id                  uuid references public.users (id) on delete set null,
    product_id               text        not null,
    plan                     text        not null check (plan in ('monthly', 'annual', 'trip')),
    transaction_id           text        not null,
    purchase_date            timestamptz not null,
    expires_at               timestamptz not null,
    revoked_at               timestamptz,
    grace_expires_at         timestamptz,
    auto_renew               boolean     not null default true,
    environment              text,
    created_at               timestamptz not null default now(),
    updated_at               timestamptz not null default now()
);
create index if not exists entitlements_user_idx on public.entitlements (user_id);

create table if not exists public.appstore_notifications (
    notification_uuid        text primary key,
    notification_type        text        not null,
    subtype                  text,
    original_transaction_id  text,
    received_at              timestamptz not null default now()
);

create table if not exists public.sessions (
    id          uuid primary key,
    user_id     uuid        not null references public.users (id) on delete cascade,
    source      text        not null,
    target      text        not null,
    started_at  timestamptz not null,
    seconds     integer     not null default 0 check (seconds >= 0),
    title       text        not null default '',
    turns       jsonb       not null default '[]'::jsonb,
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now()
);
create index if not exists sessions_user_started_idx on public.sessions (user_id, started_at desc);
create index if not exists sessions_user_updated_idx on public.sessions (user_id, updated_at);

-- One claim per user and per install. The install hash stays after the user
-- is deleted, so a reinstall or a new account cannot claim again.
create table if not exists public.referral_claims (
    id                uuid primary key default gen_random_uuid(),
    code              text        not null,
    referrer_user_id  uuid references public.users (id) on delete set null,
    claimer_user_id   uuid unique references public.users (id) on delete set null,
    install_hash      text        not null unique,
    created_at        timestamptz not null default now()
);
create index if not exists referral_claims_referrer_idx on public.referral_claims (referrer_user_id);

create table if not exists public.feedback (
    id          uuid primary key default gen_random_uuid(),
    user_id     uuid        not null references public.users (id) on delete cascade,
    message     text        not null,
    email       text,
    context     jsonb,
    created_at  timestamptz not null default now()
);
create index if not exists feedback_user_idx on public.feedback (user_id, created_at);

-- ====================================================== append-only ledger

create or replace function public.oris_ledger_guard()
returns trigger
language plpgsql
set search_path = public, pg_temp
as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'usage_ledger is append-only';
    end if;
    if (to_jsonb(new) - 'user_id') is distinct from (to_jsonb(old) - 'user_id') then
        raise exception 'usage_ledger is append-only (only user_id may change)';
    end if;
    return new;
end
$$;

drop trigger if exists usage_ledger_guard on public.usage_ledger;
create trigger usage_ledger_guard
    before update or delete on public.usage_ledger
    for each row execute function public.oris_ledger_guard();

-- ================================================================= identity

create or replace function public.oris_new_referral_code()
returns text
language plpgsql
volatile
set search_path = public, pg_temp
as $$
declare
    c_alphabet constant text := 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';  -- no I, O, 0, 1
    v_bytes bytea;
    v_code  text;
begin
    loop
        v_bytes := uuid_send(gen_random_uuid());  -- bytes 0..5 of a v4 uuid are random
        v_code := 'ORIS-';
        for i in 0..5 loop
            v_code := v_code || substr(c_alphabet, (get_byte(v_bytes, i) % 32) + 1, 1);
        end loop;
        exit when not exists (select 1 from users u where u.referral_code = v_code);
    end loop;
    return v_code;
end
$$;

create or replace function public.oris_get_user(p_user_id uuid)
returns jsonb
language sql
stable
set search_path = public, pg_temp
as $$
    select jsonb_build_object(
        'id', u.id,
        'is_anonymous', u.is_anonymous,
        'email', u.email,
        'name', u.name,
        'apple_sub', u.apple_sub,
        'referral_code', u.referral_code,
        'created_at', u.created_at)
    from users u
    where u.id = p_user_id
$$;

-- Create or return the anonymous user for an install.
create or replace function public.oris_device_sign_in(
    p_install_hash text,
    p_platform     text,
    p_app_version  text,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now  timestamptz := coalesce(p_now, now());
    v_anon uuid;
    v_user uuid;
begin
    insert into installs (install_hash, platform, app_version, created_at, last_seen_at)
    values (p_install_hash, p_platform, p_app_version, v_now, v_now)
    on conflict (install_hash) do update
        set last_seen_at = excluded.last_seen_at,
            platform     = coalesce(excluded.platform, installs.platform),
            app_version  = coalesce(excluded.app_version, installs.app_version);

    -- The install row is now locked by this transaction, which serialises
    -- concurrent sign-ins of one install.
    select i.anon_user_id into v_anon
    from installs i where i.install_hash = p_install_hash for update;

    if v_anon is not null then
        select u.id into v_user from users u where u.id = v_anon and u.is_anonymous;
    end if;

    if v_user is null then
        insert into users (is_anonymous, referral_code, created_at, updated_at)
        values (true, oris_new_referral_code(), v_now, v_now)
        returning id into v_user;
        update installs set anon_user_id = v_user where install_hash = p_install_hash;
    end if;

    return oris_get_user(v_user);
end
$$;

-- Sign in with Apple. New Apple user: the install's anonymous user is upgraded
-- in place. Known Apple user: the anonymous user's sessions, bonus seconds and
-- entitlements are merged into it and the anonymous user is deleted (its
-- daily/welcome ledger rows are anonymised by the foreign key).
create or replace function public.oris_apple_sign_in(
    p_install_hash text,
    p_apple_sub    text,
    p_email        text,
    p_name         text,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now           timestamptz := coalesce(p_now, now());
    v_anon          uuid;
    v_existing      uuid;
    v_user          uuid;
    v_dst_has_claim boolean;
begin
    if coalesce(p_apple_sub, '') = '' then
        raise exception 'apple_sub required';
    end if;
    perform pg_advisory_xact_lock(hashtextextended('oris:apple:' || p_apple_sub, 0));

    insert into installs (install_hash, created_at, last_seen_at)
    values (p_install_hash, v_now, v_now)
    on conflict (install_hash) do update set last_seen_at = excluded.last_seen_at;

    select i.anon_user_id into v_anon
    from installs i where i.install_hash = p_install_hash for update;

    if v_anon is not null then
        perform 1 from users u where u.id = v_anon and u.is_anonymous for update;
        if not found then
            v_anon := null;
        end if;
    end if;

    select u.id into v_existing from users u where u.apple_sub = p_apple_sub for update;

    if v_existing is null then
        if v_anon is not null then
            update users
            set is_anonymous = false,
                apple_sub    = p_apple_sub,
                email        = p_email,
                name         = coalesce(p_name, name),
                updated_at   = v_now
            where id = v_anon;
            v_user := v_anon;
        else
            insert into users (is_anonymous, apple_sub, email, name, referral_code, created_at, updated_at)
            values (false, p_apple_sub, p_email, p_name, oris_new_referral_code(), v_now, v_now)
            returning id into v_user;
        end if;
        update installs set anon_user_id = null where install_hash = p_install_hash;
        return oris_get_user(v_user);
    end if;

    if v_anon is not null and v_anon <> v_existing then
        update sessions set user_id = v_existing where user_id = v_anon;
        update usage_ledger set user_id = v_existing
            where user_id = v_anon and bucket in ('bonus', 'plan');
        update entitlements set user_id = v_existing where user_id = v_anon;

        select exists (select 1 from referral_claims c where c.claimer_user_id = v_existing)
            into v_dst_has_claim;
        update referral_claims set referrer_user_id = v_existing where referrer_user_id = v_anon;
        update referral_claims
            set claimer_user_id = case when v_dst_has_claim then null else v_existing end
            where claimer_user_id = v_anon;

        update feedback set user_id = v_existing where user_id = v_anon;
        delete from users where id = v_anon;
    end if;

    update installs set anon_user_id = null where install_hash = p_install_hash;
    update users
    set email      = coalesce(p_email, email),
        name       = coalesce(name, p_name),
        updated_at = v_now
    where id = v_existing;
    return oris_get_user(v_existing);
end
$$;

-- Sessions, refresh tokens and feedback go with the user (ON DELETE CASCADE).
-- Ledger rows, entitlements and referral claims stay with user_id nulled
-- (ON DELETE SET NULL); their install hash is kept, so abuse limits survive.
create or replace function public.oris_delete_user(p_user_id uuid)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
begin
    delete from users where id = p_user_id;
    return to_jsonb(found);
end
$$;

-- =========================================================== refresh tokens

create or replace function public.oris_insert_refresh_token(
    p_token_hash   text,
    p_user_id      uuid,
    p_install_hash text,
    p_family_id    uuid,
    p_expires_at   timestamptz,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now timestamptz := coalesce(p_now, now());
begin
    if not exists (select 1 from users u where u.id = p_user_id) then
        raise exception 'user_not_found';
    end if;
    insert into refresh_tokens (token_hash, user_id, install_hash, family_id, created_at, expires_at)
    values (p_token_hash, p_user_id, p_install_hash, p_family_id, v_now, p_expires_at);
    return to_jsonb(true);
end
$$;

-- Rotation. Presenting a token that was already used revokes its whole family
-- (and that revocation is committed: the function returns, it does not raise).
create or replace function public.oris_rotate_refresh_token(
    p_old_hash       text,
    p_new_hash       text,
    p_new_expires_at timestamptz,
    p_now            timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now timestamptz := coalesce(p_now, now());
    v_row refresh_tokens%rowtype;
begin
    select * into v_row from refresh_tokens t where t.token_hash = p_old_hash for update;
    if not found then
        return jsonb_build_object('status', 'invalid');
    end if;
    if v_row.used_at is not null then
        update refresh_tokens set revoked_at = v_now
            where family_id = v_row.family_id and revoked_at is null;
        return jsonb_build_object('status', 'reused');
    end if;
    if v_row.revoked_at is not null then
        return jsonb_build_object('status', 'revoked');
    end if;
    if v_row.expires_at <= v_now then
        return jsonb_build_object('status', 'expired');
    end if;

    update refresh_tokens set used_at = v_now where token_hash = p_old_hash;
    insert into refresh_tokens (token_hash, user_id, install_hash, family_id, created_at, expires_at)
    values (p_new_hash, v_row.user_id, v_row.install_hash, v_row.family_id, v_now, p_new_expires_at);

    return jsonb_build_object(
        'status', 'ok',
        'user_id', v_row.user_id,
        'install_hash', v_row.install_hash,
        'family_id', v_row.family_id);
end
$$;

create or replace function public.oris_revoke_refresh_family(
    p_family_id uuid,
    p_now       timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
begin
    update refresh_tokens set revoked_at = coalesce(p_now, now())
        where family_id = p_family_id and revoked_at is null;
    return to_jsonb(true);
end
$$;

-- ==================================================================== usage

-- Balance for (user, install) at p_now, from the ledger alone.
-- Mirrors app/metering.py compute_balance().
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
    v_daily_user      bigint;
    v_daily_install   bigint;
    v_welcome_user    bigint;
    v_welcome_install bigint;
    v_today_user      bigint;
    v_today_install   bigint;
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
    if not exists (select 1 from users u where u.id = p_user_id) then
        raise exception 'user_not_found';
    end if;

    -- daily: debits since 00:00 UTC, by user and by install; the larger wins
    select coalesce(sum(l.seconds), 0) into v_daily_user from usage_ledger l
        where l.kind = 'debit' and l.bucket = 'daily'
          and l.user_id = p_user_id and l.created_at >= v_today;
    select coalesce(sum(l.seconds), 0) into v_daily_install from usage_ledger l
        where l.kind = 'debit' and l.bucket = 'daily'
          and l.install_hash = p_install_hash and l.created_at >= v_today;

    -- welcome: all-time debits, by user and by install; the larger wins
    select coalesce(sum(l.seconds), 0) into v_welcome_user from usage_ledger l
        where l.kind = 'debit' and l.bucket = 'welcome' and l.user_id = p_user_id;
    select coalesce(sum(l.seconds), 0) into v_welcome_install from usage_ledger l
        where l.kind = 'debit' and l.bucket = 'welcome' and l.install_hash = p_install_hash;

    -- bonus: grants minus bonus debits, per user, never expires
    select coalesce(sum(l.seconds), 0) into v_granted from usage_ledger l
        where l.kind = 'grant' and l.bucket = 'bonus' and l.user_id = p_user_id;
    select coalesce(sum(l.seconds), 0) into v_bonus_spent from usage_ledger l
        where l.kind = 'debit' and l.bucket = 'bonus' and l.user_id = p_user_id;

    -- everything debited today (all buckets), same max rule
    select coalesce(sum(l.seconds), 0) into v_today_user from usage_ledger l
        where l.kind = 'debit' and l.user_id = p_user_id and l.created_at >= v_today;
    select coalesce(sum(l.seconds), 0) into v_today_install from usage_ledger l
        where l.kind = 'debit' and l.install_hash = p_install_hash and l.created_at >= v_today;

    v_daily_rem   := greatest(0, p_daily - greatest(v_daily_user, v_daily_install))::integer;
    v_welcome_rem := greatest(0, p_welcome - greatest(v_welcome_user, v_welcome_install))::integer;
    v_bonus_rem   := greatest(0, v_granted - v_bonus_spent)::integer;
    v_used_today  := greatest(v_today_user, v_today_install)::integer;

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
            'allowance_seconds', p_daily,
            'plan_remaining', 0,
            'daily_remaining', v_daily_rem,
            'welcome_remaining', v_welcome_rem,
            'bonus_remaining', v_bonus_rem,
            'used_today', v_used_today,
            'remaining', v_daily_rem + v_welcome_rem + v_bonus_rem);
    end if;

    if v_ent.plan = 'trip' then
        -- 7-day blocks (604800 s) from the purchase instant
        v_k := greatest(0, floor(extract(epoch from (v_now - v_ent.purchase_date)) / 604800))::integer;
        v_start := v_ent.purchase_date + make_interval(secs => v_k * 604800.0);
        v_end   := v_start + make_interval(secs => 604800.0);
        v_allowance := p_trip;
    else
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
        v_allowance := p_plan;
    end if;

    -- plan usage is per entitlement, not per user
    select coalesce(sum(l.seconds), 0) into v_plan_used from usage_ledger l
        where l.kind = 'debit' and l.bucket = 'plan'
          and l.entitlement_id = v_ent.original_transaction_id
          and l.created_at >= v_start;
    v_plan_rem := greatest(0, v_allowance - v_plan_used)::integer;

    return jsonb_build_object(
        'plan', v_ent.plan,
        'entitlement_id', v_ent.original_transaction_id,
        'period', case when v_ent.plan = 'trip' then 'week' else 'month' end,
        'period_start', v_start,
        'resets_at', v_end,
        'allowance_seconds', v_allowance,
        'plan_remaining', v_plan_rem,
        'daily_remaining', v_daily_rem,
        'welcome_remaining', v_welcome_rem,
        'bonus_remaining', v_bonus_rem,
        'used_today', v_used_today,
        'remaining', v_plan_rem + v_bonus_rem);
end
$$;

-- Atomic debit. Locks the user row (and the install, for the per-install
-- rule), recomputes the balance, takes up to p_seconds in spend order
-- (free: daily, welcome, bonus; paid: plan, bonus), writes one ledger row per
-- bucket touched, and returns what was taken plus the new balance.
-- A repeated idempotency key changes nothing and returns the original charge.
-- A debit that can take nothing writes a 0-second row so the key is spent.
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

    perform 1 from users u where u.id = p_user_id for no key update;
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
        v_order := array['daily', 'welcome', 'bonus'];
    else
        v_order := array['plan', 'bonus'];
    end if;

    v_left := p_seconds;
    foreach v_bucket in array v_order loop
        exit when v_left <= 0;
        v_take := least(v_left, (v_before ->> (v_bucket || '_remaining'))::integer);
        if v_take > 0 then
            insert into usage_ledger
                (user_id, install_hash, kind, bucket, seconds, entitlement_id, idempotency_key, reason, created_at)
            values
                (p_user_id, p_install_hash, 'debit', v_bucket, v_take,
                 case when v_bucket = 'plan' then v_before ->> 'entitlement_id' end,
                 p_idempotency_key, 'interpret', v_now);
            v_by := v_by || jsonb_build_object(v_bucket, v_take);
            v_debited := v_debited + v_take;
            v_left := v_left - v_take;
        end if;
    end loop;

    if v_debited = 0 then
        insert into usage_ledger
            (user_id, install_hash, kind, bucket, seconds, entitlement_id, idempotency_key, reason, created_at)
        values
            (p_user_id, p_install_hash, 'debit', v_order[array_upper(v_order, 1)], 0,
             null, p_idempotency_key, 'interpret', v_now);
    end if;

    return jsonb_build_object(
        'debited', v_debited,
        'replayed', false,
        'by_bucket', v_by,
        'balance', oris_balance(p_user_id, p_install_hash, p_welcome, p_daily, p_plan, p_trip, v_now));
end
$$;

-- Add bonus seconds (referrals, packs). false when the key was already granted.
create or replace function public.oris_grant_bonus(
    p_user_id         uuid,
    p_seconds         integer,
    p_idempotency_key text,
    p_reason          text,
    p_now             timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now timestamptz := coalesce(p_now, now());
begin
    if p_seconds is null or p_seconds <= 0 then
        raise exception 'seconds must be > 0';
    end if;
    perform 1 from users u where u.id = p_user_id for no key update;
    if not found then
        raise exception 'user_not_found';
    end if;
    if exists (select 1 from usage_ledger l
               where l.kind = 'grant' and l.idempotency_key = p_idempotency_key) then
        return to_jsonb(false);
    end if;
    insert into usage_ledger (user_id, install_hash, kind, bucket, seconds, idempotency_key, reason, created_at)
    values (p_user_id, null, 'grant', 'bonus', p_seconds, p_idempotency_key, p_reason, v_now);
    return to_jsonb(true);
end
$$;

-- ============================================================= entitlements

-- Upsert the entitlement for one verified App Store transaction.
--   p_tx            see TransactionUpdate.to_json() in app/models.py
--   p_user_id       set by verify/restore: the entitlement moves to this user
--   p_notification  {uuid, type, subtype}: recorded first; a repeated uuid
--                   returns {"status": "duplicate"} and changes nothing
create or replace function public.oris_apply_transaction(
    p_tx           jsonb,
    p_user_id      uuid default null,
    p_notification jsonb default null,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now        timestamptz := coalesce(p_now, now());
    v_otid       text        := p_tx ->> 'original_transaction_id';
    v_purchase   timestamptz := (p_tx ->> 'purchase_date')::timestamptz;
    v_expires    timestamptz := (p_tx ->> 'expires_at')::timestamptz;
    v_revoked    timestamptz := (p_tx ->> 'revoked_at')::timestamptz;
    v_grace      timestamptz := (p_tx ->> 'grace_expires_at')::timestamptz;
    v_grace_mode text        := coalesce(p_tx ->> 'grace_mode', 'keep');
    v_auto       boolean     := (p_tx ->> 'auto_renew')::boolean;
    v_cap        boolean     := coalesce((p_tx ->> 'cap_expiry')::boolean, false);
    v_token_user uuid;
    v_row        entitlements%rowtype;
    v_count      integer;
begin
    if coalesce(v_otid, '') = '' or v_purchase is null or v_expires is null then
        raise exception 'invalid transaction';
    end if;
    if p_user_id is not null then
        perform 1 from users u where u.id = p_user_id for no key update;
        if not found then
            raise exception 'user_not_found';
        end if;
    end if;
    -- one writer per subscription at a time
    perform pg_advisory_xact_lock(hashtextextended('oris:otid:' || v_otid, 0));

    if p_notification is not null then
        insert into appstore_notifications
            (notification_uuid, notification_type, subtype, original_transaction_id, received_at)
        values
            (p_notification ->> 'uuid', p_notification ->> 'type', p_notification ->> 'subtype', v_otid, v_now)
        on conflict (notification_uuid) do nothing;
        get diagnostics v_count = row_count;
        if v_count = 0 then
            return jsonb_build_object('status', 'duplicate');
        end if;
    end if;

    -- appAccountToken is the Oris user id the app passed to StoreKit
    if (p_tx ->> 'app_account_token') is not null then
        select u.id into v_token_user from users u
            where u.id::text = lower(p_tx ->> 'app_account_token');
    end if;

    select * into v_row from entitlements e where e.original_transaction_id = v_otid for update;
    if not found then
        insert into entitlements
            (original_transaction_id, user_id, product_id, plan, transaction_id, purchase_date,
             expires_at, revoked_at, grace_expires_at, auto_renew, environment, created_at, updated_at)
        values
            (v_otid,
             coalesce(p_user_id, v_token_user),
             p_tx ->> 'product_id',
             p_tx ->> 'plan',
             p_tx ->> 'transaction_id',
             v_purchase,
             case when v_cap and v_expires > v_now then v_now else v_expires end,
             v_revoked,
             case when v_grace_mode = 'set' then v_grace end,
             coalesce(v_auto, true),
             p_tx ->> 'environment',
             v_now, v_now);
        return jsonb_build_object('status', 'applied');
    end if;

    -- a later (or the same) billing period replaces the stored one;
    -- a refund of an older period does not touch the current one
    if v_purchase >= v_row.purchase_date then
        v_row.product_id     := p_tx ->> 'product_id';
        v_row.plan           := p_tx ->> 'plan';
        v_row.transaction_id := p_tx ->> 'transaction_id';
        v_row.purchase_date  := v_purchase;
        v_row.expires_at     := v_expires;
        v_row.revoked_at     := v_revoked;
        v_row.environment    := p_tx ->> 'environment';
    end if;
    if v_auto is not null then
        v_row.auto_renew := v_auto;
    end if;
    if v_grace_mode = 'set' then
        v_row.grace_expires_at := v_grace;
    elsif v_grace_mode = 'clear' then
        v_row.grace_expires_at := null;
    end if;
    if v_cap and v_row.expires_at > v_now then
        v_row.expires_at := v_now;
    end if;
    if p_user_id is not null then
        v_row.user_id := p_user_id;
    elsif v_row.user_id is null and v_token_user is not null then
        v_row.user_id := v_token_user;
    end if;

    update entitlements e
    set user_id          = v_row.user_id,
        product_id       = v_row.product_id,
        plan             = v_row.plan,
        transaction_id   = v_row.transaction_id,
        purchase_date    = v_row.purchase_date,
        expires_at       = v_row.expires_at,
        revoked_at       = v_row.revoked_at,
        grace_expires_at = v_row.grace_expires_at,
        auto_renew       = v_row.auto_renew,
        environment      = v_row.environment,
        updated_at       = v_now
    where e.original_transaction_id = v_otid;
    return jsonb_build_object('status', 'applied');
end
$$;

-- Remember a notification that needs no entitlement change. false if seen before.
create or replace function public.oris_record_notification(
    p_notification jsonb,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_count integer;
begin
    insert into appstore_notifications (notification_uuid, notification_type, subtype, received_at)
    values (p_notification ->> 'uuid', p_notification ->> 'type', p_notification ->> 'subtype',
            coalesce(p_now, now()))
    on conflict (notification_uuid) do nothing;
    get diagnostics v_count = row_count;
    return to_jsonb(v_count > 0);
end
$$;

create or replace function public.oris_list_entitlements(p_user_id uuid)
returns jsonb
language sql
stable
set search_path = public, pg_temp
as $$
    select coalesce(jsonb_agg(jsonb_build_object(
        'original_transaction_id', e.original_transaction_id,
        'user_id', e.user_id,
        'product_id', e.product_id,
        'plan', e.plan,
        'transaction_id', e.transaction_id,
        'purchase_date', e.purchase_date,
        'expires_at', e.expires_at,
        'revoked_at', e.revoked_at,
        'grace_expires_at', e.grace_expires_at,
        'auto_renew', e.auto_renew,
        'environment', e.environment,
        'updated_at', e.updated_at)), '[]'::jsonb)
    from entitlements e
    where e.user_id = p_user_id
$$;

-- ================================================================= sessions

create or replace function public.oris_list_sessions(
    p_user_id uuid,
    p_since   timestamptz default null
)
returns jsonb
language sql
stable
set search_path = public, pg_temp
as $$
    select coalesce(jsonb_agg(x.j order by x.started_at desc, x.id desc), '[]'::jsonb)
    from (
        select s.started_at, s.id,
               jsonb_build_object(
                   'id', s.id,
                   'source', s.source,
                   'target', s.target,
                   'started_at', s.started_at,
                   'seconds', s.seconds,
                   'title', s.title,
                   'turns', s.turns) as j
        from sessions s
        where s.user_id = p_user_id
          and (p_since is null or s.updated_at > p_since)
        order by s.started_at desc, s.id desc
        limit 500
    ) x
$$;

-- Upsert, owner only. {"status": "forbidden"} when the id belongs to someone else.
create or replace function public.oris_upsert_session(
    p_user_id uuid,
    p_session jsonb,
    p_now     timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now   timestamptz := coalesce(p_now, now());
    v_count integer;
begin
    if not exists (select 1 from users u where u.id = p_user_id) then
        raise exception 'user_not_found';
    end if;
    insert into sessions (id, user_id, source, target, started_at, seconds, title, turns, created_at, updated_at)
    values (
        (p_session ->> 'id')::uuid,
        p_user_id,
        p_session ->> 'source',
        p_session ->> 'target',
        (p_session ->> 'started_at')::timestamptz,
        coalesce((p_session ->> 'seconds')::integer, 0),
        coalesce(p_session ->> 'title', ''),
        coalesce(p_session -> 'turns', '[]'::jsonb),
        v_now, v_now)
    on conflict (id) do update
        set source     = excluded.source,
            target     = excluded.target,
            started_at = excluded.started_at,
            seconds    = excluded.seconds,
            title      = excluded.title,
            turns      = excluded.turns,
            updated_at = excluded.updated_at
        where sessions.user_id = p_user_id;
    get diagnostics v_count = row_count;
    if v_count = 0 then
        return jsonb_build_object('status', 'forbidden');
    end if;
    return jsonb_build_object('status', 'ok');
end
$$;

create or replace function public.oris_delete_session(p_user_id uuid, p_session_id uuid)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
begin
    delete from sessions s where s.id = p_session_id and s.user_id = p_user_id;
    return to_jsonb(found);
end
$$;

create or replace function public.oris_delete_all_sessions(p_user_id uuid)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
begin
    delete from sessions s where s.user_id = p_user_id;
    return to_jsonb(true);
end
$$;

-- ================================================================ referrals

create or replace function public.oris_referral_summary(
    p_user_id      uuid,
    p_install_hash text,
    p_window_days  integer,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now     timestamptz := coalesce(p_now, now());
    v_user    users%rowtype;
    v_first   timestamptz;
    v_install timestamptz;
    v_claimed integer;
    v_has     boolean;
begin
    select * into v_user from users u where u.id = p_user_id;
    if not found then
        raise exception 'user_not_found';
    end if;
    select count(*) into v_claimed from referral_claims c where c.referrer_user_id = p_user_id;
    select exists (select 1 from referral_claims c
                   where c.claimer_user_id = p_user_id or c.install_hash = p_install_hash)
        into v_has;
    -- "first use" = the earlier of the account's and the install's first sight
    v_first := v_user.created_at;
    select i.created_at into v_install from installs i where i.install_hash = p_install_hash;
    if v_install is not null and v_install < v_first then
        v_first := v_install;
    end if;
    return jsonb_build_object(
        'code', v_user.referral_code,
        'claimed', v_claimed,
        'can_claim', (not v_has) and v_now <= v_first + p_window_days * interval '24 hours');
end
$$;

-- Claim a referral code: both people get p_bonus bonus seconds.
-- One claim per user and per install, never your own code, only within
-- p_window_days of first use.
create or replace function public.oris_claim_referral(
    p_user_id      uuid,
    p_install_hash text,
    p_code         text,
    p_bonus        integer,
    p_window_days  integer,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now      timestamptz := coalesce(p_now, now());
    v_code     text := upper(btrim(coalesce(p_code, '')));
    v_user     users%rowtype;
    v_referrer uuid;
    v_first    timestamptz;
    v_install  timestamptz;
    v_claim    uuid := gen_random_uuid();
begin
    select * into v_user from users u where u.id = p_user_id for no key update;
    if not found then
        raise exception 'user_not_found';
    end if;
    perform pg_advisory_xact_lock(hashtextextended('oris:install:' || p_install_hash, 0));

    select u.id into v_referrer from users u where u.referral_code = v_code;
    if v_referrer is null then
        return jsonb_build_object('status', 'invalid_code');
    end if;
    if v_referrer = p_user_id then
        return jsonb_build_object('status', 'own_code');
    end if;
    if exists (select 1 from referral_claims c
               where c.claimer_user_id = p_user_id or c.install_hash = p_install_hash) then
        return jsonb_build_object('status', 'already_claimed');
    end if;

    v_first := v_user.created_at;
    select i.created_at into v_install from installs i where i.install_hash = p_install_hash;
    if v_install is not null and v_install < v_first then
        v_first := v_install;
    end if;
    if v_now > v_first + p_window_days * interval '24 hours' then
        return jsonb_build_object('status', 'window_closed');
    end if;

    begin
        insert into referral_claims (id, code, referrer_user_id, claimer_user_id, install_hash, created_at)
        values (v_claim, v_code, v_referrer, p_user_id, p_install_hash, v_now);
    exception when unique_violation then
        return jsonb_build_object('status', 'already_claimed');
    end;

    insert into usage_ledger (user_id, install_hash, kind, bucket, seconds, idempotency_key, reason, created_at)
    values
        (p_user_id, p_install_hash, 'grant', 'bonus', p_bonus,
         'referral:' || v_claim || ':claimer', 'referral', v_now),
        (v_referrer, null, 'grant', 'bonus', p_bonus,
         'referral:' || v_claim || ':referrer', 'referral', v_now);

    return jsonb_build_object('status', 'ok');
end
$$;

-- ================================================================= feedback

-- false when the user already sent p_max_per_day messages today (UTC day).
create or replace function public.oris_add_feedback(
    p_user_id     uuid,
    p_message     text,
    p_email       text,
    p_context     jsonb,
    p_max_per_day integer,
    p_now         timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now   timestamptz := coalesce(p_now, now());
    v_today timestamptz := date_trunc('day', v_now at time zone 'UTC') at time zone 'UTC';
    v_sent  integer;
begin
    perform 1 from users u where u.id = p_user_id for no key update;
    if not found then
        raise exception 'user_not_found';
    end if;
    select count(*) into v_sent from feedback f
        where f.user_id = p_user_id and f.created_at >= v_today;
    if v_sent >= p_max_per_day then
        return to_jsonb(false);
    end if;
    insert into feedback (user_id, message, email, context, created_at)
    values (p_user_id, p_message, p_email, p_context, v_now);
    return to_jsonb(true);
end
$$;

-- ============================================================ lock it down

alter table public.users                  enable row level security;
alter table public.installs               enable row level security;
alter table public.refresh_tokens         enable row level security;
alter table public.usage_ledger           enable row level security;
alter table public.entitlements           enable row level security;
alter table public.appstore_notifications enable row level security;
alter table public.sessions               enable row level security;
alter table public.referral_claims        enable row level security;
alter table public.feedback               enable row level security;
-- No policies on purpose: anon and authenticated can read and write nothing.
-- The service role bypasses RLS.

-- Belt and braces: take table privileges away from the public API roles and
-- make the oris_* functions callable by the service role only. (Supabase's
-- default privileges would otherwise let anon/authenticated call them through
-- /rest/v1/rpc; they run as SECURITY INVOKER, so RLS would still stop them.)
do $$
declare
    v_role text;
    v_tbl  text;
    v_fn   regprocedure;
begin
    foreach v_tbl in array array[
        'users', 'installs', 'refresh_tokens', 'usage_ledger', 'entitlements',
        'appstore_notifications', 'sessions', 'referral_claims', 'feedback'
    ] loop
        foreach v_role in array array['anon', 'authenticated'] loop
            if exists (select 1 from pg_roles where rolname = v_role) then
                execute format('revoke all on table public.%I from %I', v_tbl, v_role);
            end if;
        end loop;
        -- Supabase grants these by default; stated here so the migration
        -- does not depend on project defaults.
        if exists (select 1 from pg_roles where rolname = 'service_role') then
            execute format('grant all on table public.%I to service_role', v_tbl);
        end if;
    end loop;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        -- usage_ledger.id is an identity column backed by a sequence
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
