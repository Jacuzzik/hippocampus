-- Security review 14.13, findings M1 to M4. Paste into Supabase > SQL Editor after 20261124_teams.sql.
-- Safe to run more than once.

-- M1 and M2: count wrong passwords under a row lock, and lock a link for a time instead of for good.
alter table public.shares add column if not exists locked_until timestamptz;
-- Links locked for good by the old function get a fresh count.
update public.shares set failed = 0 where failed >= 10 and locked_until is null;

create or replace function public.open_share(p_id uuid, p_password text)
returns table (title text, body text, expires_at timestamptz)
language plpgsql security definer set search_path = public, extensions as $$
declare
  hit shares%rowtype;
begin
  -- "for update": calls made at once wait for each other, so none reads an old count.
  select * into hit from shares s where s.id = p_id for update;
  if not found or hit.expires_at < now() then raise exception 'this link does not exist or has expired'; end if;
  if hit.locked_until > clock_timestamp() then
    raise exception 'too many wrong passwords; try again in 15 minutes';
  end if;
  if hit.password_hash <> crypt(coalesce(p_password, ''), hit.password_hash) then
    update shares set
      failed = case when shares.failed + 1 >= 10 then 0 else shares.failed + 1 end,
      locked_until = case when shares.failed + 1 >= 10 then clock_timestamp() + interval '15 minutes' end
      where shares.id = p_id;
    return;  -- no rows: wrong password
  end if;
  update shares set failed = 0, locked_until = null where shares.id = p_id;
  return query select hit.title, hit.body, hit.expires_at;
end $$;

grant execute on function public.open_share(uuid, text) to anon, authenticated;

-- M3: owners can remove a member and change the join code; joining is limited to 10 tries an hour.
create table if not exists public.team_join_attempts (
  user_id uuid not null references auth.users (id) on delete cascade,
  at timestamptz not null default now()
);
create index if not exists team_join_attempts_user on public.team_join_attempts (user_id, at);
alter table public.team_join_attempts enable row level security;
revoke all on public.team_join_attempts from anon, authenticated;

-- A wrong code returns no rows instead of raising: an error would undo the record of the try.
create or replace function public.join_team(p_code text)
returns table (id uuid, name text)
language plpgsql security definer set search_path = public as $$
declare
  me uuid := auth.uid();
  found public.teams;
begin
  if me is null then raise exception 'sign in first'; end if;
  -- One join at a time for each person, so calls made at once cannot all pass the count.
  perform pg_advisory_xact_lock(hashtext(me::text));
  delete from public.team_join_attempts a where a.user_id = me and a.at < now() - interval '1 hour';
  if (select count(*) from public.team_join_attempts a where a.user_id = me) >= 10 then
    raise exception 'too many tries; wait an hour';
  end if;
  insert into public.team_join_attempts (user_id) values (me);
  select * into found from public.teams t where t.join_code = lower(trim(p_code));
  if found.id is null then return; end if;
  if (select count(*) from public.team_members m where m.team_id = found.id) >= 50 then
    raise exception 'the team is full (50 people)';
  end if;
  insert into public.team_members (team_id, user_id, email)
    values (found.id, me, coalesce((select u.email from auth.users u where u.id = me), ''))
    on conflict do nothing;
  return query select found.id, found.name;
end $$;

create or replace function public.is_team_owner(p_team uuid)
returns boolean language sql security definer stable set search_path = public as $$
  select exists (select 1 from public.teams where id = p_team and owner = auth.uid());
$$;

create or replace function public.remove_member(p_team uuid, p_user uuid)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_team_owner(p_team) then raise exception 'only the owner can remove a member'; end if;
  delete from public.team_members where team_id = p_team and user_id = p_user and role <> 'owner';
  if not found then raise exception 'that person is not a member who can be removed'; end if;
end $$;

create or replace function public.rotate_join_code(p_team uuid)
returns text language plpgsql security definer set search_path = public, extensions as $$
declare
  fresh text := encode(gen_random_bytes(6), 'hex');
begin
  if not public.is_team_owner(p_team) then raise exception 'only the owner can change the code'; end if;
  update public.teams set join_code = fresh where id = p_team;
  return fresh;
end $$;

revoke all on function public.join_team(text), public.is_team_owner(uuid), public.remove_member(uuid, uuid), public.rotate_join_code(uuid) from public, anon;
grant execute on function public.join_team(text), public.is_team_owner(uuid), public.remove_member(uuid, uuid), public.rotate_join_code(uuid) to authenticated;

-- M4: an item is deleted only by its author or the team's owner, and each row says who changed it last.
alter table public.team_items add column if not exists created_by uuid references auth.users (id) on delete set null;
update public.team_items set created_by = updated_by where created_by is null;

-- Set here, not by the app, so a changed app cannot claim to be someone else or take over an item.
create or replace function public.stamp_team_item()
returns trigger language plpgsql set search_path = public as $$
begin
  if auth.uid() is null then return new; end if;  -- the project owner in the SQL editor
  if tg_op = 'INSERT' then
    new.created_by := auth.uid();
  else
    new.created_by := old.created_by;
    new.team_id := old.team_id;
    new.kind := old.kind;
    new.name := old.name;
  end if;
  new.updated_by := auth.uid();
  new.updated_at := now();
  return new;
end $$;
drop trigger if exists stamp_team_item on public.team_items;
create trigger stamp_team_item before insert or update on public.team_items
  for each row execute function public.stamp_team_item();

drop policy if exists "members use items" on public.team_items;
drop policy if exists "members read items" on public.team_items;
create policy "members read items" on public.team_items for select to authenticated
  using (public.is_team_member(team_id));
drop policy if exists "members add items" on public.team_items;
create policy "members add items" on public.team_items for insert to authenticated
  with check (public.is_team_member(team_id) and updated_by = auth.uid());
drop policy if exists "members change items" on public.team_items;
create policy "members change items" on public.team_items for update to authenticated
  using (public.is_team_member(team_id))
  with check (public.is_team_member(team_id) and updated_by = auth.uid());
drop policy if exists "author or owner deletes items" on public.team_items;
create policy "author or owner deletes items" on public.team_items for delete to authenticated
  using (public.is_team_member(team_id) and (created_by = auth.uid() or public.is_team_owner(team_id)));
