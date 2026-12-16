-- =====================================================================
-- Zunart · DESFAZ a migração 20261218 (grade 2027, vagas por sessão, dia útil, trancamento, avulsa, receitas extras)
-- Nada é apagado: turmas da grade, avulsas, experimentais e o campo 'trancado' continuam em dados;
-- receitas extras vão para o schema fin_arquivo_2027_<data-hora>; cobranças e pagamentos ficam onde estão.
-- Depois deste, se quiser, rode o rollback da 20261217 e o da 20261216 (nessa ordem).
-- =====================================================================
begin;
do $$
declare s text := 'fin_arquivo_2027_' || to_char(clock_timestamp(),'YYYYMMDD_HH24MISS_MS'); t text;
begin
  execute format('create schema %I', s);
  drop view if exists public.fin_extras_v; drop view if exists public.fin_extra_parcelas_v;
  foreach t in array array['fin_extra_despesas','fin_extra_movs','fin_extra_parcelas','fin_extras','fin_extra_categorias'] loop
    execute format('alter table public.%I set schema %I', t, s);
  end loop;
  execute format('revoke all on all tables in schema %I from public, anon, authenticated', s);
end $$;
drop function if exists public.fin_resultado_mes(text), public.fin_extra_categoria(text,boolean), public.fin_extra_despesa(uuid,text,bigint,date,text),
  public.fin_extra_estornar(uuid,bigint,text), public.fin_extra_receber(uuid,bigint,date,text,text), public.fin_extra_salvar(jsonb),
  public.fin_cobrar_avulsa(text), public.zunart_destrancar(text), public.zunart_trancar(text,text), public.zunart_criar_grade(int),
  public.zunart_ocupacao(text,text,date,text,text), public.zunart_ocupa_reserva(text,jsonb), public.zunart_dias_aluno(jsonb,text[]),
  public.zunart_dow(date), public.zunart_dias(text);
-- fin_imutavel fica: protege o histórico arquivado.

-- vencimento volta a ser só "dia do mês ou último dia" (20261216)
create or replace function public.fin_venc(comp text, dia int) returns date
language sql immutable as $$
  select make_date(split_part(comp,'-',1)::int, split_part(comp,'-',2)::int,
         least(greatest(dia,1), extract(day from (make_date(split_part(comp,'-',1)::int, split_part(comp,'-',2)::int, 1)
                                + interval '1 month - 1 day'))::int)) $$;
drop function if exists public.zunart_feriado(date);

-- trava de vaga volta a contar a turma inteira (20261215)
create or replace function public.zunart_trava_vaga() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  antigo jsonb; t_dados jsonb; cap_txt text; cap numeric; n int; tid text;
begin
  if new.tabela <> 'alunos' or not public.zunart_ativo(new.dados) then return new; end if;
  tid := new.dados->>'turma';
  if coalesce(tid,'') = '' then return new; end if;
  select d.dados into antigo from public.dados d where d.tabela = 'alunos' and d.id = new.id;
  -- só confere quando entra na turma: matrícula, troca de turma ou reativação
  if antigo is not null and antigo->>'turma' is not distinct from tid and public.zunart_ativo(antigo) then
    return new;
  end if;
  -- trava a linha da turma: duas matrículas na mesma turma passam uma de cada vez
  select d.dados into t_dados from public.dados d where d.tabela = 'turmas' and d.id = tid for update;
  if t_dados is null then return new; end if;            -- turma inexistente: o app já bloqueia
  cap_txt := coalesce(t_dados->>'cap','');
  if cap_txt = '' then cap := 0;                          -- app: limite vazio conta como 0
  elsif cap_txt ~ '^\s*\d+([.,]\d+)?\s*$' then cap := replace(cap_txt, ',', '.')::numeric;
  else return new; end if;                                -- limite não numérico: app não bloqueia
  select count(*) into n from public.dados d
   where d.tabela = 'alunos' and d.id <> new.id and d.dados->>'turma' = tid and public.zunart_ativo(d.dados);
  if n >= cap then
    raise exception 'ZUNART_TURMA_LOTADA: turma % com % de % vagas ocupadas', tid, n, cap
      using errcode = 'P0001';
  end if;
  return new;
end $$;
commit;
