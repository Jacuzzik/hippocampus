-- Share links on Storage (14.04). A private bucket: each user writes and reads only the files in their own folder
-- (the first part of the path is the user's id). Links are signed URLs that expire, so no public access is given.
-- The app never applies this file; the project owner runs it once in the Supabase SQL editor.

insert into storage.buckets (id, name, public, file_size_limit)
values ('shared-notes', 'shared-notes', false, 5242880)  -- 5 MB per note
on conflict (id) do nothing;

drop policy if exists "shared notes: owner adds files" on storage.objects;
create policy "shared notes: owner adds files"
  on storage.objects for insert to authenticated
  with check (bucket_id = 'shared-notes' and (storage.foldername(name))[1] = auth.uid()::text);

drop policy if exists "shared notes: owner reads files" on storage.objects;
create policy "shared notes: owner reads files"
  on storage.objects for select to authenticated
  using (bucket_id = 'shared-notes' and (storage.foldername(name))[1] = auth.uid()::text);

drop policy if exists "shared notes: owner deletes files" on storage.objects;
create policy "shared notes: owner deletes files"
  on storage.objects for delete to authenticated
  using (bucket_id = 'shared-notes' and (storage.foldername(name))[1] = auth.uid()::text);
