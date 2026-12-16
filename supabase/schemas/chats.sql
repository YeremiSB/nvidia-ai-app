-- BAST AI — Esquema de cuentas (Supabase / PostgreSQL)
-- Ejecutar en: Supabase Dashboard -> SQL Editor -> New query -> Run
-- La app local (SQLite) sigue siendo la fuente en el dispositivo;
-- esta tabla espeja los chats por usuario para sincronizar entre dispositivos.

create table if not exists public.chats (
  id text primary key,                     -- mismo uuid que usa la app local
  user_id uuid not null references auth.users (id) on delete cascade,
  titulo text not null default 'Nueva conversación',
  fecha_creacion timestamptz not null default now(),
  fecha_actualizacion timestamptz not null default now(),
  mensajes jsonb not null default '[]'::jsonb,  -- [{rol, texto, fecha}, ...]
  actualizado_en timestamptz not null default now()
);

create index if not exists chats_user_idx on public.chats (user_id, fecha_actualizacion desc);

-- La clave de NVIDIA NO se guarda aqui: sigue solo en el dispositivo.

alter table public.chats enable row level security;

-- Cada usuario solo puede ver/crear/editar/borrar SUS chats (RLS).
drop policy if exists "chats propios select" on public.chats;
create policy "chats propios select" on public.chats
  for select using (auth.uid() = user_id);

drop policy if exists "chats propios insert" on public.chats;
create policy "chats propios insert" on public.chats
  for insert with check (auth.uid() = user_id);

drop policy if exists "chats propios update" on public.chats;
create policy "chats propios update" on public.chats
  for update using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "chats propios delete" on public.chats;
create policy "chats propios delete" on public.chats
  for delete using (auth.uid() = user_id);
