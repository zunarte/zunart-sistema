-- Cópia fiel de claude/sistema-v2/schema.sql (o SQL rodado na instalação), sem o bloco de e-mails reais.
create table if not exists public.equipe (
  email      text primary key,
  nome       text,
  papel      text not null default 'equipe' check (papel in ('admin','equipe')),
  ativo      boolean not null default true,
  criado_em  timestamptz not null default now()
);
create table if not exists public.dados (
  tabela          text not null,
  id              text not null,
  dados           jsonb not null default '{}'::jsonb,
  atualizado_em   timestamptz not null default now(),
  atualizado_por  text,
  primary key (tabela, id)
);
create index if not exists dados_tabela_idx on public.dados (tabela);
create table if not exists public.comprovantes (
  id          text primary key,
  imagem      text not null,
  criado_em   timestamptz not null default now(),
  criado_por  text
);
create table if not exists public.log (
  id      bigint generated always as identity primary key,
  quando  timestamptz not null default now(),
  quem    text,
  acao    text,
  tabela  text,
  ref     text,
  resumo  text
);
create or replace function public.meu_email() returns text
language sql stable as $$ select lower(coalesce(auth.jwt() ->> 'email','')) $$;
create or replace function public.sou_membro() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.equipe where lower(email) = public.meu_email() and ativo)
$$;
create or replace function public.sou_admin() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.equipe where lower(email) = public.meu_email() and ativo and papel = 'admin')
$$;
create or replace function public.tabela_restrita(t text) returns boolean
language sql immutable as $$ select t in ('gastos','parceiros','parcPag') $$;
alter table public.equipe       enable row level security;
alter table public.dados        enable row level security;
alter table public.comprovantes enable row level security;
alter table public.log          enable row level security;
drop policy if exists equipe_ler   on public.equipe;
drop policy if exists equipe_admin on public.equipe;
create policy equipe_ler   on public.equipe for select to authenticated using (public.sou_membro());
create policy equipe_admin on public.equipe for all    to authenticated using (public.sou_admin()) with check (public.sou_admin());
drop policy if exists dados_ler     on public.dados;
drop policy if exists dados_inserir on public.dados;
drop policy if exists dados_editar  on public.dados;
drop policy if exists dados_apagar  on public.dados;
create policy dados_ler on public.dados for select to authenticated
  using (public.sou_membro() and (not public.tabela_restrita(tabela) or public.sou_admin()));
create policy dados_inserir on public.dados for insert to authenticated
  with check (public.sou_membro() and ((not public.tabela_restrita(tabela) and tabela <> 'config') or public.sou_admin()));
create policy dados_editar on public.dados for update to authenticated
  using (public.sou_membro() and ((not public.tabela_restrita(tabela) and tabela <> 'config') or public.sou_admin()))
  with check (public.sou_membro() and ((not public.tabela_restrita(tabela) and tabela <> 'config') or public.sou_admin()));
create policy dados_apagar on public.dados for delete to authenticated
  using (public.sou_membro() and ((not public.tabela_restrita(tabela) and tabela <> 'config') or public.sou_admin()));
drop policy if exists comp_ler on public.comprovantes;
drop policy if exists comp_gravar on public.comprovantes;
drop policy if exists comp_apagar on public.comprovantes;
create policy comp_ler    on public.comprovantes for select to authenticated using (public.sou_membro());
create policy comp_gravar on public.comprovantes for insert to authenticated with check (public.sou_membro());
create policy comp_apagar on public.comprovantes for delete to authenticated using (public.sou_admin());
drop policy if exists log_ler on public.log;
create policy log_ler on public.log for select to authenticated using (public.sou_admin());
create or replace function public.carimbo() returns trigger
language plpgsql as $$
begin
  new.atualizado_em := now();
  new.atualizado_por := public.meu_email();
  return new;
end $$;
drop trigger if exists dados_carimbo on public.dados;
create trigger dados_carimbo before insert or update on public.dados
for each row execute function public.carimbo();
create or replace function public.registrar_log() returns trigger
language plpgsql security definer set search_path = public as $$
declare r record;
begin
  if tg_op = 'DELETE' then r := old; else r := new; end if;
  insert into public.log (quem, acao, tabela, ref, resumo)
  values (public.meu_email(), tg_op, r.tabela, r.id,
          left(coalesce(r.dados->>'nome', r.dados->>'desc', r.dados->>'valor', ''), 120));
  return null;
end $$;
drop trigger if exists dados_log on public.dados;
create trigger dados_log after insert or update or delete on public.dados
for each row execute function public.registrar_log();
create or replace function public.limpar_log() returns void
language sql security definer set search_path = public as $$
  delete from public.log where quando < now() - interval '365 days'
$$;
