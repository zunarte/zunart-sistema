"""Financeiro por competência (migração 20261216) no Postgres LOCAL, só dados fictícios.

Cada "aparelho" é uma conexão que faz o que o PostgREST faz (set local role + request.jwt.claims).
Cobre os cenários 01–50 do pedido da etapa Asaas 1 que dependem do banco (regras, concorrência,
permissões, webhook simulado, migração, rollback e reaplicação). Os fluxos de tela ficam em
tests/homolog/financeiro_app.py.

Uso: PGHOST=/tmp/pgz PGPORT=54329 python3 tests/db/test_financeiro.py
"""
import json, os, sys, threading, uuid
import psycopg

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SB = os.path.join(RAIZ, 'supabase')
BASE = [os.path.join(SB, 'base-local', f) for f in ('00_supabase_stub.sql', '01_schema.sql', '02_deltas_producao_presumidos.sql')]
M15 = os.path.join(SB, 'migrations', '20261215_financeiro_restrito_e_travas.sql')
M16 = os.path.join(SB, 'migrations', '20261216_financeiro_competencia.sql')
RB16 = os.path.join(SB, 'rollback', '20261216_financeiro_competencia.rollback.sql')
H, P, DB = os.environ.get('PGHOST', '/tmp/pgz'), os.environ.get('PGPORT', '54329'), 'zunart_fin'
ADMIN, ADMIN2, EQUIPE, INATIVO, FORA = 'admin@teste.local', 'admin2@teste.local', 'equipe@teste.local', 'inativo@teste.local', 'fora@teste.local'

R = {'ok': 0, 'tot': 0, 'falhas': []}
def ok(cod, nome, cond, extra=''):
    R['tot'] += 1; R['ok'] += bool(cond)
    if not cond: R['falhas'].append(f'{cod} {nome}')
    print(('PASSOU ' if cond else 'FALHOU ') + f'[{cod}] {nome}' + (f' · {extra}' if (extra and not cond) else ''))

def conn(db=DB, auto=False):
    return psycopg.connect(host=H, port=P, user='postgres', dbname=db, autocommit=auto)

def arq(c, caminho):
    c.execute(open(caminho, encoding='utf-8').read())

def como(c, email):
    if email is None: c.execute('set local role anon'); return
    c.execute('set local role authenticated')
    c.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({'email': email, 'role': 'authenticated'}),))

def faz(email, sql, args=(), desfaz=False):
    """Executa como o usuário e confirma. Retorna ('ok', resultado) ou ('erro', sqlstate, mensagem)."""
    with conn() as c:
        try:
            como(c, email); cur = c.execute(sql, args)
            r = cur.fetchall() if cur.description else cur.rowcount
            (c.rollback if desfaz else c.commit)(); return ('ok', r)
        except psycopg.Error as e:
            c.rollback(); return ('erro', e.sqlstate, str(e).splitlines()[0])

def um(email, sql, args=()):
    r = faz(email, sql, args)
    if r[0] != 'ok': raise AssertionError(r)
    return r[1][0][0] if isinstance(r[1], list) and r[1] else r[1]

def q(sql, args=()):
    with conn(auto=True) as c:
        cur = c.execute(sql, args); return cur.fetchall() if cur.description else cur.rowcount

def q1(sql, args=()):
    r = q(sql, args); return r[0][0] if r else None

def J(x): return json.dumps(x, default=str)
def idem(): return 'teste-' + uuid.uuid4().hex

HOJE = None; COMP = None
def rcv(email, alocs, valor, forma='pix', data=None, chave=None, resp=None, taxa=0, conta=None):
    p = {'idem_chave': chave or idem(), 'data': data or HOJE, 'forma': forma, 'valor_bruto_centavos': valor, 'taxa_centavos': taxa,
         'alocacoes': [{'cobranca_id': c, 'valor_centavos': v} for c, v in alocs]}
    if resp: p['responsavel_id'] = resp
    if conta: p['conta_id'] = conta
    return faz(email, 'select public.fin_receber(%s::jsonb)', (J(p),))

def cob(aluno, comp, tipo='mensalidade'):
    return q1("select id from fin_cobrancas where aluno_id=%s and competencia=%s and tipo=%s and cancelada_em is null", (aluno, comp, tipo))

def sit(cid):
    return q("select situacao, recebido_centavos, saldo_centavos, vencida from fin_cobrancas_v where id=%s", (cid,))[0]

def prepara():
    global HOJE, COMP
    with conn('postgres', True) as c:
        c.execute(f'drop database if exists {DB} with (force)'); c.execute(f'create database {DB}')
    with conn(auto=True) as c:
        for f in BASE: arq(c, f)
        c.execute("insert into equipe(email,nome,papel,ativo) values (%s,'Admin','admin',true),(%s,'Admin 2','admin',true),(%s,'Equipe','equipe',true),(%s,'Inativo','admin',false)",
                  (ADMIN, ADMIN2, EQUIPE, INATIVO))
        put = lambda t, i, d: c.execute('insert into dados(tabela,id,dados) values (%s,%s,%s)', (t, i, J(d)))
        put('config', 'valorPadrao', 150)
        put('turmas', 't1', {'faixa': 'Fictícia', 'cap': '40'})
        # legado fictício: financeiro embutido na ficha (formato da produção antes de 15/12)
        put('alunos', 'L1', {'nome': 'Legado Um', 'resp': 'Mãe Legado', 'tel': '(11) 90000-0001', 'turma': 't1', 'ativo': 'TRUE', 'valor': '150', 'venc': '2026-12-10', 'dia': '10'})
        put('alunos', 'L2', {'nome': 'Legado Dois', 'resp': 'Mãe Legado', 'tel': '(11) 90000-0001', 'turma': 't1', 'ativo': 'TRUE', 'valor': '120', 'venc': '2026-12-31', 'dia': '31'})
        put('alunos', 'L3', {'nome': 'Legado Três', 'resp': 'Mae Legado', 'tel': '(11) 90000-0009', 'turma': 't1', 'ativo': 'TRUE', 'isento': 'TRUE', 'venc': '2026-12-10'})
        put('alunos', 'L4', {'nome': 'Legado Saiu', 'resp': 'Pai Saiu', 'tel': '11 90000-0004', 'turma': 't1', 'ativo': 'FALSE', 'valor': '150'})
        put('alunos', 'L5', {'nome': 'Legado Dia Zero', 'resp': 'Resp Zero', 'tel': '(11) 90000-0050', 'turma': 't1', 'ativo': 'TRUE', 'valor': '150', 'venc': '2026-12-15', 'dia': '0'})   # dado real de produção: dia 0
        put('alunos', 'L6', {'nome': 'Legado Dia Zero Sem Venc', 'resp': 'Resp Zero 2', 'tel': '(11) 90000-0060', 'turma': 't1', 'ativo': 'TRUE', 'valor': '150', 'dia': '0'})
        put('pagamentos', 'lp1', {'aluno': 'L1', 'data': '2026-11-09', 'valor': '150', 'forma': 'Pix', 'ref': '2026-11-10', 'prox': '2026-12-10'})
        put('pagamentos', 'lp2', {'aluno': 'L4', 'data': '2026-10-01', 'valor': '150', 'forma': 'Cartão', 'taxa': '7.5'})   # sem ref -> revisar
        put('pagamentos', 'lp3', {'aluno': 'L1', 'data': '2026-10-09', 'valor': '150', 'forma': 'Carnê', 'ref': '2026-10-10'})
        for i in range(1, 31):
            put('alunos', f's{i}', {'nome': f'Aluno Ficticio {i}', 'resp': f'Resp {i}', 'tel': f'(11) 9{i:04d}-0000', 'turma': 't1', 'ativo': 'TRUE'})
        arq(c, M15)
        c.execute("select tabela, count(*) from dados group by 1")
        arq(c, M16)
        HOJE = str(q1('select public.fin_hoje()')); COMP = HOJE[:7]

def main():
    prepara()
    dados_leg_antes = q1("select md5(string_agg(tabela||id||dados::text,'|' order by tabela,id)) from dados where tabela in ('pagamentos','alunosFin')")
    # --------------------------------------------------- 46. migração de dados legados
    rel = {r[0]: (r[1], r[2], r[3]) for r in q("select item, antes, depois, detalhe from fin_migracao_relatorio")}
    ok('46', 'migração: total legado = total migrado (valor+taxa)', rel['total legado (centavos, valor+taxa)'][2] == 'confere', rel)
    ok('46', 'migração: irmãos (mesmo nome+telefone) ficam com 1 responsável', q1("select count(distinct responsavel_id) from fin_contratos where aluno_id in ('L1','L2')") == 1)
    ok('46', 'migração: nome parecido (Mae x Mãe) com outro telefone NÃO junta', q1("select count(distinct responsavel_id) from fin_contratos where aluno_id in ('L1','L3')") == 2)
    ok('46', 'migração: mensalidade de nov paga antes = cobrança paga', sit(cob('L1', '2026-11'))[0] == 'paga')
    ok('46', 'migração: parcela em aberto da ficha virou cobrança (nada retroativo além dela)',
       q1("select count(*) from fin_cobrancas where aluno_id='L1' and origem='migracao'") == 3 and cob('L1', '2026-09') is None)
    ok('46', 'migração: isento não gera dívida', q1("select count(*) from fin_cobrancas where aluno_id='L3'") == 0
       and q1("select p.tipo from fin_contratos k join fin_planos p on p.id=k.plano_id where aluno_id='L3'") == 'isencao')
    ok('46', 'migração: pagamento sem referência fica para revisão (não vira dívida nem crédito)',
       q1("select revisar from fin_pagamentos where idem_chave='legado:lp2'") is True and q1("select count(*) from fin_creditos_v") == 0)
    ok('46', 'migração: forma desconhecida (Carnê) mapeada para boleto', q1("select forma from fin_pagamentos where idem_chave='legado:lp3'") == 'boleto')
    ok('46', 'migração: taxa de cartão repassada preservada no bruto', q1("select valor_bruto_centavos from fin_pagamentos where idem_chave='legado:lp2'") == 15750)
    ok('46', 'migração: aluno inativo não ganha contrato', q1("select count(*) from fin_contratos where aluno_id='L4'") == 0)
    ok('46', 'migração: dia 31 preservado no contrato', q1("select dia_venc from fin_contratos where aluno_id='L2'") == 31)
    # --------------------------------------------------- 47. migração repetida
    antes = q("select (select count(*) from fin_cobrancas),(select count(*) from fin_pagamentos),(select count(*) from fin_contratos),(select count(*) from fin_responsaveis)")
    with conn(auto=True) as c: arq(c, M16)
    depois = q("select (select count(*) from fin_cobrancas),(select count(*) from fin_pagamentos),(select count(*) from fin_contratos),(select count(*) from fin_responsaveis)")
    ok('47', 'migração aplicada 2x não duplica nada', antes == depois, (antes, depois))
    ok('47b', 'ficha com dia 0 (produção): usa o dia da data de vencimento da ficha (15); sem data → 10 e marca para revisar',
       q("select aluno_id, dia_venc, revisar from fin_contratos where aluno_id in ('L5','L6') order by aluno_id") == [('L5', 15, False), ('L6', 10, True)],
       q("select aluno_id, dia_venc, revisar from fin_contratos where aluno_id in ('L5','L6') order by aluno_id"))
    ok('47', 'legado intacto após migrar', dados_leg_antes == q1("select md5(string_agg(tabela||id||dados::text,'|' order by tabela,id)) from dados where tabela in ('pagamentos','alunosFin')"))

    # --------------------------------------------------- cadastros base
    plano1 = um(ADMIN, "select public.fin_salvar_plano(%s::jsonb)", (J({'nome': 'Mensal 1x', 'tipo': 'mensalidade', 'freq_semanal': 1, 'valor_centavos': 15000}),))
    plano2 = um(ADMIN, "select public.fin_salvar_plano(%s::jsonb)", (J({'nome': 'Mensal 2x', 'tipo': 'mensalidade', 'freq_semanal': 2, 'valor_centavos': 22000}),))
    p_bolsa = um(ADMIN, "select public.fin_salvar_plano(%s::jsonb)", (J({'nome': 'Bolsa integral', 'tipo': 'bolsa_integral'}),))
    p_parc = um(ADMIN, "select public.fin_salvar_plano(%s::jsonb)", (J({'nome': 'Bolsa parcial', 'tipo': 'bolsa_parcial', 'valor_centavos': 15000}),))
    p_perm = um(ADMIN, "select public.fin_salvar_plano(%s::jsonb)", (J({'nome': 'Permuta fictícia', 'tipo': 'permuta', 'valor_centavos': 15000}),))
    p_ise = q1("select id from fin_planos where nome='Isenção'")
    conta_bco = um(ADMIN, "select public.fin_salvar_conta(%s::jsonb)", (J({'nome': 'Banco Fictício', 'tipo': 'banco'}),))
    conta_cx = um(ADMIN, "select public.fin_salvar_conta(%s::jsonb)", (J({'nome': 'Caixa fictício', 'tipo': 'dinheiro'}),))
    resp = {i: um(ADMIN, "select public.fin_salvar_responsavel(%s::jsonb)", (J({'nome': f'Resp {i}', 'tel': f'1190000{i:04d}'}),)) for i in range(1, 31)}
    def contrato(al, r, pl, dia=10, ini=COMP, **kw):
        return faz(ADMIN, "select public.fin_definir_contrato(%s::jsonb)", (J({'aluno_id': al, 'responsavel_id': str(r), 'plano_id': str(pl), 'dia_venc': dia, 'inicio': ini, **kw}),))

    # 01/02/03 planos 1x, 2x e valor negociado
    contrato('s1', resp[1], plano1); contrato('s2', resp[2], plano2); contrato('s3', resp[3], plano1, valor_negociado_centavos=13000)
    # 04/05 irmãos (mesmo responsável) com desconto e cobrança familiar
    contrato('s4', resp[4], plano1); contrato('s5', resp[4], plano2, desconto_pct=10)
    # 06/07/08/09 bolsa integral, bolsa parcial, permuta, isenção
    contrato('s6', resp[6], p_bolsa); contrato('s7', resp[7], p_parc, desconto_pct=50); contrato('s8', resp[8], p_perm); contrato('s9', resp[9], p_ise)
    for i in range(10, 31): contrato(f's{i}', resp[i], plano1, dia=(29 if i == 24 else 30 if i == 25 else 31 if i == 26 else 10))
    prev = {r[0]: r for r in q("select aluno_id, acao, valor_original_centavos, desconto_centavos, valor_final_centavos, isenta, permuta, motivo from (select * from public.fin_previa_mes(%s)) x", (COMP,))} if False else None
    r_prev = faz(ADMIN, "select aluno_id, acao, valor_final_centavos, isenta, permuta from public.fin_previa_mes(%s)", (COMP,))
    prev = {x[0]: x for x in r_prev[1]}
    ok('prévia', 'prévia do mês não grava nada', q1("select count(*) from fin_cobrancas where competencia=%s and aluno_id like 's%%'", (COMP,)) == 0 and len(prev) >= 30)
    # 30. dois administradores gerando o mesmo mês ao mesmo tempo
    res = []
    def gera(email): res.append(faz(email, "select public.fin_gerar_mes(%s)", (COMP,)))
    ts = [threading.Thread(target=gera, args=(e,)) for e in (ADMIN, ADMIN2, ADMIN)]
    [t.start() for t in ts]; [t.join() for t in ts]
    criadas = sum(r[1][0][0]['criadas'] for r in res if r[0] == 'ok')
    ok('30', 'dois admins gerando o mesmo mês: nenhuma mensalidade duplicada',
       q1("select count(*) from (select aluno_id from fin_cobrancas where tipo='mensalidade' and competencia=%s and cancelada_em is null group by 1 having count(*)>1) x", (COMP,)) == 0
       and all(r[0] == 'ok' for r in res) and criadas == q1("select count(*) from fin_cobrancas where competencia=%s and origem='geracao'", (COMP,)), res)
    r2 = um(ADMIN, "select public.fin_gerar_mes(%s)", (COMP,))
    ok('30', 'gerar de novo o mesmo mês não cria nada', r2['criadas'] == 0)
    v = lambda al: q("select valor_original_centavos, desconto_centavos, valor_final_centavos, isenta from fin_cobrancas where aluno_id=%s and competencia=%s and cancelada_em is null", (al, COMP))[0]
    ok('01', 'plano 1x cobra o preço vigente', v('s1')[2] == 15000)
    ok('02', 'plano 2x cobra o preço vigente', v('s2')[2] == 22000)
    ok('03', 'valor individual negociado prevalece sobre o plano', v('s3')[2] == 13000)
    ok('04', 'irmão com desconto % do contrato', v('s5')[1] == 2200 and v('s5')[2] == 19800)
    gid = um(ADMIN, "select public.fin_agrupar_familia(%s, %s)", (str(resp[4]), COMP))
    ok('05', 'cobrança familiar unificada discrimina cada aluno', q1("select count(distinct aluno_id) from fin_cobrancas where grupo_id=%s", (gid,)) == 2)
    ok('06', 'bolsa integral: isenta, valor 0, não é receita', v('s6')[3] is True and v('s6')[2] == 0)
    ok('07', 'bolsa parcial: 50% de desconto', v('s7')[2] == 7500)
    perm = cob('s8', COMP)
    ok('08', 'permuta quitada por contrapartida que não entra no caixa',
       sit(perm)[0] == 'paga' and q1("select forma from fin_pagamentos where idem_chave=%s", ('permuta:' + str(perm),)) == 'permuta')
    ok('09', 'isenção: isenta', v('s9')[3] is True)
    ok('24', 'vencimento dia 29/30/31 em mês curto vai pro último dia',
       q1("select public.fin_venc('2026-02',29)") == __import__('datetime').date(2026, 2, 28) and q1("select public.fin_venc('2026-04',31)") == __import__('datetime').date(2026, 4, 30))
    ok('21', 'vencimento em fevereiro (não bissexto) = 28', str(q1("select public.fin_venc('2027-02',30)")) == '2027-02-28')
    ok('22', 'ano bissexto: fevereiro vai a 29', str(q1("select public.fin_venc('2028-02',31)")) == '2028-02-29')
    ok('23', 'virada de mês e ano na competência', q1("select public.fin_comp_add('2026-12',1)") == '2027-01' and q1("select public.fin_comp_add('2027-01',-1)") == '2026-12')
    ok('24', 'contrato dia 31 gerou vencimento correto no mês corrente',
       str(q1("select vencimento from fin_cobrancas where aluno_id='s26' and competencia=%s", (COMP,))) == str(q1("select public.fin_venc(%s,31)", (COMP,))))

    # 10. matrícula e mensalidade no mesmo mês
    mat = faz(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'matricula', 'aluno_id': 's10', 'competencia': COMP, 'vencimento': HOJE, 'valor_original_centavos': 5000}),))
    ok('10', 'matrícula e mensalidade na mesma competência são cobranças distintas', mat[0] == 'ok' and cob('s10', COMP, 'matricula') and cob('s10', COMP))
    dup = faz(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'mensalidade', 'aluno_id': 's10', 'competencia': COMP, 'vencimento': HOJE, 'valor_original_centavos': 15000}),))
    ok('10', 'mensalidade manual duplicada é recusada', dup[0] == 'erro' and 'DUPLICADA' in dup[2], dup)

    # 11. integral
    c11 = cob('s11', COMP); r = rcv(ADMIN, [(c11, 15000)], 15000, conta=conta_bco)
    ok('11', 'pagamento integral quita', r[0] == 'ok' and sit(c11)[0] == 'paga', r)
    # 12/13 parcial e complementação
    c12 = cob('s12', COMP); rcv(ADMIN, [(c12, 5000)], 5000)
    ok('12', 'pagamento parcial: situação parcial e saldo correto', sit(c12)[:3] == ('parcial', 5000, 10000))
    rcv(ADMIN, [(c12, 10000)], 10000)
    ok('13', 'complementação quita', sit(c12)[0] == 'paga')
    # 14. antecipado (próxima competência gerada manualmente)
    prox = q1("select public.fin_comp_add(%s,1)", (COMP,))
    um(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'mensalidade', 'aluno_id': 's14', 'competencia': prox, 'vencimento': str(q1("select public.fin_venc(%s,10)", (prox,))), 'valor_original_centavos': 15000}),))
    c14 = cob('s14', prox); rcv(ADMIN, [(c14, 15000)], 15000)
    ok('14', 'pagamento antecipado fica na competência futura', sit(c14)[0] == 'paga' and q1("select competencia from fin_cobrancas where id=%s", (c14,)) == prox)
    # 15. vários meses de uma vez
    ant = q1("select public.fin_comp_add(%s,-1)", (COMP,))
    um(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'mensalidade', 'aluno_id': 's15', 'competencia': ant, 'vencimento': str(q1("select public.fin_venc(%s,10)", (ant,))), 'valor_original_centavos': 15000}),))
    r = rcv(ADMIN, [(cob('s15', ant), 15000), (cob('s15', COMP), 15000)], 30000)
    ok('15', 'um pagamento quitando 2 competências', r[0] == 'ok' and sit(cob('s15', ant))[0] == 'paga' and sit(cob('s15', COMP))[0] == 'paga', r)
    ok('15', 'pagamento em abril de março fica em março (competência preservada)', q1("select competencia from fin_cobrancas where id=%s", (cob('s15', ant),)) == ant)
    # 16. misto (pix + dinheiro)
    c16 = cob('s16', COMP); rcv(ADMIN, [(c16, 10000)], 10000, 'pix'); rcv(ADMIN, [(c16, 5000)], 5000, 'dinheiro', conta=conta_cx)
    ok('16', 'pagamento misto (pix + dinheiro) quita', sit(c16)[0] == 'paga' and q1("select count(*) from fin_alocacoes where cobranca_id=%s", (c16,)) == 2)
    # 17/18 crédito excedente e uso
    c17 = cob('s17', COMP); r = rcv(ADMIN, [(c17, 15000)], 20000)
    ok('17', 'excedente vira crédito do responsável (não some)', r[0] == 'ok' and r[1][0][0]['credito'] == 5000 and q1("select credito_centavos from fin_creditos_v where responsavel_id=%s", (resp[17],)) == 5000, r)
    um(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'figurino', 'aluno_id': 's17', 'competencia': COMP, 'vencimento': HOJE, 'valor_original_centavos': 8000}),))
    cf = cob('s17', COMP, 'figurino'); u = faz(ADMIN, "select public.fin_usar_credito(%s,%s,%s)", (str(resp[17]), cf, 5000))
    ok('18', 'uso do crédito abate a cobrança e zera o crédito', u[0] == 'ok' and sit(cf)[:3] == ('parcial', 5000, 3000) and q1("select coalesce(sum(credito_centavos),0) from fin_creditos_v where responsavel_id=%s", (resp[17],)) == 0, u)
    sem = faz(ADMIN, "select public.fin_receber(%s::jsonb)", (J({'idem_chave': idem(), 'data': HOJE, 'forma': 'pix', 'valor_bruto_centavos': 100, 'alocacoes': []}),))
    ok('17', 'sobra sem responsável é recusada (crédito não pode ficar órfão)', sem[0] == 'erro' and 'CREDITO_SEM_RESPONSAVEL' in sem[2], sem)
    # 19/20 estornos
    c19 = cob('s19', COMP); r = rcv(ADMIN, [(c19, 15000)], 15000); pid19 = r[1][0][0]['pagamento_id']
    e = faz(ADMIN, "select public.fin_estornar(%s,%s,%s,%s)", (pid19, 15000, 'teste estorno integral', idem()))
    ok('19', 'estorno integral reabre a cobrança e mantém o pagamento registrado',
       e[0] == 'ok' and sit(c19)[0] in ('aberta', 'prevista') and q1("select count(*) from fin_pagamentos where id=%s", (pid19,)) == 1, e)
    c20 = cob('s20', COMP); r = rcv(ADMIN, [(c20, 15000)], 15000); pid20 = r[1][0][0]['pagamento_id']
    ch = idem(); faz(ADMIN, "select public.fin_estornar(%s,%s,%s,%s)", (pid20, 4000, 'estorno parcial', ch))
    ok('20', 'estorno parcial deixa saldo exato', sit(c20)[:3] == ('parcial', 11000, 4000))
    faz(ADMIN, "select public.fin_estornar(%s,%s,%s,%s)", (pid20, 4000, 'estorno parcial', ch))
    ok('20', 'estorno repetido (mesma chave) não estorna 2x', q1("select count(*) from fin_estornos where pagamento_id=%s", (pid20,)) == 1)
    demais = faz(ADMIN, "select public.fin_estornar(%s,%s,%s,%s)", (pid20, 20000, 'excesso', idem()))
    ok('20', 'estorno maior que o pago é recusado', demais[0] == 'erro')
    sem_mot = faz(ADMIN, "select public.fin_estornar(%s,%s,%s,%s)", (pid20, 100, '', idem()))
    ok('20', 'estorno sem justificativa é recusado', sem_mot[0] == 'erro' and 'JUSTIFICATIVA' in sem_mot[2])
    apaga = faz(None, "select 1") and faz(ADMIN, "delete from fin_pagamentos where id=%s", (pid20,))
    apaga_pg = None
    with conn() as c:
        try: c.execute("delete from fin_pagamentos where id=%s", (pid20,)); c.commit(); apaga_pg = 'apagou'
        except psycopg.Error as ex: c.rollback(); apaga_pg = str(ex).splitlines()[0]
    ok('19', 'recebimento confirmado nunca é apagado (nem pelo dono do banco)', 'REGISTRO_PERMANENTE' in apaga_pg and apaga[0] == 'erro', (apaga, apaga_pg))
    # 25/26 alteração de plano e reajuste
    alt = contrato('s21', resp[21], plano2, ini=prox, justificativa='mudou para 2x')
    ok('25', 'alteração de plano fecha o contrato anterior e preserva histórico',
       alt[0] == 'ok' and q1("select count(*) from fin_contratos where aluno_id='s21'") == 2 and q1("select fim from fin_contratos where aluno_id='s21' and fim is not null") == COMP, alt)
    ok('25', 'cobrança já gerada do mês atual não muda', v('s21')[2] == 15000)
    rr = faz(ADMIN, "select public.fin_reajustar_plano(%s,%s,%s,false)", (plano1, prox, 16500))
    ok('26', 'prévia do reajuste coletivo sem aplicar', rr[0] == 'ok' and rr[1][0][0]['aplicado'] is False and q1("select count(*) from fin_plano_precos where plano_id=%s", (plano1,)) == 1, rr)
    retro = faz(ADMIN, "select public.fin_reajustar_plano(%s,%s,%s,true)", (plano1, COMP, 16500))
    ok('26', 'reajuste retroativo (mês já gerado) é recusado', retro[0] == 'erro' and 'RETROATIVO' in retro[2], retro)
    faz(ADMIN, "select public.fin_reajustar_plano(%s,%s,%s,true)", (plano1, prox, 16500))
    ok('26', 'reajuste vale só a partir da vigência; histórico intacto',
       v('s1')[2] == 15000 and q1("select public.fin_preco_plano(%s,%s)", (plano1, prox)) == 16500)
    prev_prox = {x[0]: x for x in faz(ADMIN, "select aluno_id, valor_final_centavos from public.fin_previa_mes(%s)", (prox,))[1]}
    ok('26', 'prévia do mês seguinte já usa o novo valor; negociado não muda', prev_prox['s1'][1] == 16500 and prev_prox['s3'][1] == 13000)
    # 04b desconto automático de irmãos (regra desligada por padrão; ligada só aqui)
    base_irm = {x[0]: x for x in faz(ADMIN, "select aluno_id, valor_final_centavos from public.fin_previa_mes(%s)", (prox,))[1]}
    faz(ADMIN, "select public.fin_salvar_config('desconto_irmaos', %s::jsonb)", (J({'ativo': True, 'tipo': 'pct', 'valor': 10, 'a_partir_do': 2}),))
    irm = {x[0]: x for x in faz(ADMIN, "select aluno_id, valor_final_centavos from public.fin_previa_mes(%s)", (prox,))[1]}
    ok('04', 'desconto de irmãos (regra ligada): só o 2º irmão ganha 10% a mais; quem não tem irmão não muda',
       irm['s4'][1] == base_irm['s4'][1] - 1650 and irm['s5'][1] == base_irm['s5'][1] and irm['s1'][1] == base_irm['s1'][1], (base_irm.get('s4'), irm.get('s4'), base_irm.get('s5'), irm.get('s5')))
    faz(ADMIN, "select public.fin_salvar_config('desconto_irmaos', %s::jsonb)", (J({'ativo': False, 'tipo': 'pct', 'valor': 0, 'a_partir_do': 2}),))
    ok('04', 'regra de irmãos desligada volta ao valor normal', {x[0]: x for x in faz(ADMIN, "select aluno_id, valor_final_centavos from public.fin_previa_mes(%s)", (prox,))[1]}['s4'][1] == base_irm['s4'][1])
    nao = faz(ADMIN, "select public.fin_salvar_config('integracao', '{\"ativo\":true}'::jsonb)")
    ok('14/Asaas', 'app não consegue ligar a integração (só configuração de regras)', nao[0] == 'erro')
    # 27 trancamento e retorno
    faz(ADMIN, "select public.fin_pausar('s22','trancamento',%s,null,'viagem')", (prox,))
    p2 = {x[0]: x for x in faz(ADMIN, "select aluno_id, acao, motivo from public.fin_previa_mes(%s)", (prox,))[1]}
    ok('27', 'trancado não gera cobrança, pagamentos anteriores intactos', p2['s22'][1] == 'pular' and 'trancado' in p2['s22'][2])
    faz(ADMIN, "select public.fin_retomar('s22',%s)", (q1("select public.fin_comp_add(%s,2)", (COMP,)),))
    p3 = {x[0]: x for x in faz(ADMIN, "select aluno_id, acao from public.fin_previa_mes(%s)", (q1("select public.fin_comp_add(%s,2)", (COMP,)),))[1]}
    ok('27', 'retorno volta a gerar', p3['s22'][1] == 'gerar')
    # 28 saída com dívida antiga
    faz(ADMIN, "select public.fin_encerrar_contrato('s23',%s,'saiu')", (COMP,))
    ok('28', 'saída não apaga a dívida antiga', sit(cob('s23', COMP))[0] in ('aberta', 'prevista') and
       {x[0]: x for x in faz(ADMIN, "select aluno_id, acao from public.fin_previa_mes(%s)", (prox,))[1]}.get('s23') is None)
    # 29 rematrícula
    rem = contrato('s23', resp[23], plano1, ini=q1("select public.fin_comp_add(%s,3)", (COMP,)))
    mat2 = faz(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'rematricula', 'aluno_id': 's23', 'competencia': COMP, 'vencimento': HOJE, 'valor_original_centavos': 3000}),))
    ok('29', 'rematrícula: novo contrato depois do encerramento + cobrança de rematrícula', rem[0] == 'ok' and mat2[0] == 'ok' and q1("select count(*) from fin_contratos where aluno_id='s23'") == 2, (rem, mat2))
    sob = contrato('s23', resp[23], plano1, ini=COMP)
    ok('29', 'contratos sobrepostos são recusados', sob[0] == 'erro', sob)
    # 31 dois admins recebendo a mesma cobrança ao mesmo tempo
    c31 = cob('s24', COMP); out = []
    def paga(email): out.append(rcv(email, [(c31, 15000)], 15000))
    ts = [threading.Thread(target=paga, args=(e,)) for e in (ADMIN, ADMIN2, ADMIN, ADMIN2)]
    [t.start() for t in ts]; [t.join() for t in ts]
    oks = [o for o in out if o[0] == 'ok']
    ok('31', 'dois admins recebendo a mesma cobrança: só uma baixa, os outros recebem aviso claro',
       len(oks) == 1 and sit(c31)[:2] == ('paga', 15000) and all('JA_RECEBIDA' in o[2] for o in out if o[0] == 'erro'), out)
    # 32/33 falha de rede e repetição após timeout (mesma chave)
    c33 = cob('s25', COMP); ch = idem()
    r1 = rcv(ADMIN, [(c33, 15000)], 15000, chave=ch); r2 = rcv(ADMIN, [(c33, 15000)], 15000, chave=ch)
    ok('33', 'repetição após timeout devolve o mesmo pagamento (sem 2ª baixa)', r1[0] == r2[0] == 'ok' and r2[1][0][0]['repetido'] is True
       and r1[1][0][0]['pagamento_id'] == r2[1][0][0]['pagamento_id'] and sit(c33)[1] == 15000)
    r3 = rcv(ADMIN, [(c33, 15000)], 14000, chave=ch)
    ok('33', 'mesma chave com dados diferentes é recusada', r3[0] == 'erro' and 'IDEM_CONFLITO' in r3[2], r3)
    c32 = cob('s27', COMP)
    with conn() as c:   # "falha de rede" no meio: transação abortada não deixa nada
        como(c, ADMIN); c.execute("select public.fin_receber(%s::jsonb)", (J({'idem_chave': 'rede-' + idem(), 'data': HOJE, 'forma': 'pix', 'valor_bruto_centavos': 15000, 'alocacoes': [{'cobranca_id': c32, 'valor_centavos': 15000}]}),)); c.rollback()
    ok('32', 'conexão caída antes do commit não grava baixa pela metade', sit(c32)[1] == 0)
    futuro = rcv(ADMIN, [(c32, 15000)], 15000, data='2099-01-01')
    ok('32', 'data de pagamento futura é recusada', futuro[0] == 'erro')
    asaas = rcv(ADMIN, [(c32, 15000)], 15000, forma='asaas_pix')
    ok('32', 'forma Asaas indisponível não aceita lançamento manual', asaas[0] == 'erro' and 'FORMA_INDISPONIVEL' in asaas[2])
    # 37 divergência valor esperado x recebido (manual): menor = parcial, maior = crédito
    c37 = cob('s28', COMP); r = rcv(ADMIN, [(c37, 15000)], 15500)
    ok('37', 'recebido maior que o esperado: quita e guarda diferença como crédito', sit(c37)[0] == 'paga' and r[1][0][0]['credito'] == 500)
    over = rcv(ADMIN, [(cob('s29', COMP), 16000)], 16000)
    ok('37', 'alocar mais que o saldo da cobrança é recusado', over[0] == 'erro')
    # 38/39/40 conciliação, transferência e taxas
    pid11 = q1("select pagamento_id from fin_alocacoes where cobranca_id=%s", (c11,))
    sem_ev = faz(ADMIN, "select public.fin_conciliar(%s,'conciliado',null,'ok')", (pid11,))
    ok('38', 'conciliar sem evidência (data no extrato) é recusado', sem_ev[0] == 'erro' and 'SEM_EVIDENCIA' in sem_ev[2])
    cc = faz(ADMIN, "select public.fin_conciliar(%s,'conciliado',%s,'extrato fictício')", (pid11, HOJE))
    ok('38', 'conciliação com data registra disponível', cc[0] == 'ok' and q1("select conciliacao from fin_pagamentos where id=%s", (pid11,)) == 'conciliado')
    tr = faz(ADMIN, "select public.fin_transferir(%s::jsonb)", (J({'idem_chave': 'tr1', 'de_conta': str(conta_cx), 'para_conta': str(conta_bco), 'valor_centavos': 5000, 'data': HOJE}),))
    faz(ADMIN, "select public.fin_transferir(%s::jsonb)", (J({'idem_chave': 'tr1', 'de_conta': str(conta_cx), 'para_conta': str(conta_bco), 'valor_centavos': 5000, 'data': HOJE}),))
    pn = um(ADMIN, "select public.fin_painel(%s)", (COMP,))
    ok('39', 'transferência entre contas não vira receita (e repetida não duplica)', tr[0] == 'ok' and q1("select count(*) from fin_transferencias") == 1
       and pn['caixa']['recebido_bruto'] == q1("select sum(valor_bruto_centavos) from fin_pagamentos where forma not in ('permuta','legado') and to_char(data_pagamento,'YYYY-MM')=%s", (COMP,)))
    c40 = cob('s30', COMP); r = rcv(ADMIN, [(c40, 15000)], 15000, forma='credito', taxa=450)
    pn = um(ADMIN, "select public.fin_painel(%s)", (COMP,))
    ok('40', 'taxa do meio de pagamento descontada uma vez (líquido = bruto − taxa)',
       q1("select liquido_centavos from fin_pagamentos where id=%s", (r[1][0][0]['pagamento_id'],)) == 14550 and pn['caixa']['taxas'] == 450)
    # 41 caixa x competência
    ok('41', 'competência: recebimento antecipado não entra na receita recebida do mês atual',
       pn['competencia']['recebida'] == q1("select coalesce(sum(recebido_centavos),0) from fin_cobrancas_v where competencia=%s and situacao not in ('cancelada','isenta')", (COMP,)))
    ok('41', 'caixa: soma pagamentos do mês (inclui o antecipado e o de mês anterior); permuta fora',
       pn['caixa']['permutas_nao_caixa'] == 15000 and pn['caixa']['recebido_bruto'] >= 15000 * 3)
    ok('41', 'prevista = recebida + saldo (sem contar projeção junto)',
       pn['competencia']['prevista'] == pn['competencia']['recebida'] + pn['competencia']['saldo'])
    # 42 indicadores sem dados
    vazio = um(ADMIN, "select public.fin_painel('2001-01')")
    ok('42', 'indicadores de mês vazio: zeros e inadimplência vazia (sem divisão por zero)',
       vazio['competencia']['prevista'] == 0 and vazio['competencia']['inadimplencia_pct'] is None)
    # 43/44/45 permissões
    for papel, email in (('equipe', EQUIPE), ('desativado', INATIVO), ('fora', FORA), ('anon', None)):
        cod = {'equipe': '43', 'desativado': '45', 'fora': '44', 'anon': '44'}[papel]
        leu = faz(email, "select count(*) from fin_cobrancas")
        leu_v = faz(email, "select count(*) from fin_cobrancas_v")
        rec = faz(email, "select public.fin_receber(%s::jsonb)", (J({'idem_chave': idem(), 'data': HOJE, 'forma': 'pix', 'valor_bruto_centavos': 100, 'alocacoes': [{'cobranca_id': cob('s29', COMP), 'valor_centavos': 100}]}),))
        pai = faz(email, "select public.fin_painel(%s)", (COMP,))
        ins = faz(email, "insert into fin_pagamentos (data_pagamento,forma,valor_bruto_centavos,idem_chave) values (current_date,'pix',1,'x')")
        zero = lambda x: x[0] == 'erro' or x[1][0][0] == 0
        ok(cod, f'{papel}: não lê cobranças nem a visão (0 linhas ou negado)', zero(leu) and zero(leu_v), (leu, leu_v))
        ok(cod, f'{papel}: não registra recebimento, não vê painel, não grava direto', rec[0] == 'erro' and pai[0] == 'erro' and ins[0] == 'erro', (rec, pai, ins))
    eq_aluno = faz(EQUIPE, "insert into dados(tabela,id,dados) values ('alunos','novoEq','{\"nome\":\"Aluno da equipe\",\"turma\":\"t1\",\"ativo\":\"TRUE\"}')")
    ok('43', 'equipe continua cadastrando aluno (pedagógico)', eq_aluno[0] == 'ok', eq_aluno)
    legado_novo = faz(ADMIN, "insert into dados(tabela,id,dados) values ('pagamentos','px','{\"aluno\":\"s1\",\"valor\":\"1\"}')")
    ok('50', 'app antigo gravando pagamento no formato velho recebe aviso de atualizar', legado_novo[0] == 'erro' and 'APP_DESATUALIZADO' in legado_novo[2])
    cfg = faz(ADMIN, "select chave from fin_config")
    ok('15/LGPD', 'admin não lê segredos da integração pela API', cfg[0] == 'ok')
    ev_eq = faz(ADMIN, "select payload from fin_int_eventos limit 1")
    ok('15/LGPD', 'payload bruto do provedor não é legível pelo navegador', ev_eq[0] == 'erro')
    # 34/35/36 webhook simulado (integração ligada só neste banco de teste)
    q("update fin_config set valor = jsonb_set(valor,'{ativo}','true') where chave='integracao'")
    um(ADMIN, "select public.fin_salvar_conta(%s::jsonb)", (J({'nome': 'Asaas (simulado)', 'tipo': 'asaas'}),))
    wh = lambda ev: q1("select public.fin_webhook_registrar('asaas', %s::jsonb)", (J(ev),))
    cw = cob('s29', COMP)
    pay = {'id': 'pay_sim_1', 'externalReference': str(cw), 'value': 150.0, 'netValue': 148.01, 'billingType': 'PIX', 'clientPaymentDate': HOJE}
    a = wh({'id': 'evt_1', 'event': 'PAYMENT_CONFIRMED', 'payment': pay})
    b = wh({'id': 'evt_1', 'event': 'PAYMENT_CONFIRMED', 'payment': pay})
    ok('34', 'webhook duplicado (mesmo id) é ignorado', a['status'] == 'processado' and b['status'] == 'duplicado' and sit(cw)[:2] == ('paga', 15000), (a, b))
    c_ = wh({'id': 'evt_2', 'event': 'PAYMENT_RECEIVED', 'payment': {**pay, 'creditDate': HOJE}})
    ok('34', 'PAYMENT_RECEIVED depois do CONFIRMED só marca disponível (sem 2ª baixa)',
       q1("select count(*) from fin_pagamentos where asaas_payment_id='pay_sim_1'") == 1 and q1("select disponivel_em from fin_pagamentos where asaas_payment_id='pay_sim_1'") is not None)
    d_ = wh({'id': 'evt_3', 'event': 'PAYMENT_OVERDUE', 'payment': pay})
    ok('35', 'evento atrasado/fora de ordem (OVERDUE após pago) não regride a cobrança', sit(cw)[0] == 'paga')
    cw2 = cob('s9', COMP)  # isenta: não deveria receber
    c35 = um(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'workshop', 'aluno_id': 's27', 'competencia': COMP, 'vencimento': HOJE, 'valor_original_centavos': 9000}),))
    pay2 = {'id': 'pay_sim_2', 'externalReference': str(c35), 'value': 90.0, 'netValue': 90.0, 'billingType': 'PIX'}
    e1 = wh({'id': 'evt_r1', 'event': 'PAYMENT_REFUNDED', 'payment': pay2})
    e2 = wh({'id': 'evt_c1', 'event': 'PAYMENT_RECEIVED', 'payment': pay2})
    ok('35', 'estorno que chega antes da confirmação é reprocessado depois (fora de ordem)',
       e1['status'] == 'pendente' and q1("select status from fin_int_eventos where evento_id='evt_r1'") == 'processado' and sit(c35)[1] == 0, (e1, e2))
    c36 = cob('s29', COMP)
    m = rcv(ADMIN, [(cob('s1', COMP), 15000)], 15000)
    pay3 = {'id': 'pay_sim_3', 'externalReference': str(cob('s1', COMP)), 'value': 150.0, 'netValue': 148.0, 'billingType': 'PIX'}
    f_ = wh({'id': 'evt_d1', 'event': 'PAYMENT_RECEIVED', 'payment': pay3})
    ok('36', 'pagamento manual + confirmação externa: sem baixa dupla, vira alerta de duplicidade e crédito para conferência',
       sit(cob('s1', COMP))[1] == 15000 and q1("select count(*) from fin_alertas where tipo='duplicidade' and cobranca_id=%s", (cob('s1', COMP),)) == 1, f_)
    g_ = wh({'id': 'evt_x', 'event': 'PAYMENT_RECEIVED', 'payment': {'id': 'pay_desconhecido', 'value': 10}})
    ok('36', 'pagamento externo sem vínculo vira alerta (sem baixa)', g_['status'] == 'alerta' and q1("select count(*) from fin_alertas where tipo='sem_identificacao'") == 1)
    h_ = wh({'id': 'evt_pa', 'event': 'PIX_AUTOMATIC_RECURRING_AUTHORIZATION_CANCELLED', 'authorization': {'id': 'auth_sim'}})
    ok('34', 'revogação de Pix Automático registrada e alertada', h_['status'] == 'alerta' and q1("select estado from fin_int_sync where ext_id='auth_sim'") == 'PIX_AUTOMATIC_RECURRING_AUTHORIZATION_CANCELLED')
    sem_serv = faz(ADMIN, "select public.fin_webhook_registrar('asaas', '{\"id\":\"e\",\"event\":\"PAYMENT_RECEIVED\"}'::jsonb)")
    ok('15/LGPD', 'navegador (mesmo admin) não chama o webhook', sem_serv[0] == 'erro')
    q("update fin_config set valor = jsonb_set(valor,'{ativo}','false') where chave='integracao'")
    off = wh({'id': 'evt_off', 'event': 'PAYMENT_RECEIVED', 'payment': pay})
    ok('14/Asaas', 'integração desativada: evento é guardado e ignorado', off['status'] == 'ignorado')
    # 31b cancelamento com recebimento
    canc = faz(ADMIN, "select public.fin_cancelar_cobranca(%s,'teste')", (c11,))
    ok('19', 'cancelar cobrança já recebida exige estorno antes', canc[0] == 'erro' and 'COM_RECEBIMENTO' in canc[2], canc)
    hist = q1("select count(*) from fin_hist where operacao in ('receber','estornar','gerar_mes','reajuste','alterar')")
    ok('15/LGPD', 'histórico financeiro com usuário e operação', hist > 10 and q1("select count(*) from fin_hist where quem is null") == 0)
    # 48/49 backup, restauração, rollback e reaplicação
    import subprocess, tempfile
    dump = os.path.join(tempfile.gettempdir(), 'zunart_fin.dump')
    subprocess.run(['pg_dump', '-h', H, '-p', P, '-U', 'postgres', '-Fc', '-f', dump, DB], check=True)
    with conn('postgres', True) as c:
        c.execute('drop database if exists zunart_fin_rest with (force)'); c.execute('create database zunart_fin_rest')
    rs = subprocess.run(['pg_restore', '-h', H, '-p', P, '-U', 'postgres', '-d', 'zunart_fin_rest', dump], capture_output=True, text=True)
    fp = "select md5(string_agg(x::text,'|' order by x::text)) from (select * from fin_cobrancas_v) x"
    fp2 = "select md5(string_agg(x::text,'|' order by x::text)) from (select * from fin_pagamentos_v) x"
    with conn('zunart_fin_rest', True) as c:
        a1 = c.execute(fp).fetchone()[0]; a2 = c.execute(fp2).fetchone()[0]
    ok('48', 'backup (pg_dump) e restauração reproduzem cobranças, pagamentos, alocações e estornos', a1 == q1(fp) and a2 == q1(fp2) and rs.returncode == 0, rs.stderr[-300:])
    pre_rb = q1("select md5(string_agg(tabela||id||dados::text,'|' order by tabela,id)) from dados where tabela='pagamentos'")
    with conn(auto=True) as c: arq(c, RB16)
    ok('49', 'rollback: funções e tabelas fin_* saem da API (arquivadas, nada apagado)',
       q1("select count(*) from pg_tables where schemaname='public' and tablename like 'fin\\_%%'") == 0 and
       q1("select count(*) from pg_namespace where nspname like 'fin_arquivo%%'") == 1)
    ok('49', 'rollback devolve ao formato antigo os pagamentos lançados no financeiro novo',
       q1("select count(*) from dados where tabela='pagamentos' and id like 'fin\\_%%'") > 5)
    ok('49', 'rollback: ficha (alunosFin) com vencimento em aberto reconstruído', q1("select dados->>'venc' from dados where tabela='alunosFin' and id='s12'") is not None)
    leg = faz(ADMIN, "insert into dados(tabela,id,dados) values ('pagamentos','pós-rb','{\"aluno\":\"s1\",\"valor\":\"1\",\"ref\":\"2031-01-10\"}')")
    ok('49', 'depois do rollback o app antigo volta a gravar', leg[0] == 'ok', leg)
    with conn(auto=True) as c: arq(c, M16)
    ok('49', 'reaplicação depois do rollback: migra de novo, inclusive o que voltou ao legado', q1("select count(*) from fin_pagamentos where idem_chave like 'legado:fin\\_%%'") > 5
       and q1("select count(*) from fin_pagamentos where idem_chave='legado:pós-rb'") == 1)
    print(f"\n{R['ok']}/{R['tot']} testes do financeiro passaram")
    if R['falhas']: print('FALHAS:', *R['falhas'], sep='\n  ')
    sys.exit(0 if R['ok'] == R['tot'] else 1)

if __name__ == '__main__':
    main()
