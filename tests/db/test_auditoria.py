"""Auditoria 16/12/2026 (prompt mestre de correção): reproduções A–G e regras consolidadas, Postgres LOCAL, dados fictícios.

Cada bloco foi escrito para FALHAR na entrega 2026.12.16-3 (log: docs/auditoria-2027/teste-antes.log) e passar depois.
Uso: PGHOST=/tmp/pgz PGPORT=54329 python3 tests/db/test_auditoria.py
"""
import json, os, sys, threading, uuid
import psycopg

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SB = os.path.join(RAIZ, 'supabase')
BASE = [os.path.join(SB, 'base-local', f) for f in ('00_supabase_stub.sql', '01_schema.sql', '02_deltas_producao_presumidos.sql')]
MIGS = ['20261215_financeiro_restrito_e_travas.sql', '20261216_financeiro_competencia.sql', '20261217_tabela_precos.sql', '20261218_grade_2027_regras.sql', '20261219_correcoes_auditoria.sql']
MIG = [os.path.join(SB, 'migrations', f) for f in MIGS]
RB = [os.path.join(SB, 'rollback', f.replace('.sql', '.rollback.sql')) for f in reversed(MIGS[2:])]
REC = os.path.join(SB, 'recuperacao', 'recuperar_arquivo.sql')
H, P, DB = os.environ.get('PGHOST', '/tmp/pgz'), os.environ.get('PGPORT', '54329'), 'zunart_auditoria'
ADMIN, ADMIN2, EQUIPE = 'admin@teste.local', 'admin2@teste.local', 'equipe@teste.local'
R = {'ok': 0, 'tot': 0, 'falhas': []}
def ok(nome, cond, extra=''):
    R['tot'] += 1; R['ok'] += bool(cond)
    if not cond: R['falhas'].append(nome)
    print(('PASSOU ' if cond else 'FALHOU ') + nome + (f' · {str(extra)[:400]}' if (extra and not cond) else ''), flush=True)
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
    if r[0] != 'ok':
        if os.environ.get('ANTES'): print('ERRO (antes):', r); return None
        raise AssertionError(r)
    return r[1][0][0] if isinstance(r[1], list) and r[1] else r[1]
def tenta(email, sql, args=()):
    r = faz(email, sql, args)
    return r[1][0][0] if r[0] == 'ok' and isinstance(r[1], list) and r[1] else r
def q(sql, args=(), db=DB):
    with conn(db, auto=True) as c:
        cur = c.execute(sql, args); return cur.fetchall() if cur.description else cur.rowcount
def q1(sql, args=(), db=DB):
    r = q(sql, args, db); return r[0][0] if r else None
def J(x): return json.dumps(x, default=str)
def erro(r, cod): return isinstance(r, tuple) and r[0] == 'erro' and cod in r[2]
def put(t, i, d, email=ADMIN): return faz(email, 'insert into dados(tabela,id,dados) values (%s,%s,%s) on conflict (tabela,id) do update set dados=excluded.dados', (t, i, J(d)))
def arq(c, f): c.execute(open(f, encoding='utf-8').read())

def cria(db):
    with conn('postgres', True) as c:
        c.execute(f'drop database if exists {db} with (force)'); c.execute(f'create database {db}')
    with conn(db, auto=True) as c:
        for f in BASE: arq(c, f)
        c.execute("insert into equipe(email,nome,papel,ativo) values (%s,'Admin','admin',true),(%s,'Admin 2','admin',true),(%s,'Equipe','equipe',true)", (ADMIN, ADMIN2, EQUIPE))
        for f in MIG:
            if os.path.exists(f): arq(c, f)
            else: print('(sem arquivo ainda:', os.path.basename(f), ')')

def base_aluno(aid, turma, freq='1', dia='ter', nome=None, valor=9900):
    put('alunos', aid, {'nome': nome or ('Aluno ' + aid), 'turma': turma, 'ativo': 'TRUE', 'freq': freq, 'dia1x': dia if freq == '1' else '', 'desde': '2026-12-01'})
    resp = um(ADMIN, "select public.fin_salvar_responsavel(%s::jsonb)", (J({'nome': 'Resp ' + aid, 'tel': '1190000' + str(abs(hash(aid)) % 10000).zfill(4)}),))
    pl = q1("select id from fin_planos where nome=%s", (f'Tabela {freq}x/semana',))
    comp = str(q1('select public.fin_comp_de(public.fin_hoje())'))
    um(ADMIN, 'select public.fin_definir_contrato(%s::jsonb)', (J({'aluno_id': aid, 'responsavel_id': resp, 'plano_id': pl, 'valor_negociado_centavos': valor, 'dia_venc': 10, 'inicio': comp}),))
    return comp

def main():
    cria(DB)
    hoje = str(q1('select public.fin_hoje()')); comp = hoje[:7]
    tenta(ADMIN, 'select public.zunart_criar_grade(2027)')
    # ===================================================== A. retorno de trancamento sem duplicar
    base_aluno('tr1', 'g2027-pa-0910')
    um(ADMIN, 'select public.fin_gerar_mes(%s)', (comp,))
    tr = tenta(ADMIN, "select public.zunart_trancar('tr1','viagem fictícia')")
    ok('A · trancar devolve um identificador estável do episódio', isinstance(tr, dict) and tr.get('episodio'), tr)
    pv = tenta(ADMIN, "select public.zunart_retorno_previa('tr1')")
    ok('A · prévia do retorno mostra conflito: competência atual já cobrada', isinstance(pv, dict) and any(c.get('tipo') == 'competencia_ja_cobrada' for c in pv.get('conflitos', [])), pv)
    r1 = faz(ADMIN, "select public.zunart_destrancar('tr1')")
    ok('A · retorno com competência já cobrada não avança sozinho para o mês seguinte (pede decisão)', erro(r1, 'ZUNART_RETORNO_CONFLITO'), r1)
    nxt = str(q1('select public.fin_comp_add(%s,1)', (comp,)))
    res = []
    def volta(): res.append(faz(ADMIN if len(res) % 2 else ADMIN2, "select public.zunart_destrancar('tr1', %s)", (nxt,)))
    th = [threading.Thread(target=volta) for _ in range(4)]; [t.start() for t in th]; [t.join() for t in th]
    mens = q1("select count(*) from fin_cobrancas where aluno_id='tr1' and tipo='mensalidade' and descricao like '%%retorno%%'")
    mat = q1("select count(*) from fin_cobrancas where aluno_id='tr1' and tipo='matricula'")
    ok('A · 4 toques/2 pessoas em paralelo: exatamente 1 matrícula e 1 mensalidade', mens == 1 and mat == 1, (mens, mat, res))
    r2 = tenta(ADMIN, "select public.zunart_destrancar('tr1', %s)", (nxt,))
    ok('A · retorno repetido depois de concluído recupera o resultado anterior sem gravar', isinstance(r2, dict) and r2.get('repetida') is True
       and q1("select count(*) from fin_cobrancas where aluno_id='tr1'") == 1 + mens + mat, r2)
    base_aluno('tr2', 'g2027-pa-0910', dia='qui')
    ok('A · retorno sem trancamento é rejeitado', erro(faz(ADMIN, "select public.zunart_destrancar('tr2')"), 'ZUNART_SEM_TRANCAMENTO'))
    put('alunos', 'tr3', {'nome': 'Sem contrato', 'turma': 'g2027-pa-0910', 'ativo': 'TRUE', 'freq': '1', 'dia1x': 'ter'})
    tenta(ADMIN, "select public.zunart_trancar('tr3','x')")
    ok('A · retorno sem contrato ativo: recusa com aviso (não cria nada)', erro(faz(ADMIN, "select public.zunart_destrancar('tr3')"), 'ZUNART_RETORNO_SEM_CONTRATO') and q1("select count(*) from fin_cobrancas where aluno_id='tr3'") == 0)
    base_aluno('tr4', 'g2027-pa-0910', dia='ter'); tenta(ADMIN, "select public.zunart_trancar('tr4','x')")
    tenta(ADMIN, "select public.zunart_liberar_vaga('tr4','revisão: trancado há muito tempo')")
    ok('A · vaga liberada: retorno exige vaga (não reocupa calado)', erro(faz(ADMIN, "select public.zunart_destrancar('tr4')"), 'ZUNART_RETORNO_SEM_VAGA'))
    # cancelamento pela ficha e reingresso
    base_aluno('rc1', 'g2027-pa-0910', dia='qui')
    um(ADMIN, "select public.fin_encerrar_contrato('rc1', %s, 'saída fictícia')", (comp,))
    q("update dados set dados = dados || '{\"ativo\":\"FALSE\",\"saida\":\"{\\\"data\\\":\\\"2026-12-01\\\"}\"}' where id='rc1'")
    q("update dados set dados = (dados - 'saida') || '{\"ativo\":\"TRUE\"}'::jsonb where id='rc1'")
    ri = tenta(ADMIN, "select public.zunart_reingresso('rc1', 'reativ:2026-12-16', %s)", (nxt,))
    ri2 = tenta(ADMIN, "select public.zunart_reingresso('rc1', 'reativ:2026-12-16', %s)", (nxt,))
    ok('A · reativar pela ficha (após cancelamento): matrícula + mensalidade uma vez só', isinstance(ri, dict) and isinstance(ri2, dict) and ri2.get('repetida')
       and q1("select count(*) from fin_cobrancas where aluno_id='rc1' and tipo='matricula'") == 1 and q1("select count(*) from fin_cobrancas where aluno_id='rc1' and tipo='mensalidade' and competencia=%s", (nxt,)) == 1, (ri, ri2))
    # ===================================================== B. sem rematrícula anual em nenhum caminho
    rb = faz(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'rematricula', 'aluno_id': 'tr2', 'competencia': comp, 'vencimento': hoje, 'valor_original_centavos': 8900}),))
    ok('B · fin_criar_cobranca recusa rematrícula', erro(rb, 'ZUNART_SEM_REMATRICULA'), rb)
    try:
        q("insert into fin_cobrancas (tipo, aluno_id, competencia, vencimento, valor_original_centavos) values ('rematricula','tr2',%s,%s,8900)", (comp, hoje)); dir_ = 'gravou'
    except psycopg.Error as e: dir_ = str(e)
    ok('B · insert direto de rematrícula também recusado (gatilho, até pelo dono do banco)', 'ZUNART_SEM_REMATRICULA' in dir_, dir_)
    # ===================================================== C. receitas extras sem duplicar
    op = 'op-' + uuid.uuid4().hex
    x1 = tenta(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'op_id': op, 'categoria': 'Projeto social', 'descricao': 'Projeto C', 'parcelas': [{'vencimento': '2027-03-10', 'valor_centavos': 50000}]}),))
    x1b = tenta(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'op_id': op, 'categoria': 'Projeto social', 'descricao': 'Projeto C', 'parcelas': [{'vencimento': '2027-03-10', 'valor_centavos': 50000}]}),))
    ok('C · criar repetido (mesma chave, queda de rede) devolve a mesma receita', isinstance(x1, str) and x1 == x1b and q1("select count(*) from fin_extras") == 1, (x1, x1b))
    xd = faz(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'op_id': op, 'categoria': 'Projeto social', 'descricao': 'OUTRA COISA', 'parcelas': [{'vencimento': '2027-03-10', 'valor_centavos': 99}]}),))
    ok('C · mesma chave com conteúdo diferente: alerta (não grava)', erro(xd, 'ZUNART_IDEM_DIVERGENTE'), xd)
    pid = q1("select id from fin_extra_parcelas where extra_id::text=%s", (x1,)) if isinstance(x1, str) else None
    ed = faz(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'id': x1, 'categoria': 'Projeto social', 'descricao': 'Projeto C editado', 'parcelas': [{'id': str(pid), 'vencimento': '2027-03-10', 'valor_centavos': 50000}]}),))
    ok('C · editar reenviando a mesma parcela (mesmo id) não duplica (R$ 500, não R$ 1.000)', ed[0] == 'ok' and q1("select contratado_centavos from fin_extras_v where id::text=%s", (x1,)) == 50000, (ed, q1("select contratado_centavos from fin_extras_v")))
    ok('C · editar com parcela sem id é recusado (use "adicionar parcela")', erro(faz(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'id': x1, 'categoria': 'Projeto social', 'descricao': 'x', 'parcelas': [{'vencimento': '2027-04-10', 'valor_centavos': 50000}]}),)), 'ZUNART_FIN_DADO_INVALIDO'))
    k2 = 'add-' + uuid.uuid4().hex
    a1 = tenta(ADMIN, "select public.fin_extra_parcela_add(%s::uuid,'2027-04-10',50000,%s)", (x1, k2)); a2 = tenta(ADMIN, "select public.fin_extra_parcela_add(%s::uuid,'2027-04-10',50000,%s)", (x1, k2))
    a3 = tenta(ADMIN, "select public.fin_extra_parcela_add(%s::uuid,'2027-04-10',50000,%s)", (x1, 'add-' + uuid.uuid4().hex))
    ok('C · adicionar parcela: repetir a mesma chave não duplica; parcela igual com outra chave é legítima', a1 == a2 and a3 != a1 and q1("select count(*) from fin_extra_parcelas where extra_id::text=%s", (x1,)) == 3, (a1, a2, a3))
    mv = tenta(ADMIN, "select public.fin_extra_receber(%s,30000,%s,'pix','rc-1')", (pid, hoje))
    e1 = tenta(ADMIN, "select public.fin_extra_estornar(%s::uuid,10000,'teste','es-1')", (mv,)); e2 = tenta(ADMIN, "select public.fin_extra_estornar(%s::uuid,10000,'teste','es-1')", (mv,))
    ok('C · estorno repetido (mesma chave) não duplica', e1 == e2 and q1("select count(*) from fin_extra_movs where valor_centavos<0") == 1, (e1, e2))
    ed2 = faz(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'id': x1, 'categoria': 'Projeto social', 'descricao': 'x', 'parcelas': [{'id': str(pid), 'vencimento': '2027-03-10', 'valor_centavos': 10000}]}),))
    ok('C · parcela com recebimento não pode ficar menor que o recebido', erro(ed2, 'ZUNART_FIN_DADO_INVALIDO'))
    # ===================================================== D. caixa pela data efetiva
    put('gastos', 'g1', {'desc': 'Gasto fictício', 'valor': '100', 'venc': '2027-03-31', 'data': '2027-04-02', 'pago': 'TRUE', 'tipo': 'var'})
    put('gastos', 'g2', {'desc': 'Gasto legado sem data', 'valor': '50', 'venc': '2027-03-15', 'pago': 'TRUE', 'tipo': 'var'})
    m3 = tenta(ADMIN, "select public.fin_resultado_mes('2027-03')"); m4 = tenta(ADMIN, "select public.fin_resultado_mes('2027-04')")
    ok('D · gasto vencido 31/03 e pago 02/04 entra no caixa de abril, não de março', isinstance(m3, dict) and isinstance(m4, dict) and (m3.get('despesas') or {}).get('pagas_caixa') == 0 and (m4.get('despesas') or {}).get('pagas_caixa') == 10000, (m3, m4))
    ok('D · pagamento legado sem data aparece para conferência (não some nem vira caixa)', isinstance(m3, dict) and (m3.get('despesas') or {}).get('pagas_sem_data') == 1)
    # ===================================================== E. avulsa válida
    put('config', 'calendario', [{'id': 'r', 'tipo': 'recesso', 'data': '2027-07-12', 'ate': '2027-07-23', 'titulo': 'recesso'}])
    ok('E · avulsa em data de outro ano da turma 2027 (22/12/2026) recusada', erro(put('avulsas', 'av1', {'nome': 'V', 'turma': 'g2027-pa-0910', 'data': '2026-12-22', 'status': 'agendada', 'nao_residente': 'TRUE'}, EQUIPE), 'ZUNART'))
    ok('E · avulsa no recesso recusada', erro(put('avulsas', 'av2', {'nome': 'V', 'turma': 'g2027-pa-0910', 'data': '2027-07-13', 'status': 'agendada', 'nao_residente': 'TRUE'}, EQUIPE), 'ZUNART'))
    ok('E · avulsa sem confirmar que mora fora recusada (sem cidade-base configurada)', erro(put('avulsas', 'av3', {'nome': 'V', 'turma': 'g2027-pa-0910', 'data': '2027-02-02', 'status': 'agendada'}, EQUIPE), 'ZUNART'))
    ok('E · situação inválida recusada', erro(put('avulsas', 'av4', {'nome': 'V', 'turma': 'g2027-pa-0910', 'data': '2027-02-02', 'status': 'qualquer', 'nao_residente': 'TRUE'}, EQUIPE), 'ZUNART'))
    ok('E · turma inexistente recusada', erro(put('avulsas', 'av5', {'nome': 'V', 'turma': 'nao-existe', 'data': '2027-02-02', 'status': 'agendada', 'nao_residente': 'TRUE'}, EQUIPE), 'ZUNART'))
    okv = put('avulsas', 'av6', {'nome': 'Visitante', 'cidade': 'Outra Cidade Fictícia', 'turma': 'g2027-pa-0910', 'data': '2027-02-02', 'status': 'agendada', 'nao_residente': 'TRUE'}, EQUIPE)
    ok('E · avulsa válida é aceita', okv[0] == 'ok', okv)
    put('avulsas', 'av6', {'nome': 'Visitante', 'turma': 'g2027-pa-0910', 'data': '2027-02-02', 'status': 'cancelada', 'nao_residente': 'TRUE'}, EQUIPE)
    ok('E · avulsa cancelada não pode ser cobrada', erro(faz(ADMIN, "select public.fin_cobrar_avulsa('av6')"), 'ZUNART'))
    put('config', 'cidadeEscola', 'Cidade Base Fictícia')
    ok('E · com cidade-base configurada, morador da cidade é recusado', erro(put('avulsas', 'av7', {'nome': 'Local', 'cidade': 'cidade base fictícia', 'turma': 'g2027-pa-0910', 'data': '2027-02-04', 'status': 'agendada'}, EQUIPE), 'ZUNART'))
    put('avulsas', 'av8', {'nome': 'Paga', 'cidade': 'Longe', 'turma': 'g2027-pa-0910', 'data': '2027-02-04', 'status': 'agendada'}, EQUIPE)
    cb = tenta(ADMIN, "select public.fin_cobrar_avulsa('av8')")
    cid = cb.get('cobranca_id') if isinstance(cb, dict) else None
    um(ADMIN, 'select public.fin_receber(%s::jsonb)', (J({'idem_chave': 'av8p', 'data': hoje, 'forma': 'pix', 'valor_bruto_centavos': 3000, 'alocacoes': [{'cobranca_id': cid, 'valor_centavos': 3000}]}),)) if cid else None
    put('avulsas', 'av8', {'nome': 'Paga', 'cidade': 'Longe', 'turma': 'g2027-pa-0910', 'data': '2027-02-04', 'status': 'cancelada'}, EQUIPE)
    ok('E · cancelar avulsa já paga abre revisão de estorno (alerta)', q1("select count(*) from fin_alertas where detalhe like '%%av8%%' and resolvido_em is null") == 1)
    # ===================================================== F. experimental por pessoa (não por telefone)
    tj = 'g2027-ja-1610'
    put('exp', 'x1', {'nome': 'Criança Um', 'tel': '(11) 95555-1111', 'turma': tj, 'data': '2027-02-02', 'status': 'veio'}, EQUIPE)
    ok('F · irmão (outro nome, mesmo WhatsApp) pode fazer a experimental', put('exp', 'x2', {'nome': 'Criança Dois', 'tel': '(11) 95555-1111', 'turma': tj, 'data': '2027-02-04', 'status': 'aguardando'}, EQUIPE)[0] == 'ok')
    ok('F · mesma pessoa (mesmo nome) é recusada', erro(put('exp', 'x3', {'nome': 'criança um', 'tel': '(11) 97777-0000', 'turma': tj, 'data': '2027-02-09', 'status': 'aguardando'}, EQUIPE), 'ZUNART_EXPERIMENTAL_REPETIDA'))
    ok('F · homônimo confirmado como outra pessoa é aceito', put('exp', 'x4', {'nome': 'Criança Um', 'nasc': '2015-01-01', 'outra_pessoa': 'TRUE', 'turma': tj, 'data': '2027-02-09', 'status': 'aguardando'}, EQUIPE)[0] == 'ok')
    put('exp', 'x5', {'nome': 'Faltou Antes', 'turma': tj, 'data': '2027-02-02', 'status': 'naoveio'}, EQUIPE)
    ok('F · quem faltou não consumiu a gratuita (pode remarcar)', put('exp', 'x6', {'nome': 'Faltou Antes', 'turma': tj, 'data': '2027-02-11', 'status': 'aguardando'}, EQUIPE)[0] == 'ok')
    ok('F · duas reservas ativas da mesma pessoa: a segunda é recusada', erro(put('exp', 'x7', {'nome': 'Faltou Antes', 'turma': tj, 'data': '2027-02-16', 'status': 'aguardando'}, EQUIPE), 'ZUNART_EXPERIMENTAL'))
    put('exp', 'x8', {'nome': 'Presença Dupla', 'turma': tj, 'data': '2027-02-02', 'status': 'veio'}, EQUIPE)
    put('exp', 'x9', {'nome': 'Presença Dupla', 'outra_pessoa': 'TRUE', 'turma': tj, 'data': '2027-02-04', 'status': 'aguardando'}, EQUIPE)
    ok('F · confirmar presença também confere o limite (edição)', erro(put('exp', 'x9', {'nome': 'Presença Dupla', 'turma': tj, 'data': '2027-02-04', 'status': 'veio'}, EQUIPE), 'ZUNART_EXPERIMENTAL_REPETIDA'))
    # ===================================================== grade: conflitos e capacidade
    put('turmas', 'minha-pa', {'grupo': 'Pequenos Artistas', 'faixa': '04–06', 'dias': 'Seg/Qua', 'hora': '17:10', 'cap': '12', 'ano': '2028'})
    pv = tenta(ADMIN, "select public.zunart_criar_grade(2028, 'previa')")
    ok('Grade · prévia aponta turma preexistente com id diferente (mesmo ano/faixa/dias/horário)', isinstance(pv, dict) and any(c.get('existente') == 'minha-pa' for c in pv.get('conflitos', [])), pv)
    cr = tenta(ADMIN, "select public.zunart_criar_grade(2028, 'criar')")
    ok('Grade · criar não duplica o grupo existente (associa à turma existente)', q1("select count(*) from dados where tabela='turmas' and dados->>'ano'='2028' and dados->>'hora'='17:10' and dados->>'dias'='Seg/Qua'") == 1
       and q1("select count(*) from dados where tabela='turmas' and dados->>'ano'='2028'") == 11, cr)
    ok('Grade · sexta 19:10 é "Artistas de Circo" faixa Adultos', q1("select dados->>'grupo'||'|'||(dados->>'faixa') from dados where id='g2027-ad-1910'") == 'Artistas de Circo|Adultos')
    for i in range(5): put('alunos', f'cap{i}', {'nome': f'Cap {i}', 'turma': 'g2027-aa-0910', 'ativo': 'TRUE', 'freq': '2'})
    t = q1("select dados from dados where id='g2027-aa-0910'"); t['cap'] = '4'
    ok('Grade · reduzir capacidade abaixo da ocupação é recusado', erro(put('turmas', 'g2027-aa-0910', t), 'ZUNART'))
    put('alunos', 'tx', {'nome': 'Transf', 'turma': 'g2027-aa-1810', 'ativo': 'TRUE', 'freq': '2'})
    for i in range(12): put('alunos', f'cheia{i}', {'nome': f'Cheia {i}', 'turma': 'g2027-aa-1910', 'ativo': 'TRUE', 'freq': '2'})
    rt = put('alunos', 'tx', {'nome': 'Transf', 'turma': 'g2027-aa-1910', 'ativo': 'TRUE', 'freq': '2'})
    ok('Grade · transferência recusada mantém a vaga anterior', erro(rt, 'ZUNART_TURMA_LOTADA') and q1("select dados->>'turma' from dados where id='tx'") == 'g2027-aa-1810')
    # ===================================================== cartão / família (valores do Sid)
    ok('Irmãos · 1x + dois no 2x = R$ 318,80', sum(tenta(ADMIN, 'select public.fin_regra_irmao(%s,%s,3,2,12500,10990)', (pl, fq))['valor_final'] for pl, fq in ((9900, 1), (14900, 2), (14900, 2))) == 31880)
    # ===================================================== G. recuperação completa após rollback (base limpa, dados não vazios)
    # ---------- H · cenário obrigatório de Receitas Extras (caixa x contratado x resultado) ----------
    prox = str(q1('select public.fin_comp_add(%s,1)', (comp,)))
    def res(m): return tenta(ADMIN, 'select public.fin_resultado_mes(%s)', (m,))
    r0, n0 = res(comp), res(prox)
    xp = tenta(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'op_id': 'h-proj', 'categoria': 'Projeto social', 'descricao': 'Projeto fictício H', 'parcelas': [{'vencimento': hoje, 'valor_centavos': 150000}, {'vencimento': prox + '-10', 'valor_centavos': 150000}]}),))
    ph = q1("select id::text from fin_extra_parcelas where extra_id::text=%s order by vencimento limit 1", (xp,))
    m1 = tenta(ADMIN, "select public.fin_extra_receber(%s,150000,%s,'pix','h-rec')", (ph, hoje))
    m1b = tenta(ADMIN, "select public.fin_extra_receber(%s,150000,%s,'pix','h-rec')", (ph, hoje))
    ok('H · recebimento repetido após timeout (mesma chave) não duplica', m1 == m1b and q1("select count(*) from fin_extra_movs where idem_chave='h-rec'") == 1, (m1, m1b))
    e1 = tenta(ADMIN, "select public.fin_extra_estornar(%s::uuid,20000,'devolução','h-est',%s)", (m1, hoje))
    tenta(ADMIN, "select public.fin_extra_estornar(%s::uuid,20000,'devolução','h-est',%s)", (m1, hoje))
    put('gastos', 'h-g1', {'desc': 'Material projeto H', 'valor': '100', 'data': hoje, 'venc': hoje, 'pago': 'TRUE'})
    put('gastos', 'h-g2', {'desc': 'Conta do mês seguinte', 'valor': '80', 'venc': prox + '-05'})
    g1 = tenta(ADMIN, 'select public.fin_extra_vincular_gasto(%s::uuid,%s)', (xp, 'h-g1')); g1b = tenta(ADMIN, 'select public.fin_extra_vincular_gasto(%s::uuid,%s)', (xp, 'h-g1'))
    ok('H · gasto vinculado uma vez só (repetir devolve o mesmo vínculo)', g1 == g1b and q1("select count(*) from fin_extra_despesas where gasto_ref='h-g1'") == 1, (g1, g1b))
    r1 = res(comp); v = q("select contratado_centavos, recebido_centavos, saldo_centavos, despesas_centavos from fin_extras_v where id::text=%s", (xp,))[0]
    d = lambda k: r1['extras'][k] - r0['extras'][k]
    ok('H · caixa líquido do projeto no mês = R$ 1.300 (1.500 − estorno 200)', d('liquido') == 130000, (d('liquido'),))
    ok('H · saldo contratado = R$ 1.700', v[0] == 300000 and v[2] == 170000, v)
    ok('H · resultado do projeto = R$ 1.200 (1.300 − gasto 100 vinculado uma vez)', v[1] - v[3] == 120000 and d('resultado') == 120000, (v, d('resultado')))
    ok('H · gasto vinculado entra uma vez no consolidado (não soma em gerais + projeto)', r1['despesas_pagas'] - r0['despesas_pagas'] == 10000, (r0['despesas_pagas'], r1['despesas_pagas']))
    ok('H · gasto que vence no mês seguinte não entra no caixa deste mês', r1['despesas']['pendentes'] == r0['despesas']['pendentes'], (r0['despesas'], r1['despesas']))
    e2 = tenta(ADMIN, "select public.fin_extra_estornar(%s::uuid,10000,'devolução 2','h-est2',%s)", (m1, prox + '-02'))
    r2, n2 = res(comp), res(prox)
    ok('H · estorno no mês seguinte não muda o caixa deste mês; sai do mês seguinte', r2['extras']['liquido'] == r1['extras']['liquido'] and n2['extras']['liquido'] - n0['extras']['liquido'] == -10000, (e2, r2['extras'], n2['extras']))
    put('eventos', 'h-ev', {'nome': 'Espetáculo H', 'data': hoje, 'itens': [{'desc': 'Ingresso', 'qtd': '10', 'preco': '20'}, {'desc': 'Pipoca', 'qtd': '5', 'preco': '4'}]})
    ev0 = res(comp)['origens']['eventos']['recebido']
    tenta(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'op_id': 'h-ev1', 'categoria': 'Espetáculo', 'descricao': 'Bilheteria H', 'evento_ref': 'h-ev', 'evento_item': 'Ingresso', 'parcelas': [{'vencimento': hoje, 'valor_centavos': 20000}]}),))
    ev1 = res(comp)['origens']['eventos']['recebido']
    ok('H · contrato x vendas da praça: só o item vinculado sai de Eventos (pipoca continua)', ev0 - ev1 == 20000, (ev0, ev1))
    dup = tenta(ADMIN, 'select public.fin_extra_salvar(%s::jsonb)', (J({'op_id': 'h-ev2', 'categoria': 'Espetáculo', 'descricao': 'Bilheteria H (de novo)', 'evento_ref': 'h-ev', 'evento_item': 'Ingresso', 'parcelas': [{'vencimento': hoje, 'valor_centavos': 20000}]}),))
    ev2 = res(comp)['origens']['eventos']['recebido']
    ok('H · evento vinculado duas vezes: o item não é descontado duas vezes de Eventos', ev2 == ev1, (dup, ev1, ev2))
    # ---------- H2 · despesa vinculada repetida (timeout / toque duplo / paralelo) ----------
    nd0 = q1("select count(*) from fin_extra_despesas where extra_id::text=%s", (xp,))
    d1 = tenta(ADMIN, "select public.fin_extra_despesa(%s::uuid,'Transporte H',5000,%s,'','h-desp')", (xp, hoje))
    d2 = tenta(ADMIN, "select public.fin_extra_despesa(%s::uuid,'Transporte H',5000,%s,'','h-desp')", (xp, hoje))
    ok('H2 · despesa repetida com a mesma chave (timeout) grava uma vez só', d1 == d2 and q1("select count(*) from fin_extra_despesas where extra_id::text=%s", (xp,)) == nd0 + 1, (d1, d2))
    d3 = tenta(ADMIN, "select public.fin_extra_despesa(%s::uuid,'Transporte H',9900,%s,'','h-desp')", (xp, hoje))
    ok('H2 · mesma chave com valor diferente é recusada', erro(d3, 'ZUNART_IDEM_DIVERGENTE'), d3)
    d4 = tenta(ADMIN, "select public.fin_extra_despesa(%s::uuid,'Sem chave',5000,%s,'')", (xp, hoje))
    d4b = tenta(ADMIN, "select public.fin_extra_despesa(%s::uuid,'Sem chave',5000,%s,'','')", (xp, hoje))
    ok('H2 · despesa sem chave de operação é recusada (assinatura antiga não existe mais; chave vazia = ZUNART_FIN_DADO_INVALIDO)', isinstance(d4, tuple) and erro(d4b, 'ZUNART_FIN_DADO_INVALIDO') and q1("select count(*) from fin_extra_despesas where descricao='Sem chave'") == 0, d4)
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(4) as ex_:
        rs = list(ex_.map(lambda _: tenta(ADMIN, "select public.fin_extra_despesa(%s::uuid,'Paralela H',3000,%s,'','h-par')", (xp, hoje)), range(4)))
    ok('H2 · 4 toques simultâneos = 1 despesa', q1("select count(*) from fin_extra_despesas where descricao='Paralela H'") == 1, rs)
    d5 = tenta(ADMIN, "select public.fin_extra_despesa(%s::uuid,'Gasto geral',10000,%s,'h-g1','h-desp-g1')", (xp, hoje))
    ok('H2 · despesa apontando para gasto já vinculado não conta duas vezes', q1("select count(*) from fin_extra_despesas where gasto_ref='h-g1'") == 1, d5)
    d6 = tenta(ADMIN, "select public.fin_extra_despesa('00000000-0000-0000-0000-000000000000'::uuid,'X',100,%s,'','h-x')", (hoje,))
    ok('H2 · despesa em receita inexistente recusada com mensagem clara', erro(d6, 'receita extra não encontrada'), d6)
    ok('vagas · aluno 1x no "Sáb" (com acento) ocupa o sábado no banco', q1("select public.zunart_dias_aluno('{\"freq\":\"1\",\"dia1x\":\"Sáb\"}'::jsonb, array['sab'])") == ['sab'])
    # ---------- cartão: +R$ 7,50 por pagamento ----------
    for base, esp in ((25000, 25750), (18800, 19550), (23800, 24550)):
        tot = q1("select %s + coalesce((select valor_centavos from fin_tabela_precos where item='acrescimo_cartao' order by vigente_desde desc, id desc limit 1), 750)", (base,))
        ok(f'cartão · R$ {base/100:.2f} → R$ {esp/100:.2f} (acréscimo por pagamento, não por item)', tot == esp, tot)
    if os.path.exists(REC):
        dbg = 'zunart_recup'; cria(dbg)
        with conn(dbg, auto=True) as c:
            c.execute("insert into dados(tabela,id,dados) values ('alunos','i1','{\"nome\":\"Irmão 1\",\"ativo\":\"TRUE\",\"freq\":\"2\"}'),('alunos','i2','{\"nome\":\"Irmão 2\",\"ativo\":\"TRUE\",\"freq\":\"2\"}')")
        def adm(sql, a=()):
            with conn(dbg) as c:
                como(c, ADMIN); r = c.execute(sql, a).fetchone(); c.commit(); return r[0] if r else None
        adm("select public.zunart_vincular_irmaos('i1','i2')")
        adm("select public.fin_salvar_preco('avulsa', 3300, public.fin_hoje(), 'novas', (select max(id) from fin_tabela_precos where item='avulsa'), 'personalizado')")
        xg = adm("select public.fin_extra_salvar(%s::jsonb)", (J({'op_id': 'g1', 'categoria': 'Espetáculo', 'descricao': 'Recuperar', 'parcelas': [{'vencimento': '2027-03-10', 'valor_centavos': 150000}, {'vencimento': '2027-04-10', 'valor_centavos': 150000}]}),))
        pg = q1("select id from fin_extra_parcelas order by vencimento limit 1", db=dbg)
        mg = adm("select public.fin_extra_receber(%s,150000,'2027-03-10','pix','g-r1')", (pg,))
        adm("select public.fin_extra_estornar(%s::uuid,20000,'teste','g-e1')", (mg,))
        adm("select public.fin_extra_despesa(%s::uuid,'Despesa recuperar',10000,'2027-03-12','','g-desp-1')", (xg,))
        with conn(dbg, auto=True) as c: c.execute("insert into comprovantes(id,imagem) values ('extra_'||%s||'_1','data:image/jpeg;base64,ANEXOFICTICIO')", (xg,))
        TB = ['fin_extras', 'fin_extra_parcelas', 'fin_extra_movs', 'fin_extra_despesas', 'fin_extra_categorias', 'fin_tabela_precos', 'fin_irmaos', 'comprovantes']
        def foto(): return {t: q(f"select count(*), md5(coalesce(string_agg(x::text,'|' order by x::text),'')) from public.{t} x", db=dbg)[0] for t in TB}
        antes = foto()
        ok('G · base de ensaio NÃO vazia (extras, parcelas, movimentos, despesas, irmãos, preço personalizado, anexo)', all(antes[t][0] > 0 for t in TB), antes)
        with conn(dbg, auto=True) as c:
            for f in RB: arq(c, f)
            for f in MIG[2:]: arq(c, f)
        ok('G · depois de rollback + reaplicação os dados ficam só no arquivo (reprodução do achado)', q1('select count(*) from fin_extras', db=dbg) == 0)
        with conn(dbg, auto=True) as c:
            arq(c, REC); r = c.execute('select public.zunart_recuperar_arquivo()').fetchone()[0]
        depois = foto()
        ok('G · recuperação explícita devolve tudo (contagem + hash iguais)', antes == depois, {t: (antes[t], depois[t]) for t in TB if antes[t] != depois[t]})
        with conn(dbg, auto=True) as c: r2 = c.execute('select public.zunart_recuperar_arquivo()').fetchone()[0]
        ok('G · recuperar de novo não duplica', foto() == antes, r2)
    else:
        ok('G · procedimento de recuperação existe', False, 'sem supabase/recuperacao/recuperar_arquivo.sql')
    print(f"\n{R['ok']}/{R['tot']} testes da auditoria passaram")
    if R['falhas']: print('FALHAS:', *R['falhas'], sep='\n  '); sys.exit(1)

if __name__ == '__main__':
    main()
