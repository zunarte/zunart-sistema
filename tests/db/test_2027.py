"""Regras do Sid para 2027 (migrações 20261217 revisada + 20261218) no Postgres LOCAL, só dados fictícios.

Primeiro foi rodado contra a base anterior para REPRODUZIR os problemas do pente fino (resultado guardado em
docs/redesign-2027/teste-antes.log); depois contra a versão corrigida.
Uso: PGHOST=/tmp/pgz PGPORT=54329 python3 tests/db/test_2027.py
"""
import json, os, sys, threading, uuid, datetime
import psycopg

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SB = os.path.join(RAIZ, 'supabase')
BASE = [os.path.join(SB, 'base-local', f) for f in ('00_supabase_stub.sql', '01_schema.sql', '02_deltas_producao_presumidos.sql')]
MIG = [os.path.join(SB, 'migrations', f) for f in ('20261215_financeiro_restrito_e_travas.sql', '20261216_financeiro_competencia.sql', '20261217_tabela_precos.sql', '20261218_grade_2027_regras.sql', '20261219_correcoes_auditoria.sql')]
RB = [os.path.join(SB, 'rollback', f) for f in ('20261219_correcoes_auditoria.rollback.sql', '20261218_grade_2027_regras.rollback.sql', '20261217_tabela_precos.rollback.sql')]
H, P, DB = os.environ.get('PGHOST', '/tmp/pgz'), os.environ.get('PGPORT', '54329'), 'zunart_2027'
ADMIN, ADMIN2, EQUIPE = 'admin@teste.local', 'admin2@teste.local', 'equipe@teste.local'
R = {'ok': 0, 'tot': 0, 'falhas': []}
def ok(nome, cond, extra=''):
    R['tot'] += 1; R['ok'] += bool(cond)
    if not cond: R['falhas'].append(nome)
    print(('PASSOU ' if cond else 'FALHOU ') + nome + (f' · {str(extra)[:900]}' if (extra and not cond) else ''))
def conn(db=DB, auto=False): return psycopg.connect(host=H, port=P, user='postgres', dbname=db, autocommit=auto)
def como(c, email):
    if email is None: c.execute('set local role anon'); return
    c.execute('set local role authenticated'); c.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({'email': email, 'role': 'authenticated'}),))
def faz(email, sql, args=()):
    with conn() as c:
        try:
            como(c, email); cur = c.execute(sql, args); r = cur.fetchall() if cur.description else cur.rowcount; c.commit(); return ('ok', r)
        except psycopg.Error as e:
            c.rollback(); return ('erro', e.sqlstate, str(e).splitlines()[0])
def um(email, sql, args=()):
    r = faz(email, sql, args)
    if r[0] != 'ok': raise AssertionError(r)
    return r[1][0][0] if isinstance(r[1], list) and r[1] else r[1]
def tenta(email, sql, args=()):
    try: return um(email, sql, args)
    except Exception as e: return ('ERRO', str(e)[:200])
def q(sql, args=()):
    with conn(auto=True) as c:
        cur = c.execute(sql, args); return cur.fetchall() if cur.description else cur.rowcount
def q1(sql, args=()):
    r = q(sql, args); return r[0][0] if r else None
def J(x): return json.dumps(x, default=str)
def erro(r, cod): return r[0] == 'erro' and cod in r[2]
def put(t, i, d, email=ADMIN): return faz(email, 'insert into dados(tabela,id,dados) values (%s,%s,%s) on conflict (tabela,id) do update set dados=excluded.dados', (t, i, J(d)))

def prepara():
    with conn('postgres', True) as c:
        c.execute(f'drop database if exists {DB} with (force)'); c.execute(f'create database {DB}')
    with conn(auto=True) as c:
        for f in BASE: c.execute(open(f, encoding='utf-8').read())
        c.execute("insert into equipe(email,nome,papel,ativo) values (%s,'Admin','admin',true),(%s,'Admin 2','admin',true),(%s,'Equipe','equipe',true)", (ADMIN, ADMIN2, EQUIPE))
        c.execute("insert into dados(tabela,id,dados) values ('turmas','t26','{\"faixa\":\"07–09\",\"dias\":\"Seg/Qua\",\"hora\":\"17:10\",\"cap\":\"12\",\"ano\":\"2026\"}')")
        for f in MIG:
            if os.path.exists(f): c.execute(open(f, encoding='utf-8').read())
            else: print('(sem arquivo ainda:', os.path.basename(f), ')')

def main():
    prepara()
    hoje = datetime.date.fromisoformat(str(q1('select public.fin_hoje()')))
    # =========================================================== 1. preços confirmados
    tab = tenta(ADMIN, 'select public.fin_tabela_atual()')
    it = tab.get('itens', {}) if isinstance(tab, dict) else {}
    v = lambda k: (it.get(k) or {}).get('valor')
    ok('preço 1x = R$ 99 (até 13 e 14+)', v('mens_1x_ate13') == 9900 and v('mens_1x_14mais') == 9900, {k: v(k) for k in it})
    ok('preço 2x = R$ 149 (até 13 e 14+)', v('mens_2x_ate13') == 14900 and v('mens_2x_14mais') == 14900)
    ok('matrícula = R$ 89 por aluno', v('matricula') == 8900)
    ok('irmãos 2x: dois = R$ 125 e três = R$ 109,90 (dois valores, não um só)', v('irmao_2x_dois') == 12500 and v('irmao_2x_tres') == 10990)
    ok('sem rematrícula anual na tabela', 'rematricula' not in it)
    ok('aula avulsa = R$ 30', v('avulsa') == 3000)
    ok('cartão +R$ 7,50 por pagamento', v('acrescimo_cartao') == 750 and (tab.get('acrescimo_cartao') or {}).get('modo') == 'por_transacao')
    # =========================================================== 2. irmãos (só 2x)
    rg = lambda pl, fq, n, n2: tenta(ADMIN, 'select public.fin_regra_irmao(%s,%s,%s,%s,%s,%s)', (pl, fq, n, n2, 12500, 10990))
    casos = [('dois irmãos no 2x: R$ 125 cada', (14900, 2, 2, 2), 12500, False), ('dois irmãos, este no 1x: R$ 99', (9900, 1, 2, 1), 9900, False),
             ('dois irmãos, este no 2x e o outro no 1x: R$ 125', (14900, 2, 2, 1), 12500, False), ('três no 2x: R$ 109,90 cada', (14900, 2, 3, 3), 10990, False),
             ('um no 1x e dois no 2x: o do 2x paga R$ 109,90', (14900, 2, 3, 2), 10990, False), ('um no 1x e dois no 2x: o do 1x paga R$ 99', (9900, 1, 3, 2), 9900, False),
             ('dois no 1x e um no 2x: revisão do admin (não adivinha)', (14900, 2, 3, 1), 14900, True), ('quatro ou mais: sem regra automática', (14900, 2, 4, 4), 14900, True),
             ('sem irmão: R$ 149', (14900, 2, 1, 1), 14900, False)]
    for nome, args, esp, pend in casos:
        r = rg(*args)
        ok('irmãos · ' + nome, isinstance(r, dict) and r.get('valor_final') == esp and bool(r.get('pendente')) == pend, r)
    ok('desconto nunca aumenta (irmão > plano)', isinstance(rg(10000, 2, 2, 2), dict) and rg(10000, 2, 2, 2).get('valor_final') == 10000)
    # =========================================================== 3. vencimento: dia original, fim do mês, dia útil, feriados
    put('config', 'calendario', [{'id': 'f1', 'tipo': 'feriado', 'titulo': 'Confraternização', 'data': '2027-01-01'},
                                 {'id': 'f2', 'tipo': 'feriado', 'titulo': 'Feriado fictício A', 'data': '2027-03-08'},
                                 {'id': 'f3', 'tipo': 'feriado', 'titulo': 'Feriado fictício B', 'data': '2027-03-09'},
                                 {'id': 'r1', 'tipo': 'recesso', 'titulo': 'Recesso (escola fecha, banco abre)', 'data': '2027-07-12', 'ate': '2027-07-23'}])
    ve = lambda comp, dia: str(q1('select public.fin_venc(%s,%s)', (comp, dia)))
    ok('dia 10 caindo no domingo → segunda (2027-01-10 → 11)', ve('2027-01', 10) == '2027-01-11', ve('2027-01', 10))
    ok('dia 31 em fevereiro → último dia (28) e, sendo domingo, 1º/03', ve('2027-02', 31) == '2027-03-01', ve('2027-02', 31))
    ok('ano bissexto: dia 30 em fev/2028 → 29/02 (terça)', ve('2028-02', 30) == '2028-02-29', ve('2028-02', 30))
    ok('feriado configurado em 1º/jan (sexta) → segunda 04/01', ve('2027-01', 1) == '2027-01-04', ve('2027-01', 1))
    ok('feriados consecutivos (08 e 09/03) → 10/03', ve('2027-03', 8) == '2027-03-10', ve('2027-03', 8))
    ok('recesso da escola NÃO move vencimento', ve('2027-07', 14) == '2027-07-14', ve('2027-07', 14))
    ok('virada de ano: dez/2026 dia 31 (quinta) fica 31/12', ve('2026-12', 31) == '2026-12-31')
    ok('dia original preservado para a competência seguinte (mar/2027 dia 31 → 31/03)', ve('2027-03', 31) == '2027-03-31')
    # =========================================================== 4. grade 2027 e vagas por sessão (o banco barra a 13ª)
    r = tenta(ADMIN, "select public.zunart_criar_grade(2027)")
    turmas27 = q("select id, dados from dados where tabela='turmas' and dados->>'ano'='2027' order by id")
    sess = sum(len([d for d in t[1]['dias'].split('/') if d]) for t in turmas27)
    ok('grade 2027: 11 grupos e 20 sessões semanais, cap 12, 50 min', len(turmas27) == 11 and sess == 20 and all(t[1]['cap'] == '12' and t[1].get('duracao') == '50' for t in turmas27), (r, len(turmas27), sess))
    ok('grade 2027 não mexe na turma de 2026', q1("select dados->>'ano' from dados where tabela='turmas' and id='t26'") == '2026')
    ok('grade repetida não duplica', tenta(ADMIN, "select public.zunart_criar_grade(2027)") is not None and q1("select count(*) from dados where tabela='turmas' and dados->>'ano'='2027'") == 11)
    sq = next((t for t in turmas27 if t[1].get('grupo') == 'Artistas em Ação' and t[1]['hora'] == '18:10'), None)
    tid = sq[0] if sq else 'x'
    for i in range(11): put('alunos', f'v{i}', {'nome': f'Vaga {i}', 'turma': tid, 'ativo': 'TRUE', 'freq': '2', 'desde': '2027-01-05'})
    r1x = put('alunos', 'v1x', {'nome': 'Um por semana', 'turma': tid, 'ativo': 'TRUE', 'freq': '1', 'dia1x': 'seg', 'desde': '2027-01-05'})
    ok('12ª vaga (1x na segunda) entra', r1x[0] == 'ok', r1x)
    r2x = put('alunos', 'v13', {'nome': 'Décima terceira', 'turma': tid, 'ativo': 'TRUE', 'freq': '2', 'desde': '2027-01-05'})
    ok('13ª vaga no 2x é barrada pelo banco (segunda lotada)', erro(r2x, 'ZUNART_TURMA_LOTADA'), r2x)
    rq = put('alunos', 'v13q', {'nome': 'Só quarta', 'turma': tid, 'ativo': 'TRUE', 'freq': '1', 'dia1x': 'qua', 'desde': '2027-01-05'})
    ok('1x na quarta ainda entra (a quarta tem vaga)', rq[0] == 'ok', rq)
    rq2 = put('alunos', 'v14q', {'nome': 'Outra quarta', 'turma': tid, 'ativo': 'TRUE', 'freq': '1', 'dia1x': 'qua', 'desde': '2027-01-05'})
    ok('quarta lotada: barra', erro(rq2, 'ZUNART_TURMA_LOTADA'), rq2)
    sex = 'g2027-ad-1910'  # Artistas de Circo · Adultos (só 1x)
    ok('sexta (Adultos) só aceita 1x', erro(put('alunos', 'ad2', {'nome': 'Adulto 2x', 'turma': sex, 'ativo': 'TRUE', 'freq': '2'}), 'ZUNART'), )
    # corrida pela última vaga
    seg = next((t[0] for t in turmas27 if t[1].get('grupo') == 'Pequenos Artistas' and t[1]['hora'] == '18:10'), 'x')
    for i in range(11): put('alunos', f'p{i}', {'nome': f'Pequeno {i}', 'turma': seg, 'ativo': 'TRUE', 'freq': '2', 'desde': '2027-01-05'})
    res = []
    def corre(i): res.append(put('alunos', f'pc{i}', {'nome': f'Corrida {i}', 'turma': seg, 'ativo': 'TRUE', 'freq': '2', 'desde': '2027-01-05'}, ADMIN if i % 2 else ADMIN2))
    th = [threading.Thread(target=corre, args=(i,)) for i in range(4)]; [t.start() for t in th]; [t.join() for t in th]
    ok('4 cadastros disputando a última vaga: só 1 entra', sum(1 for x in res if x[0] == 'ok') == 1 and q1("select count(*) from dados where tabela='alunos' and dados->>'turma'=%s", (seg,)) == 12, res)
    # experimental e avulsa ocupam vaga na data
    ter = next((t for t in turmas27 if t[1].get('grupo') == 'Jovens Artistas' and t[1]['hora'] == '16:10'), None)
    tj = ter[0] if ter else 'x'
    for i in range(11): put('alunos', f'j{i}', {'nome': f'Jovem {i}', 'turma': tj, 'ativo': 'TRUE', 'freq': '2', 'desde': '2027-01-05'})
    ex = put('exp', 'e1', {'nome': 'Exp Ficticia', 'tel': '(11) 95555-0001', 'turma': tj, 'data': '2027-02-02', 'status': 'aguardando'}, EQUIPE)
    ok('experimental ocupa a 12ª vaga na data (terça 02/02)', ex[0] == 'ok', ex)
    ok('outra experimental na mesma data: barrada (lotada)', erro(put('exp', 'e2', {'nome': 'Exp Dois', 'tel': '(11) 95555-0002', 'turma': tj, 'data': '2027-02-02', 'status': 'aguardando'}, EQUIPE), 'ZUNART_TURMA_LOTADA'))
    ok('experimental em quinta (outra data) entra', put('exp', 'e2', {'nome': 'Exp Dois', 'tel': '(11) 95555-0002', 'turma': tj, 'data': '2027-02-04', 'status': 'aguardando'}, EQUIPE)[0] == 'ok')
    ok('matrícula regular barrada enquanto a data reservada está cheia', erro(put('alunos', 'j12', {'nome': 'Novo 2x', 'turma': tj, 'ativo': 'TRUE', 'freq': '2', 'desde': '2027-01-20'}), 'ZUNART_TURMA_LOTADA'))
    ok('experimental remarcada (não compareceu) libera a data', put('exp', 'e1', {'nome': 'Exp Ficticia', 'tel': '(11) 95555-0001', 'turma': tj, 'data': '2027-02-02', 'status': 'naoveio'}, EQUIPE)[0] == 'ok')
    ok('experimental em data que não é dia da turma: recusada', erro(put('exp', 'e3', {'nome': 'Exp Tres', 'turma': tj, 'data': '2027-02-03', 'status': 'aguardando'}, EQUIPE), 'ZUNART'))
    av = put('avulsas', 'av1', {'nome': 'Visitante Ficticio', 'cidade': 'Outra Cidade', 'turma': tj, 'data': '2027-02-02', 'status': 'agendada', 'nao_residente': 'TRUE'}, EQUIPE)
    ok('aula avulsa ocupa vaga só na data', av[0] == 'ok' and erro(put('avulsas', 'av2', {'nome': 'Visitante 2', 'turma': tj, 'data': '2027-02-02', 'status': 'agendada', 'nao_residente': 'TRUE'}, EQUIPE), 'ZUNART_TURMA_LOTADA'), av)
    ok('aula avulsa não cria matrícula nem contrato', q1("select count(*) from dados where tabela='alunos' and dados->>'nome' like 'Visitante%%'") == 0 and q1("select count(*) from fin_contratos where aluno_id like 'av%%'") == 0)
    # conversão: experimental vira matrícula sem duplicar a vaga
    put('avulsas', 'av1', {'nome': 'Visitante Ficticio', 'turma': tj, 'data': '2027-02-02', 'status': 'cancelada', 'nao_residente': 'TRUE'}, EQUIPE)
    put('exp', 'e2', {'nome': 'Exp Dois', 'turma': tj, 'data': '2027-02-04', 'status': 'aguardando'}, EQUIPE)
    conv = put('exp', 'e2', {'nome': 'Exp Dois', 'turma': tj, 'data': '2027-02-04', 'status': 'fechou'}, EQUIPE)
    al = put('alunos', 'e2al', {'nome': 'Exp Dois', 'turma': tj, 'ativo': 'TRUE', 'freq': '2', 'desde': '2027-02-04'}, EQUIPE)
    ok('experimental convertida em matrícula ocupa 1 vaga (não 2)', conv[0] == 'ok' and al[0] == 'ok', (conv, al))
    # isolamento 2026 x 2027: turma de 2026 não soma na de 2027
    for i in range(12): put('alunos', f'o{i}', {'nome': f'Antigo {i}', 'turma': 't26', 'ativo': 'TRUE'})
    ok('alunos de 2026 continuam na turma de 2026 (sem transferência)', q1("select count(*) from dados where tabela='alunos' and dados->>'turma'='t26'") == 12)
    # =========================================================== 5. experimental gratuita: uma por pessoa
    ok('segunda experimental realizada da mesma pessoa é recusada', (put('exp', 'e9', {'nome': 'Repetida', 'tel': '(11) 97777-0009', 'turma': tj, 'data': '2027-02-09', 'status': 'veio'}, EQUIPE)[0] == 'ok'
        and erro(put('exp', 'e10', {'nome': 'Repetida', 'tel': '11977770009', 'turma': tj, 'data': '2027-02-11', 'status': 'aguardando'}, EQUIPE), 'ZUNART_EXPERIMENTAL_REPETIDA')))
    # =========================================================== 6. trancamento: para cobrança futura, não libera vaga
    resp = um(ADMIN, "select public.fin_salvar_responsavel(%s::jsonb)", (J({'nome': 'Resp Tranca', 'tel': '11966660000'}),))
    pl = q1("select id from fin_planos where nome='Tabela 2x/semana'")
    comp = hoje.isoformat()[:7]
    put('alunos', 'tr1', {'nome': 'Tranca Ficticio', 'turma': 'g2027-pa-0910', 'ativo': 'TRUE', 'freq': '1', 'dia1x': 'ter', 'desde': '2027-01-05'})
    um(ADMIN, 'select public.fin_definir_contrato(%s::jsonb)', (J({'aluno_id': 'tr1', 'responsavel_id': resp, 'plano_id': pl, 'valor_negociado_centavos': 9900, 'dia_venc': 10, 'inicio': comp}),))
    um(ADMIN, 'select public.fin_gerar_mes(%s)', (comp,))
    antes = q1("select count(*) from fin_cobrancas where aluno_id='tr1'")
    t = tenta(ADMIN, "select public.zunart_trancar('tr1', 'viagem (fictício)')")
    prox = q1("select public.fin_comp_add(%s,1)", (comp,)); um(ADMIN, 'select public.fin_gerar_mes(%s)', (prox,))
    ok('trancamento: nada é gerado nos meses seguintes, sem prazo', q1("select count(*) from fin_cobrancas where aluno_id='tr1'") == antes and q1("select ate from fin_pausas p join fin_contratos c on c.id=p.contrato_id where c.aluno_id='tr1'") is None, t)
    ok('trancamento: valores já lançados continuam', antes >= 1 and q1("select count(*) from fin_cobrancas where aluno_id='tr1' and cancelada_em is null") == antes)
    ok('trancamento NÃO libera a vaga', q1("select dados->>'ativo' from dados where id='tr1'") == 'TRUE' and q1("select dados->>'trancado' from dados where id='tr1'") not in (None, ''))
    prox2 = q1("select public.fin_comp_add(%s,2)", (comp,))
    rt = tenta(ADMIN, "select public.zunart_destrancar('tr1', %s)", (prox2,))   # competência atual já cobrada: o admin escolhe (20261219)
    ok('retorno do trancamento: matrícula + mensalidade de novo', isinstance(rt, dict) and q1("select count(*) from fin_cobrancas where aluno_id='tr1' and tipo='matricula'") == 1
       and q1("select count(*) from fin_cobrancas where aluno_id='tr1' and tipo='mensalidade' and vencimento=public.fin_hoje() and competencia=%s", (prox2,)) == 1, rt)
    # =========================================================== 7. receitas extras
    cat = tenta(ADMIN, "select id from fin_extra_categorias where nome='Projeto social'")
    ex = tenta(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'op_id': 'proj-1', 'categoria': 'Projeto social', 'descricao': 'Projeto fictício', 'contratante': 'Instituto Fictício', 'inicio': '2027-03-01', 'fim': '2027-06-30',
                                                                     'parcelas': [{'vencimento': '2027-03-10', 'valor_centavos': 100000}, {'vencimento': '2027-04-10', 'valor_centavos': 100000}]}),))
    ok('receita extra criada com parcelas (contratado R$ 2.000)', isinstance(ex, str) or (isinstance(ex, (dict,)) and 'id' in ex), ex)
    exid = ex if isinstance(ex, str) else (ex.get('id') if isinstance(ex, dict) else None)
    par = q("select id from fin_extra_parcelas where extra_id::text=%s order by vencimento", (exid,)) if exid else []
    r1 = tenta(ADMIN, 'select public.fin_extra_receber(%s,%s,%s,%s,%s)', (par[0][0] if par else None, 60000, '2027-03-10', 'pix', 'x1'))
    r1b = tenta(ADMIN, 'select public.fin_extra_receber(%s,%s,%s,%s,%s)', (par[0][0] if par else None, 60000, '2027-03-10', 'pix', 'x1'))
    s = q("select contratado_centavos, recebido_centavos, saldo_centavos, situacao from fin_extras_v where id::text=%s", (exid,)) if exid else []
    ok('recebimento parcial: contratado ≠ recebido; saldo correto; repetir não duplica', s == [(200000, 60000, 140000, 'parcial')], (s, r1, r1b))
    mv = q1("select id from fin_extra_movs where idem_chave='x1'") if exid else None
    tenta(ADMIN, 'select public.fin_extra_estornar(%s,%s,%s)', (mv, 20000, 'devolução fictícia'))
    s = q("select recebido_centavos, saldo_centavos from fin_extras_v where id::text=%s", (exid,)) if exid else []
    ok('estorno parcial reduz o recebido e mantém histórico', s == [(40000, 160000)] and q1("select count(*) from fin_extra_movs") == 2, s)
    # dupla contagem com Eventos
    put('eventos', 'ev1', {'nome': 'Espetáculo fictício', 'data': '2027-03-20', 'itens': [{'desc': 'Ingresso', 'qtd': 10, 'preco': 30, 'custo': 0}], 'gastos': []})
    ex2 = tenta(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'op_id': 'bilh-1', 'categoria': 'Espetáculo', 'descricao': 'Bilheteria do espetáculo', 'evento_ref': 'ev1', 'evento_item': 'Ingresso', 'parcelas': [{'vencimento': '2027-03-20', 'valor_centavos': 30000}]}),))
    p2 = q("select p.id from fin_extra_parcelas p join fin_extras e on e.id=p.extra_id where e.evento_ref='ev1'")
    tenta(ADMIN, 'select public.fin_extra_receber(%s,%s,%s,%s,%s)', (p2[0][0] if p2 else None, 30000, '2027-03-20', 'dinheiro', 'x2'))
    res = tenta(ADMIN, "select public.fin_resultado_mes('2027-03')")
    orig = res.get('origens', {}) if isinstance(res, dict) else {}
    # caixa de março: 600 (projeto) + 300 (bilheteria); o estorno de 200 caiu na data do estorno (hoje), não em março
    ok('resultado do mês: receita de Evento vinculado conta uma vez só', orig.get('receitas_extras', {}).get('recebido') == 90000 and orig.get('eventos', {}).get('recebido') == 0, res)
    ok('resultado do mês: mostra a receber separado do recebido', orig.get('receitas_extras', {}).get('a_receber') == 60000, orig)
    # =========================================================== 8. permissões
    ok('equipe não lê receitas extras', faz(EQUIPE, 'select count(*) from fin_extras')[0] == 'erro' or faz(EQUIPE, 'select count(*) from fin_extras')[1][0][0] == 0)
    ok('equipe não chama resultado do mês', erro(faz(EQUIPE, "select public.fin_resultado_mes('2027-03')"), 'SEM_PERMISSAO'))
    ok('equipe não cria a grade', erro(faz(EQUIPE, 'select public.zunart_criar_grade(2028)'), 'SEM_PERMISSAO'))
    ok('equipe não tranca (mexe em cobrança)', erro(faz(EQUIPE, "select public.zunart_trancar('tr1','x')"), 'SEM_PERMISSAO'))
    ok('anônimo não lê dados nem a grade', faz(None, "select count(*) from dados")[0] == 'erro' or faz(None, "select count(*) from dados")[1][0][0] == 0)
    # =========================================================== 9. rollback e reaplicação (dados preservados)
    if os.path.exists(RB[0]):
        snap = (q1("select count(*) from dados"), q1("select count(*) from fin_cobrancas"), q1("select count(*) from fin_pagamentos"))
        with conn(auto=True) as c:
            for f in RB: c.execute(open(f, encoding='utf-8').read())
        ok('rollback 18→17→16: dados, cobranças e pagamentos preservados', snap == (q1("select count(*) from dados"), q1("select count(*) from fin_cobrancas"), q1("select count(*) from fin_pagamentos")), snap)
        with conn(auto=True) as c:
            for f in MIG[2:]: c.execute(open(f, encoding='utf-8').read())
        ok('reaplicação depois do rollback', q1("select count(*) from dados where tabela='turmas' and dados->>'ano'='2027'") == 11 and tenta(ADMIN, 'select public.fin_tabela_atual()') is not None)
    else:
        ok('rollback 18→17→16: dados preservados', False, 'sem arquivo de rollback')
    print(f"\n{R['ok']}/{R['tot']} testes das regras 2027 passaram")
    if R['falhas']: print('FALHAS:', *R['falhas'], sep='\n  '); sys.exit(1)

if __name__ == '__main__':
    main()
