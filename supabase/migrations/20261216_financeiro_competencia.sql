-- =====================================================================
-- Zunart · migração 2026-12-16 · FINANCEIRO POR COMPETÊNCIA (etapa Asaas 1)
-- NÃO APLICADA EM PRODUÇÃO. Pré-requisito: 20261215_financeiro_restrito_e_travas.sql.
-- Desfazer: supabase/rollback/20261216_financeiro_competencia.rollback.sql (fora de migrations/).
-- Documentação: docs/financeiro-competencia.md
--
-- FONTES DE VERDADE DEPOIS DESTA MIGRAÇÃO
--   mensalidades e outras cobranças de aluno ... fin_cobrancas
--   dinheiro recebido de aluno/responsável ..... fin_pagamentos (+ fin_alocacoes = quanto de cada
--                                                 pagamento quitou cada cobrança; o que sobra = crédito)
--   estornos ................................... fin_estornos (+ alocações negativas)
--   valor/plano/vencimento do aluno ............ fin_contratos (+ fin_planos/fin_plano_precos)
--   pagamentos de parceiros .................... dados 'parcPag' (como antes, NÃO migra)
--   eventos (praça de alimentação etc.) ........ dados 'eventos' (como antes, NÃO migra)
--   gastos ..................................... dados 'gastos' (como antes)
--   ARQUIVO CONGELADO (só leitura): dados 'pagamentos' e 'alunosFin' — continuam no banco
--   para histórico e rollback; gravações novas são recusadas (app antigo recebe aviso).
--
-- Dinheiro sempre em CENTAVOS inteiros (bigint). Competência 'AAAA-MM'. Datas civis em
-- America/Sao_Paulo. Toda gravação passa por funções (RPC) que exigem admin; a equipe não
-- lê nem grava nenhuma tabela fin_*. A integração Asaas fica DESATIVADA (fin_config).
-- A migração é repetível: rodar de novo não duplica nada.
-- =====================================================================
begin;

-- ------------------------------------------------------------- utilitários
create or replace function public.fin_hoje() returns date
language sql stable as $$ select (now() at time zone 'America/Sao_Paulo')::date $$;

create or replace function public.fin_comp_ok(c text) returns boolean
language sql immutable as $$ select c ~ '^[0-9]{4}-(0[1-9]|1[0-2])$' $$;

create or replace function public.fin_comp_de(d date) returns text
language sql immutable as $$ select to_char(d, 'YYYY-MM') $$;

-- vencimento civil: dia 29/30/31 em mês menor vira o último dia do mês (inclui bissexto)
create or replace function public.fin_venc(comp text, dia int) returns date
language sql immutable as $$
  select make_date(split_part(comp,'-',1)::int, split_part(comp,'-',2)::int,
         least(greatest(dia,1), extract(day from (make_date(split_part(comp,'-',1)::int, split_part(comp,'-',2)::int, 1)
                                + interval '1 month - 1 day'))::int)) $$;

create or replace function public.fin_comp_add(comp text, n int) returns text
language sql immutable as $$
  select to_char(make_date(split_part(comp,'-',1)::int, split_part(comp,'-',2)::int, 1) + make_interval(months => n), 'YYYY-MM') $$;

-- serviço = Edge Function com chave service_role (o PostgREST faz SET ROLE service_role), ou conexão direta do dono
-- do banco SEM 'set role' (migração, SQL Editor). Pela API o PostgREST sempre faz SET ROLE anon/authenticated.
create or replace function public.fin_sou_servico() returns boolean
language sql stable as $$
  select current_setting('role') = 'service_role'
      or (current_setting('role') = 'none' and session_user not in ('authenticator','anon','authenticated')) $$;

create or replace function public.fin_exige_admin() returns void
language plpgsql stable security definer set search_path = public as $$
begin
  if not (public.sou_admin() or public.fin_sou_servico()) then
    raise exception 'ZUNART_SEM_PERMISSAO_FINANCEIRO: somente administradores' using errcode = '42501';
  end if;
end $$;

-- ------------------------------------------------------------- tabelas
create table if not exists public.fin_config (
  chave  text primary key,
  valor  jsonb not null,
  atualizado_em timestamptz not null default now()
);

create table if not exists public.fin_contas (
  id    uuid primary key default gen_random_uuid(),
  nome  text not null unique check (length(btrim(nome)) > 0),
  tipo  text not null default 'banco' check (tipo in ('dinheiro','banco','asaas','outra')),
  saldo_inicial_centavos bigint not null default 0,
  saldo_inicial_em date,
  ativa boolean not null default true,
  criado_em timestamptz not null default now()
);

create table if not exists public.fin_responsaveis (
  id     uuid primary key default gen_random_uuid(),
  nome   text not null check (length(btrim(nome)) > 0),
  tel    text,
  email  text,
  documento text,                         -- CPF/CNPJ: opcional, só quando o Asaas exigir
  forma_preferida text check (forma_preferida in ('pix','dinheiro','credito','debito','transferencia','boleto')),
  obs    text,
  asaas_customer_id text unique,
  ativo  boolean not null default true,
  origem text not null default 'manual' check (origem in ('manual','migracao')),
  revisar boolean not null default false,
  revisar_motivo text,
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);

create table if not exists public.fin_planos (
  id    uuid primary key default gen_random_uuid(),
  nome  text not null unique check (length(btrim(nome)) > 0),
  tipo  text not null check (tipo in ('mensalidade','personalizado','bolsa_integral','bolsa_parcial','permuta','isencao')),
  freq_semanal smallint check (freq_semanal between 1 and 7),
  ativo boolean not null default true,
  criado_em timestamptz not null default now()
);

-- reajuste com data de vigência: nunca altera cobranças já geradas
create table if not exists public.fin_plano_precos (
  id    uuid primary key default gen_random_uuid(),
  plano_id uuid not null references public.fin_planos(id) on delete cascade,
  vigente_desde text not null check (public.fin_comp_ok(vigente_desde)),
  valor_centavos bigint not null check (valor_centavos >= 0),
  criado_em timestamptz not null default now(),
  unique (plano_id, vigente_desde)
);

create table if not exists public.fin_contratos (
  id    uuid primary key default gen_random_uuid(),
  aluno_id text not null,
  responsavel_id uuid not null references public.fin_responsaveis(id),
  plano_id uuid not null references public.fin_planos(id),
  valor_negociado_centavos bigint check (valor_negociado_centavos >= 0),
  desconto_fixo_centavos bigint not null default 0 check (desconto_fixo_centavos >= 0),
  desconto_pct numeric(5,2) not null default 0 check (desconto_pct between 0 and 100),
  dia_venc smallint not null check (dia_venc between 1 and 31),
  inicio text not null check (public.fin_comp_ok(inicio)),       -- 1ª competência cobrada
  fim    text check (fim is null or public.fin_comp_ok(fim)),    -- última competência cobrada
  meses_cobranca smallint[] check (meses_cobranca is null or meses_cobranca <@ array[1,2,3,4,5,6,7,8,9,10,11,12]::smallint[]),
  motivo_fim text,
  obs text,
  origem text not null default 'manual' check (origem in ('manual','migracao')),
  revisar boolean not null default false,
  revisar_motivo text,
  criado_em timestamptz not null default now(),
  criado_por text,
  check (fim is null or fim >= inicio)
);
create index if not exists fin_contratos_aluno_idx on public.fin_contratos (aluno_id);
create unique index if not exists fin_contrato_aberto_uniq on public.fin_contratos (aluno_id) where fim is null;

-- suspensão temporária e trancamento (retorno = preencher ate)
create table if not exists public.fin_pausas (
  id    uuid primary key default gen_random_uuid(),
  contrato_id uuid not null references public.fin_contratos(id) on delete cascade,
  tipo  text not null check (tipo in ('suspensao','trancamento')),
  de    text not null check (public.fin_comp_ok(de)),
  ate   text check (ate is null or public.fin_comp_ok(ate)),
  motivo text,
  criado_em timestamptz not null default now(),
  check (ate is null or ate >= de)
);

create table if not exists public.fin_cobranca_grupos (
  id    uuid primary key default gen_random_uuid(),
  responsavel_id uuid not null references public.fin_responsaveis(id),
  competencia text not null check (public.fin_comp_ok(competencia)),
  descricao text,
  criado_em timestamptz not null default now()
);

create table if not exists public.fin_cobrancas (
  id    uuid primary key default gen_random_uuid(),
  tipo  text not null check (tipo in ('mensalidade','matricula','rematricula','figurino','espetaculo','workshop',
                                      'aula_particular','aula_avulsa','evento','produto','outra')),
  aluno_id text,
  contrato_id uuid references public.fin_contratos(id),
  responsavel_id uuid references public.fin_responsaveis(id),
  grupo_id uuid references public.fin_cobranca_grupos(id),
  competencia text not null check (public.fin_comp_ok(competencia)),
  emissao date not null default public.fin_hoje(),
  vencimento date not null,
  descricao text,
  valor_original_centavos bigint not null check (valor_original_centavos >= 0),
  desconto_centavos bigint not null default 0 check (desconto_centavos >= 0),
  acrescimo_centavos bigint not null default 0 check (acrescimo_centavos >= 0),
  valor_final_centavos bigint generated always as (valor_original_centavos - desconto_centavos + acrescimo_centavos) stored,
  isenta boolean not null default false,
  isencao_motivo text,
  cancelada_em timestamptz,
  cancel_motivo text,
  origem text not null default 'manual' check (origem in ('manual','geracao','migracao','asaas')),
  revisar boolean not null default false,
  revisar_motivo text,
  asaas_payment_id text unique,
  criado_em timestamptz not null default now(),
  criado_por text,
  check (desconto_centavos <= valor_original_centavos + acrescimo_centavos),
  check (cancelada_em is null or cancel_motivo is not null)
);
create index if not exists fin_cobrancas_aluno_idx on public.fin_cobrancas (aluno_id, competencia);
create index if not exists fin_cobrancas_venc_idx on public.fin_cobrancas (vencimento);
-- uma mensalidade por aluno e competência (gerar de novo, ou dois admins ao mesmo tempo, não duplica)
create unique index if not exists fin_mensalidade_uniq on public.fin_cobrancas (aluno_id, competencia)
  where tipo = 'mensalidade' and cancelada_em is null;

create table if not exists public.fin_pagamentos (
  id    uuid primary key default gen_random_uuid(),
  responsavel_id uuid references public.fin_responsaveis(id),
  data_pagamento date not null,
  forma text not null check (forma in ('pix','dinheiro','credito','debito','transferencia','boleto','permuta',
                                       'asaas_pix','asaas_pix_automatico','asaas_cartao_recorrente','legado')),
  valor_bruto_centavos bigint not null check (valor_bruto_centavos > 0),
  taxa_centavos bigint not null default 0 check (taxa_centavos >= 0),   -- custo do meio de pagamento (sai da escola)
  liquido_centavos bigint generated always as (valor_bruto_centavos - taxa_centavos) stored,
  conta_id uuid references public.fin_contas(id),
  disponivel_previsto date,
  disponivel_em date,
  conciliacao text not null default 'pendente' check (conciliacao in ('pendente','conciliado','divergente')),
  conciliacao_obs text,
  origem text not null default 'manual' check (origem in ('manual','asaas','migracao','geracao')),
  idem_chave text not null unique,
  idem_hash text,
  asaas_payment_id text,
  comprovante_id text,
  comprovante_txt text,
  obs text,
  revisar boolean not null default false,
  revisar_motivo text,
  criado_em timestamptz not null default now(),
  criado_por text,
  check (taxa_centavos <= valor_bruto_centavos)
);
create unique index if not exists fin_pag_asaas_uniq on public.fin_pagamentos (asaas_payment_id) where asaas_payment_id is not null;
create index if not exists fin_pag_data_idx on public.fin_pagamentos (data_pagamento);

create table if not exists public.fin_estornos (
  id    uuid primary key default gen_random_uuid(),
  pagamento_id uuid not null references public.fin_pagamentos(id),
  valor_centavos bigint not null check (valor_centavos > 0),
  data  date not null,
  motivo text not null check (length(btrim(motivo)) > 0),
  origem text not null default 'manual' check (origem in ('manual','asaas')),
  idem_chave text not null unique,
  criado_em timestamptz not null default now(),
  criado_por text
);

-- quanto de cada pagamento quitou cada cobrança (negativo = desfeito por estorno)
create table if not exists public.fin_alocacoes (
  id    bigint generated always as identity primary key,
  pagamento_id uuid not null references public.fin_pagamentos(id),
  cobranca_id uuid not null references public.fin_cobrancas(id),
  valor_centavos bigint not null check (valor_centavos <> 0),
  estorno_id uuid references public.fin_estornos(id),
  criado_em timestamptz not null default now(),
  criado_por text,
  check ((valor_centavos < 0) = (estorno_id is not null))
);
create index if not exists fin_aloc_cob_idx on public.fin_alocacoes (cobranca_id);
create index if not exists fin_aloc_pag_idx on public.fin_alocacoes (pagamento_id);

create table if not exists public.fin_transferencias (
  id    uuid primary key default gen_random_uuid(),
  de_conta uuid not null references public.fin_contas(id),
  para_conta uuid not null references public.fin_contas(id),
  valor_centavos bigint not null check (valor_centavos > 0),
  data  date not null,
  motivo text,
  idem_chave text not null unique,
  criado_em timestamptz not null default now(),
  criado_por text,
  check (de_conta <> para_conta)
);

-- mensagem preparada ≠ WhatsApp aberto ≠ envio confirmado ≠ pagamento
create table if not exists public.fin_mensagens (
  id    bigint generated always as identity primary key,
  cobranca_id uuid not null references public.fin_cobrancas(id),
  modelo text not null,
  estado text not null check (estado in ('preparada','whatsapp_aberto','envio_confirmado')),
  quando timestamptz not null default now(),
  por   text
);
create index if not exists fin_msg_cob_idx on public.fin_mensagens (cobranca_id, quando desc);

create table if not exists public.fin_alertas (
  id    bigint generated always as identity primary key,
  tipo  text not null check (tipo in ('duplicidade','divergencia','sem_identificacao','fora_de_ordem',
                                      'pagamento_externo','estorno_parcial','chargeback','integracao','migracao')),
  cobranca_id uuid references public.fin_cobrancas(id),
  pagamento_id uuid references public.fin_pagamentos(id),
  detalhe text not null,
  criado_em timestamptz not null default now(),
  resolvido_em timestamptz,
  resolvido_por text,
  resolucao text
);

-- histórico de ações financeiras (sem dados pessoais além do necessário)
create table if not exists public.fin_hist (
  id    bigint generated always as identity primary key,
  quando timestamptz not null default now(),
  quem  text,
  operacao text not null,
  entidade text not null,
  ref   text,
  detalhe jsonb,
  justificativa text
);
create index if not exists fin_hist_ref_idx on public.fin_hist (entidade, ref);

-- integração (Asaas): eventos recebidos com chave única (idempotência) e estado de sincronização
create table if not exists public.fin_int_eventos (
  provedor text not null,
  evento_id text not null,
  tipo  text not null,
  recurso_id text,
  payload jsonb not null,
  recebido_em timestamptz not null default now(),
  status text not null default 'pendente' check (status in ('pendente','processado','ignorado','alerta','erro')),
  tentativas int not null default 0,
  erro  text,
  processado_em timestamptz,
  primary key (provedor, evento_id)
);

create table if not exists public.fin_int_sync (
  id    bigint generated always as identity primary key,
  provedor text not null,
  entidade text not null check (entidade in ('cliente','cobranca','assinatura','autorizacao_pix')),
  entidade_id text not null,
  ext_id text,
  estado text not null default 'pendente',
  idem_chave text not null unique,
  tentativas int not null default 0,
  ultimo_erro text,
  atualizado_em timestamptz not null default now(),
  unique (provedor, entidade, entidade_id)
);

create table if not exists public.fin_migracao_relatorio (
  id    bigint generated always as identity primary key,
  rodada timestamptz not null,
  item  text not null,
  antes text,
  depois text,
  detalhe text
);

-- ------------------------------------------------------------- segurança: só admin lê; ninguém grava direto
do $$
declare t text;
begin
  foreach t in array array['fin_config','fin_contas','fin_responsaveis','fin_planos','fin_plano_precos','fin_contratos',
    'fin_pausas','fin_cobranca_grupos','fin_cobrancas','fin_pagamentos','fin_estornos','fin_alocacoes',
    'fin_transferencias','fin_mensagens','fin_alertas','fin_hist','fin_int_eventos','fin_int_sync','fin_migracao_relatorio']
  loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon, authenticated', t);
    execute format('grant select on public.%I to authenticated', t);
    execute format('drop policy if exists %I on public.%I', t||'_admin_ler', t);
    execute format('create policy %I on public.%I for select to authenticated using (public.sou_admin())', t||'_admin_ler', t);
  end loop;
end $$;
-- configuração da integração (tokens etc.) nunca é lida pelo navegador, nem por admin
drop policy if exists fin_config_admin_ler on public.fin_config;
create policy fin_config_admin_ler on public.fin_config for select to authenticated
  using (public.sou_admin() and chave not like 'segredo%');
revoke all on public.fin_int_eventos from authenticated;   -- payload bruto do provedor: só serviço
grant select (provedor, evento_id, tipo, recurso_id, recebido_em, status, tentativas, erro, processado_em)
  on public.fin_int_eventos to authenticated;

insert into public.fin_config (chave, valor) values
  ('integracao', '{"provedor":"asaas","ativo":false,"ambiente":"sandbox","observacao":"desativada: nenhuma chamada externa"}'),
  ('desconto_irmaos', '{"ativo":false,"tipo":"pct","valor":0,"a_partir_do":2}'),
  ('lembretes', '{"dias_antes":3,"repetir_atraso_dias":7,"max_lembretes":2}'),
  ('taxas', '{"matricula_centavos":null,"rematricula_centavos":null}'),
  ('formas_indisponiveis', '["asaas_pix","asaas_pix_automatico","asaas_cartao_recorrente"]')
on conflict (chave) do nothing;

-- ------------------------------------------------------------- integridade (gatilhos)
-- uma cobrança nunca recebe mais que o valor final; um pagamento nunca aloca mais que o líquido de estornos
create or replace function public.fin_checa_alocacao() returns trigger
language plpgsql as $$
declare tot bigint; fin bigint; bruto bigint; est bigint; usado bigint;
begin
  select coalesce(sum(valor_centavos),0) into tot from public.fin_alocacoes where cobranca_id = new.cobranca_id;
  select valor_final_centavos into fin from public.fin_cobrancas where id = new.cobranca_id;
  if tot > fin then raise exception 'ZUNART_FIN_ALOCACAO_EXCEDE_COBRANCA: cobrança % receberia % de %', new.cobranca_id, tot, fin; end if;
  if tot < 0 then raise exception 'ZUNART_FIN_ALOCACAO_NEGATIVA: cobrança %', new.cobranca_id; end if;
  select valor_bruto_centavos into bruto from public.fin_pagamentos where id = new.pagamento_id;
  select coalesce(sum(valor_centavos),0) into est from public.fin_estornos where pagamento_id = new.pagamento_id;
  select coalesce(sum(valor_centavos),0) into usado from public.fin_alocacoes where pagamento_id = new.pagamento_id;
  if usado > bruto - est then raise exception 'ZUNART_FIN_ALOCACAO_EXCEDE_PAGAMENTO: pagamento % usaria % de %', new.pagamento_id, usado, bruto - est; end if;
  if usado < 0 then raise exception 'ZUNART_FIN_ALOCACAO_NEGATIVA: pagamento %', new.pagamento_id; end if;
  return null;
end $$;
drop trigger if exists fin_alocacoes_checa on public.fin_alocacoes;
create constraint trigger fin_alocacoes_checa after insert or update on public.fin_alocacoes
  deferrable initially deferred for each row execute function public.fin_checa_alocacao();

-- valor final da cobrança não pode ficar abaixo do que já foi recebido
create or replace function public.fin_checa_cobranca() returns trigger
language plpgsql as $$
declare tot bigint;
begin
  select coalesce(sum(valor_centavos),0) into tot from public.fin_alocacoes where cobranca_id = new.id;
  if tot > new.valor_final_centavos then
    raise exception 'ZUNART_FIN_VALOR_ABAIXO_DO_RECEBIDO: cobrança % já recebeu %', new.id, tot;
  end if;
  if (new.cancelada_em is not null or new.isenta) and tot > 0 then
    raise exception 'ZUNART_FIN_COBRANCA_COM_RECEBIMENTO: estorne antes de cancelar/isentar (cobrança %)', new.id;
  end if;
  return null;
end $$;
drop trigger if exists fin_cobrancas_checa on public.fin_cobrancas;
create constraint trigger fin_cobrancas_checa after update on public.fin_cobrancas
  deferrable initially deferred for each row execute function public.fin_checa_cobranca();

-- registro confirmado nunca some: sem DELETE em pagamentos, alocações, estornos, cobranças e histórico
create or replace function public.fin_sem_apagar() returns trigger
language plpgsql as $$
begin
  raise exception 'ZUNART_FIN_REGISTRO_PERMANENTE: % não pode ser apagado (use estorno/cancelamento)', tg_table_name;
end $$;
do $$
declare t text;
begin
  foreach t in array array['fin_pagamentos','fin_alocacoes','fin_estornos','fin_cobrancas','fin_hist','fin_transferencias']
  loop
    execute format('drop trigger if exists %I on public.%I', t||'_sem_apagar', t);
    execute format('create trigger %I before delete on public.%I for each row execute function public.fin_sem_apagar()', t||'_sem_apagar', t);
  end loop;
end $$;

-- contratos do mesmo aluno não podem se sobrepor
create or replace function public.fin_checa_contrato() returns trigger
language plpgsql as $$
begin
  if exists (select 1 from public.fin_contratos c where c.aluno_id = new.aluno_id and c.id <> new.id
               and c.inicio <= coalesce(new.fim, '9999-12') and new.inicio <= coalesce(c.fim, '9999-12')) then
    raise exception 'ZUNART_FIN_CONTRATO_SOBREPOSTO: aluno % já tem contrato nesse período', new.aluno_id;
  end if;
  return null;
end $$;
drop trigger if exists fin_contratos_checa on public.fin_contratos;
create constraint trigger fin_contratos_checa after insert or update on public.fin_contratos
  deferrable initially deferred for each row execute function public.fin_checa_contrato();

-- ------------------------------------------------------------- visões (leitura do app; herdam a RLS: security_invoker)
create or replace view public.fin_cobrancas_v with (security_invoker = true) as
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

create or replace view public.fin_pagamentos_v with (security_invoker = true) as
select p.*,
  coalesce(e.estornado, 0) as estornado_centavos,
  coalesce(al.alocado, 0) as alocado_centavos,
  p.valor_bruto_centavos - coalesce(e.estornado,0) - coalesce(al.alocado,0) as credito_livre_centavos
from public.fin_pagamentos p
left join (select pagamento_id, sum(valor_centavos) estornado from public.fin_estornos group by pagamento_id) e on e.pagamento_id = p.id
left join (select pagamento_id, sum(valor_centavos) alocado from public.fin_alocacoes group by pagamento_id) al on al.pagamento_id = p.id;

create or replace view public.fin_creditos_v with (security_invoker = true) as
select responsavel_id, sum(credito_livre_centavos) as credito_centavos
  from public.fin_pagamentos_v where responsavel_id is not null and not revisar and credito_livre_centavos > 0
 group by responsavel_id;

grant select on public.fin_cobrancas_v, public.fin_pagamentos_v, public.fin_creditos_v to authenticated;
revoke all on public.fin_cobrancas_v, public.fin_pagamentos_v, public.fin_creditos_v from anon;

-- ------------------------------------------------------------- histórico
create or replace function public.fin_log(op text, ent text, ref text, det jsonb default null, just text default null) returns void
language sql security definer set search_path = public as $$
  insert into public.fin_hist (quem, operacao, entidade, ref, detalhe, justificativa)
  values (coalesce(nullif(public.meu_email(),''), case when public.fin_sou_servico() then 'servico' end), op, ent, ref, det, just) $$;

-- ------------------------------------------------------------- versão (o app usa para saber se o financeiro novo existe)
create or replace function public.fin_versao() returns text
language sql stable as $$ select '2026.12.16-1' $$;

-- ------------------------------------------------------------- cadastros
create or replace function public.fin_salvar_responsavel(p jsonb) returns uuid
language plpgsql security definer set search_path = public as $$
declare rid uuid := nullif(p->>'id','')::uuid;
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(p->>'nome'),'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: informe o nome do responsável'; end if;
  if rid is null then
    insert into public.fin_responsaveis (nome, tel, email, documento, forma_preferida, obs)
    values (btrim(p->>'nome'), nullif(p->>'tel',''), nullif(p->>'email',''), nullif(p->>'documento',''),
            nullif(p->>'forma_preferida',''), nullif(p->>'obs','')) returning id into rid;
    perform public.fin_log('criar','responsavel',rid::text);
  else
    update public.fin_responsaveis set nome = btrim(p->>'nome'), tel = nullif(p->>'tel',''), email = nullif(p->>'email',''),
      documento = nullif(p->>'documento',''), forma_preferida = nullif(p->>'forma_preferida',''), obs = nullif(p->>'obs',''),
      revisar = coalesce((p->>'revisar')::boolean, revisar), atualizado_em = now()
     where id = rid;
    if not found then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: responsável %', rid; end if;
    perform public.fin_log('editar','responsavel',rid::text);
  end if;
  return rid;
end $$;

create or replace function public.fin_salvar_conta(p jsonb) returns uuid
language plpgsql security definer set search_path = public as $$
declare cid uuid := nullif(p->>'id','')::uuid;
begin
  perform public.fin_exige_admin();
  if cid is null then
    insert into public.fin_contas (nome, tipo, saldo_inicial_centavos, saldo_inicial_em)
    values (btrim(p->>'nome'), coalesce(nullif(p->>'tipo',''),'banco'), coalesce((p->>'saldo_inicial_centavos')::bigint,0),
            nullif(p->>'saldo_inicial_em','')::date) returning id into cid;
  else
    update public.fin_contas set nome = btrim(p->>'nome'), tipo = coalesce(nullif(p->>'tipo',''),tipo),
      saldo_inicial_centavos = coalesce((p->>'saldo_inicial_centavos')::bigint, saldo_inicial_centavos),
      saldo_inicial_em = coalesce(nullif(p->>'saldo_inicial_em','')::date, saldo_inicial_em),
      ativa = coalesce((p->>'ativa')::boolean, ativa) where id = cid;
  end if;
  perform public.fin_log('salvar','conta',cid::text);
  return cid;
end $$;

create or replace function public.fin_salvar_plano(p jsonb) returns uuid
language plpgsql security definer set search_path = public as $$
declare pid uuid := nullif(p->>'id','')::uuid;
begin
  perform public.fin_exige_admin();
  if pid is null then
    insert into public.fin_planos (nome, tipo, freq_semanal) values (btrim(p->>'nome'), p->>'tipo', nullif(p->>'freq_semanal','')::smallint)
    returning id into pid;
    if p ? 'valor_centavos' and nullif(p->>'valor_centavos','') is not null then
      insert into public.fin_plano_precos (plano_id, vigente_desde, valor_centavos)
      values (pid, coalesce(nullif(p->>'vigente_desde',''), '2000-01'), (p->>'valor_centavos')::bigint);
    end if;
  else
    update public.fin_planos set nome = btrim(p->>'nome'), freq_semanal = nullif(p->>'freq_semanal','')::smallint,
      ativo = coalesce((p->>'ativo')::boolean, ativo) where id = pid;
  end if;
  perform public.fin_log('salvar','plano',pid::text);
  return pid;
end $$;

-- preço do plano vigente na competência
create or replace function public.fin_preco_plano(pid uuid, comp text) returns bigint
language sql stable as $$
  select valor_centavos from public.fin_plano_precos where plano_id = pid and vigente_desde <= comp
   order by vigente_desde desc limit 1 $$;

-- reajuste: aplicar=false só mostra a prévia (contratos afetados, antes/depois); nunca mexe em cobranças existentes
create or replace function public.fin_reajustar_plano(pid uuid, vigente text, novo bigint, aplicar boolean) returns jsonb
language plpgsql security definer set search_path = public as $$
declare res jsonb;
begin
  perform public.fin_exige_admin();
  if not public.fin_comp_ok(vigente) then raise exception 'ZUNART_FIN_DADO_INVALIDO: competência de vigência'; end if;
  if vigente <= public.fin_comp_de(public.fin_hoje()) and aplicar and exists (
       select 1 from public.fin_cobrancas c join public.fin_contratos k on k.id = c.contrato_id
        where k.plano_id = pid and c.competencia >= vigente and c.cancelada_em is null) then
    raise exception 'ZUNART_FIN_REAJUSTE_RETROATIVO: já existem mensalidades geradas a partir de %; escolha uma vigência futura', vigente;
  end if;
  select jsonb_build_object('plano', pid, 'vigente_desde', vigente, 'valor_antes', public.fin_preco_plano(pid, vigente),
         'valor_novo', novo,
         'contratos_afetados', (select count(*) from public.fin_contratos k where k.plano_id = pid and k.valor_negociado_centavos is null
                                  and coalesce(k.fim,'9999-12') >= vigente),
         'contratos_com_valor_negociado_nao_mudam', (select count(*) from public.fin_contratos k where k.plano_id = pid
                                  and k.valor_negociado_centavos is not null and coalesce(k.fim,'9999-12') >= vigente),
         'aplicado', aplicar) into res;
  if aplicar then
    insert into public.fin_plano_precos (plano_id, vigente_desde, valor_centavos) values (pid, vigente, novo)
    on conflict (plano_id, vigente_desde) do update set valor_centavos = excluded.valor_centavos;
    perform public.fin_log('reajuste','plano',pid::text,res);
  end if;
  return res;
end $$;

-- define/troca o contrato do aluno a partir de uma competência: fecha o anterior (histórico preservado)
create or replace function public.fin_definir_contrato(p jsonb) returns uuid
language plpgsql security definer set search_path = public as $$
declare aid text := p->>'aluno_id'; ini text := p->>'inicio'; atual public.fin_contratos; cid uuid;
begin
  perform public.fin_exige_admin();
  if coalesce(aid,'') = '' or not public.fin_comp_ok(coalesce(ini,'')) then raise exception 'ZUNART_FIN_DADO_INVALIDO: aluno e competência de início'; end if;
  if not exists (select 1 from public.dados where tabela='alunos' and id = aid) then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno %', aid; end if;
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
        obs = nullif(p->>'obs',''), revisar = false, revisar_motivo = null
       where id = atual.id;
      perform public.fin_log('corrigir','contrato',atual.id::text,p, nullif(p->>'justificativa',''));
      return atual.id;
    end if;
    update public.fin_contratos set fim = public.fin_comp_add(ini,-1), motivo_fim = coalesce(nullif(p->>'justificativa',''),'alteração de plano/valor')
     where id = atual.id;
  end if;
  insert into public.fin_contratos (aluno_id, responsavel_id, plano_id, valor_negociado_centavos, desconto_fixo_centavos, desconto_pct,
                                    dia_venc, inicio, meses_cobranca, obs, criado_por)
  values (aid, (p->>'responsavel_id')::uuid, (p->>'plano_id')::uuid, nullif(p->>'valor_negociado_centavos','')::bigint,
          coalesce(nullif(p->>'desconto_fixo_centavos','')::bigint,0), coalesce(nullif(p->>'desconto_pct','')::numeric,0),
          (p->>'dia_venc')::smallint, ini,
          case when jsonb_typeof(p->'meses_cobranca') = 'array' then array(select jsonb_array_elements_text(p->'meses_cobranca')::smallint) end,
          nullif(p->>'obs',''), public.meu_email())
  returning id into cid;
  perform public.fin_log(case when atual.id is null then 'criar' else 'alterar' end,'contrato',cid::text,p, nullif(p->>'justificativa',''));
  return cid;
end $$;

-- saída/encerramento: não apaga nem cancela dívidas antigas
create or replace function public.fin_encerrar_contrato(aid text, ultima text, motivo text) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  if not public.fin_comp_ok(coalesce(ultima,'')) then raise exception 'ZUNART_FIN_DADO_INVALIDO: última competência'; end if;
  update public.fin_contratos set fim = greatest(inicio, ultima), motivo_fim = motivo where aluno_id = aid and fim is null;
  perform public.fin_log('encerrar','contrato',aid,jsonb_build_object('ultima',ultima),motivo);
end $$;

create or replace function public.fin_pausar(aid text, tipo text, de text, ate text, motivo text) returns uuid
language plpgsql security definer set search_path = public as $$
declare cid uuid; pid uuid;
begin
  perform public.fin_exige_admin();
  select id into cid from public.fin_contratos where aluno_id = aid and fim is null;
  if cid is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno sem contrato ativo'; end if;
  insert into public.fin_pausas (contrato_id, tipo, de, ate, motivo) values (cid, tipo, de, nullif(ate,''), motivo) returning id into pid;
  perform public.fin_log('pausar','contrato',cid::text,jsonb_build_object('tipo',tipo,'de',de,'ate',ate),motivo);
  return pid;
end $$;

-- retorno: fecha a pausa aberta na competência anterior ao retorno
create or replace function public.fin_retomar(aid text, volta text) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  update public.fin_pausas p set ate = greatest(p.de, public.fin_comp_add(volta,-1))
    from public.fin_contratos c where c.id = p.contrato_id and c.aluno_id = aid and p.ate is null;
  perform public.fin_log('retomar','contrato',aid,jsonb_build_object('volta',volta));
end $$;

-- ------------------------------------------------------------- geração de mensalidades
-- prévia: o que seria gerado na competência (nada é gravado)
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
          + case when coalesce((irm->>'ativo')::boolean,false) and o.n_irmao >= coalesce((irm->>'a_partir_do')::int,2)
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

-- gera de verdade (idempotente; trava por competência; dois admins ao mesmo tempo não duplicam)
create or replace function public.fin_gerar_mes(comp text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare r record; criadas int := 0; puladas int := 0; ja int := 0; cid uuid; pid uuid;
begin
  perform public.fin_exige_admin();
  if comp > public.fin_comp_de(public.fin_hoje() + 62) then
    raise exception 'ZUNART_FIN_GERACAO_FUTURA: só é possível gerar até 2 meses à frente';
  end if;
  perform pg_advisory_xact_lock(hashtext('fin_gerar:'||comp));
  for r in select * from public.fin_previa_mes(comp) loop
    if r.acao <> 'gerar' then
      if r.motivo = 'já existe mensalidade desta competência' then ja := ja + 1; else puladas := puladas + 1; end if;
      continue;
    end if;
    insert into public.fin_cobrancas (tipo, aluno_id, contrato_id, responsavel_id, competencia, vencimento, descricao,
                                      valor_original_centavos, desconto_centavos, isenta, isencao_motivo, origem, criado_por)
    values ('mensalidade', r.aluno_id, r.contrato_id, r.responsavel_id, comp, r.vencimento, 'Mensalidade '||comp,
            r.valor_original_centavos, r.desconto_centavos, r.isenta, case when r.isenta then 'plano '||r.plano end, 'geracao', public.meu_email())
    on conflict (aluno_id, competencia) where tipo = 'mensalidade' and cancelada_em is null do nothing
    returning id into cid;
    if cid is null then ja := ja + 1; continue; end if;
    criadas := criadas + 1;
    -- permuta: quitada por contrapartida, que NÃO entra no caixa
    if r.permuta and r.valor_final_centavos > 0 then
      insert into public.fin_pagamentos (responsavel_id, data_pagamento, forma, valor_bruto_centavos, origem, idem_chave, conciliacao, obs, criado_por)
      values (r.responsavel_id, r.vencimento, 'permuta', r.valor_final_centavos, 'geracao', 'permuta:'||cid, 'conciliado', 'permuta (não é dinheiro)', public.meu_email())
      returning id into pid;
      insert into public.fin_alocacoes (pagamento_id, cobranca_id, valor_centavos, criado_por) values (pid, cid, r.valor_final_centavos, public.meu_email());
    end if;
    cid := null;
  end loop;
  perform public.fin_log('gerar_mes','competencia',comp,jsonb_build_object('criadas',criadas,'ja_existiam',ja,'puladas',puladas));
  return jsonb_build_object('competencia',comp,'criadas',criadas,'ja_existiam',ja,'puladas',puladas);
end $$;

-- cobrança avulsa (matrícula, figurino, aula avulsa...) ou mensalidade de mês anterior legítima
create or replace function public.fin_criar_cobranca(p jsonb) returns uuid
language plpgsql security definer set search_path = public as $$
declare cid uuid; comp text := p->>'competencia'; aid text := nullif(p->>'aluno_id',''); rid uuid := nullif(p->>'responsavel_id','')::uuid;
begin
  perform public.fin_exige_admin();
  if not public.fin_comp_ok(coalesce(comp,'')) then raise exception 'ZUNART_FIN_DADO_INVALIDO: competência'; end if;
  if (p->>'valor_original_centavos') is null or (p->>'valor_original_centavos')::bigint < 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: valor'; end if;
  if aid is not null and rid is null then
    select responsavel_id into rid from public.fin_contratos where aluno_id = aid and inicio <= comp and coalesce(fim,'9999-12') >= comp;
  end if;
  insert into public.fin_cobrancas (tipo, aluno_id, contrato_id, responsavel_id, competencia, vencimento, descricao,
                                    valor_original_centavos, desconto_centavos, acrescimo_centavos, origem, criado_por, grupo_id)
  values (p->>'tipo', aid,
          (select id from public.fin_contratos where aluno_id = aid and inicio <= comp and coalesce(fim,'9999-12') >= comp),
          rid, comp, (p->>'vencimento')::date, nullif(p->>'descricao',''),
          (p->>'valor_original_centavos')::bigint, coalesce(nullif(p->>'desconto_centavos','')::bigint,0),
          coalesce(nullif(p->>'acrescimo_centavos','')::bigint,0), 'manual', public.meu_email(), nullif(p->>'grupo_id','')::uuid)
  returning id into cid;
  perform public.fin_log('criar','cobranca',cid::text,p,nullif(p->>'justificativa',''));
  return cid;
exception when unique_violation then
  raise exception 'ZUNART_FIN_MENSALIDADE_DUPLICADA: já existe mensalidade de % para este aluno', comp;
end $$;

create or replace function public.fin_ajustar_cobranca(cid uuid, p jsonb, justificativa text) returns void
language plpgsql security definer set search_path = public as $$
declare antes public.fin_cobrancas;
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(justificativa),'') = '' then raise exception 'ZUNART_FIN_JUSTIFICATIVA: informe o motivo'; end if;
  select * into antes from public.fin_cobrancas where id = cid for update;
  if not found then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: cobrança'; end if;
  if antes.cancelada_em is not null then raise exception 'ZUNART_FIN_COBRANCA_CANCELADA'; end if;
  update public.fin_cobrancas set
    vencimento = coalesce(nullif(p->>'vencimento','')::date, vencimento),
    desconto_centavos = coalesce(nullif(p->>'desconto_centavos','')::bigint, desconto_centavos),
    acrescimo_centavos = coalesce(nullif(p->>'acrescimo_centavos','')::bigint, acrescimo_centavos),
    descricao = coalesce(nullif(p->>'descricao',''), descricao),
    revisar = coalesce((p->>'revisar')::boolean, revisar)
   where id = cid;
  perform public.fin_log('ajustar','cobranca',cid::text,
    jsonb_build_object('antes',jsonb_build_object('vencimento',antes.vencimento,'desconto',antes.desconto_centavos,'acrescimo',antes.acrescimo_centavos),'novo',p), justificativa);
end $$;

create or replace function public.fin_cancelar_cobranca(cid uuid, motivo text) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(motivo),'') = '' then raise exception 'ZUNART_FIN_JUSTIFICATIVA: informe o motivo'; end if;
  update public.fin_cobrancas set cancelada_em = now(), cancel_motivo = motivo where id = cid and cancelada_em is null;
  if not found then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: cobrança ativa'; end if;
  perform public.fin_log('cancelar','cobranca',cid::text,null,motivo);
end $$;

create or replace function public.fin_isentar_cobranca(cid uuid, motivo text) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(motivo),'') = '' then raise exception 'ZUNART_FIN_JUSTIFICATIVA: informe o motivo'; end if;
  update public.fin_cobrancas set isenta = true, isencao_motivo = motivo where id = cid and cancelada_em is null;
  if not found then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: cobrança ativa'; end if;
  perform public.fin_log('isentar','cobranca',cid::text,null,motivo);
end $$;

-- cobrança familiar unificada: agrupa as cobranças dos irmãos (cada aluno continua discriminado)
create or replace function public.fin_agrupar_familia(rid uuid, comp text) returns uuid
language plpgsql security definer set search_path = public as $$
declare gid uuid;
begin
  perform public.fin_exige_admin();
  select id into gid from public.fin_cobranca_grupos where responsavel_id = rid and competencia = comp;
  if gid is null then
    insert into public.fin_cobranca_grupos (responsavel_id, competencia, descricao) values (rid, comp, 'Cobrança familiar '||comp) returning id into gid;
  end if;
  update public.fin_cobrancas set grupo_id = gid where responsavel_id = rid and competencia = comp and cancelada_em is null and grupo_id is null;
  perform public.fin_log('agrupar','grupo',gid::text);
  return gid;
end $$;

-- ------------------------------------------------------------- recebimentos
-- p: {idem_chave, responsavel_id?, data, forma, valor_bruto_centavos, taxa_centavos?, conta_id?, comprovante_id?,
--     comprovante_txt?, obs?, alocacoes:[{cobranca_id, valor_centavos}]}. O que sobrar vira crédito do responsável.
-- Repetir a mesma chamada (timeout, toque duplo) devolve o mesmo pagamento, sem segunda baixa.
create or replace function public.fin_receber(p jsonb) returns jsonb
language plpgsql security definer set search_path = public as $$
declare pid uuid; idem text := p->>'idem_chave'; h text; rid uuid := nullif(p->>'responsavel_id','')::uuid;
        bruto bigint := (p->>'valor_bruto_centavos')::bigint; taxa bigint := coalesce(nullif(p->>'taxa_centavos','')::bigint,0);
        a jsonb; soma bigint := 0; c record; v bigint; forma text := p->>'forma'; dt date := (p->>'data')::date; ex public.fin_pagamentos;
begin
  perform public.fin_exige_admin();
  if coalesce(idem,'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: idem_chave'; end if;
  h := md5((p - 'comprovante_id' - 'comprovante_txt' - 'obs')::text);
  select * into ex from public.fin_pagamentos where idem_chave = idem;
  if found then
    if ex.idem_hash is distinct from h then raise exception 'ZUNART_FIN_IDEM_CONFLITO: chave já usada com outros dados'; end if;
    return jsonb_build_object('pagamento_id', ex.id, 'repetido', true);
  end if;
  if bruto is null or bruto <= 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: valor recebido'; end if;
  if taxa < 0 or taxa > bruto then raise exception 'ZUNART_FIN_DADO_INVALIDO: taxa'; end if;
  if dt is null or dt > public.fin_hoje() then raise exception 'ZUNART_FIN_DADO_INVALIDO: data do pagamento não pode ser futura'; end if;
  if forma = 'legado' or forma in (select jsonb_array_elements_text(valor) from public.fin_config where chave = 'formas_indisponiveis') then
    raise exception 'ZUNART_FIN_FORMA_INDISPONIVEL: % ainda não está integrado', forma;
  end if;
  -- trava as cobranças em ordem fixa (evita impasse entre dois aparelhos)
  for c in select co.* from public.fin_cobrancas co
            where co.id in (select (x->>'cobranca_id')::uuid from jsonb_array_elements(coalesce(p->'alocacoes','[]')) x)
            order by co.id for update loop
    if c.cancelada_em is not null or c.isenta then raise exception 'ZUNART_FIN_COBRANCA_INATIVA: cobrança % está cancelada/isenta', c.id; end if;
    if rid is null then rid := c.responsavel_id; end if;
  end loop;
  -- acréscimo repassado ao responsável (ex.: taxa do cartão), na mesma transação do recebimento
  for a in select * from jsonb_array_elements(coalesce(p->'acrescimos','[]')) loop
    v := (a->>'valor_centavos')::bigint;
    if v is null or v <= 0 or coalesce(btrim(a->>'motivo'),'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: acréscimo'; end if;
    update public.fin_cobrancas set acrescimo_centavos = acrescimo_centavos + v where id = (a->>'cobranca_id')::uuid and cancelada_em is null and not isenta;
    if not found then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: cobrança do acréscimo'; end if;
    perform public.fin_log('acrescimo','cobranca',a->>'cobranca_id',jsonb_build_object('valor',v), a->>'motivo');
  end loop;
  insert into public.fin_pagamentos (responsavel_id, data_pagamento, forma, valor_bruto_centavos, taxa_centavos, conta_id,
          disponivel_previsto, disponivel_em, conciliacao, origem, idem_chave, idem_hash, comprovante_id, comprovante_txt, obs, criado_por)
  values (rid, dt, forma, bruto, taxa, nullif(p->>'conta_id','')::uuid,
          coalesce(nullif(p->>'disponivel_previsto','')::date, case when forma in ('dinheiro','pix','transferencia') then dt end),
          case when forma = 'dinheiro' then dt end, 'pendente', 'manual', idem, h,
          nullif(p->>'comprovante_id',''), nullif(p->>'comprovante_txt',''), nullif(p->>'obs',''), public.meu_email())
  returning id into pid;
  for a in select * from jsonb_array_elements(coalesce(p->'alocacoes','[]')) loop
    v := (a->>'valor_centavos')::bigint;
    if v is null or v <= 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: valor alocado'; end if;
    select saldo_centavos into c from public.fin_cobrancas_v where id = (a->>'cobranca_id')::uuid;
    if v > c.saldo_centavos then
      raise exception 'ZUNART_FIN_JA_RECEBIDA: a cobrança % tem saldo de % (outro aparelho pode ter registrado antes)', a->>'cobranca_id', c.saldo_centavos;
    end if;
    insert into public.fin_alocacoes (pagamento_id, cobranca_id, valor_centavos, criado_por) values (pid, (a->>'cobranca_id')::uuid, v, public.meu_email());
    soma := soma + v;
  end loop;
  if soma > bruto then raise exception 'ZUNART_FIN_DADO_INVALIDO: distribuição maior que o valor recebido'; end if;
  if bruto - soma > 0 and rid is null then
    raise exception 'ZUNART_FIN_CREDITO_SEM_RESPONSAVEL: sobra de % sem responsável para guardar o crédito', bruto - soma;
  end if;
  perform public.fin_log('receber','pagamento',pid::text,jsonb_build_object('valor',bruto,'forma',forma,'alocado',soma,'credito',bruto-soma));
  return jsonb_build_object('pagamento_id', pid, 'repetido', false, 'alocado', soma, 'credito', bruto - soma);
end $$;

-- usa crédito (sobra de pagamentos anteriores) para quitar uma cobrança
create or replace function public.fin_usar_credito(rid uuid, cid uuid, valor bigint) returns bigint
language plpgsql security definer set search_path = public as $$
declare r record; falta bigint := valor; usar bigint; saldo bigint;
begin
  perform public.fin_exige_admin();
  perform pg_advisory_xact_lock(hashtext('fin_credito:'||rid::text));
  perform 1 from public.fin_cobrancas where id = cid for update;
  select saldo_centavos into saldo from public.fin_cobrancas_v where id = cid;
  if valor <= 0 or valor > saldo then raise exception 'ZUNART_FIN_DADO_INVALIDO: valor maior que o saldo da cobrança (%)', saldo; end if;
  for r in select id, credito_livre_centavos from public.fin_pagamentos_v
            where responsavel_id = rid and credito_livre_centavos > 0 and not revisar order by data_pagamento, criado_em loop
    exit when falta = 0;
    usar := least(falta, r.credito_livre_centavos);
    insert into public.fin_alocacoes (pagamento_id, cobranca_id, valor_centavos, criado_por) values (r.id, cid, usar, public.meu_email());
    falta := falta - usar;
  end loop;
  if falta > 0 then raise exception 'ZUNART_FIN_CREDITO_INSUFICIENTE: faltam %', falta; end if;
  perform public.fin_log('usar_credito','cobranca',cid::text,jsonb_build_object('valor',valor,'responsavel',rid));
  return valor;
end $$;

-- estorno: primeiro consome a sobra (crédito) do pagamento, depois desfaz alocações (competência mais recente primeiro)
create or replace function public.fin_estornar(pid uuid, valor bigint, motivo text, idem text, dt date default null, origem_ text default 'manual') returns uuid
language plpgsql security definer set search_path = public as $$
declare p record; eid uuid; resto bigint; livre bigint; r record; tira bigint;
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(motivo),'') = '' then raise exception 'ZUNART_FIN_JUSTIFICATIVA: informe o motivo do estorno'; end if;
  select id into eid from public.fin_estornos where idem_chave = idem;
  if found then return eid; end if;
  perform 1 from public.fin_pagamentos where id = pid for update;
  select * into p from public.fin_pagamentos_v where id = pid;
  if not found then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: pagamento'; end if;
  if valor <= 0 or valor > p.valor_bruto_centavos - p.estornado_centavos then
    raise exception 'ZUNART_FIN_DADO_INVALIDO: estorno maior que o valor ainda não estornado (%)', p.valor_bruto_centavos - p.estornado_centavos;
  end if;
  insert into public.fin_estornos (pagamento_id, valor_centavos, data, motivo, origem, idem_chave, criado_por)
  values (pid, valor, coalesce(dt, public.fin_hoje()), motivo, origem_, idem, public.meu_email()) returning id into eid;
  livre := greatest(p.credito_livre_centavos, 0);
  resto := valor - least(valor, livre);
  for r in select a.cobranca_id, sum(a.valor_centavos) v, max(c.competencia) comp
             from public.fin_alocacoes a join public.fin_cobrancas c on c.id = a.cobranca_id
            where a.pagamento_id = pid group by a.cobranca_id having sum(a.valor_centavos) > 0
            order by max(c.competencia) desc, a.cobranca_id loop
    exit when resto = 0;
    tira := least(resto, r.v);
    insert into public.fin_alocacoes (pagamento_id, cobranca_id, valor_centavos, estorno_id, criado_por) values (pid, r.cobranca_id, -tira, eid, public.meu_email());
    resto := resto - tira;
  end loop;
  perform public.fin_log('estornar','pagamento',pid::text,jsonb_build_object('valor',valor),motivo);
  return eid;
end $$;

-- correção de dados do pagamento (não muda valor: valor errado = estorno + novo recebimento)
create or replace function public.fin_corrigir_pagamento(pid uuid, p jsonb, justificativa text) returns void
language plpgsql security definer set search_path = public as $$
declare antes public.fin_pagamentos;
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(justificativa),'') = '' then raise exception 'ZUNART_FIN_JUSTIFICATIVA: informe o motivo'; end if;
  select * into antes from public.fin_pagamentos where id = pid for update;
  if not found then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: pagamento'; end if;
  if nullif(p->>'data','')::date > public.fin_hoje() then raise exception 'ZUNART_FIN_DADO_INVALIDO: data futura'; end if;
  update public.fin_pagamentos set
    data_pagamento = coalesce(nullif(p->>'data','')::date, data_pagamento),
    forma = coalesce(nullif(p->>'forma',''), forma),
    conta_id = coalesce(nullif(p->>'conta_id','')::uuid, conta_id),
    taxa_centavos = coalesce(nullif(p->>'taxa_centavos','')::bigint, taxa_centavos),
    comprovante_txt = coalesce(nullif(p->>'comprovante_txt',''), comprovante_txt),
    responsavel_id = coalesce(nullif(p->>'responsavel_id','')::uuid, responsavel_id),
    revisar = coalesce((p->>'revisar')::boolean, revisar),
    revisar_motivo = case when (p->>'revisar')::boolean is false then null else revisar_motivo end
   where id = pid;
  perform public.fin_log('corrigir','pagamento',pid::text,
    jsonb_build_object('antes',jsonb_build_object('data',antes.data_pagamento,'forma',antes.forma,'taxa',antes.taxa_centavos),'novo',p), justificativa);
end $$;

-- distribui um pagamento já registrado (ex.: legado marcado para revisão) em cobranças
create or replace function public.fin_alocar(pid uuid, cid uuid, valor bigint, justificativa text) returns void
language plpgsql security definer set search_path = public as $$
declare livre bigint; saldo bigint;
begin
  perform public.fin_exige_admin();
  perform 1 from public.fin_pagamentos where id = pid for update;
  perform 1 from public.fin_cobrancas where id = cid for update;
  select credito_livre_centavos into livre from public.fin_pagamentos_v where id = pid;
  select saldo_centavos into saldo from public.fin_cobrancas_v where id = cid;
  if valor <= 0 or valor > livre or valor > saldo then raise exception 'ZUNART_FIN_DADO_INVALIDO: livre % / saldo %', livre, saldo; end if;
  insert into public.fin_alocacoes (pagamento_id, cobranca_id, valor_centavos, criado_por) values (pid, cid, valor, public.meu_email());
  perform public.fin_log('alocar','pagamento',pid::text,jsonb_build_object('cobranca',cid,'valor',valor),justificativa);
end $$;

create or replace function public.fin_conciliar(pid uuid, estado text, disponivel date, p_obs text) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  if estado not in ('pendente','conciliado','divergente') then raise exception 'ZUNART_FIN_DADO_INVALIDO: estado'; end if;
  if estado = 'conciliado' and disponivel is null and not exists (select 1 from public.fin_pagamentos where id = pid and disponivel_em is not null) then
    raise exception 'ZUNART_FIN_CONCILIACAO_SEM_EVIDENCIA: informe a data em que o dinheiro apareceu na conta';
  end if;
  update public.fin_pagamentos set conciliacao = estado, disponivel_em = coalesce(disponivel, disponivel_em), conciliacao_obs = p_obs where id = pid;
  perform public.fin_log('conciliar','pagamento',pid::text,jsonb_build_object('estado',estado,'disponivel',disponivel),p_obs);
end $$;

create or replace function public.fin_transferir(p jsonb) returns uuid
language plpgsql security definer set search_path = public as $$
declare tid uuid;
begin
  perform public.fin_exige_admin();
  select id into tid from public.fin_transferencias where idem_chave = p->>'idem_chave';
  if found then return tid; end if;
  insert into public.fin_transferencias (de_conta, para_conta, valor_centavos, data, motivo, idem_chave, criado_por)
  values ((p->>'de_conta')::uuid, (p->>'para_conta')::uuid, (p->>'valor_centavos')::bigint, (p->>'data')::date, nullif(p->>'motivo',''), p->>'idem_chave', public.meu_email())
  returning id into tid;
  perform public.fin_log('transferir','conta',tid::text,p);
  return tid;
end $$;

create or replace function public.fin_registrar_msg(cid uuid, modelo text, estado text) returns void
language plpgsql security definer set search_path = public as $$
declare s text;
begin
  perform public.fin_exige_admin();
  select situacao into s from public.fin_cobrancas_v where id = cid;
  if s in ('paga','isenta','cancelada') and modelo not in ('recibo','confirmacao','parcial') then
    raise exception 'ZUNART_FIN_COBRANCA_INDEVIDA: cobrança % está %', cid, s;
  end if;
  insert into public.fin_mensagens (cobranca_id, modelo, estado, por) values (cid, modelo, estado, public.meu_email());
end $$;

-- regras editáveis pelo admin (a integração e segredos NÃO são editáveis por aqui)
create or replace function public.fin_salvar_config(k text, v jsonb) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  if k not in ('desconto_irmaos','lembretes','taxas') then raise exception 'ZUNART_FIN_DADO_INVALIDO: configuração % não é editável pelo app', k; end if;
  insert into public.fin_config (chave, valor) values (k, v) on conflict (chave) do update set valor = excluded.valor, atualizado_em = now();
  perform public.fin_log('config','config',k,v);
end $$;

create or replace function public.fin_resolver_alerta(aid bigint, p_resolucao text) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  update public.fin_alertas set resolvido_em = now(), resolvido_por = public.meu_email(), resolucao = p_resolucao where id = aid and resolvido_em is null;
end $$;

-- ------------------------------------------------------------- painel (cada indicador com definição explícita)
-- visão competência: cobranças cuja competência = mes. visão caixa: pagamentos com data no mês.
create or replace function public.fin_painel(mes text) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare h date := public.fin_hoje(); r jsonb; ativas record; cx record; proj jsonb; contas jsonb;
begin
  perform public.fin_exige_admin();
  select
    coalesce(sum(valor_final_centavos) filter (where situacao not in ('cancelada','isenta')),0) prevista,
    coalesce(sum(recebido_centavos) filter (where situacao not in ('cancelada','isenta')),0) recebida,
    coalesce(sum(saldo_centavos) filter (where situacao not in ('cancelada','isenta')),0) saldo,
    coalesce(sum(saldo_centavos) filter (where situacao not in ('cancelada','isenta') and vencimento >= h),0) a_vencer,
    coalesce(sum(saldo_centavos) filter (where vencida),0) vencido,
    coalesce(sum(valor_final_centavos) filter (where situacao not in ('cancelada','isenta') and vencimento < h),0) base_venc,
    count(*) filter (where situacao = 'parcial') n_parciais,
    coalesce(sum(recebido_centavos) filter (where situacao = 'parcial'),0) v_parciais,
    count(*) filter (where situacao not in ('cancelada')) n_cobrancas,
    count(*) filter (where situacao = 'isenta') n_isentas
  into ativas from public.fin_cobrancas_v where competencia = mes;
  select
    coalesce(sum(valor_bruto_centavos) filter (where forma not in ('permuta','legado')),0) bruto,
    coalesce(sum(taxa_centavos) filter (where forma not in ('permuta','legado')),0) taxas,
    coalesce(sum(valor_bruto_centavos) filter (where forma = 'permuta'),0) permutas,
    coalesce(sum(valor_bruto_centavos) filter (where forma = 'legado'),0) legado
  into cx from public.fin_pagamentos where fin_comp_de(data_pagamento) = mes;
  select jsonb_build_object(
    'd30', jsonb_build_object('constituida', coalesce(sum(saldo_centavos) filter (where vencimento > h and vencimento <= h+30),0)),
    'd60', jsonb_build_object('constituida', coalesce(sum(saldo_centavos) filter (where vencimento > h and vencimento <= h+60),0)),
    'd90', jsonb_build_object('constituida', coalesce(sum(saldo_centavos) filter (where vencimento > h and vencimento <= h+90),0)))
  into proj from public.fin_cobrancas_v where situacao in ('aberta','parcial','prevista');
  -- projeção: contratos ativos em competências ainda NÃO geradas (não soma com as cobranças existentes)
  proj := proj || (select jsonb_object_agg('proj_'||n.n, coalesce(x.v,0)) from (values (30),(60),(90)) n(n) left join (
    select nn.n as n2, sum(greatest(0, b.base - ct.desconto_fixo_centavos - round(b.base * ct.desconto_pct / 100.0)::bigint)) as v
      from (values (30),(60),(90)) nn(n)
      cross join lateral (select public.fin_comp_add(public.fin_comp_de(h), i) comp from generate_series(0,3) i) g
      join public.fin_contratos ct on ct.inicio <= g.comp and coalesce(ct.fim,'9999-12') >= g.comp
      join public.fin_planos pl on pl.id = ct.plano_id and pl.tipo not in ('bolsa_integral','isencao','permuta')
      cross join lateral (select coalesce(ct.valor_negociado_centavos, public.fin_preco_plano(ct.plano_id, g.comp), 0) as base) b
     where public.fin_venc(g.comp, ct.dia_venc) > h and public.fin_venc(g.comp, ct.dia_venc) <= h + nn.n
       and not exists (select 1 from public.fin_cobrancas c where c.aluno_id = ct.aluno_id and c.competencia = g.comp and c.tipo='mensalidade' and c.cancelada_em is null)
       and not exists (select 1 from public.fin_pausas z where z.contrato_id = ct.id and z.de <= g.comp and coalesce(z.ate,'9999-12') >= g.comp)
     group by nn.n) x on x.n2 = n.n);
  select coalesce(jsonb_agg(jsonb_build_object('id',c.id,'nome',c.nome,'tipo',c.tipo,
      'saldo_inicial',c.saldo_inicial_centavos,
      'entradas', coalesce((select sum(p.liquido_centavos) from public.fin_pagamentos p where p.conta_id = c.id and p.forma not in ('permuta','legado')
                             and (p.disponivel_em is not null)),0),
      'a_disponibilizar', coalesce((select sum(p.liquido_centavos) from public.fin_pagamentos p where p.conta_id = c.id and p.forma not in ('permuta','legado')
                             and p.disponivel_em is null),0),
      'estornos', coalesce((select sum(e.valor_centavos) from public.fin_estornos e join public.fin_pagamentos p on p.id = e.pagamento_id where p.conta_id = c.id),0),
      'transf_entrada', coalesce((select sum(t.valor_centavos) from public.fin_transferencias t where t.para_conta = c.id),0),
      'transf_saida', coalesce((select sum(t.valor_centavos) from public.fin_transferencias t where t.de_conta = c.id),0)) order by c.nome),'[]')
  into contas from public.fin_contas c where c.ativa;
  r := jsonb_build_object(
    'mes', mes, 'hoje', h,
    'competencia', jsonb_build_object(
       'prevista', ativas.prevista, 'recebida', ativas.recebida, 'saldo', ativas.saldo, 'a_vencer', ativas.a_vencer,
       'vencido', ativas.vencido, 'parciais_qtd', ativas.n_parciais, 'parciais_recebido', ativas.v_parciais,
       'inadimplencia_reais', ativas.vencido,
       'inadimplencia_pct', case when ativas.base_venc > 0 then round(ativas.vencido * 100.0 / ativas.base_venc, 1) end,
       'cobrancas', ativas.n_cobrancas, 'isentas', ativas.n_isentas),
    'caixa', jsonb_build_object(
       'recebido_bruto', cx.bruto,
       'estornos', coalesce((select sum(e.valor_centavos) from public.fin_estornos e join public.fin_pagamentos p on p.id = e.pagamento_id
                              where public.fin_comp_de(e.data) = mes and p.forma not in ('permuta','legado')),0),
       'taxas', cx.taxas, 'permutas_nao_caixa', cx.permutas, 'legado_revisar', cx.legado),
    'projecao', proj, 'contas', contas,
    'definicoes', jsonb_build_object(
       'prevista','soma do valor final das cobranças da competência (sem canceladas e isentas)',
       'recebida','soma do que foi alocado a essas cobranças, em qualquer data de pagamento',
       'saldo','prevista − recebida',
       'a_vencer','saldo das cobranças da competência com vencimento hoje ou depois',
       'vencido','saldo das cobranças da competência com vencimento antes de hoje',
       'inadimplencia_pct','vencido ÷ valor final das cobranças da competência já vencidas × 100 (vazio se nada venceu)',
       'recebido_bruto','pagamentos com data no mês, sem permutas',
       'liquido','recebido_bruto − estornos do mês − taxas (taxa descontada uma vez, no pagamento)',
       'projecao','constituída = saldo de cobranças já geradas que vencem na janela; projetada = contratos ativos em competências ainda não geradas'));
  return r;
end $$;

-- ------------------------------------------------------------- integração (webhook): só o serviço chama; idempotente
create or replace function public.fin_webhook_registrar(prov text, evento jsonb) returns jsonb
language plpgsql security definer set search_path = public as $$
declare eid text := evento->>'id'; v_tipo text := evento->>'event'; ativo boolean; ins int;
begin
  if not public.fin_sou_servico() then raise exception 'ZUNART_FIN_SO_SERVICO' using errcode = '42501'; end if;
  if coalesce(eid,'') = '' or coalesce(v_tipo,'') = '' then raise exception 'ZUNART_FIN_EVENTO_INVALIDO'; end if;
  insert into public.fin_int_eventos (provedor, evento_id, tipo, recurso_id, payload)
  values (prov, eid, v_tipo, coalesce(evento#>>'{payment,id}', evento#>>'{subscription,id}', evento#>>'{authorization,id}'), evento)
  on conflict do nothing;
  get diagnostics ins = row_count;
  if ins = 0 then return jsonb_build_object('status','duplicado'); end if;
  select coalesce((valor->>'ativo')::boolean,false) into ativo from public.fin_config where chave = 'integracao';
  if not coalesce(ativo,false) then
    update public.fin_int_eventos set status = 'ignorado', erro = 'integração desativada', processado_em = now() where provedor = prov and evento_id = eid;
    return jsonb_build_object('status','ignorado');
  end if;
  return public.fin_webhook_processar(prov, eid);
end $$;

create or replace function public.fin_webhook_processar(prov text, eid text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare ev public.fin_int_eventos; pay jsonb; cob public.fin_cobrancas; sit record; pid uuid; forma text; v bigint; liq bigint;
        st text := 'processado'; msg text; aloc bigint;
begin
  if not public.fin_sou_servico() then raise exception 'ZUNART_FIN_SO_SERVICO' using errcode = '42501'; end if;
  select * into ev from public.fin_int_eventos where provedor = prov and evento_id = eid for update;
  if ev.status in ('processado','ignorado') then return jsonb_build_object('status', ev.status); end if;
  update public.fin_int_eventos set tentativas = tentativas + 1 where provedor = prov and evento_id = eid;
  pay := ev.payload->'payment';
  if ev.tipo like 'PAYMENT_%' then
    select * into cob from public.fin_cobrancas
     where asaas_payment_id = pay->>'id' or id::text = pay->>'externalReference' order by (asaas_payment_id = pay->>'id') desc limit 1;
    if not found then
      insert into public.fin_alertas (tipo, detalhe) values ('sem_identificacao', ev.tipo||' de cobrança externa sem vínculo: '||coalesce(pay->>'id','?'));
      st := 'alerta';
    elsif cob.asaas_payment_id is null and pay->>'id' is not null then
      update public.fin_cobrancas set asaas_payment_id = pay->>'id' where id = cob.id;
    end if;
  end if;
  if st = 'processado' and ev.tipo in ('PAYMENT_CONFIRMED','PAYMENT_RECEIVED') then
    select id into pid from public.fin_pagamentos where asaas_payment_id = pay->>'id';
    if pid is not null then
      if ev.tipo = 'PAYMENT_RECEIVED' then
        update public.fin_pagamentos set disponivel_em = coalesce(nullif(pay->>'creditDate','')::date, nullif(pay->>'clientPaymentDate','')::date, public.fin_hoje())
         where id = pid and disponivel_em is null;
      end if;
      msg := 'confirmação repetida/atualizada: sem nova baixa';
    else
      perform 1 from public.fin_cobrancas where id = cob.id for update;
      select * into sit from public.fin_cobrancas_v where id = cob.id;
      v := round((pay->>'value')::numeric * 100)::bigint;
      liq := coalesce(round((pay->>'netValue')::numeric * 100)::bigint, v);
      forma := case when pay->>'pixAutomaticAuthorization' is not null then 'asaas_pix_automatico'
                    when pay->>'billingType' = 'PIX' then 'asaas_pix'
                    when pay->>'billingType' = 'CREDIT_CARD' then 'asaas_cartao_recorrente'
                    when pay->>'billingType' = 'BOLETO' then 'boleto' else 'asaas_pix' end;
      insert into public.fin_pagamentos (responsavel_id, data_pagamento, forma, valor_bruto_centavos, taxa_centavos, conta_id,
             disponivel_previsto, disponivel_em, origem, idem_chave, asaas_payment_id, conciliacao, obs)
      values (cob.responsavel_id, coalesce(nullif(pay->>'clientPaymentDate','')::date, nullif(pay->>'paymentDate','')::date, public.fin_hoje()),
              forma, v, greatest(v - liq, 0), (select id from public.fin_contas where tipo = 'asaas' and ativa order by criado_em limit 1),
              nullif(pay->>'estimatedCreditDate','')::date,
              case when ev.tipo = 'PAYMENT_RECEIVED' then coalesce(nullif(pay->>'creditDate','')::date, public.fin_hoje()) end,
              'asaas', 'asaas:'||(pay->>'id'), pay->>'id', 'pendente', 'Asaas '||ev.tipo)
      returning id into pid;
      aloc := least(v, greatest(sit.saldo_centavos,0));
      if sit.situacao in ('cancelada','isenta') then aloc := 0; end if;
      if aloc > 0 then
        insert into public.fin_alocacoes (pagamento_id, cobranca_id, valor_centavos, criado_por) values (pid, cob.id, aloc, 'asaas');
      end if;
      if aloc < v then
        -- pagamento manual já quitou (ou quitou parte): NÃO duplica baixa; vira crédito e alerta para conferência
        insert into public.fin_alertas (tipo, cobranca_id, pagamento_id, detalhe)
        values (case when sit.recebido_centavos > 0 then 'duplicidade' else 'divergencia' end, cob.id, pid,
                format('Asaas confirmou %s, cobrança tinha saldo %s (recebido antes: %s). Sobra ficou como crédito para conferência.',
                       v, sit.saldo_centavos, sit.recebido_centavos));
        st := 'alerta';
      end if;
      if v <> sit.valor_final_centavos and sit.recebido_centavos = 0 then
        insert into public.fin_alertas (tipo, cobranca_id, pagamento_id, detalhe)
        values ('divergencia', cob.id, pid, format('valor esperado %s, recebido %s', sit.valor_final_centavos, v));
        st := 'alerta';
      end if;
    end if;
  elsif st = 'processado' and ev.tipo = 'PAYMENT_REFUNDED' then
    select id into pid from public.fin_pagamentos where asaas_payment_id = pay->>'id';
    if pid is null then
      insert into public.fin_alertas (tipo, cobranca_id, detalhe) values ('fora_de_ordem', cob.id, 'estorno recebido antes da confirmação: '||(pay->>'id'));
      update public.fin_int_eventos set status = 'pendente', erro = 'aguardando confirmação' where provedor = prov and evento_id = eid;
      return jsonb_build_object('status','pendente');
    end if;
    select valor_bruto_centavos - estornado_centavos into v from public.fin_pagamentos_v where id = pid;
    if v > 0 then perform public.fin_estornar(pid, v, 'Asaas: '||ev.tipo, 'asaas-estorno:'||eid, public.fin_hoje(), 'asaas'); end if;
  elsif st = 'processado' and ev.tipo in ('PAYMENT_PARTIALLY_REFUNDED','PAYMENT_CHARGEBACK_REQUESTED','PAYMENT_CHARGEBACK_DISPUTE',
                                         'PAYMENT_RECEIVED_IN_CASH_UNDONE','PAYMENT_DELETED','PAYMENT_REPROVED_BY_RISK_ANALYSIS',
                                         'PAYMENT_CREDIT_CARD_CAPTURE_REFUSED') then
    insert into public.fin_alertas (tipo, cobranca_id, detalhe)
    values (case when ev.tipo like '%CHARGEBACK%' then 'chargeback' when ev.tipo = 'PAYMENT_PARTIALLY_REFUNDED' then 'estorno_parcial' else 'integracao' end,
            cob.id, ev.tipo||' em '||coalesce(pay->>'id','?')||': conferir e registrar manualmente');
    st := 'alerta';
  elsif st = 'processado' and ev.tipo in ('PAYMENT_CREATED','PAYMENT_UPDATED','PAYMENT_OVERDUE','PAYMENT_RESTORED') then
    -- informativo; chegando depois da confirmação não muda nada (fora de ordem tratado por não regredir estado)
    msg := 'informativo';
  elsif ev.tipo like 'SUBSCRIPTION_%' or ev.tipo like 'PIX_AUTOMATIC_RECURRING_%' then
    insert into public.fin_int_sync (provedor, entidade, entidade_id, ext_id, estado, idem_chave)
    values (prov, case when ev.tipo like 'SUBSCRIPTION_%' then 'assinatura' else 'autorizacao_pix' end,
            coalesce(ev.recurso_id,'?'), ev.recurso_id, ev.tipo, prov||':'||coalesce(ev.recurso_id,'?'))
    on conflict (provedor, entidade, entidade_id) do update set estado = excluded.estado, atualizado_em = now();
    if ev.tipo in ('SUBSCRIPTION_INACTIVATED','SUBSCRIPTION_DELETED','PIX_AUTOMATIC_RECURRING_AUTHORIZATION_CANCELLED',
                   'PIX_AUTOMATIC_RECURRING_AUTHORIZATION_EXPIRED','PIX_AUTOMATIC_RECURRING_AUTHORIZATION_REFUSED') then
      insert into public.fin_alertas (tipo, detalhe) values ('integracao', ev.tipo||' '||coalesce(ev.recurso_id,'')||': próximas cobranças não serão automáticas');
      st := 'alerta';
    end if;
  elsif st = 'processado' then
    st := 'ignorado'; msg := 'evento sem tratamento nesta etapa';
  end if;
  update public.fin_int_eventos set status = st, erro = msg, processado_em = now() where provedor = prov and evento_id = eid;
  -- eventos de estorno que aguardavam a confirmação: tenta de novo
  if ev.tipo in ('PAYMENT_CONFIRMED','PAYMENT_RECEIVED') then
    perform public.fin_webhook_processar(prov, e.evento_id) from public.fin_int_eventos e
      where e.provedor = prov and e.status = 'pendente' and e.recurso_id = ev.recurso_id and e.evento_id <> eid;
  end if;
  return jsonb_build_object('status', st);
end $$;

-- ------------------------------------------------------------- legado: congela 'pagamentos' e 'alunosFin'
create or replace function public.zunart_legado_congelado() returns trigger
language plpgsql as $$
begin
  if new.tabela in ('pagamentos','alunosFin') then
    raise exception 'ZUNART_APP_DESATUALIZADO: % agora é registrado no financeiro novo (atualize o app)', new.tabela using errcode = 'P0001';
  end if;
  return new;
end $$;
drop trigger if exists dados_legado_congelado on public.dados;
create trigger dados_legado_congelado before insert or update on public.dados
for each row execute function public.zunart_legado_congelado();

-- ------------------------------------------------------------- migração dos dados existentes (repetível)
create or replace function public.fin_migrar_legado() returns jsonb
language plpgsql security definer set search_path = public as $$
declare rod timestamptz := clock_timestamp(); a record; f jsonb; rid uuid; cid uuid; kid uuid; pid uuid; pl_pad uuid; pl_ise uuid;
        vpad bigint; comp text; dia int; venc date; n_resp int := 0; n_cont int := 0; n_cob int := 0; n_pag int := 0; n_rev int := 0;
        tot_leg bigint; tot_new bigint; p record; ref date; val bigint; tx bigint; cobr uuid;
begin
  if not (public.fin_sou_servico() or public.sou_admin()) then raise exception 'ZUNART_SEM_PERMISSAO_FINANCEIRO' using errcode = '42501'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_migrar_legado'));
  -- contas: só as que já aparecem nos lançamentos de gastos (nenhum banco inventado)
  insert into public.fin_contas (nome, tipo)
  select distinct btrim(d.dados->>'conta'), case when lower(btrim(d.dados->>'conta')) in ('caixa','dinheiro') then 'dinheiro' else 'banco' end
    from public.dados d where d.tabela = 'gastos' and coalesce(btrim(d.dados->>'conta'),'') <> ''
  on conflict (nome) do nothing;
  -- planos: mensalidade padrão (valor de Ajustes, se houver) e isenção
  insert into public.fin_planos (nome, tipo) values ('Mensalidade padrão','mensalidade'), ('Isenção','isencao') on conflict (nome) do nothing;
  select id into pl_pad from public.fin_planos where nome = 'Mensalidade padrão';
  select id into pl_ise from public.fin_planos where nome = 'Isenção';
  select round(nullif(btrim(d.dados #>> '{}'),'')::numeric * 100)::bigint into vpad from public.dados d where d.tabela='config' and d.id='valorPadrao'
    and btrim(d.dados #>> '{}') ~ '^[0-9]+([.,][0-9]+)?$';
  if vpad is not null and not exists (select 1 from public.fin_plano_precos where plano_id = pl_pad) then
    insert into public.fin_plano_precos (plano_id, vigente_desde, valor_centavos) values (pl_pad, '2000-01', vpad);
  end if;

  for a in select d.id, d.dados al, coalesce(fz.dados, '{}'::jsonb) fin from public.dados d
             left join public.dados fz on fz.tabela = 'alunosFin' and fz.id = d.id
            where d.tabela = 'alunos' order by d.id loop
    f := a.al || a.fin;   -- linha antiga com campos embutidos também vale
    -- responsável financeiro: mesmo telefone E mesmo nome = mesma pessoa (só nome parecido NÃO junta)
    rid := null;
    if coalesce(btrim(a.al->>'resp'),'') <> '' or coalesce(btrim(a.al->>'nome'),'') <> '' then
      select r.id into rid from public.fin_responsaveis r
       where r.origem = 'migracao'
         and lower(btrim(r.nome)) = lower(btrim(coalesce(nullif(a.al->>'resp',''), a.al->>'nome')))
         and coalesce(regexp_replace(r.tel,'\D','','g'),'') = coalesce(regexp_replace(a.al->>'tel','\D','','g'),'')
       limit 1;
      if rid is null then
        insert into public.fin_responsaveis (nome, tel, origem, revisar, revisar_motivo)
        values (btrim(coalesce(nullif(a.al->>'resp',''), a.al->>'nome')), nullif(a.al->>'tel',''), 'migracao',
                coalesce(btrim(a.al->>'resp'),'') = '', case when coalesce(btrim(a.al->>'resp'),'') = '' then 'sem responsável na ficha: usado o próprio aluno' end)
        returning id into rid;
        n_resp := n_resp + 1;
      end if;
    end if;
    -- contrato: só para aluno ativo com dados financeiros; começa na competência do vencimento em aberto
    if coalesce(a.al->>'ativo','') ~* '^(true|verdadeiro|sim|1)$' and not exists (select 1 from public.fin_contratos where aluno_id = a.id) then
      /* dia válido = 1..31; ficha com dia 0, vazio ou texto → dia da data de vencimento da ficha; sem nada → 10 e marca para revisar */
      dia := (select x from unnest(array[case when coalesce(f->>'dia','') ~ '^\s*\d{1,2}\s*$' then btrim(f->>'dia')::int end,
                                          case when coalesce(f->>'venc','') ~ '^\d{4}-\d{2}-\d{2}$' then extract(day from (f->>'venc')::date)::int end])
                with ordinality u(x, o) where x between 1 and 31 order by o limit 1);
      comp := case when coalesce(f->>'venc','') ~ '^\d{4}-\d{2}-\d{2}$' then public.fin_comp_de((f->>'venc')::date) else public.fin_comp_de(public.fin_hoje()) end;
      val := case when coalesce(f->>'valor','') ~ '^[0-9]+([.,][0-9]+)?$' then round(replace(f->>'valor',',','.')::numeric * 100)::bigint end;
      insert into public.fin_contratos (aluno_id, responsavel_id, plano_id, valor_negociado_centavos, dia_venc, inicio, origem, revisar, revisar_motivo, obs)
      values (a.id, rid, case when coalesce(f->>'isento','') ~* '^(true|verdadeiro|sim|1)$' then pl_ise else pl_pad end,
              case when val is not null and val is distinct from vpad then val end,
              coalesce(dia, 10), comp, 'migracao',
              dia is null or (val is null and vpad is null),
              case when dia is null then 'sem dia de vencimento na ficha (usado 10)' when val is null and vpad is null then 'sem valor de mensalidade' end,
              'migrado da ficha')
      returning id into kid;
      n_cont := n_cont + 1;
      -- a parcela em aberto que o app já mostrava (venc da ficha) vira a cobrança da competência; nada retroativo
      if coalesce(f->>'venc','') ~ '^\d{4}-\d{2}-\d{2}$' and not (coalesce(f->>'isento','') ~* '^(true|verdadeiro|sim|1)$')
         and coalesce(val, vpad) is not null then
        insert into public.fin_cobrancas (tipo, aluno_id, contrato_id, responsavel_id, competencia, vencimento, descricao,
                                          valor_original_centavos, origem)
        values ('mensalidade', a.id, kid, rid, comp, (f->>'venc')::date, 'Mensalidade '||comp||' (em aberto na migração)', coalesce(val, vpad), 'migracao')
        on conflict do nothing;
        n_cob := n_cob + 1;
      end if;
    end if;
  end loop;

  -- pagamentos antigos: viram pagamentos 'migracao'; com vencimento de referência, quitam a competência correspondente
  for p in select d.id, d.dados x from public.dados d where d.tabela = 'pagamentos' order by d.id loop
    if exists (select 1 from public.fin_pagamentos where idem_chave = 'legado:'||p.id) then continue; end if;
    val := round(coalesce(nullif(p.x->>'valor',''),'0')::numeric * 100)::bigint;
    tx := round(coalesce(nullif(p.x->>'taxa',''),'0')::numeric * 100)::bigint;
    if val <= 0 then
      insert into public.fin_migracao_relatorio (rodada, item, detalhe) values (rod, 'pagamento ignorado (valor zero)', p.id);
      continue;
    end if;
    select r.id into rid from public.dados d join public.fin_responsaveis r on r.origem = 'migracao'
       and lower(btrim(r.nome)) = lower(btrim(coalesce(nullif(d.dados->>'resp',''), d.dados->>'nome')))
       and coalesce(regexp_replace(r.tel,'\D','','g'),'') = coalesce(regexp_replace(d.dados->>'tel','\D','','g'),'')
     where d.tabela = 'alunos' and d.id = p.x->>'aluno' limit 1;
    ref := case when coalesce(p.x->>'ref','') ~ '^\d{4}-\d{2}-\d{2}$' then (p.x->>'ref')::date end;
    insert into public.fin_pagamentos (responsavel_id, data_pagamento, forma, valor_bruto_centavos, taxa_centavos, origem, idem_chave,
                                       comprovante_id, comprovante_txt, conciliacao, revisar, revisar_motivo, obs, criado_por)
    values (rid, coalesce(nullif(p.x->>'data','')::date, ref, public.fin_hoje()),
            case lower(coalesce(p.x->>'forma','')) when 'pix' then 'pix' when 'dinheiro' then 'dinheiro' when 'cartão' then 'credito'
                 when 'boleto' then 'boleto' when 'carnê' then 'boleto' when 'transferência' then 'transferencia' else 'legado' end,
            val + tx, 0, 'migracao', 'legado:'||p.id,
            case when coalesce(p.x->>'comp_img','') <> '' then p.id end, nullif(p.x->>'comp_txt',''),
            'pendente', ref is null or rid is null or lower(coalesce(p.x->>'forma','')) not in ('pix','dinheiro','cartão','boleto','carnê','transferência'),
            case when ref is null then 'pagamento antigo sem vencimento de referência' when rid is null then 'aluno não encontrado no cadastro'
                 when lower(coalesce(p.x->>'forma','')) not in ('pix','dinheiro','cartão','boleto','carnê','transferência') then 'forma de pagamento desconhecida' end,
            case when tx > 0 then 'inclui taxa de cartão repassada de '||tx||' centavos' end, nullif(p.x->>'por',''))
    returning id into pid;
    n_pag := n_pag + 1;
    if ref is not null and rid is not null then
      comp := public.fin_comp_de(ref);
      select id into cobr from public.fin_cobrancas where aluno_id = p.x->>'aluno' and competencia = comp and tipo='mensalidade' and cancelada_em is null;
      if cobr is null then
        insert into public.fin_cobrancas (tipo, aluno_id, contrato_id, responsavel_id, competencia, vencimento, descricao,
                                          valor_original_centavos, acrescimo_centavos, origem)
        values ('mensalidade', p.x->>'aluno', (select id from public.fin_contratos where aluno_id = p.x->>'aluno' order by inicio limit 1),
                rid, comp, ref, 'Mensalidade '||comp||' (paga antes da migração)', val, tx, 'migracao')
        returning id into cobr;
        insert into public.fin_alocacoes (pagamento_id, cobranca_id, valor_centavos, criado_por) values (pid, cobr, val + tx, 'migracao');
      else
        update public.fin_pagamentos set revisar = true, revisar_motivo = 'já existe cobrança da competência '||comp||': distribuir manualmente' where id = pid;
      end if;
    else
      n_rev := n_rev + 1;
    end if;
    cobr := null;
  end loop;

  select coalesce(sum(round(coalesce(nullif(x.dados->>'valor',''),'0')::numeric*100) + round(coalesce(nullif(x.dados->>'taxa',''),'0')::numeric*100)),0)
    into tot_leg from public.dados x where x.tabela = 'pagamentos';
  select coalesce(sum(valor_bruto_centavos),0) into tot_new from public.fin_pagamentos where origem = 'migracao';
  insert into public.fin_migracao_relatorio (rodada, item, antes, depois, detalhe) values
    (rod, 'alunos (dados)', (select count(*) from public.dados where tabela='alunos')::text, null, null),
    (rod, 'responsáveis criados nesta rodada', null, n_resp::text, 'agrupados só quando nome E telefone são iguais'),
    (rod, 'contratos criados nesta rodada', (select count(*) from public.dados where tabela='alunos' and coalesce(dados->>'ativo','') ~* '^(true|verdadeiro|sim|1)$')::text||' alunos ativos', n_cont::text, null),
    (rod, 'mensalidades em aberto criadas', null, n_cob::text, 'a parcela que a ficha já mostrava; nenhuma retroativa'),
    (rod, 'pagamentos legados', (select count(*) from public.dados where tabela='pagamentos')::text, (select count(*) from public.fin_pagamentos where origem='migracao')::text, null),
    (rod, 'total legado (centavos, valor+taxa)', tot_leg::text, tot_new::text, case when tot_leg = tot_new then 'confere' else 'DIVERGE' end),
    (rod, 'para revisão: pagamentos', null, (select count(*) from public.fin_pagamentos where origem='migracao' and revisar)::text, null),
    (rod, 'para revisão: contratos', null, (select count(*) from public.fin_contratos where origem='migracao' and revisar)::text, null),
    (rod, 'para revisão: responsáveis', null, (select count(*) from public.fin_responsaveis where origem='migracao' and revisar)::text, null);
  perform public.fin_log('migrar','legado',rod::text,jsonb_build_object('responsaveis',n_resp,'contratos',n_cont,'cobrancas',n_cob,'pagamentos',n_pag));
  return jsonb_build_object('rodada',rod,'responsaveis',n_resp,'contratos',n_cont,'cobrancas',n_cob,'pagamentos',n_pag,'revisar',n_rev,
                            'total_legado',tot_leg,'total_migrado',tot_new);
end $$;

-- ------------------------------------------------------------- permissões das funções
do $$
declare f record;
begin
  for f in select p.oid::regprocedure sig, p.proname from pg_proc p where p.pronamespace = 'public'::regnamespace and p.proname like 'fin\_%' loop
    execute format('revoke all on function %s from public, anon', f.sig);
    if f.proname in ('fin_webhook_registrar','fin_webhook_processar','fin_migrar_legado','fin_checa_alocacao','fin_checa_cobranca',
                     'fin_sem_apagar','fin_checa_contrato','fin_log') then
      execute format('revoke all on function %s from authenticated', f.sig);
    else
      execute format('grant execute on function %s to authenticated', f.sig);
    end if;
  end loop;
end $$;
revoke all on function public.zunart_legado_congelado() from public, anon, authenticated;

select public.fin_migrar_legado();

commit;
