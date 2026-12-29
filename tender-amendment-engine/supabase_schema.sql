-- TenderDelta shared cloud workspace storage for Supabase Postgres
-- Run once in the Supabase SQL Editor, then set SUPABASE_URL and
-- SUPABASE_SERVICE_ROLE_KEY in your Vercel Project Environment Variables.

create table if not exists public.tenderdelta_workspaces (
  tender_id text primary key,
  filename text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  payload jsonb not null
);

create index if not exists idx_tenderdelta_workspaces_created_at
  on public.tenderdelta_workspaces (created_at desc);

alter table public.tenderdelta_workspaces enable row level security;

-- Intentionally no anon/public policies: all reads and writes go through the
-- server-side Vercel function (api/workspaces.py) using SUPABASE_SERVICE_ROLE_KEY.
