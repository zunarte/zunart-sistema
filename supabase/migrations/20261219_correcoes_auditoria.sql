-- =====================================================================
-- Zunart · migração 2026-12-19 · CORREÇÕES DA AUDITORIA (prompt mestre de correção e aceite local)
-- NÃO APLICADA EM PRODUÇÃO. Pré-requisitos: 20261215 … 20261218.
-- Desfazer: supabase/rollback/20261219_correcoes_auditoria.rollback.sql (preserva dados)
--
--  A) Trancamento com EPISÓDIO estável; retorno travado, idempotente, com prévia de conflitos; sem avançar mês
--     sozinho; recusa sem trancamento / sem contrato / sem vaga. Reingresso após cancelamento pela ficha.
--     Liberar vaga é ação explícita (não apaga histórico; não é cancelamento).
--  B) Sem rematrícula anual em NENHUM caminho de nova cobrança (gatilho no banco; histórico preservado).
--  C) Receitas extras: criar (chave de operação) × editar (ids estáveis) × adicionar parcela; estorno idempotente;
--     lançamento rápido; conta de destino; gasto existente vinculado uma vez; evento: só o ITEM vinculado sai de Eventos.
--  D) fin_resultado_mes: caixa pela data efetiva (pagamento/estorno), taxas e estornos como no financeiro padrão,
--     competência separada, despesas pagas × pendentes × sem data, resultado regular × extras × consolidado.
--  E) Aula avulsa validada no banco (situação, turma, ano, dia, data, feriado/recesso, lotação, não residente).
--     Cancelar avulsa já paga abre revisão de estorno.
--  F) Experimental gratuita por PESSOA (nome + nascimento), não por telefone; homônimo confirmado; faltou não consome;
--     uma reserva ativa por pessoa; limite conferido também ao confirmar presença.
--  Grade: prévia de conflitos (mesmo ano/faixa/dias/horário com outro id) e associação sem duplicar; sexta 19:10 =
--     Artistas de Circo (Adultos); capacidade não pode ficar abaixo da ocupação.
-- Repetível.
-- =====================================================================
begin;

-- ------------------------------------------------------------- utilidades
create or replace function public.zunart_nome_norm(t text) returns text
language sql immutable as $$
  select regexp_replace(translate(lower(btrim(coalesce(t,''))), 'áàâãäéèêëíìîïóòôõöúùûüç', 'aaaaaeeeeiiiiooooouuuuc'), '\s+', ' ', 'g') $$;
create or replace function public.zunart_json_txt(d jsonb, k text) returns jsonb
language sql immutable as $$
  select case when jsonb_typeof(d->k) = 'object' then d->k
              when jsonb_typeof(d->k) = 'string' and left(d->>k,1) = '{' then (d->>k)::jsonb else null end $$;
create or replace function public.zunart_tem(d jsonb, k text) returns boolean
language sql immutable as $$ select coalesce(d->>k,'') not in ('','null','{}','FALSE','false') $$;

-- ------------------------------------------------------------- ocupação: vaga liberada não ocupa
create or replace function public.zunart_ocupacao(tid text, w text, d date, excluir_tab text, excluir_id text) returns int
language plpgsql stable security definer set search_path = public as $$
declare td text[]; n int;
begin
  select public.zunart_dias(dados->>'dias') into td from public.dados where tabela='turmas' and id = tid;
  select count(*) into n from public.dados a
   where a.tabela = 'alunos' and a.dados->>'turma' = tid and public.zunart_ativo(a.dados)
     and not public.zunart_tem(a.dados, 'vaga_liberada')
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

create or replace function public.zunart_sem_aula(d date) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from public.dados c, jsonb_array_elements(case when jsonb_typeof(c.dados) = 'array' then c.dados else '[]'::jsonb end) e
     where c.tabela = 'config' and c.id = 'calendario' and e->>'tipo' in ('feriado','recesso')
       and public.fin_data_ok(e->>'data') is not null
       and d between (e->>'data')::date and coalesce(public.fin_data_ok(nullif(e->>'ate','')), (e->>'data')::date)) $$;

-- ------------------------------------------------------------- trava de vagas + validações (alunos, exp, avulsas, turmas)
create or replace function public.zunart_trava_vaga() returns trigger
language plpgsql security definer set search_path = public as $$
declare antigo jsonb; t jsonb; tid text; cap int; td text[]; dias_novos text[]; dias_velhos text[] := '{}'; w text; n int;
        dt date; pior record; ident text; base text; cid uuid; st text;
begin
  if new.tabela not in ('alunos','exp','avulsas','turmas') then return new; end if;
  select d.dados into antigo from public.dados d where d.tabela = new.tabela and d.id = new.id;

  /* ---------- turma: capacidade não pode ficar abaixo da ocupação ---------- */
  if new.tabela = 'turmas' then
    if antigo is null then return new; end if;
    if coalesce(new.dados->>'cap','') !~ '^\s*\d+\s*$' then return new; end if;
    cap := (new.dados->>'cap')::int; td := public.zunart_dias(new.dados->>'dias');
    foreach w in array td loop
      n := public.zunart_ocupacao(new.id, w, null, '', '');
      if n > cap then raise exception 'ZUNART_TURMA_CAPACIDADE: % já tem % aluno(s) na %; a capacidade não pode ficar em %', new.id, n, w, cap using errcode = 'P0001'; end if;
    end loop;
    return new;
  end if;

  /* ---------- experimental gratuita: uma realizada por PESSOA ---------- */
  if new.tabela = 'exp' then
    st := coalesce(new.dados->>'status','aguardando');
    if st in ('aguardando','veio') and not public.zunart_tem(new.dados, 'outra_pessoa')
       and (antigo is null or st is distinct from antigo->>'status'
            or public.zunart_nome_norm(new.dados->>'nome') is distinct from public.zunart_nome_norm(antigo->>'nome')) then
      ident := public.zunart_nome_norm(new.dados->>'nome');
      if ident <> '' then
        perform pg_advisory_xact_lock(hashtext('exp:'||ident));
        if exists (select 1 from public.dados e where e.tabela = 'exp' and e.id <> new.id
                    and public.zunart_nome_norm(e.dados->>'nome') = ident
                    and (coalesce(e.dados->>'nasc','') = '' or coalesce(new.dados->>'nasc','') = '' or e.dados->>'nasc' = new.dados->>'nasc')
                    and coalesce(e.dados->>'status','') in ('veio','fechou','desistiu')) then
          raise exception 'ZUNART_EXPERIMENTAL_REPETIDA: % já fez a aula experimental gratuita (se for outra pessoa com o mesmo nome, confirme)', new.dados->>'nome' using errcode = 'P0001';
        end if;
        if st = 'aguardando' and exists (select 1 from public.dados e where e.tabela = 'exp' and e.id <> new.id
                    and public.zunart_nome_norm(e.dados->>'nome') = ident
                    and (coalesce(e.dados->>'nasc','') = '' or coalesce(new.dados->>'nasc','') = '' or e.dados->>'nasc' = new.dados->>'nasc')
                    and coalesce(e.dados->>'status','aguardando') = 'aguardando') then
          raise exception 'ZUNART_EXPERIMENTAL_DUPLICADA: % já tem uma experimental agendada (remarque a existente)', new.dados->>'nome' using errcode = 'P0001';
        end if;
      end if;
    end if;
  end if;

  /* ---------- aula avulsa: validações ---------- */
  if new.tabela = 'avulsas' then
    st := coalesce(new.dados->>'status','agendada');
    if st not in ('agendada','veio','cancelada') then raise exception 'ZUNART_DADO_INVALIDO: situação da aula avulsa (agendada, veio ou cancelada)' using errcode = 'P0001'; end if;
    if st = 'cancelada' then
      if antigo is not null and coalesce(antigo->>'status','agendada') <> 'cancelada' then
        select c.id into cid from public.fin_cobrancas_v c where c.idem_chave = 'avulsa:'||new.id and c.recebido_centavos > 0;
        if cid is not null and not exists (select 1 from public.fin_alertas where cobranca_id = cid and resolvido_em is null and detalhe like 'Aula avulsa % cancelada%') then
          insert into public.fin_alertas (tipo, cobranca_id, detalhe)
          values ('divergencia', cid, 'Aula avulsa '||new.id||' cancelada com valor já recebido: revisar estorno (nada foi estornado automaticamente)');
        end if;
      end if;
      return new;
    end if;
    if not exists (select 1 from public.dados where tabela='turmas' and id = new.dados->>'turma') then
      raise exception 'ZUNART_DADO_INVALIDO: turma da aula avulsa não existe' using errcode = 'P0001'; end if;
    dt := public.fin_data_ok(new.dados->>'data');
    if dt is null then raise exception 'ZUNART_DADO_INVALIDO: data da aula avulsa' using errcode = 'P0001'; end if;
    select dados into t from public.dados where tabela='turmas' and id = new.dados->>'turma';
    if coalesce(t->>'ano','') ~ '^\d{4}$' and extract(year from dt)::int <> (t->>'ano')::int then
      raise exception 'ZUNART_DADO_INVALIDO: a turma é de % e a data é de %', t->>'ano', extract(year from dt) using errcode = 'P0001'; end if;
    if public.zunart_sem_aula(dt) then raise exception 'ZUNART_DADO_INVALIDO: não há aula em % (feriado/recesso)', to_char(dt,'DD/MM/YYYY') using errcode = 'P0001'; end if;
    select dados #>> '{}' into base from public.dados where tabela='config' and id='cidadeEscola';
    if coalesce(base,'') <> '' then
      if public.zunart_nome_norm(new.dados->>'cidade') in ('', public.zunart_nome_norm(base)) then
        raise exception 'ZUNART_DADO_INVALIDO: aula avulsa é para quem mora fora de % (informe a cidade)', base using errcode = 'P0001'; end if;
    elsif not public.zunart_tem(new.dados, 'nao_residente') then
      raise exception 'ZUNART_DADO_INVALIDO: confirme que a pessoa mora fora do município da escola (cidade-base ainda não configurada)' using errcode = 'P0001';
    end if;
  end if;

  tid := new.dados->>'turma';
  if coalesce(tid,'') = '' then return new; end if;
  select d.dados into t from public.dados d where d.tabela = 'turmas' and d.id = tid for update;
  if t is null then return new; end if;
  if coalesce(t->>'cap','') ~ '^\s*\d+\s*$' then cap := (t->>'cap')::int; elsif coalesce(t->>'cap','') = '' then cap := 0; else return new; end if;
  td := public.zunart_dias(t->>'dias');

  if new.tabela = 'alunos' then
    if not public.zunart_ativo(new.dados) or public.zunart_tem(new.dados, 'vaga_liberada') then return new; end if;
    if coalesce(new.dados->>'freq','') = '2' and cardinality(td) = 1 then
      raise exception 'ZUNART_DADO_INVALIDO: esta turma tem aula só 1x por semana' using errcode = 'P0001'; end if;
    if coalesce(new.dados->>'freq','') = '1' and coalesce(new.dados->>'dia1x','') <> '' and cardinality(td) > 0
       and not left(lower(new.dados->>'dia1x'),3) = any(td) then
      raise exception 'ZUNART_DADO_INVALIDO: o dia escolhido não é dia desta turma' using errcode = 'P0001'; end if;
    dias_novos := public.zunart_dias_aluno(new.dados, td);
    if antigo is not null and antigo->>'turma' is not distinct from tid and public.zunart_ativo(antigo) and not public.zunart_tem(antigo, 'vaga_liberada') then
      dias_velhos := public.zunart_dias_aluno(antigo, td);
    end if;
    foreach w in array dias_novos loop
      continue when w = any(dias_velhos);
      n := public.zunart_ocupacao(tid, w, null, 'alunos', new.id);
      if n >= cap then raise exception 'ZUNART_TURMA_LOTADA: turma % lotada na %: % de % vagas', tid, w, n, cap using errcode = 'P0001'; end if;
      select r.dados->>'data' dt, public.zunart_ocupacao(tid, w, (r.dados->>'data')::date, 'alunos', new.id) n into pior
        from public.dados r
       where r.tabela in ('exp','avulsas') and r.dados->>'turma' = tid and public.zunart_ocupa_reserva(r.tabela, r.dados)
         and public.fin_data_ok(r.dados->>'data') >= greatest(public.fin_hoje(), coalesce(public.fin_data_ok(new.dados->>'desde'), public.fin_hoje()))
         and public.zunart_dow((r.dados->>'data')::date) = w
       order by 2 desc limit 1;
      if pior.n is not null and pior.n >= cap then
        raise exception 'ZUNART_TURMA_LOTADA: turma % lotada em % (experimental/avulsa reservada): % de % vagas', tid, pior.dt, pior.n, cap using errcode = 'P0001'; end if;
    end loop;
    return new;
  end if;

  if not public.zunart_ocupa_reserva(new.tabela, new.dados) then return new; end if;
  dt := public.fin_data_ok(new.dados->>'data');
  if dt is null then raise exception 'ZUNART_DADO_INVALIDO: informe a data da aula' using errcode = 'P0001'; end if;
  if antigo is not null and public.zunart_ocupa_reserva(new.tabela, antigo) and antigo->>'turma' is not distinct from tid
     and antigo->>'data' is not distinct from new.dados->>'data' then return new; end if;
  w := public.zunart_dow(dt);
  if cardinality(td) > 0 and not w = any(td) then raise exception 'ZUNART_DADO_INVALIDO: % não é dia desta turma', to_char(dt,'DD/MM') using errcode = 'P0001'; end if;
  if new.tabela = 'exp' and coalesce(t->>'ano','') ~ '^\d{4}$' and extract(year from dt)::int <> (t->>'ano')::int then
    raise exception 'ZUNART_DADO_INVALIDO: a turma é de % e a data é de %', t->>'ano', extract(year from dt) using errcode = 'P0001'; end if;
  n := public.zunart_ocupacao(tid, w, dt, new.tabela, new.id);
  if n >= cap then raise exception 'ZUNART_TURMA_LOTADA: turma % lotada em %: % de % vagas (entre na lista de espera)', tid, to_char(dt,'DD/MM'), n, cap using errcode = 'P0001'; end if;
  return new;
end $$;

-- ------------------------------------------------------------- B) sem rematrícula anual
create or replace function public.fin_sem_rematricula() returns trigger language plpgsql as $$
begin
  if new.tipo = 'rematricula' then
    raise exception 'ZUNART_SEM_REMATRICULA: não existe rematrícula anual. Retorno após cancelamento/trancamento é nova matrícula' using errcode = 'P0001';
  end if;
  return new;
end $$;
drop trigger if exists fin_cobrancas_sem_rematricula on public.fin_cobrancas;
create trigger fin_cobrancas_sem_rematricula before insert on public.fin_cobrancas for each row execute function public.fin_sem_rematricula();

-- ------------------------------------------------------------- grade: prévia de conflitos, sem duplicar
drop function if exists public.zunart_criar_grade(int);
create or replace function public.zunart_criar_grade(ano int, modo text default 'criar') returns jsonb
language plpgsql security definer set search_path = public as $$
declare g record; ex text; criados int := 0; conf jsonb := '[]'; assoc int := 0;
begin
  perform public.fin_exige_admin();
  if ano < 2026 or ano > 2100 then raise exception 'ZUNART_DADO_INVALIDO: ano'; end if;
  if modo not in ('previa','criar') then raise exception 'ZUNART_DADO_INVALIDO: modo'; end if;
  for g in select * from (values
      ('aa-0910','Artistas em Ação','07–09','Seg/Qua','09:10'), ('pa-1710s','Pequenos Artistas','04–06','Seg/Qua','17:10'),
      ('aa-1810','Artistas em Ação','07–09','Seg/Qua','18:10'), ('aa-1910','Artistas em Ação','07–09','Seg/Qua','19:10'),
      ('pa-0910','Pequenos Artistas','04–06','Ter/Qui','09:10'), ('ja-1610','Jovens Artistas','10–13','Ter/Qui','16:10'),
      ('pa-1710t','Pequenos Artistas','04–06','Ter/Qui','17:10'), ('pa-1810','Pequenos Artistas','04–06','Ter/Qui','18:10'),
      ('ja-1910','Jovens Artistas','10–13','Ter/Qui','19:10'), ('ac-1810','Artistas de Circo','14–17','Sex','18:10'),
      ('ad-1910','Artistas de Circo','Adultos','Sex','19:10')) x(k, grupo, faixa, dias, hora) loop
    continue when exists (select 1 from public.dados where tabela='turmas' and id = 'g'||ano||'-'||g.k);
    select d.id into ex from public.dados d where d.tabela='turmas' and d.dados->>'ano' = ano::text and d.dados->>'hora' = g.hora
       and public.zunart_dias(d.dados->>'dias') = public.zunart_dias(g.dias)
       and (replace(coalesce(d.dados->>'faixa',''),'-','–') = g.faixa or lower(coalesce(d.dados->>'grupo','')) = lower(g.grupo)) limit 1;
    if ex is not null then
      conf := conf || jsonb_build_array(jsonb_build_object('grupo', g.grupo, 'faixa', g.faixa, 'dias', g.dias, 'hora', g.hora, 'existente', ex,
                'acao', 'associar à turma existente (não cria outra)'));
      if modo = 'criar' then
        update public.dados set dados = dados || jsonb_build_object('grupo', coalesce(nullif(dados->>'grupo',''), g.grupo), 'duracao', coalesce(nullif(dados->>'duracao',''),'50'), 'oficial','TRUE')
         where tabela='turmas' and id = ex;
        assoc := assoc + 1;
      end if;
      continue;
    end if;
    if modo = 'criar' then
      insert into public.dados (tabela, id, dados)
      values ('turmas', 'g'||ano||'-'||g.k, jsonb_build_object('id','g'||ano||'-'||g.k,'grupo',g.grupo,'faixa',g.faixa,'dias',g.dias,'hora',g.hora,
              'cap','12','duracao','50','ano',ano::text,'oficial','TRUE'))
      on conflict (tabela, id) do nothing;
      criados := criados + 1;
    end if;
  end loop;
  if modo = 'criar' then perform public.fin_log('criar','grade',ano::text,jsonb_build_object('criados',criados,'associados',assoc)); end if;
  return jsonb_build_object('modo', modo, 'criados', criados, 'associados', assoc, 'conflitos', conf);
end $$;
update public.dados set dados = dados || '{"grupo":"Artistas de Circo","faixa":"Adultos"}'::jsonb
 where tabela='turmas' and id like 'g____-ad-1910' and dados->>'grupo' = 'Adultos';

-- ------------------------------------------------------------- A) trancamento com episódio; retorno seguro
create or replace function public.zunart_trancar(aid text, motivo text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare de text := public.fin_comp_de(public.fin_hoje()); pid uuid; tem boolean; a jsonb; tr jsonb; ep text; fut jsonb;
begin
  perform public.fin_exige_admin();
  perform pg_advisory_xact_lock(hashtext('tranca:'||aid));
  select dados into a from public.dados where tabela='alunos' and id = aid for update;
  if a is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno'; end if;
  tr := public.zunart_json_txt(a, 'trancado');
  if tr is not null and tr ? 'episodio' then return tr || jsonb_build_object('repetida', true); end if;
  ep := gen_random_uuid()::text;
  while exists (select 1 from public.fin_cobrancas where aluno_id = aid and tipo='mensalidade' and competencia = de and cancelada_em is null) loop
    de := public.fin_comp_add(de, 1);
  end loop;
  /* cobranças futuras já emitidas: não apaga, não estorna; vai para revisão do admin */
  select coalesce(jsonb_agg(jsonb_build_object('cobranca_id', c.id, 'competencia', c.competencia, 'vencimento', c.vencimento, 'saldo', c.saldo_centavos)), '[]')
    into fut from public.fin_cobrancas_v c where c.aluno_id = aid and c.tipo = 'mensalidade' and c.vencimento > public.fin_hoje()
                                         and c.situacao not in ('cancelada','isenta','paga');
  tr := jsonb_build_object('episodio', ep, 'data', public.fin_hoje(), 'motivo', coalesce(motivo,''), 'a_partir', de, 'cobrancas_futuras', fut);
  update public.dados set dados = dados || jsonb_build_object('trancado', tr::text) where tabela='alunos' and id = aid;
  tem := exists (select 1 from public.fin_contratos where aluno_id = aid and fim is null);
  if tem then pid := public.fin_pausar(aid, 'trancamento', de, null, coalesce(nullif(btrim(motivo),''),'trancamento')); end if;
  if jsonb_array_length(fut) > 0 then
    insert into public.fin_alertas (tipo, cobranca_id, detalhe)
    select 'divergencia', (x->>'cobranca_id')::uuid, 'Trancamento ('||aid||'): cobrança futura já emitida; lembretes suspensos, revisar (não foi apagada)'
      from jsonb_array_elements(fut) x;
  end if;
  perform public.fin_log('trancar','aluno',aid,tr,motivo);
  return tr || jsonb_build_object('pausa', pid, 'contrato', tem);
end $$;

create or replace function public.zunart_retorno_previa(aid text) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare a jsonb; tr jsonb; comp text := public.fin_comp_de(public.fin_hoje()); k public.fin_contratos; conf jsonb := '[]'; c record; v bigint;
begin
  perform public.fin_exige_admin();
  select dados into a from public.dados where tabela='alunos' and id = aid;
  if a is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno'; end if;
  tr := public.zunart_json_txt(a, 'trancado');
  if tr is null then conf := conf || '[{"tipo":"sem_trancamento"}]'; end if;
  if not public.zunart_ativo(a) or public.zunart_tem(a,'vaga_liberada') then conf := conf || '[{"tipo":"sem_vaga","texto":"a vaga foi liberada: reocupe pela ficha (confere a capacidade)"}]'; end if;
  select * into k from public.fin_contratos where aluno_id = aid and fim is null;
  if k.id is null then conf := conf || '[{"tipo":"sem_contrato"}]'; end if;
  select x.id, x.situacao, x.saldo_centavos into c from public.fin_cobrancas_v x where x.aluno_id = aid and x.tipo='mensalidade' and x.competencia = comp and x.situacao <> 'cancelada' limit 1;
  if c.id is not null then conf := conf || jsonb_build_array(jsonb_build_object('tipo','competencia_ja_cobrada','competencia',comp,'cobranca_id',c.id,'situacao',c.situacao,
                                        'opcao', public.fin_comp_add(comp,1))); end if;
  v := case when k.id is not null then coalesce(k.valor_negociado_centavos, public.fin_preco_plano(k.plano_id, comp)) end;
  return jsonb_build_object('episodio', tr->>'episodio', 'competencia', comp, 'mensalidade', v, 'matricula', public.fin_preco_item('matricula', public.fin_hoje()),
                            'dia_venc', extract(day from public.fin_hoje())::int, 'conflitos', conf);
end $$;

/* núcleo comum: matrícula + mensalidade integral e antecipada do reingresso, idempotente pelo episódio */
create or replace function public.zunart_reingresso_core(aid text, ep text, comp text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare hoje date := public.fin_hoje(); k public.fin_contratos; v bigint; mid uuid; mat jsonb; pz record; idem text := 'retorno:'||ep||':mens';
begin
  select id into mid from public.fin_cobrancas where idem_chave = idem;
  if mid is not null then
    return jsonb_build_object('repetida', true, 'episodio', ep, 'mensalidade', mid,
      'matricula', (select jsonb_build_object('cobranca_id', id) from public.fin_cobrancas where idem_chave = 'taxa:matricula:'||aid||':retorno:'||ep));
  end if;
  select * into k from public.fin_contratos where aluno_id = aid and fim is null;
  if k.id is null then raise exception 'ZUNART_RETORNO_SEM_CONTRATO: aluno sem contrato ativo. Defina o contrato na ficha antes do retorno' using errcode = 'P0001'; end if;
  if not public.fin_comp_ok(comp) or comp < public.fin_comp_de(hoje) then raise exception 'ZUNART_DADO_INVALIDO: competência do retorno'; end if;
  if exists (select 1 from public.fin_cobrancas where aluno_id = aid and tipo='mensalidade' and competencia = comp and cancelada_em is null) then
    raise exception 'ZUNART_RETORNO_CONFLITO: já existe mensalidade de % para este aluno. Veja a prévia e escolha outra competência', comp using errcode = 'P0001';
  end if;
  for pz in select * from public.fin_pausas where contrato_id = k.id and ate is null loop
    if pz.de >= comp then delete from public.fin_pausas where id = pz.id;
    else update public.fin_pausas set ate = public.fin_comp_add(comp,-1) where id = pz.id; end if;
  end loop;
  v := coalesce(k.valor_negociado_centavos, public.fin_preco_plano(k.plano_id, comp));
  if v is null or v <= 0 then raise exception 'ZUNART_RETORNO_SEM_CONTRATO: contrato sem valor de mensalidade'; end if;
  insert into public.fin_cobrancas (tipo, aluno_id, contrato_id, responsavel_id, competencia, vencimento, descricao, valor_original_centavos, origem, criado_por, idem_chave)
  values ('mensalidade', aid, k.id, k.responsavel_id, comp, hoje, 'Mensalidade (retorno)', v, 'manual', public.meu_email(), idem) returning id into mid;
  update public.fin_contratos set dia_venc = extract(day from hoje)::int where id = k.id;
  mat := public.fin_cobrar_taxa(aid, 'matricula', 'retorno:'||ep, false, null);
  return jsonb_build_object('repetida', false, 'episodio', ep, 'competencia', comp, 'mensalidade', mid, 'matricula', mat);
end $$;

drop function if exists public.zunart_destrancar(text);
create or replace function public.zunart_destrancar(aid text, p_comp text default null) returns jsonb
language plpgsql security definer set search_path = public as $$
declare a jsonb; tr jsonb; ep text; r jsonb; comp text := coalesce(nullif(p_comp,''), public.fin_comp_de(public.fin_hoje()));
begin
  perform public.fin_exige_admin();
  perform pg_advisory_xact_lock(hashtext('tranca:'||aid));
  select dados into a from public.dados where tabela='alunos' and id = aid for update;
  if a is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno'; end if;
  tr := public.zunart_json_txt(a, 'trancado');
  if tr is null then
    if public.zunart_json_txt(a, 'ultimo_retorno') is not null then return public.zunart_json_txt(a, 'ultimo_retorno') || '{"repetida":true}'::jsonb; end if;
    raise exception 'ZUNART_SEM_TRANCAMENTO: o aluno não está trancado' using errcode = 'P0001';
  end if;
  if not public.zunart_ativo(a) or public.zunart_tem(a,'vaga_liberada') then
    raise exception 'ZUNART_RETORNO_SEM_VAGA: a vaga foi liberada. Reocupe a vaga pela ficha (o sistema confere a capacidade) e depois registre o retorno' using errcode = 'P0001';
  end if;
  ep := coalesce(tr->>'episodio', 'legado:'||coalesce(tr->>'data','?'));
  r := public.zunart_reingresso_core(aid, ep, comp);
  update public.dados set dados = (dados - 'trancado') || jsonb_build_object('ultimo_retorno', r::text) where tabela='alunos' and id = aid;
  perform public.fin_log('destrancar','aluno',aid,r);
  return r;
end $$;

/* reativação pela ficha depois de cancelamento: nova matrícula + mensalidade, mesmo núcleo, episódio estável */
create or replace function public.zunart_reingresso(aid text, episodio text, p_comp text default null) returns jsonb
language plpgsql security definer set search_path = public as $$
declare a jsonb; k public.fin_contratos; ult public.fin_contratos; comp text := coalesce(nullif(p_comp,''), public.fin_comp_de(public.fin_hoje())); r jsonb;
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(episodio),'') = '' then raise exception 'ZUNART_DADO_INVALIDO: identificador do reingresso'; end if;
  perform pg_advisory_xact_lock(hashtext('tranca:'||aid));
  select dados into a from public.dados where tabela='alunos' and id = aid for update;
  if a is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno'; end if;
  if not public.zunart_ativo(a) then raise exception 'ZUNART_RETORNO_SEM_VAGA: reative o aluno pela ficha (confere a vaga) antes de cobrar o reingresso' using errcode = 'P0001'; end if;
  if exists (select 1 from public.fin_cobrancas where idem_chave = 'retorno:'||episodio||':mens') then return public.zunart_reingresso_core(aid, episodio, comp); end if;
  select * into k from public.fin_contratos where aluno_id = aid and fim is null;
  if k.id is null then
    select * into ult from public.fin_contratos where aluno_id = aid order by criado_em desc limit 1;
    if ult.id is null then raise exception 'ZUNART_RETORNO_SEM_CONTRATO: sem contrato anterior; defina o contrato na ficha' using errcode = 'P0001'; end if;
    perform public.fin_definir_contrato(jsonb_build_object('aluno_id', aid, 'responsavel_id', ult.responsavel_id, 'plano_id', ult.plano_id,
      'valor_negociado_centavos', ult.valor_negociado_centavos, 'dia_venc', extract(day from public.fin_hoje())::int, 'inicio', comp,
      'preco_origem', ult.preco_origem, 'faixa', ult.faixa, 'freq', ult.freq, 'valor_sugerido_centavos', ult.valor_sugerido_centavos,
      'ajuste_justificativa', ult.ajuste_justificativa, 'justificativa', 'reingresso após cancelamento (mesmas condições do último contrato)'));
  end if;
  r := public.zunart_reingresso_core(aid, episodio, comp);
  perform public.fin_log('reingresso','aluno',aid,r);
  return r;
end $$;

create or replace function public.zunart_liberar_vaga(aid text, motivo text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare v jsonb;
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(motivo),'') = '' then raise exception 'ZUNART_FIN_JUSTIFICATIVA: informe o motivo da liberação da vaga'; end if;
  v := jsonb_build_object('data', public.fin_hoje(), 'motivo', btrim(motivo), 'por', public.meu_email());
  update public.dados set dados = dados || jsonb_build_object('vaga_liberada', v::text) where tabela='alunos' and id = aid;
  if not found then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno'; end if;
  perform public.fin_log('liberar_vaga','aluno',aid,v,motivo);
  return v;
end $$;
/* reocupar: tira a marca e o gatilho confere a capacidade como uma entrada nova */
create or replace function public.zunart_reocupar_vaga(aid text) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  update public.dados set dados = dados - 'vaga_liberada' where tabela='alunos' and id = aid;
  perform public.fin_log('reocupar_vaga','aluno',aid,'{}'::jsonb);
end $$;

-- ------------------------------------------------------------- E) avulsa: cobrar só se válida
create or replace function public.fin_cobrar_avulsa(avid text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare a jsonb; idem text := 'avulsa:'||avid; cid uuid; v bigint; dt date;
begin
  perform public.fin_exige_admin();
  select dados into a from public.dados where tabela='avulsas' and id = avid for update;
  if a is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aula avulsa'; end if;
  if coalesce(a->>'status','agendada') not in ('agendada','veio') then raise exception 'ZUNART_DADO_INVALIDO: aula avulsa cancelada não é cobrada' using errcode = 'P0001'; end if;
  update public.dados set dados = dados where tabela='avulsas' and id = avid;   -- revalida no gatilho (turma, ano, dia, feriado, residência)
  perform pg_advisory_xact_lock(hashtext(idem));
  select id into cid from public.fin_cobrancas where idem_chave = idem;
  if cid is not null then return jsonb_build_object('cobranca_id', cid, 'repetida', true); end if;
  v := public.fin_preco_item('avulsa', public.fin_hoje());
  if v is null then raise exception 'ZUNART_FIN_PRECO_NAO_CONFIGURADO: preço da aula avulsa não configurado'; end if;
  dt := public.fin_data_ok(a->>'data');
  insert into public.fin_cobrancas (tipo, aluno_id, competencia, vencimento, descricao, valor_original_centavos, origem, criado_por, idem_chave)
  values ('aula_avulsa', 'avulsa:'||avid, public.fin_comp_de(dt), dt, 'Aula avulsa · '||coalesce(a->>'nome',''), v, 'manual', public.meu_email(), idem)
  returning id into cid;
  perform public.fin_log('criar','cobranca',cid::text,jsonb_build_object('tipo','aula_avulsa','nao_residente_confirmado_por',public.meu_email()));
  return jsonb_build_object('cobranca_id', cid, 'repetida', false, 'valor', v);
end $$;

-- ------------------------------------------------------------- C) receitas extras
alter table public.fin_extras add column if not exists op_id text;
alter table public.fin_extras add column if not exists op_hash text;
alter table public.fin_extras add column if not exists evento_item text;
alter table public.fin_extras add column if not exists atualizado_em timestamptz not null default now();
create unique index if not exists fin_extras_op_uniq on public.fin_extras (op_id) where op_id is not null;
drop index if exists public.fin_extras_evento_uniq;
create unique index if not exists fin_extras_evento_item_uniq on public.fin_extras (evento_ref, evento_item) where evento_ref is not null and evento_item is not null and cancelada_em is null;
alter table public.fin_extra_parcelas add column if not exists op_id text;
create unique index if not exists fin_extra_parcelas_op_uniq on public.fin_extra_parcelas (op_id) where op_id is not null;
alter table public.fin_extra_movs add column if not exists conta_id uuid references public.fin_contas(id);
create unique index if not exists fin_extra_despesas_gasto_uniq on public.fin_extra_despesas (gasto_ref) where gasto_ref is not null;
drop view if exists public.fin_extras_v;
create view public.fin_extras_v with (security_invoker = true) as
  select e.*, c.nome categoria, coalesce(sum(p.valor_centavos),0)::bigint contratado_centavos, coalesce(sum(p.recebido_centavos),0)::bigint recebido_centavos,
         (coalesce(sum(p.valor_centavos),0) - coalesce(sum(p.recebido_centavos),0))::bigint saldo_centavos,
         coalesce((select sum(valor_centavos) from public.fin_extra_despesas d where d.extra_id = e.id),0)::bigint despesas_centavos,
         case when e.cancelada_em is not null then 'cancelada'
              when coalesce(sum(p.recebido_centavos),0) = 0 then 'a_receber'
              when coalesce(sum(p.recebido_centavos),0) < coalesce(sum(p.valor_centavos),0) then 'parcial' else 'quitada' end situacao
    from public.fin_extras e join public.fin_extra_categorias c on c.id = e.categoria_id
    left join public.fin_extra_parcelas_v p on p.extra_id = e.id
   group by e.id, c.nome;
grant select on public.fin_extras_v to authenticated; revoke all on public.fin_extras_v from anon;

drop function if exists public.fin_extra_salvar(jsonb);
create or replace function public.fin_extra_salvar(p jsonb) returns text
language plpgsql security definer set search_path = public as $$
declare eid uuid := nullif(p->>'id','')::uuid; cat int; x jsonb; h text; ex public.fin_extras; i int := 0; rec bigint;
begin
  perform public.fin_exige_admin();
  select id into cat from public.fin_extra_categorias where nome = p->>'categoria' or id::text = p->>'categoria_id';
  if cat is null then raise exception 'ZUNART_FIN_DADO_INVALIDO: categoria'; end if;
  if coalesce(btrim(p->>'descricao'),'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: descrição'; end if;
  if eid is null then
    /* CRIAR: exige chave da operação (o app gera uma por formulário); repetir a chave devolve a mesma receita */
    if coalesce(p->>'op_id','') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: chave da operação (op_id)'; end if;
    h := md5(jsonb_build_array(cat, btrim(p->>'descricao'), coalesce(p->>'contratante',''), coalesce(p->'parcelas','[]'))::text);
    perform pg_advisory_xact_lock(hashtext('fin_extra_op:'||(p->>'op_id')));
    select * into ex from public.fin_extras where op_id = p->>'op_id';
    if ex.id is not null then
      if ex.op_hash is distinct from h then raise exception 'ZUNART_IDEM_DIVERGENTE: esta operação já foi registrada com outro conteúdo; recarregue e confira' using errcode = 'P0001'; end if;
      return ex.id::text;
    end if;
    insert into public.fin_extras (categoria_id, descricao, contratante, inicio, fim, evento_ref, evento_item, obs, criado_por, op_id, op_hash)
    values (cat, btrim(p->>'descricao'), nullif(p->>'contratante',''), public.fin_data_ok(p->>'inicio'), public.fin_data_ok(p->>'fim'),
            nullif(p->>'evento_ref',''), nullif(p->>'evento_item',''), nullif(p->>'obs',''), public.meu_email(), p->>'op_id', h) returning id into eid;
    for x in select * from jsonb_array_elements(coalesce(p->'parcelas','[]')) loop
      i := i + 1;
      if public.fin_data_ok(x->>'vencimento') is null or coalesce((x->>'valor_centavos')::bigint,0) <= 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: parcela'; end if;
      insert into public.fin_extra_parcelas (extra_id, vencimento, valor_centavos, op_id) values (eid, (x->>'vencimento')::date, (x->>'valor_centavos')::bigint, (p->>'op_id')||':'||i);
    end loop;
  else
    /* EDITAR: campos e parcelas existentes pelo id; parcela nova só por fin_extra_parcela_add */
    select * into ex from public.fin_extras where id = eid for update;
    if ex.id is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: receita extra'; end if;
    if nullif(p->>'versao','') is not null and ex.atualizado_em::text <> p->>'versao' then
      raise exception 'ZUNART_FIN_CONFLITO: esta receita foi alterada por outra pessoa. Recarregue e revise' using errcode = 'P0001'; end if;
    update public.fin_extras set categoria_id = cat, descricao = btrim(p->>'descricao'), contratante = nullif(p->>'contratante',''),
      inicio = public.fin_data_ok(p->>'inicio'), fim = public.fin_data_ok(p->>'fim'), obs = nullif(p->>'obs',''), atualizado_em = clock_timestamp() where id = eid;
    for x in select * from jsonb_array_elements(coalesce(p->'parcelas','[]')) loop
      if coalesce(x->>'id','') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: na edição cada parcela precisa do id (para parcela nova use "adicionar parcela")'; end if;
      select recebido_centavos into rec from public.fin_extra_parcelas_v where id = (x->>'id')::uuid and extra_id = eid;
      if rec is null then raise exception 'ZUNART_FIN_DADO_INVALIDO: parcela não pertence a esta receita'; end if;
      if (x->>'valor_centavos')::bigint < rec or (x->>'valor_centavos')::bigint <= 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: parcela não pode ficar menor que o já recebido (%)', rec; end if;
      update public.fin_extra_parcelas set vencimento = (x->>'vencimento')::date, valor_centavos = (x->>'valor_centavos')::bigint where id = (x->>'id')::uuid;
    end loop;
  end if;
  perform public.fin_log('salvar','extra',eid::text,p);
  return eid::text;
end $$;

create or replace function public.fin_extra_parcela_add(eid uuid, venc date, valor bigint, op text) returns text
language plpgsql security definer set search_path = public as $$
declare pid uuid; pr public.fin_extra_parcelas;
begin
  perform public.fin_exige_admin();
  if coalesce(op,'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: chave da operação'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_extra_op:'||op));
  select * into pr from public.fin_extra_parcelas where op_id = op;
  if pr.id is not null then
    if pr.extra_id <> eid or pr.vencimento <> venc or pr.valor_centavos <> valor then raise exception 'ZUNART_IDEM_DIVERGENTE: operação repetida com conteúdo diferente' using errcode = 'P0001'; end if;
    return pr.id::text;
  end if;
  if venc is null or valor is null or valor <= 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: parcela'; end if;
  insert into public.fin_extra_parcelas (extra_id, vencimento, valor_centavos, op_id) values (eid, venc, valor, op) returning id into pid;
  return pid::text;
end $$;

drop function if exists public.fin_extra_receber(uuid,bigint,date,text,text);
create or replace function public.fin_extra_receber(par uuid, valor bigint, dt date, forma text, idem text, conta uuid default null) returns text
language plpgsql security definer set search_path = public as $$
declare m public.fin_extra_movs; s bigint; mid uuid;
begin
  perform public.fin_exige_admin();
  if coalesce(idem,'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: chave de idempotência'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_extra:'||par));
  select * into m from public.fin_extra_movs where idem_chave = idem;
  if m.id is not null then
    if m.parcela_id <> par or m.valor_centavos <> valor then raise exception 'ZUNART_IDEM_DIVERGENTE: recebimento repetido com conteúdo diferente' using errcode = 'P0001'; end if;
    return m.id::text;
  end if;
  select saldo_centavos into s from public.fin_extra_parcelas_v where id = par;
  if s is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: parcela'; end if;
  if valor is null or valor <= 0 or valor > s then raise exception 'ZUNART_FIN_DADO_INVALIDO: valor maior que o saldo da parcela (%)', s; end if;
  insert into public.fin_extra_movs (parcela_id, data, valor_centavos, forma, idem_chave, criado_por, conta_id)
  values (par, coalesce(dt, public.fin_hoje()), valor, forma, idem, public.meu_email(), conta) returning id into mid;
  perform public.fin_log('receber','extra',par::text,jsonb_build_object('valor',valor,'forma',forma,'conta',conta));
  return mid::text;
end $$;

drop function if exists public.fin_extra_estornar(uuid,bigint,text);
create or replace function public.fin_extra_estornar(mov uuid, valor bigint, motivo text, idem text default null, dt date default null) returns text
language plpgsql security definer set search_path = public as $$
declare m public.fin_extra_movs; e public.fin_extra_movs; ja bigint; nid uuid;
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(motivo),'') = '' then raise exception 'ZUNART_FIN_JUSTIFICATIVA: informe o motivo do estorno'; end if;
  select * into m from public.fin_extra_movs where id = mov and valor_centavos > 0;
  if m.id is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: recebimento'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_extra:'||m.parcela_id));
  if coalesce(idem,'') <> '' then
    select * into e from public.fin_extra_movs where idem_chave = idem;
    if e.id is not null then
      if e.estorno_de <> mov or e.valor_centavos <> -valor then raise exception 'ZUNART_IDEM_DIVERGENTE: estorno repetido com conteúdo diferente' using errcode = 'P0001'; end if;
      return e.id::text;
    end if;
  end if;
  select coalesce(-sum(valor_centavos),0) into ja from public.fin_extra_movs where estorno_de = mov;
  if valor is null or valor <= 0 or valor > m.valor_centavos - ja then raise exception 'ZUNART_FIN_DADO_INVALIDO: estorno maior que o recebido'; end if;
  insert into public.fin_extra_movs (parcela_id, data, valor_centavos, forma, estorno_de, motivo, criado_por, idem_chave, conta_id)
  values (m.parcela_id, coalesce(dt, public.fin_hoje()), -valor, m.forma, mov, btrim(motivo), public.meu_email(), nullif(idem,''), m.conta_id) returning id into nid;
  perform public.fin_log('estornar','extra',mov::text,jsonb_build_object('valor',valor),motivo);
  return nid::text;
end $$;

/* lançamento rápido (celular): dinheiro recebido agora, sem contrato detalhado; idempotente pela chave */
create or replace function public.fin_extra_rapido(p jsonb) returns text
language plpgsql security definer set search_path = public as $$
declare eid text; pid uuid; v bigint := (p->>'valor_centavos')::bigint; dt date := coalesce(public.fin_data_ok(p->>'data'), public.fin_hoje());
begin
  perform public.fin_exige_admin();
  if v is null or v <= 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: valor'; end if;
  eid := public.fin_extra_salvar(jsonb_build_object('op_id', p->>'op_id', 'categoria', p->>'categoria', 'descricao', p->>'descricao', 'contratante', p->>'contratante',
          'obs', p->>'obs', 'parcelas', jsonb_build_array(jsonb_build_object('vencimento', dt, 'valor_centavos', v))));
  select id into pid from public.fin_extra_parcelas where extra_id = eid::uuid order by vencimento limit 1;
  perform public.fin_extra_receber(pid, v, dt, coalesce(p->>'forma','pix'), (p->>'op_id')||':rec', nullif(p->>'conta_id','')::uuid);
  return eid;
end $$;

/* vincular um gasto já lançado no Financeiro: entra uma vez só (não soma de novo nas despesas gerais) */
create or replace function public.fin_extra_vincular_gasto(eid uuid, gasto text) returns text
language plpgsql security definer set search_path = public as $$
declare g jsonb; nid uuid; v bigint;
begin
  perform public.fin_exige_admin();
  select dados into g from public.dados where tabela='gastos' and id = gasto;
  if g is null then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: gasto'; end if;
  select id into nid from public.fin_extra_despesas where gasto_ref = gasto;
  if nid is not null then return nid::text; end if;
  v := round(coalesce(nullif(g->>'valor',''),'0')::numeric * 100)::bigint;
  insert into public.fin_extra_despesas (extra_id, descricao, valor_centavos, data, gasto_ref, criado_por)
  values (eid, coalesce(g->>'desc','Gasto'), v, coalesce(public.fin_data_ok(g->>'data'), public.fin_data_ok(g->>'venc'), public.fin_hoje()), gasto, public.meu_email()) returning id into nid;
  return nid::text;
end $$;

-- ------------------------------------------------------------- D) resultado do mês reconciliável
create or replace function public.fin_resultado_mes(comp text) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare d_ini date := (comp||'-01')::date; d_fim date := ((comp||'-01')::date + interval '1 month - 1 day')::date;
        o jsonb := '{}'; t text; rec bigint; arec bigint; tot_ar bigint := 0; bruto bigint; est bigint; tax bigint; liq bigint;
        x_rec bigint; x_est bigint; x_arec bigint; x_desp bigint; ev bigint; parc bigint; dp bigint; dpend bigint; dsem int; dext bigint;
        legados int; por_tipo jsonb := '{}';
begin
  perform public.fin_exige_admin();
  /* operação regular: igual ao financeiro padrão (bruto − estornos − taxas), pela data efetiva */
  select coalesce(sum(valor_bruto_centavos),0), coalesce(sum(taxa_centavos),0) into bruto, tax from public.fin_pagamentos
   where data_pagamento between d_ini and d_fim and forma not in ('permuta','legado');
  select coalesce(sum(e.valor_centavos),0) into est from public.fin_estornos e join public.fin_pagamentos p on p.id = e.pagamento_id
   where e.data between d_ini and d_fim and p.forma not in ('permuta','legado');
  liq := bruto - est - tax;
  foreach t in array array['mensalidade','matricula','aula_avulsa'] loop
    select coalesce(sum(a.valor_centavos),0) into rec from public.fin_alocacoes a join public.fin_pagamentos p on p.id = a.pagamento_id
      join public.fin_cobrancas c on c.id = a.cobranca_id where c.tipo = t and p.data_pagamento between d_ini and d_fim and p.forma not in ('permuta','legado');
    select coalesce(sum(saldo_centavos),0) into arec from public.fin_cobrancas_v where tipo = t and competencia = comp and situacao not in ('cancelada','isenta');
    o := o || jsonb_build_object(case t when 'mensalidade' then 'mensalidades' when 'matricula' then 'matriculas' else 'avulsas' end, jsonb_build_object('recebido',rec,'a_receber',arec));
    tot_ar := tot_ar + arec;
  end loop;
  select count(*) into legados from public.fin_pagamentos where forma = 'legado' and data_pagamento between d_ini and d_fim;
  /* receitas extras (caixa por data do movimento; estorno na data do estorno) */
  select coalesce(sum(valor_centavos) filter (where valor_centavos > 0),0), coalesce(-sum(valor_centavos) filter (where valor_centavos < 0),0)
    into x_rec, x_est from public.fin_extra_movs where data between d_ini and d_fim;
  select coalesce(sum(p.saldo_centavos),0) into x_arec from public.fin_extra_parcelas_v p join public.fin_extras e on e.id = p.extra_id
   where p.vencimento between d_ini and d_fim and e.cancelada_em is null;
  select coalesce(sum(valor_centavos),0) into x_desp from public.fin_extra_despesas where data between d_ini and d_fim;
  o := o || jsonb_build_object('receitas_extras', jsonb_build_object('recebido', x_rec - x_est, 'bruto', x_rec, 'estornos', x_est, 'a_receber', x_arec, 'despesas_vinculadas', x_desp));
  tot_ar := tot_ar + x_arec;
  /* Eventos: vendas; só sai o ITEM vinculado a uma receita extra (vendas independentes continuam) */
  select coalesce(sum(round((it->>'qtd')::numeric * (it->>'preco')::numeric * 100)),0)::bigint into ev
    from public.dados d, jsonb_array_elements(case when jsonb_typeof(d.dados->'itens') = 'array' then d.dados->'itens'
                                                   when jsonb_typeof(d.dados->'itens') = 'string' then (d.dados->>'itens')::jsonb else '[]' end) it
   where d.tabela = 'eventos' and public.fin_data_ok(d.dados->>'data') between d_ini and d_fim
     and not exists (select 1 from public.fin_extras e where e.evento_ref = d.id and e.cancelada_em is null
                       and public.zunart_nome_norm(e.evento_item) = public.zunart_nome_norm(it->>'desc'))
     and coalesce(it->>'qtd','') ~ '^\d+(\.\d+)?$' and coalesce(it->>'preco','') ~ '^\d+(\.\d+)?$';
  o := o || jsonb_build_object('eventos', jsonb_build_object('recebido', ev, 'obs', 'vendas de Eventos; item vinculado a Receita Extra conta só lá'));
  select coalesce(sum(round(coalesce(nullif(d.dados->>'valor',''),'0')::numeric*100)),0)::bigint into parc from public.dados d where d.tabela='parcPag' and d.dados->>'mes' = comp;
  o := o || jsonb_build_object('parceiros', jsonb_build_object('recebido', parc));
  /* despesas: caixa pela data efetiva do pagamento; pendentes pelo vencimento; pagas sem data = conferir */
  select coalesce(sum(round(coalesce(nullif(d.dados->>'valor',''),'0')::numeric*100)) filter (where public.zunart_tem(d.dados,'pago') and public.fin_data_ok(d.dados->>'data') between d_ini and d_fim),0)::bigint,
         coalesce(sum(round(coalesce(nullif(d.dados->>'valor',''),'0')::numeric*100)) filter (where not public.zunart_tem(d.dados,'pago') and left(coalesce(d.dados->>'venc',''),7) = comp),0)::bigint,
         count(*) filter (where public.zunart_tem(d.dados,'pago') and public.fin_data_ok(d.dados->>'data') is null and left(coalesce(d.dados->>'venc',''),7) = comp)
    into dp, dpend, dsem from public.dados d where d.tabela = 'gastos';
  select coalesce(sum(valor_centavos),0) into dext from public.fin_extra_despesas where data between d_ini and d_fim and gasto_ref is null;
  return jsonb_build_object('competencia', comp, 'origens', o,
    'regular', jsonb_build_object('bruto', bruto, 'estornos', est, 'taxas', tax, 'liquido', liq, 'parceiros', parc, 'eventos', ev),
    'extras', jsonb_build_object('liquido', x_rec - x_est, 'despesas', x_desp, 'resultado', x_rec - x_est - x_desp),
    'despesas', jsonb_build_object('pagas_caixa', dp, 'pendentes', dpend, 'pagas_sem_data', dsem, 'extras_sem_gasto', dext),
    'recebido_total', liq + parc + ev + x_rec - x_est, 'a_receber_total', tot_ar, 'despesas_pagas', dp + dext,
    'resultado_regular', liq + parc + ev - dp, 'resultado_consolidado', liq + parc + ev + x_rec - x_est - dp - dext,
    'resultado', liq + parc + ev + x_rec - x_est - dp - dext, 'pagamentos_legados', legados,
    'estimativa', dpend > 0 or dsem > 0,
    'nota', 'caixa pela data efetiva; contratado não é recebido; saldo bancário não é resultado; lucro sem todos os custos é estimativa');
end $$;

-- ------------------------------------------------------------- dia do aluno 1x sem acento (auditoria 2: "Sáb" não casava com 'sab')
create or replace function public.zunart_dias_aluno(a jsonb, tdias text[]) returns text[]
language sql immutable as $$
  select case when coalesce(a->>'freq','') = '1' and coalesce(a->>'dia1x','') <> ''
                then array[left(translate(lower(btrim(a->>'dia1x')), 'áàâãéêíóôõúç', 'aaaaeeiooouc'), 3)]
              when coalesce(a->>'freq','') = '1' and cardinality(tdias) = 1 then tdias
              else tdias end $$;

-- ------------------------------------------------------------- despesa vinculada idempotente (auditoria 2: repetir não duplica)
alter table public.fin_extra_despesas add column if not exists op_id text, add column if not exists op_hash text;
create unique index if not exists fin_extra_despesas_op_uk on public.fin_extra_despesas (op_id) where op_id is not null;
drop function if exists public.fin_extra_despesa(uuid, text, bigint, date, text);
create or replace function public.fin_extra_despesa(eid uuid, descricao text, valor bigint, dt date, gasto_ref text, op text) returns text
language plpgsql security definer set search_path = public as $$
declare nid uuid; ex record; h text; g text := nullif(btrim(coalesce(gasto_ref,'')),''); d date := coalesce(dt, public.fin_hoje());
begin
  perform public.fin_exige_admin();
  if coalesce(btrim(op),'') = '' then raise exception 'ZUNART_FIN_DADO_INVALIDO: operação sem chave (recarregue o app)' using errcode = 'P0001'; end if;
  if coalesce(btrim(descricao),'') = '' or coalesce(valor,0) <= 0 then raise exception 'ZUNART_FIN_DADO_INVALIDO: descrição e valor' using errcode = 'P0001'; end if;
  perform pg_advisory_xact_lock(hashtext('fin_extra_despesa:' || op));
  h := md5(concat_ws('|', eid, btrim(descricao), valor, d, g));
  select * into ex from public.fin_extra_despesas where op_id = op;
  if found then
    if ex.op_hash is distinct from h then raise exception 'ZUNART_IDEM_DIVERGENTE: esta despesa já foi registrada com outro conteúdo; recarregue e confira' using errcode = 'P0001'; end if;
    return ex.id::text;
  end if;
  if not exists (select 1 from public.fin_extras where id = eid) then raise exception 'ZUNART_FIN_DADO_INVALIDO: receita extra não encontrada' using errcode = 'P0001'; end if;
  if g is not null then
    select id into nid from public.fin_extra_despesas where gasto_ref = g;
    if found then return nid::text; end if;   -- gasto geral já vinculado: entra uma vez só
  end if;
  insert into public.fin_extra_despesas (extra_id, descricao, valor_centavos, data, gasto_ref, criado_por, op_id, op_hash)
  values (eid, btrim(descricao), valor, d, g, public.meu_email(), op, h) returning id into nid;
  return nid::text;
end $$;

-- ------------------------------------------------------------- permissões
do $$
declare f record;
begin
  for f in select p.oid::regprocedure sig, p.proname from pg_proc p where p.pronamespace = 'public'::regnamespace
             and p.proname in ('zunart_nome_norm','zunart_json_txt','zunart_tem','zunart_sem_aula','zunart_criar_grade','zunart_trancar','zunart_retorno_previa',
                               'zunart_reingresso_core','zunart_destrancar','zunart_reingresso','zunart_liberar_vaga','zunart_reocupar_vaga','fin_cobrar_avulsa',
                               'fin_extra_salvar','fin_extra_despesa','fin_extra_parcela_add','fin_extra_receber','fin_extra_estornar','fin_extra_rapido','fin_extra_vincular_gasto',
                               'fin_resultado_mes','fin_sem_rematricula','zunart_ocupacao','zunart_trava_vaga') loop
    execute format('revoke all on function %s from public, anon', f.sig);
    if f.proname in ('zunart_reingresso_core','fin_sem_rematricula','zunart_ocupacao','zunart_trava_vaga') then
      execute format('revoke all on function %s from authenticated', f.sig);
    else
      execute format('grant execute on function %s to authenticated', f.sig);
    end if;
  end loop;
end $$;

commit;
