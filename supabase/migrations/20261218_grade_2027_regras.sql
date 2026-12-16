-- =====================================================================
-- Zunart · migração 2026-12-18 · GRADE 2027, VAGAS POR SESSÃO, VENCIMENTO EM DIA ÚTIL,
--                                TRANCAMENTO, EXPERIMENTAL/AVULSA E RECEITAS EXTRAS
-- NÃO APLICADA EM PRODUÇÃO. Pré-requisitos: 20261215, 20261216, 20261217.
-- Desfazer: supabase/rollback/20261218_grade_2027_regras.rollback.sql (preserva dados)
--
--  1) fin_venc: dia original; se faltar no mês, último dia; fim de semana ou FERIADO cadastrado na agenda
--     (config 'calendario', tipo 'feriado') → próximo dia útil. Recesso da escola não move vencimento.
--  2) Vagas por SESSÃO (turma × dia da semana), 12 por horário, conferidas no BANCO:
--     2x ocupa os dois dias; 1x ocupa o dia escolhido (dia1x); experimental e avulsa ocupam só a data.
--     Turma de um dia só (sexta) não aceita 2x. Concorrência: trava da linha da turma.
--  3) Experimental gratuita: uma realizada por pessoa (mesmo WhatsApp ou mesmo nome sem WhatsApp).
--  4) zunart_criar_grade(ano): grade oficial (11 grupos, 20 sessões, 50 min, cap 12), sem mexer em outro ano.
--  5) zunart_trancar / zunart_destrancar: sem prazo; para cobranças futuras, não libera vaga;
--     retorno = matrícula + mensalidade de novo.
--  6) Aula avulsa: registro 'avulsas' (sem matrícula); cobrança própria 'aula_avulsa' (R$ 30 da tabela).
--  7) Receitas Extras (projetos sociais, espetáculos, eventos avulsos): contratado ≠ recebido, parcelas,
--     recebimento parcial, estorno, despesas vinculadas; fin_resultado_mes por origem sem contar Evento 2x.
-- Repetível.
-- =====================================================================
begin;

-- ------------------------------------------------------------- 1) vencimento em dia útil
create or replace function public.zunart_feriado(d date) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from public.dados c,
           jsonb_array_elements(case when jsonb_typeof(c.dados) = 'array' then c.dados else '[]'::jsonb end) e
     where c.tabela = 'config' and c.id = 'calendario' and e->>'tipo' = 'feriado'
       and public.fin_data_ok(e->>'data') is not null
       and d between (e->>'data')::date and coalesce(public.fin_data_ok(nullif(e->>'ate','')), (e->>'data')::date)) $$;

create or replace function public.fin_venc(comp text, dia int) returns date
language plpgsql stable as $$
declare d date := make_date(split_part(comp,'-',1)::int, split_part(comp,'-',2)::int,
          least(greatest(dia,1), extract(day from (make_date(split_part(comp,'-',1)::int, split_part(comp,'-',2)::int, 1)
                + interval '1 month - 1 day'))::int));
begin
  for i in 1..45 loop
    exit when extract(isodow from d) < 6 and not public.zunart_feriado(d);
    d := d + 1;
  end loop;
  return d;
end $$;

-- ------------------------------------------------------------- 2) vagas por sessão
create or replace function public.zunart_dias(txt text) returns text[]
language sql immutable as $$
  select coalesce(array_agg(distinct x), '{}') from (
    select left(translate(lower(btrim(p)), 'áàâãéêíóôõúç', 'aaaaeeiooouc'), 3) x
      from regexp_split_to_table(coalesce(txt,''), '[/,;]|\s+e\s+|\s+') p) s
   where x in ('dom','seg','ter','qua','qui','sex','sab') $$;

create or replace function public.zunart_dow(d date) returns text
language sql immutable as $$ select ('{dom,seg,ter,qua,qui,sex,sab}'::text[])[extract(dow from d)::int + 1] $$;

-- dias que um aluno ocupa na turma: 2x (ou sem frequência, como antes) = todos; 1x = o dia escolhido
create or replace function public.zunart_dias_aluno(a jsonb, tdias text[]) returns text[]
language sql immutable as $$
  select case when coalesce(a->>'freq','') = '1' and coalesce(a->>'dia1x','') <> '' then array[left(lower(a->>'dia1x'),3)]
              when coalesce(a->>'freq','') = '1' and cardinality(tdias) = 1 then tdias
              else tdias end $$;

create or replace function public.zunart_ocupa_reserva(tabela text, d jsonb) returns boolean
language sql immutable as $$
  select case tabela when 'exp' then coalesce(d->>'status','aguardando') = 'aguardando'
                     when 'avulsas' then coalesce(d->>'status','agendada') in ('agendada','veio') else false end $$;

/* ocupação de uma sessão: regulares (inclusive trancados: trancar não libera vaga) + reservas da data */
create or replace function public.zunart_ocupacao(tid text, w text, d date, excluir_tab text, excluir_id text) returns int
language plpgsql stable security definer set search_path = public as $$
declare td text[]; n int;
begin
  select public.zunart_dias(dados->>'dias') into td from public.dados where tabela='turmas' and id = tid;
  select count(*) into n from public.dados a
   where a.tabela = 'alunos' and a.dados->>'turma' = tid and public.zunart_ativo(a.dados)
     and not (excluir_tab = 'alunos' and a.id = excluir_id)
     and w = any(public.zunart_dias_aluno(a.dados, td))
     and (d is null or coalesce(public.fin_data_ok(a.dados->>'desde'), '1900-01-01') <= d);
  if d is not null then
    n := n + (select count(*) from public.dados r
               where r.tabela in ('exp','avulsas') and r.dados->>'turma' = tid and r.dados->>'data' = d::text
                 and public.zunart_ocupa_reserva(r.tabela, r.dados) and not (r.tabela = excluir_tab and r.id = excluir_id));
  end if;
  return n;
end $$;

create or replace function public.zunart_trava_vaga() returns trigger
language plpgsql security definer set search_path = public as $$
declare antigo jsonb; t jsonb; tid text; cap int; td text[]; dias_novos text[]; dias_velhos text[] := '{}'; w text; n int;
        dt date; pior record; tel text; nome text;
begin
  if new.tabela not in ('alunos','exp','avulsas') then return new; end if;
  select d.dados into antigo from public.dados d where d.tabela = new.tabela and d.id = new.id;

  /* experimental gratuita: uma realizada por pessoa */
  if new.tabela = 'exp' and antigo is null then
    tel := public.zunart_tel_norm(new.dados->>'tel'); nome := lower(btrim(coalesce(new.dados->>'nome','')));
    if exists (select 1 from public.dados e where e.tabela = 'exp' and e.id <> new.id
                and coalesce(e.dados->>'status','') in ('veio','fechou','desistiu')
                and ((length(tel) >= 10 and public.zunart_tel_norm(e.dados->>'tel') = tel)
                     or (length(tel) < 10 and nome <> '' and lower(btrim(e.dados->>'nome')) = nome))) then
      raise exception 'ZUNART_EXPERIMENTAL_REPETIDA: essa pessoa já fez a aula experimental gratuita' using errcode = 'P0001';
    end if;
  end if;

  tid := new.dados->>'turma';
  if coalesce(tid,'') = '' then return new; end if;
  -- trava a linha da turma: cadastros na mesma turma passam um de cada vez
  select d.dados into t from public.dados d where d.tabela = 'turmas' and d.id = tid for update;
  if t is null then return new; end if;
  if coalesce(t->>'cap','') ~ '^\s*\d+\s*$' then cap := (t->>'cap')::int; elsif coalesce(t->>'cap','') = '' then cap := 0; else return new; end if;
  td := public.zunart_dias(t->>'dias');

  if new.tabela = 'alunos' then
    if not public.zunart_ativo(new.dados) then return new; end if;
    if coalesce(new.dados->>'freq','') = '2' and cardinality(td) = 1 then
      raise exception 'ZUNART_DADO_INVALIDO: esta turma tem aula só 1x por semana' using errcode = 'P0001';
    end if;
    if coalesce(new.dados->>'freq','') = '1' and coalesce(new.dados->>'dia1x','') <> '' and cardinality(td) > 0
       and not left(lower(new.dados->>'dia1x'),3) = any(td) then
      raise exception 'ZUNART_DADO_INVALIDO: o dia escolhido não é dia desta turma' using errcode = 'P0001';
    end if;
    dias_novos := public.zunart_dias_aluno(new.dados, td);
    if antigo is not null and antigo->>'turma' is not distinct from tid and public.zunart_ativo(antigo) then
      dias_velhos := public.zunart_dias_aluno(antigo, td);
    end if;
    foreach w in array dias_novos loop
      continue when w = any(dias_velhos);           -- já ocupava esse dia
      n := public.zunart_ocupacao(tid, w, null, 'alunos', new.id);
      if n >= cap then
        raise exception 'ZUNART_TURMA_LOTADA: turma % lotada na %: % de % vagas', tid, w, n, cap using errcode = 'P0001';
      end if;
      /* datas futuras com experimental/avulsa reservada */
      select r.dados->>'data' dt, public.zunart_ocupacao(tid, w, (r.dados->>'data')::date, 'alunos', new.id) n into pior
        from public.dados r
       where r.tabela in ('exp','avulsas') and r.dados->>'turma' = tid and public.zunart_ocupa_reserva(r.tabela, r.dados)
         and public.fin_data_ok(r.dados->>'data') >= greatest(public.fin_hoje(), coalesce(public.fin_data_ok(new.dados->>'desde'), public.fin_hoje()))
         and public.zunart_dow((r.dados->>'data')::date) = w
       order by 2 desc limit 1;
      if pior.n is not null and pior.n >= cap then
        raise exception 'ZUNART_TURMA_LOTADA: turma % lotada em % (experimental/avulsa reservada): % de % vagas', tid, pior.dt, pior.n, cap using errcode = 'P0001';
      end if;
    end loop;
    return new;
  end if;

  /* experimental / avulsa: ocupa a vaga só na data */
  if not public.zunart_ocupa_reserva(new.tabela, new.dados) then return new; end if;
  dt := public.fin_data_ok(new.dados->>'data');
  if dt is null then raise exception 'ZUNART_DADO_INVALIDO: informe a data da aula' using errcode = 'P0001'; end if;
  if antigo is not null and public.zunart_ocupa_reserva(new.tabela, antigo) and antigo->>'turma' is not distinct from tid
     and antigo->>'data' is not distinct from new.dados->>'data' then return new; end if;
  w := public.zunart_dow(dt);
  if cardinality(td) > 0 and not w = any(td) then
    raise exception 'ZUNART_DADO_INVALIDO: % não é dia desta turma', to_char(dt,'DD/MM') using errcode = 'P0001';
  end if;
  n := public.zunart_ocupacao(tid, w, dt, new.tabela, new.id);
  if n >= cap then
    raise exception 'ZUNART_TURMA_LOTADA: turma % lotada em %: % de % vagas (entre na lista de espera)', tid, to_char(dt,'DD/MM'), n, cap using errcode = 'P0001';
  end if;
  return new;
end $$;
drop trigger if exists dados_trava_vaga on public.dados;
create trigger dados_trava_vaga before insert or update on public.dados
for each row execute function public.zunart_trava_vaga();

-- ------------------------------------------------------------- 4) grade oficial
create or replace function public.zunart_criar_grade(ano int) returns int
language plpgsql security definer set search_path = public as $$
declare g record; n int := 0; rc int;
begin
  perform public.fin_exige_admin();
  if ano < 2026 or ano > 2100 then raise exception 'ZUNART_DADO_INVALIDO: ano'; end if;
  for g in select * from (values
      ('aa-0910','Artistas em Ação','07–09','Seg/Qua','09:10'), ('pa-1710s','Pequenos Artistas','04–06','Seg/Qua','17:10'),
      ('aa-1810','Artistas em Ação','07–09','Seg/Qua','18:10'), ('aa-1910','Artistas em Ação','07–09','Seg/Qua','19:10'),
      ('pa-0910','Pequenos Artistas','04–06','Ter/Qui','09:10'), ('ja-1610','Jovens Artistas','10–13','Ter/Qui','16:10'),
      ('pa-1710t','Pequenos Artistas','04–06','Ter/Qui','17:10'), ('pa-1810','Pequenos Artistas','04–06','Ter/Qui','18:10'),
      ('ja-1910','Jovens Artistas','10–13','Ter/Qui','19:10'), ('ac-1810','Artistas de Circo','14–17','Sex','18:10'),
      ('ad-1910','Adultos','Adultos','Sex','19:10')) x(k, grupo, faixa, dias, hora) loop
    insert into public.dados (tabela, id, dados)
    values ('turmas', 'g'||ano||'-'||g.k, jsonb_build_object('id','g'||ano||'-'||g.k,'grupo',g.grupo,'faixa',g.faixa,'dias',g.dias,'hora',g.hora,
            'cap','12','duracao','50','ano',ano::text,'oficial','TRUE'))
    on conflict (tabela, id) do nothing;
    get diagnostics rc = row_count; n := n + rc;
  end loop;
  perform public.fin_log('criar','grade',ano::text,jsonb_build_object('novas',n));
  return n;
end $$;

-- ------------------------------------------------------------- 5) trancamento (sem prazo)
create or replace function public.zunart_trancar(aid text, motivo text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare de text := public.fin_comp_de(public.fin_hoje()); pid uuid; tem boolean;
begin
  perform public.fin_exige_admin();
  if not exists (select 1 from public.dados where tabela='alunos' and id = aid) then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno'; end if;
  -- a partir da 1ª competência ainda não lançada (o que já foi lançado continua como está)
  while exists (select 1 from public.fin_cobrancas where aluno_id = aid and tipo='mensalidade' and competencia = de and cancelada_em is null) loop
    de := public.fin_comp_add(de, 1);
  end loop;
  update public.dados set dados = dados || jsonb_build_object('trancado', jsonb_build_object('data', public.fin_hoje(), 'motivo', coalesce(motivo,''), 'a_partir', de)::text)
   where tabela='alunos' and id = aid;
  tem := exists (select 1 from public.fin_contratos where aluno_id = aid and fim is null);
  if tem then pid := public.fin_pausar(aid, 'trancamento', de, null, coalesce(nullif(btrim(motivo),''),'trancamento')); end if;
  perform public.fin_log('trancar','aluno',aid,jsonb_build_object('a_partir',de),motivo);
  return jsonb_build_object('a_partir', de, 'pausa', pid, 'contrato', tem);
end $$;

create or replace function public.zunart_destrancar(aid text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare hoje date := public.fin_hoje(); comp text := public.fin_comp_de(public.fin_hoje()); k public.fin_contratos; v bigint; mat jsonb; mid uuid; pz record;
begin
  perform public.fin_exige_admin();
  update public.dados set dados = dados - 'trancado' where tabela='alunos' and id = aid;
  select * into k from public.fin_contratos where aluno_id = aid and fim is null;
  if k.id is not null then
    -- 1ª competência ainda sem mensalidade: é ela que o retorno cobra (integral e antecipada, vencendo hoje)
    while exists (select 1 from public.fin_cobrancas where aluno_id = aid and tipo='mensalidade' and competencia = comp and cancelada_em is null) loop
      comp := public.fin_comp_add(comp, 1);
    end loop;
    for pz in select * from public.fin_pausas where contrato_id = k.id and ate is null loop
      if pz.de >= comp then delete from public.fin_pausas where id = pz.id;          -- não chegou a valer
      else update public.fin_pausas set ate = public.fin_comp_add(comp,-1) where id = pz.id; end if;
    end loop;
    v := coalesce(k.valor_negociado_centavos, public.fin_preco_plano(k.plano_id, comp));
    if v > 0 then
      insert into public.fin_cobrancas (tipo, aluno_id, contrato_id, responsavel_id, competencia, vencimento, descricao, valor_original_centavos, origem, criado_por)
      values ('mensalidade', aid, k.id, k.responsavel_id, comp, hoje, 'Mensalidade (retorno do trancamento)', v, 'manual', public.meu_email()) returning id into mid;
    end if;
    update public.fin_contratos set dia_venc = extract(day from hoje)::int where id = k.id;   -- próximas: mesmo dia do retorno
  end if;
  mat := public.fin_cobrar_taxa(aid, 'matricula', 'retorno:'||hoje, false, null);
  perform public.fin_log('destrancar','aluno',aid,jsonb_build_object('mensalidade',mid,'competencia',comp,'matricula',mat->'cobranca_id'));
  return jsonb_build_object('mensalidade', mid, 'competencia', comp, 'matricula', mat);
end $$;

-- ------------------------------------------------------------- 6) aula avulsa (cobrança própria)
create or replace function public.fin_cobrar_avulsa(avid text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare a jsonb; idem text := 'avulsa:'||avid; cid uuid; v bigint; dt date;
begin
  perform public.fin_exige_admin();
  select dados into a from public.dados where tabela='avulsas' and id = avid;
  if a is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aula avulsa'; end if;
  perform pg_advisory_xact_lock(hashtext(idem));
  select id into cid from public.fin_cobrancas where idem_chave = idem;
  if cid is not null then return jsonb_build_object('cobranca_id', cid, 'repetida', true); end if;
  v := public.fin_preco_item('avulsa', public.fin_hoje());
  if v is null then raise exception 'ZUNART_FIN_PRECO_NAO_CONFIGURADO: preço da aula avulsa não configurado'; end if;
  dt := coalesce(public.fin_data_ok(a->>'data'), public.fin_hoje());
  insert into public.fin_cobrancas (tipo, aluno_id, competencia, vencimento, descricao, valor_original_centavos, origem, criado_por, idem_chave)
  values ('aula_avulsa', 'avulsa:'||avid, public.fin_comp_de(dt), dt, 'Aula avulsa · '||coalesce(a->>'nome',''), v, 'manual', public.meu_email(), idem)
  returning id into cid;
  return jsonb_build_object('cobranca_id', cid, 'repetida', false, 'valor', v);
end $$;

-- ------------------------------------------------------------- 7) receitas extras
create table if not exists public.fin_extra_categorias (
  id serial primary key, nome text not null unique, ativa boolean not null default true);
insert into public.fin_extra_categorias (nome) values ('Projeto social'),('Espetáculo'),('Evento avulso') on conflict (nome) do nothing;
create table if not exists public.fin_extras (
  id uuid primary key default gen_random_uuid(),
  categoria_id int not null references public.fin_extra_categorias(id),
  descricao text not null check (btrim(descricao) <> ''),
  contratante text, inicio date, fim date, evento_ref text, obs text,
  cancelada_em timestamptz, cancelada_motivo text,
  criado_em timestamptz not null default now(), criado_por text);
create unique index if not exists fin_extras_evento_uniq on public.fin_extras (evento_ref) where evento_ref is not null and cancelada_em is null;
create table if not exists public.fin_extra_parcelas (
  id uuid primary key default gen_random_uuid(),
  extra_id uuid not null references public.fin_extras(id),
  vencimento date not null, valor_centavos bigint not null check (valor_centavos > 0));
create table if not exists public.fin_extra_movs (
  id uuid primary key default gen_random_uuid(),
  parcela_id uuid not null references public.fin_extra_parcelas(id),
  data date not null, valor_centavos bigint not null check (valor_centavos <> 0),
  forma text, idem_chave text unique, estorno_de uuid references public.fin_extra_movs(id), motivo text,
  criado_em timestamptz not null default now(), criado_por text);
create table if not exists public.fin_extra_despesas (
  id uuid primary key default gen_random_uuid(),
  extra_id uuid not null references public.fin_extras(id),
  descricao text not null, valor_centavos bigint not null check (valor_centavos > 0), data date not null, gasto_ref text,
  criado_em timestamptz not null default now(), criado_por text);

create or replace function public.fin_imutavel() returns trigger language plpgsql as $$
begin raise exception 'ZUNART_FIN_REGISTRO_PERMANENTE: recebimentos não são alterados nem apagados (use estorno)'; end $$;
drop trigger if exists fin_extra_movs_imutavel on public.fin_extra_movs;
create trigger fin_extra_movs_imutavel before update or delete on public.fin_extra_movs for each row execute function public.fin_imutavel();

create or replace view public.fin_extra_parcelas_v with (security_invoker = true) as
  select p.*, coalesce(m.rec,0) recebido_centavos, p.valor_centavos - coalesce(m.rec,0) saldo_centavos,
         (p.valor_centavos - coalesce(m.rec,0) > 0 and p.vencimento < public.fin_hoje()) vencida
    from public.fin_extra_parcelas p left join (select parcela_id, sum(valor_centavos) rec from public.fin_extra_movs group by 1) m on m.parcela_id = p.id;
create or replace view public.fin_extras_v with (security_invoker = true) as
  select e.*, c.nome categoria, coalesce(sum(p.valor_centavos),0)::bigint contratado_centavos, coalesce(sum(p.recebido_centavos),0)::bigint recebido_centavos,
         (coalesce(sum(p.valor_centavos),0) - coalesce(sum(p.recebido_centavos),0))::bigint saldo_centavos,
         coalesce((select sum(valor_centavos) from public.fin_extra_despesas d where d.extra_id = e.id),0)::bigint despesas_centavos,
         case when e.cancelada_em is not null then 'cancelada'
              when coalesce(sum(p.recebido_centavos),0) = 0 then 'a_receber'
              when coalesce(sum(p.recebido_centavos),0) < coalesce(sum(p.valor_centavos),0) then 'parcial' else 'quitada' end situacao
    from public.fin_extras e join public.fin_extra_categorias c on c.id = e.categoria_id
    left join public.fin_extra_parcelas_v p on p.extra_id = e.id
   group by e.id, c.nome;

create or replace function public.fin_extra_salvar(p jsonb) returns text
language plpgsql security definer set search_path = public as $$
declare eid uuid := nullif(p->>'id','')::uuid; cat int; x jsonb;
begin
  perform public.fin_exige_admin();
  select id into cat from public.fin_extra_categorias where nome = p->>'categoria' or id::text = p->>'categoria_id';
  if cat is null then raise exception 'ZUNART_FIN_DADO_INVALIDO: categoria'; end if;
  if coalesce(btrim(p->>'descricao'),'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: descrição'; end if;
  if eid is null then
    insert into public.fin_extras (categoria_id, descricao, contratante, inicio, fim, evento_ref, obs, criado_por)
    values (cat, btrim(p->>'descricao'), nullif(p->>'contratante',''), public.fin_data_ok(p->>'inicio'), public.fin_data_ok(p->>'fim'),
            nullif(p->>'evento_ref',''), nullif(p->>'obs',''), public.meu_email()) returning id into eid;
  else
    update public.fin_extras set categoria_id = cat, descricao = btrim(p->>'descricao'), contratante = nullif(p->>'contratante',''),
      inicio = public.fin_data_ok(p->>'inicio'), fim = public.fin_data_ok(p->>'fim'), obs = nullif(p->>'obs','') where id = eid;
  end if;
  for x in select * from jsonb_array_elements(coalesce(p->'parcelas','[]')) loop
    if public.fin_data_ok(x->>'vencimento') is null or coalesce((x->>'valor_centavos')::bigint,0) <= 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: parcela'; end if;
    insert into public.fin_extra_parcelas (extra_id, vencimento, valor_centavos) values (eid, (x->>'vencimento')::date, (x->>'valor_centavos')::bigint);
  end loop;
  perform public.fin_log('salvar','extra',eid::text,p);
  return eid::text;
end $$;

create or replace function public.fin_extra_receber(par uuid, valor bigint, dt date, forma text, idem text) returns text
language plpgsql security definer set search_path = public as $$
declare mid uuid; s bigint;
begin
  perform public.fin_exige_admin();
  if coalesce(idem,'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: chave de idempotência'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_extra:'||par));
  select id into mid from public.fin_extra_movs where idem_chave = idem;
  if mid is not null then return mid::text; end if;
  select saldo_centavos into s from public.fin_extra_parcelas_v where id = par;
  if s is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: parcela'; end if;
  if valor is null or valor <= 0 or valor > s then raise exception 'ZUNART_FIN_DADO_INVALIDO: valor maior que o saldo da parcela (%)', s; end if;
  insert into public.fin_extra_movs (parcela_id, data, valor_centavos, forma, idem_chave, criado_por)
  values (par, coalesce(dt, public.fin_hoje()), valor, forma, idem, public.meu_email()) returning id into mid;
  perform public.fin_log('receber','extra',par::text,jsonb_build_object('valor',valor,'forma',forma));
  return mid::text;
end $$;

create or replace function public.fin_extra_estornar(mov uuid, valor bigint, motivo text) returns text
language plpgsql security definer set search_path = public as $$
declare m public.fin_extra_movs; ja bigint; nid uuid;
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(motivo),'') = '' then raise exception 'ZUNART_FIN_JUSTIFICATIVA: informe o motivo do estorno'; end if;
  select * into m from public.fin_extra_movs where id = mov and valor_centavos > 0;
  if m.id is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: recebimento'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_extra:'||m.parcela_id));
  select coalesce(-sum(valor_centavos),0) into ja from public.fin_extra_movs where estorno_de = mov;
  if valor is null or valor <= 0 or valor > m.valor_centavos - ja then raise exception 'ZUNART_FIN_DADO_INVALIDO: estorno maior que o recebido'; end if;
  insert into public.fin_extra_movs (parcela_id, data, valor_centavos, forma, estorno_de, motivo, criado_por)
  values (m.parcela_id, public.fin_hoje(), -valor, m.forma, mov, btrim(motivo), public.meu_email()) returning id into nid;
  perform public.fin_log('estornar','extra',mov::text,jsonb_build_object('valor',valor),motivo);
  return nid::text;
end $$;

create or replace function public.fin_extra_despesa(eid uuid, descricao text, valor bigint, dt date, gasto_ref text) returns text
language plpgsql security definer set search_path = public as $$
declare nid uuid;
begin
  perform public.fin_exige_admin();
  insert into public.fin_extra_despesas (extra_id, descricao, valor_centavos, data, gasto_ref, criado_por)
  values (eid, descricao, valor, coalesce(dt, public.fin_hoje()), nullif(gasto_ref,''), public.meu_email()) returning id into nid;
  return nid::text;
end $$;

create or replace function public.fin_extra_categoria(nome_ text, ativa_ boolean) returns int
language plpgsql security definer set search_path = public as $$
declare cid int;
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(nome_),'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: nome'; end if;
  insert into public.fin_extra_categorias (nome, ativa) values (btrim(nome_), coalesce(ativa_,true))
  on conflict (nome) do update set ativa = excluded.ativa returning id into cid;
  return cid;
end $$;

/* resultado do mês por origem: caixa recebido x a receber; Evento vinculado a Receita Extra conta só uma vez */
create or replace function public.fin_resultado_mes(comp text) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare d_ini date := (comp||'-01')::date; d_fim date := ((comp||'-01')::date + interval '1 month - 1 day')::date; o jsonb := '{}'; t text;
        rec bigint; arec bigint; ev bigint; desp bigint; parc bigint; tot bigint := 0; atot bigint := 0;
begin
  perform public.fin_exige_admin();
  foreach t in array array['mensalidade','matricula','aula_avulsa'] loop
    select coalesce(sum(a.valor_centavos),0) into rec from public.fin_alocacoes a join public.fin_pagamentos p on p.id = a.pagamento_id
      join public.fin_cobrancas c on c.id = a.cobranca_id where c.tipo = t and p.data_pagamento between d_ini and d_fim and p.forma not in ('permuta','legado');
    select coalesce(sum(saldo_centavos),0) into arec from public.fin_cobrancas_v where tipo = t and competencia = comp and situacao not in ('cancelada','isenta');
    o := o || jsonb_build_object(case t when 'mensalidade' then 'mensalidades' when 'matricula' then 'matriculas' else 'avulsas' end, jsonb_build_object('recebido',rec,'a_receber',arec));
    tot := tot + rec; atot := atot + arec;
  end loop;
  select coalesce(sum(valor_centavos),0) into rec from public.fin_extra_movs where data between d_ini and d_fim;
  select coalesce(sum(saldo_centavos),0) into arec from public.fin_extra_parcelas_v p join public.fin_extras e on e.id = p.extra_id
   where p.vencimento between d_ini and d_fim and e.cancelada_em is null;
  o := o || jsonb_build_object('receitas_extras', jsonb_build_object('recebido',rec,'a_receber',arec)); tot := tot + rec; atot := atot + arec;
  /* Eventos (módulo antigo): soma itens vendidos; se o evento foi lançado em Receitas Extras, não soma de novo */
  select coalesce(sum(round((it->>'qtd')::numeric * (it->>'preco')::numeric * 100)),0)::bigint into ev
    from public.dados d, jsonb_array_elements(case when jsonb_typeof(d.dados->'itens') = 'array' then d.dados->'itens'
                                                   when jsonb_typeof(d.dados->'itens') = 'string' then (d.dados->>'itens')::jsonb else '[]' end) it
   where d.tabela = 'eventos' and public.fin_data_ok(d.dados->>'data') between d_ini and d_fim
     and not exists (select 1 from public.fin_extras e where e.evento_ref = d.id and e.cancelada_em is null)
     and coalesce(it->>'qtd','') ~ '^\d+(\.\d+)?$' and coalesce(it->>'preco','') ~ '^\d+(\.\d+)?$';
  o := o || jsonb_build_object('eventos', jsonb_build_object('recebido',ev,'obs','itens vendidos de Eventos não vinculados a Receitas Extras')); tot := tot + ev;
  select coalesce(sum(round(coalesce(nullif(d.dados->>'valor',''),'0')::numeric*100)),0)::bigint into parc from public.dados d where d.tabela='parcPag' and d.dados->>'mes' = comp;
  o := o || jsonb_build_object('parceiros', jsonb_build_object('recebido',parc)); tot := tot + parc;
  select coalesce(sum(round(coalesce(nullif(d.dados->>'valor',''),'0')::numeric*100)),0)::bigint into desp from public.dados d
   where d.tabela = 'gastos' and left(coalesce(d.dados->>'venc', d.dados->>'data',''),7) = comp and coalesce(d.dados->>'pago','') ~* '^(true|1|sim)$';
  desp := desp + (select coalesce(sum(valor_centavos),0) from public.fin_extra_despesas where data between d_ini and d_fim);
  return jsonb_build_object('competencia', comp, 'origens', o, 'recebido_total', tot, 'a_receber_total', atot, 'despesas_pagas', desp, 'resultado', tot - desp,
    'nota', 'contratado não é recebido: só entra no caixa o que foi efetivamente recebido');
end $$;

-- ------------------------------------------------------------- RLS e permissões
do $$
declare t text; f record;
begin
  foreach t in array array['fin_extra_categorias','fin_extras','fin_extra_parcelas','fin_extra_movs','fin_extra_despesas'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon, authenticated', t);
    execute format('grant select on public.%I to authenticated', t);
    execute format('drop policy if exists %I on public.%I', t||'_admin_ler', t);
    execute format('create policy %I on public.%I for select to authenticated using (public.sou_admin())', t||'_admin_ler', t);
  end loop;
  grant select on public.fin_extras_v, public.fin_extra_parcelas_v to authenticated;
  revoke all on public.fin_extras_v, public.fin_extra_parcelas_v from anon;
  for f in select p.oid::regprocedure sig, p.proname from pg_proc p where p.pronamespace = 'public'::regnamespace
             and p.proname in ('zunart_feriado','fin_venc','zunart_dias','zunart_dow','zunart_dias_aluno','zunart_ocupa_reserva','zunart_ocupacao',
                               'zunart_trava_vaga','zunart_criar_grade','zunart_trancar','zunart_destrancar','fin_cobrar_avulsa','fin_imutavel',
                               'fin_extra_salvar','fin_extra_receber','fin_extra_estornar','fin_extra_despesa','fin_extra_categoria','fin_resultado_mes') loop
    execute format('revoke all on function %s from public, anon', f.sig);
    if f.proname in ('zunart_trava_vaga','fin_imutavel','zunart_ocupacao') then
      execute format('revoke all on function %s from authenticated', f.sig);
    else
      execute format('grant execute on function %s to authenticated', f.sig);
    end if;
  end loop;
end $$;
revoke all on all sequences in schema public from anon;

commit;
