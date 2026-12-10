-- Promo codes, set by hand.
--
-- Add a row to promo_codes in the Supabase table editor and the code works
-- at once. What a code gives is whatever its row says:
--
--   bonus_seconds  extra interpreting time, added to the person's bonus
--                  (never expires, spent after everything else)
--   plan + plan_days
--                  the plan itself (monthly | annual | trip) for that many
--                  days, with no purchase: the paywall is bypassed and the
--                  plan's monthly hours apply
--
-- A code may give either or both. Limits, all optional:
--
--   max_redemptions  how many people in total may use it (null = no limit)
--   expires_at       last moment it can be redeemed (null = never)
--   active           set false to switch a code off without deleting it
--
-- One person redeems a given code once: by account, and by install, so
-- deleting the account and signing up again does not reset it.
--
-- Examples:
--   insert into promo_codes (code, bonus_seconds, note)
--   values ('WELCOME60', 3600, 'an extra hour');
--
--   insert into promo_codes (code, plan, plan_days, max_redemptions, note)
--   values ('PRESS2027', 'annual', 365, 25, 'a free year for press');
--
-- To take a plan back: set revoked_at on the row in entitlements whose
-- original_transaction_id starts with 'promo:'.

create table if not exists public.promo_codes (
    code             text primary key check (code = upper(code) and code ~ '^[A-Z0-9]{3,32}$'),
    bonus_seconds    integer     not null default 0 check (bonus_seconds >= 0),
    plan             text        check (plan in ('monthly', 'annual', 'trip')),
    plan_days        integer     check (plan_days > 0),
    max_redemptions  integer     check (max_redemptions > 0),
    expires_at       timestamptz,
    active           boolean     not null default true,
    note             text,
    created_at       timestamptz not null default now(),
    check ((plan is null) = (plan_days is null)),
    check (bonus_seconds > 0 or plan is not null)
);

create table if not exists public.promo_redemptions (
    id            bigint generated always as identity primary key,
    code          text        not null references public.promo_codes (code) on update cascade,
    user_id       uuid        references public.users (id) on delete set null,
    install_hash  text        not null,
    created_at    timestamptz not null default now(),
    unique (code, install_hash)
);
create unique index if not exists promo_redemptions_user_idx
    on public.promo_redemptions (code, user_id) where user_id is not null;

alter table public.promo_codes       enable row level security;
alter table public.promo_redemptions enable row level security;

create or replace function public.oris_redeem_promo(
    p_user_id      uuid,
    p_install_hash text,
    p_code         text,
    p_now          timestamptz default null
)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_now   timestamptz := coalesce(p_now, now());
    v_code  text := upper(regexp_replace(coalesce(p_code, ''), '[^A-Za-z0-9]', '', 'g'));
    v_promo promo_codes%rowtype;
    v_used  integer;
    v_ends  timestamptz;
    v_id    text;
begin
    perform 1 from users u where u.id = p_user_id for no key update;
    if not found then
        raise exception 'user_not_found';
    end if;

    -- one redemption of a code at a time, so the total can't be overrun
    select * into v_promo from promo_codes c where c.code = v_code for update;
    if not found or not v_promo.active then
        return jsonb_build_object('status', 'invalid_code');
    end if;
    if v_promo.expires_at is not null and v_now >= v_promo.expires_at then
        return jsonb_build_object('status', 'expired');
    end if;
    if exists (select 1 from promo_redemptions r
               where r.code = v_code and (r.user_id = p_user_id or r.install_hash = p_install_hash)) then
        return jsonb_build_object('status', 'already_redeemed');
    end if;
    select count(*) into v_used from promo_redemptions r where r.code = v_code;
    if v_promo.max_redemptions is not null and v_used >= v_promo.max_redemptions then
        return jsonb_build_object('status', 'used_up');
    end if;

    begin
        insert into promo_redemptions (code, user_id, install_hash, created_at)
        values (v_code, p_user_id, p_install_hash, v_now);
    exception when unique_violation then
        return jsonb_build_object('status', 'already_redeemed');
    end;

    if v_promo.bonus_seconds > 0 then
        insert into usage_ledger (user_id, install_hash, kind, bucket, seconds, idempotency_key, reason, created_at)
        values (p_user_id, p_install_hash, 'grant', 'bonus', v_promo.bonus_seconds,
                'promo:' || v_code || ':' || p_user_id, 'promo', v_now);
    end if;

    if v_promo.plan is not null then
        v_id   := 'promo:' || v_code || ':' || p_user_id;
        v_ends := v_now + v_promo.plan_days * interval '24 hours';
        insert into entitlements (original_transaction_id, user_id, product_id, plan, transaction_id,
                                  purchase_date, expires_at, auto_renew, environment, created_at, updated_at)
        values (v_id, p_user_id, 'promo', v_promo.plan, v_id, v_now, v_ends, false, 'Promo', v_now, v_now);
    end if;

    return jsonb_build_object(
        'status', 'ok',
        'bonus_seconds', v_promo.bonus_seconds,
        'plan', v_promo.plan,
        'plan_days', v_promo.plan_days,
        'plan_expires_at', v_ends
    );
end
$$;

-- Lock the new tables and function to the server, like everything else.
do $$
declare
    v_role text;
    v_tbl  text;
begin
    foreach v_tbl in array array['promo_codes', 'promo_redemptions'] loop
        foreach v_role in array array['anon', 'authenticated'] loop
            if exists (select 1 from pg_roles where rolname = v_role) then
                execute format('revoke all on table public.%I from %I', v_tbl, v_role);
            end if;
        end loop;
        if exists (select 1 from pg_roles where rolname = 'service_role') then
            execute format('grant all on table public.%I to service_role', v_tbl);
        end if;
    end loop;
    revoke all on function public.oris_redeem_promo(uuid, text, text, timestamptz) from public;
    foreach v_role in array array['anon', 'authenticated'] loop
        if exists (select 1 from pg_roles where rolname = v_role) then
            execute format('revoke all on function public.oris_redeem_promo(uuid, text, text, timestamptz) from %I', v_role);
        end if;
    end loop;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        grant execute on function public.oris_redeem_promo(uuid, text, text, timestamptz) to service_role;
        grant usage, select on all sequences in schema public to service_role;
    end if;
end
$$;

notify pgrst, 'reload schema';
