-- ATENÇÃO: reconstruído a partir dos registros da instalação, NÃO é cópia da produção.
-- O texto exato aplicado em produção não ficou guardado. Conferir com
-- supabase/consulta-producao-somente-leitura.sql antes de aplicar a migração.

-- 14/12: 'eventos' passou a ser restrita ao admin (registro da instalação)
create or replace function public.tabela_restrita(t text) returns boolean
language sql immutable as $$ select t in ('gastos','parceiros','parcPag','eventos') $$;

-- 14/12: criada para o upsert da foto do aluno funcionar (registro: "update para membros").
-- Forma presumida:
drop policy if exists comp_editar on public.comprovantes;
create policy comp_editar on public.comprovantes for update to authenticated
  using (public.sou_membro()) with check (public.sou_membro());
