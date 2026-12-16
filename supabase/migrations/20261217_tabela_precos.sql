-- =====================================================================
-- Zunart · migração 2026-12-17 · TABELA DE PREÇOS E REGRAS COMERCIAIS
-- NÃO APLICADA EM PRODUÇÃO. Pré-requisitos: 20261215 e 20261216.
-- Desfazer: supabase/rollback/20261217_tabela_precos.rollback.sql
--
-- O que muda
--   fin_tabela_precos ...... preços editáveis (8 itens), com histórico imutável e vigência.
--                            Item sem linha = NÃO CONFIGURADO (diferente de zero).
--   fin_irmaos ............. vínculo de irmãos confirmado por uma pessoa (nunca automático).
--   fin_irmaos_recusas ..... "não são irmãos" (não sugere de novo).
--   fin_contratos .......... guarda faixa, frequência, valor sugerido, detalhe do cálculo e
--                            justificativa de valor negociado. Contratos existentes NÃO mudam.
--   fin_cobrancas.idem_chave  taxa de matrícula/rematrícula não duplica (mesma chave = mesma cobrança).
--   fin_config ............. 'acrescimo_cartao' (modo; confirmado: uma vez por pagamento).
--   config 'taxaCartao' .... passa a ser lida só pelo admin (como valorPadrao e pix).
-- Regras confirmadas pelo Sid (16/12/2026): 1x R$ 99, 2x R$ 149, matrícula R$ 89 por aluno, sem rematrícula anual,
-- irmãos só no 2x (dois irmãos: R$ 125 cada no 2x; três com 2+ no 2x: R$ 109,90 cada no 2x; o 1x paga R$ 99;
-- dois no 1x + um no 2x e 4+ irmãos: revisão do admin), cartão +R$ 7,50 por pagamento, aula avulsa R$ 30.
-- Valor final de irmão = menor(preço do plano, preço de irmão). Nunca aumenta.
-- A equipe não lê preços: tabelas fin_* só admin; funções de preço exigem admin.
-- Repetível: rodar de novo não duplica nada.
-- =====================================================================
begin;

-- ------------------------------------------------------------- tabela de preços (histórico imutável)
create table if not exists public.fin_tabela_precos (
  id    bigserial primary key,
  item  text not null,
  valor_centavos bigint not null check (valor_centavos >= 0),
  vigente_desde date not null,
  aplicacao text not null default 'novas' check (aplicacao in ('novas','revisao','selecionados')),
  valor_anterior_centavos bigint,
  obs   text,
  criado_em timestamptz not null default now(),
  criado_por text
);
alter table public.fin_tabela_precos drop constraint if exists fin_tabela_precos_item_check;
alter table public.fin_tabela_precos add constraint fin_tabela_precos_item_check check (item in ('mens_1x_ate13','mens_1x_14mais','mens_2x_ate13','mens_2x_14mais',
  'irmao_2x_dois','irmao_2x_tres','matricula','avulsa','acrescimo_cartao'));
create index if not exists fin_tabela_precos_item_idx on public.fin_tabela_precos (item, vigente_desde desc, id desc);

create or replace function public.fin_tabela_imutavel() returns trigger
language plpgsql as $$
begin
  raise exception 'ZUNART_FIN_REGISTRO_PERMANENTE: histórico de preços não pode ser alterado nem apagado (lance um novo preço)';
end $$;
drop trigger if exists fin_tabela_precos_imutavel on public.fin_tabela_precos;
create trigger fin_tabela_precos_imutavel before update or delete on public.fin_tabela_precos
  for each row execute function public.fin_tabela_imutavel();

-- ------------------------------------------------------------- irmãos
create table if not exists public.fin_irmaos (
  aluno_id text primary key,
  grupo uuid not null,
  vinculado_por text,
  vinculado_em timestamptz not null default now()
);
create index if not exists fin_irmaos_grupo_idx on public.fin_irmaos (grupo);
create table if not exists public.fin_irmaos_recusas (
  a text not null, b text not null,
  recusado_por text, recusado_em timestamptz not null default now(),
  primary key (a, b), check (a < b)
);

-- ------------------------------------------------------------- contratos e cobranças: colunas novas
alter table public.fin_contratos add column if not exists preco_origem text not null default 'manual';
alter table public.fin_contratos drop constraint if exists fin_contratos_preco_origem_check;
alter table public.fin_contratos add constraint fin_contratos_preco_origem_check check (preco_origem in ('manual','tabela'));
alter table public.fin_contratos add column if not exists faixa text;
alter table public.fin_contratos drop constraint if exists fin_contratos_faixa_check;
alter table public.fin_contratos add constraint fin_contratos_faixa_check check (faixa is null or faixa in ('ate13','14mais'));
alter table public.fin_contratos add column if not exists freq smallint;
alter table public.fin_contratos drop constraint if exists fin_contratos_freq_check;
alter table public.fin_contratos add constraint fin_contratos_freq_check check (freq is null or freq in (1,2));
alter table public.fin_contratos add column if not exists valor_sugerido_centavos bigint;
alter table public.fin_contratos add column if not exists preco_detalhe jsonb;
alter table public.fin_contratos add column if not exists ajuste_justificativa text;
alter table public.fin_contratos add column if not exists irmao_aplicado boolean not null default false;

alter table public.fin_cobrancas add column if not exists idem_chave text;
create unique index if not exists fin_cobrancas_idem_uniq on public.fin_cobrancas (idem_chave) where idem_chave is not null;
-- a visão fin_cobrancas_v usa c.*: recria para incluir a coluna nova
drop view if exists public.fin_cobrancas_v;
create view public.fin_cobrancas_v with (security_invoker = true) as
select c.*,
  coalesce(a.recebido, 0) as recebido_centavos,
  case when c.cancelada_em is not null or c.isenta then 0 else c.valor_final_centavos - coalesce(a.recebido,0) end as saldo_centavos,
  case
    when c.cancelada_em is not null then 'cancelada'
    when c.isenta then 'isenta'
    when coalesce(a.recebido,0) >= c.valor_final_centavos then 'paga'
    when coalesce(a.recebido,0) > 0 then 'parcial'
    when c.competencia > public.fin_comp_de(public.fin_hoje()) then 'prevista'
    else 'aberta' end as situacao,
  (c.cancelada_em is null and not c.isenta and coalesce(a.recebido,0) < c.valor_final_centavos
     and c.vencimento < public.fin_hoje()) as vencida,
  case when c.cancelada_em is null and not c.isenta and coalesce(a.recebido,0) < c.valor_final_centavos
       and c.vencimento < public.fin_hoje() then public.fin_hoje() - c.vencimento else 0 end as dias_atraso,
  (select max(m.quando) from public.fin_mensagens m where m.cobranca_id = c.id and m.estado = 'envio_confirmado') as ultima_cobranca_em,
  (select m.estado from public.fin_mensagens m where m.cobranca_id = c.id order by m.quando desc, m.id desc limit 1) as ultima_msg_estado
from public.fin_cobrancas c
left join (select cobranca_id, sum(valor_centavos) recebido from public.fin_alocacoes group by cobranca_id) a on a.cobranca_id = c.id;
grant select on public.fin_cobrancas_v to authenticated;
revoke all on public.fin_cobrancas_v from anon;

-- ------------------------------------------------------------- utilitários puros
create or replace function public.zunart_tel_norm(t text) returns text
language sql immutable as $$
  select case when length(d) in (12,13) and left(d,2) = '55' then substr(d,3) else d end
    from (select regexp_replace(coalesce(t,''), '\D', '', 'g') d) x $$;

create or replace function public.fin_idade(nasc date, ref date) returns int
language sql immutable as $$
  select case when nasc is null or ref is null or nasc > ref then null
              else date_part('year', age(ref, nasc))::int end $$;

-- até 13 anos completos | a partir de 14 (inclui adultos); sem idade = sem faixa
create or replace function public.fin_faixa(idade int) returns text
language sql immutable as $$ select case when idade is null then null when idade <= 13 then 'ate13' else '14mais' end $$;

-- data 'AAAA-MM-DD' válida ou null (nunca erro)
create or replace function public.fin_data_ok(t text) returns date
language plpgsql immutable as $$
begin
  if t is null or t !~ '^\d{4}-\d{2}-\d{2}$' then return null; end if;
  return t::date;
exception when others then return null;
end $$;

-- preço vigente de um item numa data; null = NÃO CONFIGURADO (diferente de zero)
create or replace function public.fin_preco_item(it text, ref date) returns bigint
language sql stable as $$
  select valor_centavos from public.fin_tabela_precos
   where item = it and vigente_desde <= ref order by vigente_desde desc, id desc limit 1 $$;

-- regra de irmão (pura). n_total = irmãos ativos da família contando este; n2 = quantos estão no 2x (contando este).
drop function if exists public.fin_regra_irmao(bigint,bigint,jsonb,int,boolean,boolean);
create or replace function public.fin_regra_irmao(plano bigint, freq int, n_total int, n2 int, p_dois bigint, p_tres bigint)
returns jsonb language plpgsql immutable as $$
declare mot text; eleg boolean := false; fim bigint := plano; pend boolean := false; esp bigint;
begin
  if coalesce(n_total,1) <= 1 then mot := 'sem irmão matriculado';
  elsif freq is distinct from 2 then mot := 'desconto de irmão só vale no 2x';
  elsif n_total = 2 then esp := p_dois; mot := 'dois irmãos: preço especial no 2x';
  elsif n_total = 3 and n2 >= 2 then esp := p_tres; mot := 'três irmãos (dois ou mais no 2x): preço especial no 2x';
  elsif n_total = 3 then mot := 'dois irmãos no 1x e um no 2x: regra ainda não definida, revisão do admin'; pend := true;
  else mot := '4 ou mais irmãos: sem regra automática, revisão do admin'; pend := true;
  end if;
  if esp is not null then
    if plano is null then mot := 'preço do plano não configurado'; pend := true;
    else eleg := true; fim := least(plano, esp);
      if esp >= plano then mot := mot || ' (não é menor que o plano: fica o do plano)'; end if;
    end if;
  elsif mot like '%especial%' then mot := 'preço de irmão não configurado'; pend := true;
  end if;
  return jsonb_build_object('elegivel', eleg, 'pendente', pend, 'motivo', mot, 'valor_final', fim,
                            'beneficio', case when plano is null or fim is null then 0 else plano - fim end);
end $$;

create or replace function public.zunart_aluno_ativo(aid text) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.dados where tabela='alunos' and id = aid
                   and coalesce(dados->>'ativo','') ~* '^(true|verdadeiro|sim|1)$' and coalesce(dados->>'trancado','') in ('','null','{}')) $$;

-- ------------------------------------------------------------- cálculo do preço (admin)
-- p: {aluno_id?, nasc?, faixa? (só quando não há nascimento), freq (1|2), irmao? (bool), adicional? (bool), data?}
create or replace function public.fin_calcular_preco(p jsonb) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare aid text := nullif(p->>'aluno_id',''); ref date := coalesce(public.fin_data_ok(p->>'data'), public.fin_hoje());
        nasc date; idade int; faixa text; freq int := nullif(p->>'freq','')::int; item text; plano bigint;
        r jsonb; pend text[] := '{}'; nasc_txt text; n_out int := 0; n2_out int := 0; ids text[];
begin
  perform public.fin_exige_admin();
  if freq is not null and freq not in (1,2) then raise exception 'ZUNART_FIN_DADO_INVALIDO: frequência semanal (1 ou 2)'; end if;
  nasc_txt := case when p ? 'nasc' then p->>'nasc' when aid is not null then
                (select dados->>'nasc' from public.dados where tabela='alunos' and id = aid) end;
  nasc := public.fin_data_ok(nasc_txt);
  if coalesce(nasc_txt,'') <> '' and nasc is null then pend := array_append(pend, 'data de nascimento inválida'); end if;
  if nasc is not null and nasc > ref then pend := array_append(pend, 'data de nascimento no futuro'); nasc := null; end if;
  idade := public.fin_idade(nasc, ref);
  faixa := coalesce(public.fin_faixa(idade), case when p->>'faixa' in ('ate13','14mais') then p->>'faixa' end);
  if faixa is null then pend := array_append(pend, 'sem data de nascimento: escolha a faixa manualmente'); end if;
  if freq is null then pend := array_append(pend, 'escolha 1x ou 2x por semana'); end if;
  item := case when faixa is not null and freq is not null then 'mens_'||freq||'x_'||faixa end;
  plano := case when item is not null then public.fin_preco_item(item, ref) end;
  if item is not null and plano is null then pend := array_append(pend, 'preço de '||freq||'x/semana não configurado'); end if;
  /* família: irmãos vinculados (grupo) + os escolhidos na tela da matrícula; só ativos e não trancados contam */
  ids := array(select jsonb_array_elements_text(case when jsonb_typeof(p->'irmaos_ids') = 'array' then p->'irmaos_ids' else '[]' end));
  with fam as (
    select i2.aluno_id from public.fin_irmaos i1 join public.fin_irmaos i2 on i2.grupo = i1.grupo
     where i1.aluno_id = any(array_append(ids, aid))
    union select unnest(ids))
  select count(*), count(*) filter (where coalesce(d.dados->>'freq','') = '2')
    into n_out, n2_out
    from (select distinct aluno_id from fam where aluno_id is distinct from aid) f
    join public.dados d on d.tabela = 'alunos' and d.id = f.aluno_id
   where public.zunart_aluno_ativo(f.aluno_id);
  if coalesce((p->>'irmao')::boolean, false) and n_out = 0 then pend := array_append(pend, 'marcou "possui irmão": vincule o irmão para calcular'); end if;
  r := public.fin_regra_irmao(plano, freq, 1 + n_out, n2_out + case when freq = 2 then 1 else 0 end,
                              public.fin_preco_item('irmao_2x_dois', ref), public.fin_preco_item('irmao_2x_tres', ref));
  if (r->>'pendente')::boolean then pend := array_append(pend, (r->>'motivo')); end if;
  return jsonb_build_object(
    'data', ref, 'nasc', nasc, 'idade', idade, 'faixa', faixa, 'freq', freq, 'item', item,
    'preco_padrao', plano, 'tem_irmao', n_out > 0, 'irmaos', n_out, 'irmaos_2x', n2_out,
    'preco_irmao_dois', public.fin_preco_item('irmao_2x_dois', ref), 'preco_irmao_tres', public.fin_preco_item('irmao_2x_tres', ref),
    'irmao', r, 'valor_final', r->'valor_final',
    'matricula', public.fin_preco_item('matricula', ref), 'avulsa', public.fin_preco_item('avulsa', ref),
    'acrescimo_cartao', public.fin_preco_item('acrescimo_cartao', ref), 'modo_cartao', 'por_transacao',
    'pendencias', to_jsonb(pend));
end $$;

-- ------------------------------------------------------------- edição da tabela (admin, com conflito)
-- esperado = id do último lançamento do item que a tela mostrava (null se não havia); se mudou, recusa.
create or replace function public.fin_salvar_preco(it text, valor bigint, vigente date, aplicacao text, esperado bigint, p_obs text)
returns bigint language plpgsql security definer set search_path = public as $$
declare atual bigint; nid bigint; ant bigint;
begin
  perform public.fin_exige_admin();
  if valor is null or valor < 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: valor'; end if;
  if vigente is null or vigente < public.fin_hoje() then raise exception 'ZUNART_FIN_DADO_INVALIDO: a vigência não pode ser no passado (o histórico não muda)'; end if;
  if coalesce(aplicacao,'novas') not in ('novas','revisao','selecionados') then raise exception 'ZUNART_FIN_DADO_INVALIDO: aplicação'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_tabela:'||it));
  select max(id) into atual from public.fin_tabela_precos where item = it;
  if atual is distinct from esperado then
    raise exception 'ZUNART_FIN_CONFLITO: este preço foi alterado por outra pessoa. Recarregue e revise antes de salvar';
  end if;
  ant := public.fin_preco_item(it, vigente);
  insert into public.fin_tabela_precos (item, valor_centavos, vigente_desde, aplicacao, valor_anterior_centavos, obs, criado_por)
  values (it, valor, vigente, coalesce(aplicacao,'novas'), ant, nullif(btrim(coalesce(p_obs,'')),''), public.meu_email())
  returning id into nid;
  perform public.fin_log('preco','tabela',it,jsonb_build_object('antes',ant,'novo',valor,'vigente',vigente,'aplicacao',aplicacao));
  return nid;
end $$;

create or replace function public.fin_tabela_atual() returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare res jsonb := '{}'; it text; hoje date := public.fin_hoje(); cur record; prox record; ult bigint;
begin
  perform public.fin_exige_admin();
  foreach it in array array['mens_1x_ate13','mens_1x_14mais','mens_2x_ate13','mens_2x_14mais','irmao_2x_dois','irmao_2x_tres','matricula','avulsa','acrescimo_cartao'] loop
    select * into cur from public.fin_tabela_precos where item = it and vigente_desde <= hoje order by vigente_desde desc, id desc limit 1;
    select * into prox from public.fin_tabela_precos where item = it and vigente_desde > hoje order by vigente_desde, id desc limit 1;
    select max(id) into ult from public.fin_tabela_precos where item = it;
    res := res || jsonb_build_object(it, jsonb_build_object(
      'valor', cur.valor_centavos, 'vigente_desde', cur.vigente_desde, 'configurado', cur.id is not null, 'ultimo_id', ult,
      'proximo', case when prox.id is not null then jsonb_build_object('valor', prox.valor_centavos, 'vigente_desde', prox.vigente_desde) end));
  end loop;
  return jsonb_build_object('itens', res,
    'acrescimo_cartao', coalesce((select valor from public.fin_config where chave='acrescimo_cartao'),'{}'));
end $$;

-- ------------------------------------------------------------- irmãos (equipe pode informar; nunca automático)
create or replace function public.zunart_irmaos() returns table (aluno_id text, grupo uuid)
language plpgsql stable security definer set search_path = public as $$
begin
  if not public.sou_membro() then raise exception 'ZUNART_SEM_PERMISSAO: somente a equipe da escola' using errcode = '42501'; end if;
  return query select i.aluno_id, i.grupo from public.fin_irmaos i;
end $$;

create or replace function public.zunart_vincular_irmaos(p_a text, p_b text) returns uuid
language plpgsql security definer set search_path = public as $$
declare ga uuid; gb uuid; g uuid;
begin
  if not public.sou_membro() then raise exception 'ZUNART_SEM_PERMISSAO: somente a equipe da escola' using errcode = '42501'; end if;
  if p_a is null or p_b is null or p_a = p_b then raise exception 'ZUNART_FIN_DADO_INVALIDO: escolha dois alunos diferentes'; end if;
  if (select count(*) from public.dados where tabela='alunos' and id in (p_a,p_b)) <> 2 then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_irmaos'));
  select grupo into ga from public.fin_irmaos where aluno_id = p_a;
  select grupo into gb from public.fin_irmaos where aluno_id = p_b;
  g := coalesce(ga, gb, gen_random_uuid());
  if gb is not null and gb <> g then update public.fin_irmaos set grupo = g where grupo = gb; end if;
  insert into public.fin_irmaos (aluno_id, grupo, vinculado_por) values (p_a, g, public.meu_email()), (p_b, g, public.meu_email())
  on conflict (aluno_id) do update set grupo = excluded.grupo;
  delete from public.fin_irmaos_recusas r where (r.a, r.b) = (least(p_a,p_b), greatest(p_a,p_b));
  perform public.fin_log('vincular','irmaos',p_a,jsonb_build_object('com',p_b));
  return g;
end $$;

create or replace function public.zunart_desvincular_irmao(aid text) returns void
language plpgsql security definer set search_path = public as $$
declare g uuid;
begin
  if not public.sou_membro() then raise exception 'ZUNART_SEM_PERMISSAO: somente a equipe da escola' using errcode = '42501'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_irmaos'));
  delete from public.fin_irmaos where aluno_id = aid returning grupo into g;
  if g is not null and (select count(*) from public.fin_irmaos where grupo = g) < 2 then delete from public.fin_irmaos where grupo = g; end if;
  perform public.fin_log('desvincular','irmaos',aid);
end $$;

create or replace function public.zunart_recusar_irmaos(p_a text, p_b text) returns void
language plpgsql security definer set search_path = public as $$
begin
  if not public.sou_membro() then raise exception 'ZUNART_SEM_PERMISSAO: somente a equipe da escola' using errcode = '42501'; end if;
  if p_a is null or p_b is null or p_a = p_b then raise exception 'ZUNART_FIN_DADO_INVALIDO'; end if;
  insert into public.fin_irmaos_recusas (a, b, recusado_por) values (least(p_a,p_b), greatest(p_a,p_b), public.meu_email()) on conflict do nothing;
end $$;

-- alunos ativos com o mesmo WhatsApp (só sugestão: quem confirma é uma pessoa)
create or replace function public.zunart_sugerir_irmaos(tel text, excluir text) returns table (aluno_id text, nome text)
language plpgsql stable security definer set search_path = public as $$
declare t text := public.zunart_tel_norm(tel); g uuid;
begin
  if not public.sou_membro() then raise exception 'ZUNART_SEM_PERMISSAO: somente a equipe da escola' using errcode = '42501'; end if;
  if length(t) < 10 then return; end if;
  select grupo into g from public.fin_irmaos where fin_irmaos.aluno_id = excluir;
  return query
    select d.id, d.dados->>'nome' from public.dados d
     where d.tabela = 'alunos' and coalesce(d.dados->>'ativo','') ~* '^(true|verdadeiro|sim|1)$'
       and d.id is distinct from excluir
       and t in (public.zunart_tel_norm(d.dados->>'tel'), public.zunart_tel_norm(d.dados->>'tel2'))
       and not exists (select 1 from public.fin_irmaos_recusas r where (r.a, r.b) = (least(d.id, coalesce(excluir,'')), greatest(d.id, coalesce(excluir,''))))
       and not exists (select 1 from public.fin_irmaos i where i.aluno_id = d.id and i.grupo = g)
     order by d.dados->>'nome';
end $$;

-- ------------------------------------------------------------- taxa de matrícula/rematrícula (registro próprio, sem duplicar)
-- ref identifica a matrícula (ex.: data de entrada). Mesma chamada de novo = mesma cobrança.
create or replace function public.fin_cobrar_taxa(aid text, tipo text, ref text, isentar boolean, motivo text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare idem text; cid uuid; v bigint; rid uuid; hoje date := public.fin_hoje(); s record;
begin
  perform public.fin_exige_admin();
  if tipo <> 'matricula' then raise exception 'ZUNART_FIN_DADO_INVALIDO: só existe taxa de matrícula (sem rematrícula anual)'; end if;
  if coalesce(aid,'') = '' or coalesce(ref,'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: aluno e referência'; end if;
  if not exists (select 1 from public.dados where tabela='alunos' and id = aid) then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno %', aid; end if;
  idem := 'taxa:'||tipo||':'||aid||':'||ref;
  perform pg_advisory_xact_lock(hashtext(idem));
  select id into cid from public.fin_cobrancas where idem_chave = idem;
  if cid is not null then
    select situacao, saldo_centavos, valor_final_centavos into s from public.fin_cobrancas_v where id = cid;
    return jsonb_build_object('cobranca_id', cid, 'repetida', true, 'situacao', s.situacao, 'saldo', s.saldo_centavos, 'valor', s.valor_final_centavos);
  end if;
  v := public.fin_preco_item(tipo, hoje);
  if v is null then raise exception 'ZUNART_FIN_PRECO_NAO_CONFIGURADO: taxa de % não configurada na Tabela de preços', tipo; end if;
  if coalesce(isentar,false) and coalesce(btrim(motivo),'') = '' then raise exception 'ZUNART_FIN_JUSTIFICATIVA: isenção precisa de justificativa'; end if;
  select responsavel_id into rid from public.fin_contratos where aluno_id = aid and fim is null;
  insert into public.fin_cobrancas (tipo, aluno_id, contrato_id, responsavel_id, competencia, vencimento, descricao,
                                    valor_original_centavos, isenta, isencao_motivo, origem, criado_por, idem_chave)
  values (tipo, aid, (select id from public.fin_contratos where aluno_id = aid and fim is null), rid, public.fin_comp_de(hoje), hoje,
          case tipo when 'matricula' then 'Taxa de matrícula' else 'Taxa de rematrícula' end,
          v, coalesce(isentar,false), case when isentar then btrim(motivo) end, 'manual', public.meu_email(), idem)
  returning id into cid;
  perform public.fin_log('criar','cobranca',cid::text,jsonb_build_object('tipo',tipo,'valor',v,'isenta',coalesce(isentar,false)),motivo);
  return jsonb_build_object('cobranca_id', cid, 'repetida', false, 'situacao', case when isentar then 'isenta' else 'aberta' end,
                            'saldo', case when isentar then 0 else v end, 'valor', v);
end $$;

-- ------------------------------------------------------------- aplicar a tabela a contratos selecionados (prévia + confirmação)
create or replace function public.fin_aplicar_tabela(aids text[], a_partir text, aplicar boolean) returns jsonb
language plpgsql security definer set search_path = public as $$
declare aid text; k public.fin_contratos; calc jsonb; antes bigint; novo bigint; res jsonb := '[]'; mot text; pid uuid; v_nome text; fq int;
begin
  perform public.fin_exige_admin();
  if not public.fin_comp_ok(coalesce(a_partir,'')) or a_partir <= public.fin_comp_de(public.fin_hoje()) then
    raise exception 'ZUNART_FIN_DADO_INVALIDO: o novo valor só pode valer a partir de um mês futuro';
  end if;
  foreach aid in array coalesce(aids,'{}') loop
    mot := null; novo := null; antes := null; calc := null;
    select dados->>'nome' into v_nome from public.dados where tabela='alunos' and id = aid;
    select * into k from public.fin_contratos where aluno_id = aid and fim is null;
    if k.id is null then mot := 'sem contrato ativo';
    else
      antes := coalesce(k.valor_negociado_centavos, public.fin_preco_plano(k.plano_id, a_partir));
      fq := coalesce(k.freq, nullif((select dados->>'freq' from public.dados where tabela='alunos' and id = aid),'')::int);
      if fq is null then mot := 'frequência semanal não informada na ficha';
      else
        calc := public.fin_calcular_preco(jsonb_build_object('aluno_id', aid, 'freq', fq, 'data', public.fin_venc(a_partir, 1), 'faixa', k.faixa));
        novo := nullif(calc->>'valor_final','')::bigint;
        if novo is null then mot := coalesce(calc->'pendencias'->>0, 'preço não configurado');
        elsif exists (select 1 from public.fin_cobrancas c where c.aluno_id = aid and c.tipo = 'mensalidade' and c.cancelada_em is null and c.competencia >= a_partir) then
          mot := 'já existe mensalidade gerada a partir de '||a_partir;
        elsif novo = antes then mot := 'sem mudança';
        end if;
      end if;
    end if;
    if aplicar and mot is null then
      select id into pid from public.fin_planos where nome = 'Tabela '||fq||'x/semana';
      perform public.fin_definir_contrato(jsonb_build_object('aluno_id', aid, 'responsavel_id', k.responsavel_id, 'plano_id', pid,
        'valor_negociado_centavos', novo, 'valor_sugerido_centavos', novo, 'preco_origem', 'tabela', 'faixa', calc->>'faixa', 'freq', fq,
        'preco_detalhe', calc, 'irmao_aplicado', (calc->'irmao'->>'elegivel')::boolean, 'dia_venc', k.dia_venc, 'inicio', a_partir,
        'justificativa', 'reajuste pela tabela de preços (confirmado pelo admin)'));
    end if;
    res := res || jsonb_build_object('aluno_id', aid, 'nome', v_nome, 'antes', antes, 'depois', novo, 'faixa', calc->>'faixa',
                                     'negociado', k.ajuste_justificativa is not null, 'aplicado', aplicar and mot is null, 'motivo', mot);
  end loop;
  return res;
end $$;

-- ------------------------------------------------------------- pendências comerciais (calculadas, não duplicam)
create or replace function public.fin_pendencias_preco() returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare res jsonb := '[]'; it text; hoje date := public.fin_hoje(); k record; calc jsonb; atual bigint;
begin
  perform public.fin_exige_admin();
  foreach it in array array['mens_1x_ate13','mens_1x_14mais','mens_2x_ate13','mens_2x_14mais','irmao_2x_dois','irmao_2x_tres','matricula','avulsa','acrescimo_cartao'] loop
    if public.fin_preco_item(it, hoje) is null then
      res := res || jsonb_build_array(jsonb_build_object('tipo','preco_nao_configurado','item',it,'texto','Preço não configurado: '||it));
    end if;
  end loop;
  /* revisão de fevereiro (preço e faixa): nada muda no aniversário */
  if extract(month from hoje) = 2 then
    res := res || coalesce((select jsonb_agg(jsonb_build_object('tipo','faixa_revisao','aluno_id',k2.aluno_id,'nome',d.dados->>'nome',
                       'texto','Revisão de fevereiro: '||(d.dados->>'nome')||' agora está na faixa 14+ (contrato não muda sozinho)'))
      from public.fin_contratos k2 join public.dados d on d.tabela='alunos' and d.id = k2.aluno_id
     where k2.fim is null and k2.faixa = 'ate13' and public.fin_idade(public.fin_data_ok(d.dados->>'nasc'),hoje) >= 14),'[]');
  end if;
  /* família mudou (entrada, saída, trancamento, retorno): o preço da tabela de hoje difere do contrato → revisar (nunca retroativo) */
  for k in select c.*, d.dados->>'nome' nome from public.fin_contratos c join public.dados d on d.tabela='alunos' and d.id = c.aluno_id
            where c.fim is null and c.preco_origem = 'tabela' and c.ajuste_justificativa is null and public.zunart_aluno_ativo(c.aluno_id)
              and (exists (select 1 from public.fin_irmaos i where i.aluno_id = c.aluno_id) or c.irmao_aplicado) loop
    calc := public.fin_calcular_preco(jsonb_build_object('aluno_id', k.aluno_id, 'freq', k.freq, 'faixa', k.faixa));
    atual := coalesce(k.valor_negociado_centavos, 0);
    if (calc->'irmao'->>'pendente')::boolean then
      res := res || jsonb_build_array(jsonb_build_object('tipo','irmao_revisao_manual','aluno_id',k.aluno_id,'nome',k.nome,'texto',k.nome||': '||(calc->'irmao'->>'motivo')));
    elsif nullif(calc->>'valor_final','')::bigint is distinct from atual then
      res := res || jsonb_build_array(jsonb_build_object('tipo','irmao_revisar','aluno_id',k.aluno_id,'nome',k.nome,'antes',atual,'depois',calc->'valor_final',
        'texto',k.nome||': a família de irmãos mudou; pela tabela seria '||to_char((calc->>'valor_final')::numeric/100,'FM999990D00')||' (hoje '||to_char(atual::numeric/100,'FM999990D00')||'). Revise com prévia.'));
    end if;
  end loop;
  return res;
end $$;

-- ------------------------------------------------------------- configuração editável (inclui as regras novas, validadas)
create or replace function public.fin_salvar_config(k text, v jsonb) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  if k not in ('desconto_irmaos','lembretes','taxas','acrescimo_cartao') then
    raise exception 'ZUNART_FIN_DADO_INVALIDO: configuração % não é editável pelo app', k;
  end if;
  if k = 'acrescimo_cartao' and coalesce(v->>'modo','') not in ('por_transacao','por_aluno') then
    raise exception 'ZUNART_FIN_DADO_INVALIDO: modo do acréscimo do cartão';
  end if;
  insert into public.fin_config (chave, valor) values (k, v) on conflict (chave) do update set valor = excluded.valor, atualizado_em = now();
  perform public.fin_log('config','config',k,v);
end $$;

-- taxa do cartão passa a ser só do admin (como mensalidade padrão e chave Pix)
create or replace function public.zunart_config_restrita(t text, i text) returns boolean
language sql immutable as $$ select t = 'config' and i in ('valorPadrao','pix','taxaCartao') $$;

-- ------------------------------------------------------------- funções da 20261216 ajustadas
-- contrato guarda faixa/frequência/valor sugerido; valor diferente do sugerido exige justificativa
create or replace function public.fin_definir_contrato(p jsonb) returns uuid
language plpgsql security definer set search_path = public as $$
declare aid text := p->>'aluno_id'; ini text := p->>'inicio'; atual public.fin_contratos; cid uuid;
begin
  perform public.fin_exige_admin();
  if coalesce(aid,'') = '' or not public.fin_comp_ok(coalesce(ini,'')) then raise exception 'ZUNART_FIN_DADO_INVALIDO: aluno e competência de início'; end if;
  if not exists (select 1 from public.dados where tabela='alunos' and id = aid) then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno %', aid; end if;
  -- valor diferente do sugerido pela tabela: exige justificativa (o sugerido fica guardado)
  if coalesce(p->>'preco_origem','') = 'tabela' and nullif(p->>'valor_sugerido_centavos','') is not null
     and nullif(p->>'valor_negociado_centavos','')::bigint is distinct from (p->>'valor_sugerido_centavos')::bigint
     and coalesce(btrim(p->>'ajuste_justificativa'),'') = '' then
    raise exception 'ZUNART_FIN_JUSTIFICATIVA: valor diferente do sugerido pela tabela precisa de justificativa';
  end if;
  perform pg_advisory_xact_lock(hashtext('fin_contrato:'||aid));
  select * into atual from public.fin_contratos where aluno_id = aid and fim is null;
  if found then
    if atual.inicio >= ini then
      -- mesma competência de início: corrige o contrato aberto (antes de qualquer cobrança gerada nele)
      if exists (select 1 from public.fin_cobrancas where contrato_id = atual.id) then
        raise exception 'ZUNART_FIN_CONTRATO_COM_COBRANCAS: o contrato atual já gerou cobranças; a mudança precisa valer a partir de um mês depois de %', atual.inicio;
      end if;
      update public.fin_contratos set responsavel_id = (p->>'responsavel_id')::uuid, plano_id = (p->>'plano_id')::uuid,
        valor_negociado_centavos = nullif(p->>'valor_negociado_centavos','')::bigint,
        desconto_fixo_centavos = coalesce(nullif(p->>'desconto_fixo_centavos','')::bigint,0),
        desconto_pct = coalesce(nullif(p->>'desconto_pct','')::numeric,0),
        dia_venc = (p->>'dia_venc')::smallint, inicio = ini,
        meses_cobranca = case when jsonb_typeof(p->'meses_cobranca') = 'array' then array(select jsonb_array_elements_text(p->'meses_cobranca')::smallint) end,
        obs = nullif(p->>'obs',''), revisar = false, revisar_motivo = null,
        preco_origem = coalesce(nullif(p->>'preco_origem',''),'manual'), faixa = nullif(p->>'faixa',''),
        freq = nullif(p->>'freq','')::smallint, valor_sugerido_centavos = nullif(p->>'valor_sugerido_centavos','')::bigint,
        preco_detalhe = case when jsonb_typeof(p->'preco_detalhe') = 'object' then p->'preco_detalhe' end,
        ajuste_justificativa = nullif(btrim(coalesce(p->>'ajuste_justificativa','')),''),
        irmao_aplicado = coalesce((p->>'irmao_aplicado')::boolean,false)
       where id = atual.id;
      perform public.fin_log('corrigir','contrato',atual.id::text,p, nullif(p->>'justificativa',''));
      return atual.id;
    end if;
    update public.fin_contratos set fim = public.fin_comp_add(ini,-1), motivo_fim = coalesce(nullif(p->>'justificativa',''),'alteração de plano/valor')
     where id = atual.id;
  end if;
  insert into public.fin_contratos (aluno_id, responsavel_id, plano_id, valor_negociado_centavos, desconto_fixo_centavos, desconto_pct,
                                    dia_venc, inicio, meses_cobranca, obs, criado_por,
                                    preco_origem, faixa, freq, valor_sugerido_centavos, preco_detalhe, ajuste_justificativa, irmao_aplicado)
  values (aid, (p->>'responsavel_id')::uuid, (p->>'plano_id')::uuid, nullif(p->>'valor_negociado_centavos','')::bigint,
          coalesce(nullif(p->>'desconto_fixo_centavos','')::bigint,0), coalesce(nullif(p->>'desconto_pct','')::numeric,0),
          (p->>'dia_venc')::smallint, ini,
          case when jsonb_typeof(p->'meses_cobranca') = 'array' then array(select jsonb_array_elements_text(p->'meses_cobranca')::smallint) end,
          nullif(p->>'obs',''), public.meu_email(),
          coalesce(nullif(p->>'preco_origem',''),'manual'), nullif(p->>'faixa',''), nullif(p->>'freq','')::smallint,
          nullif(p->>'valor_sugerido_centavos','')::bigint,
          case when jsonb_typeof(p->'preco_detalhe') = 'object' then p->'preco_detalhe' end,
          nullif(btrim(coalesce(p->>'ajuste_justificativa','')),''), coalesce((p->>'irmao_aplicado')::boolean,false))
  returning id into cid;
  perform public.fin_log(case when atual.id is null then 'criar' else 'alterar' end,'contrato',cid::text,p, nullif(p->>'justificativa',''));
  return cid;
end $$;
-- prévia do mês: contrato com preço da tabela já tem o benefício de irmão; não aplica desconto antigo por cima
create or replace function public.fin_previa_mes(comp text) returns table (
  aluno_id text, contrato_id uuid, responsavel_id uuid, plano text, vencimento date,
  valor_original_centavos bigint, desconto_centavos bigint, valor_final_centavos bigint,
  isenta boolean, permuta boolean, acao text, motivo text)
language plpgsql stable security definer set search_path = public as $$
declare irm jsonb;
begin
  perform public.fin_exige_admin();
  if not public.fin_comp_ok(coalesce(comp,'')) then raise exception 'ZUNART_FIN_DADO_INVALIDO: competência'; end if;
  select valor into irm from public.fin_config where chave = 'desconto_irmaos';
  return query
  with base as (
    select k.*, pl.tipo as ptipo, pl.nome as pnome,
           coalesce(k.valor_negociado_centavos, public.fin_preco_plano(k.plano_id, comp)) as preco,
           exists (select 1 from public.fin_pausas z where z.contrato_id = k.id and z.de <= comp and coalesce(z.ate,'9999-12') >= comp) as pausado,
           exists (select 1 from public.fin_cobrancas c where c.aluno_id = k.aluno_id and c.competencia = comp
                     and c.tipo = 'mensalidade' and c.cancelada_em is null) as ja,
           exists (select 1 from public.dados d where d.tabela='alunos' and d.id = k.aluno_id) as existe
      from public.fin_contratos k join public.fin_planos pl on pl.id = k.plano_id
     where k.inicio <= comp and coalesce(k.fim,'9999-12') >= comp
  ), ordem as (
    select b.*, row_number() over (partition by b.responsavel_id order by b.preco desc nulls last, b.aluno_id) as n_irmao,
           count(*) over (partition by b.responsavel_id) as qtd_irmaos
      from base b where not b.pausado and not b.ja and b.existe
  ), calc as (
    select o.*,
      case when o.ptipo in ('bolsa_integral','isencao') then 0 else coalesce(o.preco,0) end as orig,
      case when o.ptipo in ('bolsa_integral','isencao') then 0 else
        least(coalesce(o.preco,0),
          o.desconto_fixo_centavos
          + round(coalesce(o.preco,0) * o.desconto_pct / 100.0)::bigint
          + case when coalesce((irm->>'ativo')::boolean,false) and o.preco_origem <> 'tabela' and o.n_irmao >= coalesce((irm->>'a_partir_do')::int,2)
                 then case when irm->>'tipo' = 'fixo' then coalesce((irm->>'valor')::bigint,0)
                           else round(coalesce(o.preco,0) * coalesce((irm->>'valor')::numeric,0) / 100.0)::bigint end
                 else 0 end) end as desc_
      from ordem o
  )
  select c.aluno_id, c.id, c.responsavel_id, c.pnome, public.fin_venc(comp, c.dia_venc),
         c.orig, c.desc_, c.orig - c.desc_, c.ptipo in ('bolsa_integral','isencao') or (c.orig - c.desc_) = 0,
         c.ptipo = 'permuta',
         case when c.preco is null and c.ptipo not in ('bolsa_integral','isencao') then 'pular' else 'gerar' end,
         case when c.preco is null and c.ptipo not in ('bolsa_integral','isencao') then 'plano sem preço vigente nesta competência'
              when c.meses_cobranca is not null and not (split_part(comp,'-',2)::smallint = any (c.meses_cobranca)) then 'mês fora dos meses de cobrança do contrato'
              else null end
    from calc c
   where c.meses_cobranca is null or split_part(comp,'-',2)::smallint = any (c.meses_cobranca)
  union all
  select b.aluno_id, b.id, b.responsavel_id, b.pnome, null::date, null::bigint, null::bigint, null::bigint, null::boolean, null::boolean,
         'pular', case when b.ja then 'já existe mensalidade desta competência' when b.pausado then 'contrato suspenso/trancado'
                       when not b.existe then 'aluno não existe mais no cadastro' end
    from base b where b.ja or b.pausado or not b.existe
  union all
  select b.aluno_id, b.id, b.responsavel_id, b.pnome, null::date, null, null, null, null, null, 'pular', 'mês fora dos meses de cobrança do contrato'
    from base b where not b.ja and not b.pausado and b.existe and b.meses_cobranca is not null
     and not (split_part(comp,'-',2)::smallint = any (b.meses_cobranca));
end $$;
-- ------------------------------------------------------------- RLS das tabelas novas: só admin lê; ninguém grava direto
do $$
declare t text;
begin
  foreach t in array array['fin_tabela_precos','fin_irmaos','fin_irmaos_recusas'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon, authenticated', t);
    execute format('grant select on public.%I to authenticated', t);
    execute format('drop policy if exists %I on public.%I', t||'_admin_ler', t);
    execute format('create policy %I on public.%I for select to authenticated using (public.sou_admin())', t||'_admin_ler', t);
  end loop;
end $$;
revoke all on sequence public.fin_tabela_precos_id_seq from anon, authenticated;

-- ------------------------------------------------------------- planos da tabela e valores iniciais (só se ainda não existem)
insert into public.fin_planos (nome, tipo, freq_semanal) values
  ('Tabela 1x/semana','mensalidade',1), ('Tabela 2x/semana','mensalidade',2)
on conflict (nome) do nothing;

insert into public.fin_config (chave, valor) values
  ('acrescimo_cartao', '{"modo":"por_transacao"}')            -- como já funcionava: uma vez por recebimento
on conflict (chave) do nothing;

do $$
declare hoje date := public.fin_hoje(); tx jsonb; cart numeric; it text; v bigint; o text;
begin
  select valor into tx from public.fin_config where chave = 'taxas';
  begin
    select round((dados #>> '{}')::numeric * 100) into cart from public.dados where tabela='config' and id='taxaCartao';
  exception when others then cart := null;
  end;
  for it, v, o in
    select * from (values
      ('mens_1x_ate13',  9900::bigint, 'confirmado pelo proprietário em 16/12/2026'),
      ('mens_1x_14mais', 9900, 'confirmado pelo proprietário em 16/12/2026'),
      ('mens_2x_ate13',  14900, 'confirmado pelo proprietário em 16/12/2026'),
      ('mens_2x_14mais', 14900, 'confirmado pelo proprietário em 16/12/2026'),
      ('irmao_2x_dois',  12500, 'dois irmãos: cada um no 2x paga este valor (confirmado em 16/12/2026)'),
      ('irmao_2x_tres',  10990, 'três irmãos com 2+ no 2x: cada um no 2x paga este valor (confirmado em 16/12/2026)'),
      ('matricula',      8900, 'por aluno (confirmado em 16/12/2026)'),
      ('avulsa',         3000, 'aula avulsa para quem vem de outra cidade (confirmado em 16/12/2026)'),
      ('acrescimo_cartao', coalesce(cart::bigint, 750),
                         case when cart is not null then 'copiado de Ajustes (taxa do cartão)' else 'por pagamento (confirmado em 16/12/2026)' end)
    ) x(i, v, o)
  loop
    continue when v is null;   -- não configurado fica não configurado
    if not exists (select 1 from public.fin_tabela_precos where item = it) then
      insert into public.fin_tabela_precos (item, valor_centavos, vigente_desde, aplicacao, obs, criado_por)
      values (it, v, hoje, 'novas', o, 'migracao');
    end if;
  end loop;
end $$;

-- ------------------------------------------------------------- permissões das funções
do $$
declare f record;
begin
  for f in select p.oid::regprocedure sig, p.proname from pg_proc p where p.pronamespace = 'public'::regnamespace
             and p.proname in ('fin_tabela_imutavel','fin_preco_item','fin_regra_irmao','fin_idade','fin_faixa','fin_data_ok',
                               'fin_calcular_preco','fin_salvar_preco','fin_tabela_atual','fin_cobrar_taxa','fin_aplicar_tabela',
                               'fin_pendencias_preco','fin_salvar_config','zunart_tel_norm','zunart_aluno_ativo','zunart_irmaos',
                               'zunart_vincular_irmaos','zunart_desvincular_irmao','zunart_recusar_irmaos','zunart_sugerir_irmaos') loop
    execute format('revoke all on function %s from public, anon', f.sig);
    if f.proname in ('fin_tabela_imutavel','fin_preco_item','zunart_aluno_ativo') then
      execute format('revoke all on function %s from authenticated', f.sig);
    else
      execute format('grant execute on function %s to authenticated', f.sig);
    end if;
  end loop;
end $$;

commit;
