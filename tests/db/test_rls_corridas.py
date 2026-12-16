"""Testes de permissão (RLS) e de corrida no banco LOCAL, com dados fictícios.

Banco: Postgres 16 puro + supabase/base-local/00_supabase_stub.sql (papéis anon/authenticated
e auth.jwt() lendo request.jwt.claims, como o PostgREST). NÃO é o Supabase real.
Cada "aparelho" é uma conexão independente que faz o mesmo que o PostgREST:
  begin; set local role authenticated; set local request.jwt.claims = {...}; <sql>; commit

Uso: PGHOST=/tmp/pgz PGPORT=54329 python3 tests/db/test_rls_corridas.py
"""
import json, os, sys, threading, time
import psycopg
from psycopg import errors

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SB = os.path.join(RAIZ, 'supabase')
MIG = os.path.join(SB, 'migrations', '20261215_financeiro_restrito_e_travas.sql')
RBK = os.path.join(SB, 'rollback', '20261215_financeiro_restrito_e_travas.rollback.sql')  # fora de migrations/: nunca roda sozinho
BASE = [os.path.join(SB, 'base-local', f) for f in ('00_supabase_stub.sql', '01_schema.sql', '02_deltas_producao_presumidos.sql')]
H, P, DB = os.environ.get('PGHOST', '/tmp/pgz'), os.environ.get('PGPORT', '54329'), 'zunart_teste'
ADMIN, EQUIPE, FORA, INATIVO = 'admin@teste.local', 'equipe@teste.local', 'fora@teste.local', 'inativo@teste.local'

R = {'ok': 0, 'tot': 0}
def ok(nome, cond, extra=''):
    R['tot'] += 1; R['ok'] += bool(cond)
    print(('PASSOU ' if cond else 'FALHOU ') + nome + (f' · {extra}' if (extra and not cond) else ''))

def conn(db=DB, auto=False):
    return psycopg.connect(host=H, port=P, user='postgres', dbname=db, autocommit=auto)

def roda_arquivo(c, caminho):
    with open(caminho, encoding='utf-8') as f:
        c.execute(f.read())

def prepara():
    with conn('postgres', True) as c:
        c.execute(f'drop database if exists {DB} with (force)'); c.execute(f'create database {DB}')
    with conn(auto=True) as c:
        for f in BASE: roda_arquivo(c, f)
        c.execute("insert into equipe(email,nome,papel,ativo) values (%s,'Admin Teste','admin',true),(%s,'Equipe Teste','equipe',true),(%s,'Inativo','equipe',false)", (ADMIN, EQUIPE, INATIVO))
        put = lambda t, i, d: c.execute('insert into dados(tabela,id,dados) values (%s,%s,%s)', (t, i, json.dumps(d)))
        put('turmas', 't1', {'faixa': 'Fictícia A', 'cap': '2'})
        put('turmas', 't2', {'faixa': 'Fictícia B', 'cap': '5'})
        put('turmas', 't3', {'faixa': 'Fictícia lotada antiga', 'cap': '1'})
        put('alunos', 'a1', {'nome': 'Aluno Um', 'turma': 't1', 'ativo': 'TRUE', 'valor': '150', 'venc': '2026-12-10', 'dia': '10', 'isento': 'FALSE', 'cobrado': ''})
        put('alunos', 'a2', {'nome': 'Aluno Dois', 'turma': 't2', 'ativo': 'TRUE', 'valor': '120', 'venc': '2026-12-05', 'dia': '5', 'isento': 'FALSE', 'cobrado': ''})
        put('alunos', 'a3', {'nome': 'Aluno Três', 'turma': 't3', 'ativo': 'TRUE', 'valor': '100', 'venc': '2026-12-01'})
        put('alunos', 'a4', {'nome': 'Aluno Quatro', 'turma': 't3', 'ativo': 'TRUE', 'valor': '100', 'venc': '2026-12-01'})  # t3 já acima do limite (dado antigo)
        put('pagamentos', 'p1', {'aluno': 'a1', 'ref': '2026-11-10', 'prox': '2026-12-10', 'valor': '150', 'data': '2026-11-09'})
        c.execute("insert into comprovantes(id,imagem) values ('p1','data:image/jpeg;base64,COMPROVANTE'),('foto_a1','data:image/jpeg;base64,FOTO')")
        put('config', 'valorPadrao', 150)
        put('config', 'pix', 'chave@ficticia.local')
        put('config', 'pixNome', 'ESCOLA FICTICIA')
        put('config', 'diasAntes', 0)
        put('config', 'escola', 'Escola Fictícia')
        put('config', 'msgs', {'antes': 'Oi! Pix: chave@ficticia.local', 'vencido': 'Pix {pix} copia {pixcopia}', 'boasvindas': 'Bem-vindo!'})

def como(c, email):
    """Abre a 'requisição' como o PostgREST: papel + claims só nesta transação."""
    if email is None:
        c.execute('set local role anon'); return
    c.execute('set local role authenticated')
    c.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({'email': email, 'role': 'authenticated'}),))

def tenta(email, sql, args=()):
    """Roda um comando numa transação isolada e desfaz. Retorna ('ok', linhas_afetadas|linhas) ou ('erro', sqlstate, msg)."""
    with conn() as c:
        try:
            como(c, email); cur = c.execute(sql, args)
            r = cur.fetchall() if cur.description else cur.rowcount
            c.rollback(); return ('ok', r)
        except psycopg.Error as e:
            c.rollback(); return ('erro', e.sqlstate, str(e).splitlines()[0])

def upsert_sql(n):
    """Mesmo SQL que o PostgREST gera para sb.from('dados').upsert([...],{onConflict:'tabela,id'})."""
    vals = ','.join(['(%s,%s,%s::jsonb)'] * n)
    return f'insert into dados(tabela,id,dados) values {vals} on conflict (tabela,id) do update set tabela=excluded.tabela,id=excluded.id,dados=excluded.dados'

def linhas(sql, args=()):
    with conn(auto=True) as c:
        return c.execute(sql, args).fetchall()

def aluno(i):
    return linhas("select dados from dados where tabela='alunos' and id=%s", (i,))[0][0]

def fin(i):
    r = linhas("select dados from dados where tabela='alunosFin' and id=%s", (i,))
    return r[0][0] if r else {}

FINK = ['valor', 'venc', 'isento', 'dia', 'cobrado']

UPS_COMP = "insert into comprovantes(id,imagem) values (%s,%s) on conflict (id) do update set imagem=excluded.imagem"

# ------------------------------------------------------------------ permissões
def permissoes_base():
    print('\n== Produção presumida (antes da migração): o que comp_editar e a RLS permitem ==')
    r = tenta(EQUIPE, "select id from comprovantes where id='p1'")
    ok('BASE equipe LÊ comprovante financeiro (problema)', r == ('ok', [('p1',)]), r)
    r = tenta(EQUIPE, "update comprovantes set imagem='trocado' where id='p1'")
    ok('BASE equipe SOBRESCREVE comprovante financeiro via comp_editar (problema)', r == ('ok', 1), r)
    r = tenta(EQUIPE, UPS_COMP, ('p1', 'trocado'))
    ok('BASE equipe sobrescreve comprovante pelo upsert do app (problema)', r == ('ok', 1), r)
    r = tenta(EQUIPE, "insert into comprovantes(id,imagem) values ('p999','x')")
    ok('BASE equipe cria comprovante para qualquer pagamento (problema)', r == ('ok', 1), r)
    r = tenta(EQUIPE, "select id from dados where tabela='pagamentos'")
    ok('BASE equipe LÊ pagamentos (problema)', r == ('ok', [('p1',)]), r)
    r = tenta(EQUIPE, upsert_sql(1), ('pagamentos', 'pX', json.dumps({'aluno': 'a2', 'ref': '2026-12-05'})))
    ok('BASE equipe GRAVA pagamento (problema)', r == ('ok', 1), r)
    r = tenta(EQUIPE, "select dados->>'valor', dados->>'venc', dados->>'isento', dados->>'dia', dados->>'cobrado' from dados where tabela='alunos' and id='a1'")
    ok('BASE equipe LÊ valor/vencimento/isento/dia/cobrança na ficha (problema)', r == ('ok', [('150', '2026-12-10', 'FALSE', '10', '')]), r)
    r = tenta(EQUIPE, "update dados set dados=jsonb_set(dados,'{valor}','\"1\"') where tabela='alunos' and id='a1'")
    ok('BASE equipe altera mensalidade do aluno (problema)', r == ('ok', 1), r)
    r = tenta(EQUIPE, UPS_COMP, ('foto_a1', 'nova'))
    ok('BASE equipe troca foto do aluno (o que comp_editar quis liberar)', r == ('ok', 1), r)
    r = tenta(EQUIPE, "delete from comprovantes where id='p1'")
    ok('BASE equipe não apaga comprovante (comp_apagar só admin)', r == ('ok', 0), r)
    r = tenta(EQUIPE, "select id, dados from dados where tabela='config' and id in ('valorPadrao','pix') order by id")
    ok('BASE equipe LÊ mensalidade padrão e chave Pix (problema)', r == ('ok', [('pix', 'chave@ficticia.local'), ('valorPadrao', 150)]), r)
    r = tenta(EQUIPE, "select dados->>'antes' from dados where tabela='config' and id='msgs'")
    ok('BASE mensagem com a chave Pix escrita, legível pela equipe (problema)', r == ('ok', [('Oi! Pix: chave@ficticia.local',)]), r)

def permissoes_migrada():
    print('\n== Depois da migração ==')
    for quem, rot in [(None, 'anônimo'), (FORA, 'logado sem vínculo'), (INATIVO, 'membro inativo')]:
        r1 = tenta(quem, 'select id from comprovantes'); r2 = tenta(quem, 'select id from dados')
        ok(f'{rot}: não lê comprovantes, fotos nem dados', r1 == ('ok', []) and r2 == ('ok', []), (r1, r2))
        r = tenta(quem, UPS_COMP, ('foto_a1', 'x'))
        ok(f'{rot}: não envia foto', r[0] == 'erro' and r[1] == '42501', r)
    # equipe x comprovante financeiro
    r = tenta(EQUIPE, "select id from comprovantes order by id")
    ok('equipe lê só fotos (não vê comprovante p1)', r == ('ok', [('foto_a1',)]), r)
    r = tenta(EQUIPE, "update comprovantes set imagem='trocado' where id='p1'")
    ok('equipe NÃO altera comprovante financeiro (0 linhas)', r == ('ok', 0), r)
    r = tenta(EQUIPE, UPS_COMP, ('p1', 'trocado'))
    ok('equipe NÃO sobrescreve comprovante pelo upsert', r[0] == 'erro' and r[1] == '42501', r)
    r = tenta(EQUIPE, "insert into comprovantes(id,imagem) values ('p999','x')")
    ok('equipe NÃO cria comprovante financeiro', r[0] == 'erro' and r[1] == '42501', r)
    r = tenta(EQUIPE, "delete from comprovantes where id='p1'")
    ok('equipe NÃO apaga comprovante', r == ('ok', 0), r)
    # equipe x foto (precisa continuar funcionando)
    r = tenta(EQUIPE, UPS_COMP, ('foto_a1', 'nova'))
    ok('equipe TROCA foto de aluno existente (upsert do app)', r == ('ok', 1), r)
    r = tenta(EQUIPE, UPS_COMP, ('foto_a2', 'primeira'))
    ok('equipe ENVIA primeira foto de aluno', r == ('ok', 1), r)
    r = tenta(EQUIPE, "select id from comprovantes where id='foto_a1'")
    ok('equipe LÊ foto de aluno', r == ('ok', [('foto_a1',)]), r)
    # equipe x pagamentos
    r = tenta(EQUIPE, "select id from dados where tabela='pagamentos'")
    ok('equipe NÃO lê pagamentos', r == ('ok', []), r)
    r = tenta(EQUIPE, upsert_sql(1), ('pagamentos', 'pX', json.dumps({'aluno': 'a2', 'ref': '2026-12-05'})))
    ok('equipe NÃO grava pagamento', r[0] == 'erro' and r[1] == '42501', r)
    r = tenta(EQUIPE, "update dados set dados='{}' where tabela='pagamentos'")
    ok('equipe NÃO altera pagamento (0 linhas)', r == ('ok', 0), r)
    r = tenta(EQUIPE, "delete from dados where tabela='pagamentos'")
    ok('equipe NÃO apaga pagamento (0 linhas)', r == ('ok', 0), r)
    # financeiro migrado para alunosFin, sem perda
    ok('migração: financeiro de cada aluno foi para alunosFin igual ao original',
       fin('a1') == {'id': 'a1', 'valor': '150', 'venc': '2026-12-10', 'dia': '10', 'isento': 'FALSE', 'cobrado': ''}
       and fin('a3') == {'id': 'a3', 'valor': '100', 'venc': '2026-12-01'}, (fin('a1'), fin('a3')))
    ok('migração: nenhuma ficha guarda mais campos financeiros',
       linhas("select count(*) from dados where tabela='alunos' and dados ?| array['valor','venc','isento','dia','cobrado']")[0][0] == 0)
    # equipe x leitura do financeiro da ficha (o ponto deste pedido)
    r = tenta(EQUIPE, "select id, dados from dados where tabela='alunos' order by id")
    vaz = r[0] == 'ok' and all(not (set(d) & set(FINK)) for _, d in r[1])
    ok('equipe lê as 4 fichas (cadastro continua)', r[0] == 'ok' and [x[0] for x in r[1]] == ['a1', 'a2', 'a3', 'a4'], r)
    ok('equipe NÃO recebe valor, vencimento, isento, dia nem aviso de cobrança na leitura direta da ficha', vaz, r)
    r = tenta(EQUIPE, "select dados->>'valor', dados->>'venc', dados->>'isento', dados->>'dia', dados->>'cobrado' from dados where tabela='alunos' and id='a1'")
    ok('equipe: consulta explícita aos campos financeiros volta vazia', r == ('ok', [(None, None, None, None, None)]), r)
    r = tenta(EQUIPE, "select id from dados where tabela='alunosFin'")
    ok('equipe NÃO lê alunosFin', r == ('ok', []), r)
    r = tenta(EQUIPE, "select count(*) from dados where dados ?| array['valor','venc','isento','dia','cobrado'] and tabela not in ('turmas','exp','espera','chamadas','config')")
    ok('equipe: nenhuma linha visível de aluno/pagamento com campo financeiro', r == ('ok', [(0,)]), r)
    # equipe x escrita
    r = tenta(EQUIPE, upsert_sql(1), ('alunosFin', 'a1', json.dumps({'id': 'a1', 'valor': '1'})))
    ok('equipe NÃO grava alunosFin', r[0] == 'erro' and r[1] == '42501', r)
    r = tenta(EQUIPE, "update dados set dados='{}' where tabela='alunosFin'")
    ok('equipe NÃO altera alunosFin (0 linhas)', r == ('ok', 0), r)
    with conn() as c:
        como(c, EQUIPE)
        c.execute(upsert_sql(1), ('alunos', 'a1', json.dumps(dict(aluno('a1'), nome='Aluno Um Editado'))))
        d = c.execute("select dados from dados where tabela='alunos' and id='a1'").fetchone()[0]; c.rollback()
    ok('equipe edita ficha (nome) e o financeiro fica intacto', d['nome'] == 'Aluno Um Editado' and fin('a1')['venc'] == '2026-12-10', d)
    r = tenta(EQUIPE, upsert_sql(1), ('alunos', 'a1', json.dumps(dict(aluno('a1'), valor='1', venc='2030-01-01'))))
    ok('ficha com campo financeiro é recusada (app antigo)', r[0] == 'erro' and 'ZUNART_APP_DESATUALIZADO' in r[2], r)
    r = tenta(EQUIPE, upsert_sql(1), ('alunos', 'n1', json.dumps({'nome': 'Novo', 'turma': 't2', 'ativo': 'TRUE', 'valor': '200'})))
    ok('equipe NÃO matricula já definindo mensalidade', r[0] == 'erro' and 'ZUNART_APP_DESATUALIZADO' in r[2], r)
    r = tenta(EQUIPE, upsert_sql(1), ('alunos', 'n1', json.dumps({'nome': 'Novo', 'turma': 't2', 'ativo': 'TRUE'})))
    ok('equipe matricula aluno (só cadastro)', r == ('ok', 1), r)
    with conn() as c:
        como(c, EQUIPE); n = c.execute("delete from dados where tabela='alunos' and id='a4'").rowcount
        c.execute("reset role"); sobra = c.execute("select count(*) from dados where tabela='alunosFin' and id='a4'").fetchone()[0]; c.rollback()
    ok('equipe apaga aluno e o financeiro dele vai junto', n == 1 and sobra == 0, (n, sobra))
    r = tenta(EQUIPE, upsert_sql(1), ('chamadas', 't2_2026-12-14', json.dumps({'turma': 't2', 'data': '2026-12-14', 'presentes': '["a2"]'})))
    ok('equipe continua fazendo chamada', r == ('ok', 1), r)
    # mensalidade padrão e chave Pix
    r = tenta(EQUIPE, "select id from dados where tabela='config' order by id")
    ok('equipe lista config sem valorPadrao e sem pix (mantém as operacionais)', r == ('ok', [('diasAntes',), ('escola',), ('msgs',), ('pixNome',)]), r)
    for i in ('valorPadrao', 'pix'):
        r = tenta(EQUIPE, "select dados from dados where tabela='config' and id=%s", (i,))
        ok(f'equipe pedindo config {i} direto recebe nada', r == ('ok', []), r)
    r = tenta(EQUIPE, "select count(*) from dados where dados::text like '%%chave@ficticia.local%%' or dados::text like '%%\"valorPadrao\"%%'")
    ok('equipe: chave Pix não aparece em nenhuma linha visível (nem nas mensagens)', r == ('ok', [(0,)]), r)
    r = tenta(EQUIPE, "select dados->>'antes', dados->>'vencido' from dados where tabela='config' and id='msgs'")
    ok('equipe lê as mensagens, com a chave trocada por {pix}', r == ('ok', [('Oi! Pix: {pix}', 'Pix {pix} copia {pixcopia}')]), r)
    for i, v in (('valorPadrao', '999'), ('pix', '"outra@x.local"')):
        r = tenta(EQUIPE, upsert_sql(1), ('config', i, v))
        ok(f'equipe NÃO grava config {i} (upsert)', r[0] == 'erro' and r[1] == '42501', r)
        r = tenta(EQUIPE, "update dados set dados=%s::jsonb where tabela='config' and id=%s", (v, i))
        ok(f'equipe NÃO altera config {i} (0 linhas)', r == ('ok', 0), r)
        r = tenta(EQUIPE, "delete from dados where tabela='config' and id=%s", (i,))
        ok(f'equipe NÃO apaga config {i} (0 linhas)', r == ('ok', 0), r)
    for quem, rot in [(None, 'anônimo'), (FORA, 'logado sem vínculo')]:
        r = tenta(quem, "select id from dados where tabela='config'")
        ok(f'{rot}: não lê configuração', r == ('ok', []), r)
    r = tenta(ADMIN, "select id, dados from dados where tabela='config' and id in ('valorPadrao','pix') order by id")
    ok('admin lê mensalidade padrão e chave Pix (valores preservados)', r == ('ok', [('pix', 'chave@ficticia.local'), ('valorPadrao', 150)]), r)
    with conn() as c:
        como(c, ADMIN)
        c.execute(upsert_sql(2), ['config', 'valorPadrao', '175', 'config', 'pix', '"nova@ficticia.local"'])
        d = c.execute("select id, dados from dados where tabela='config' and id in ('valorPadrao','pix') order by id").fetchall(); c.rollback()
    ok('admin altera mensalidade padrão e chave Pix (upsert do app)', d == [('pix', 'nova@ficticia.local'), ('valorPadrao', 175)], d)
    # admin continua com tudo
    r = tenta(ADMIN, "select id from comprovantes order by id")
    ok('admin lê comprovante e foto', r == ('ok', [('foto_a1',), ('p1',)]), r)
    r = tenta(ADMIN, UPS_COMP, ('p1', 'reenviado'))
    ok('admin reenviar anexo (upsert) funciona', r == ('ok', 1), r)
    r = tenta(ADMIN, "delete from comprovantes where id='p1'")
    ok('admin apaga comprovante', r == ('ok', 1), r)
    r = tenta(ADMIN, "select id from dados where tabela='pagamentos'")
    ok('admin lê pagamentos', r == ('ok', [('p1',)]), r)
    r = tenta(ADMIN, "select dados->>'valor', dados->>'venc', dados->>'isento', dados->>'dia', dados->>'cobrado' from dados where tabela='alunosFin' and id='a1'")
    ok('admin VÊ valor, vencimento, isento, dia e aviso de cobrança', r == ('ok', [('150', '2026-12-10', 'FALSE', '10', '')]), r)
    with conn() as c:
        como(c, ADMIN)
        c.execute(upsert_sql(2), ['alunos', 'a1', json.dumps(aluno('a1')), 'alunosFin', 'a1', json.dumps(dict(fin('a1'), valor='170'))])
        d = c.execute("select dados from dados where tabela='alunosFin' and id='a1'").fetchone()[0]; c.rollback()
    ok('admin altera mensalidade (ficha + alunosFin no mesmo envio, como o app)', d['valor'] == '170', d)
    # vaga: regras sequenciais
    r = tenta(ADMIN, upsert_sql(1), ('alunos', 'a3', json.dumps(dict(aluno('a3'), nome='Aluno Três Editado'))))
    ok('editar aluno de turma já acima do limite (dado antigo) continua possível', r == ('ok', 1), r)
    r = tenta(ADMIN, upsert_sql(1), ('alunos', 'a2', json.dumps(dict(aluno('a2'), turma='t3'))))
    ok('trocar para turma lotada é barrado no banco', r[0] == 'erro' and 'ZUNART_TURMA_LOTADA' in r[2], r)
    r = tenta(ADMIN, upsert_sql(1), ('alunos', 'a4', json.dumps(dict(aluno('a4'), ativo='FALSE'))))
    ok('inativar aluno em turma lotada continua possível', r == ('ok', 1), r)

# ------------------------------------------------------------------ corridas
def espera_bloqueio(c_obs, pid, limite=5):
    t0 = time.time()
    while time.time() - t0 < limite:
        w = c_obs.execute('select wait_event_type from pg_stat_activity where pid=%s', (pid,)).fetchone()
        if w and w[0] == 'Lock': return True
        time.sleep(0.05)
    return False

def corrida(email_a, ops_a, email_b, ops_b):
    """A grava e segura a transação; B tenta a mesma coisa em outra conexão.
    Retorna (b_ficou_esperando, resultado_a, resultado_b)."""
    res = {}
    ca, cb, obs = conn(), conn(), conn(auto=True)
    pid_b = cb.info.backend_pid
    try:
        como(ca, email_a); ca.execute(upsert_sql(len(ops_a)), [x for o in ops_a for x in (o[0], o[1], json.dumps(o[2]))])
        def roda_b():
            try:
                como(cb, email_b); cb.execute(upsert_sql(len(ops_b)), [x for o in ops_b for x in (o[0], o[1], json.dumps(o[2]))]); cb.commit(); res['b'] = 'ok'
            except psycopg.Error as e:
                cb.rollback(); res['b'] = ('erro', e.sqlstate, str(e).splitlines()[0])
        tb = threading.Thread(target=roda_b); tb.start()
        esperou = espera_bloqueio(obs, pid_b)
        ca.commit(); res['a'] = 'ok'; tb.join(10)
        return esperou, res.get('a'), res.get('b')
    finally:
        ca.close(); cb.close(); obs.close()

def corrida_livre(fazer, n=20):
    """Duas conexões disparam juntas (barreira), n vezes. Retorna lista de (#sucessos)."""
    out = []
    for i in range(n):
        bar = threading.Barrier(2); res = []
        def um(lado):
            c = conn()
            try:
                como(c, fazer[lado][0]); bar.wait()
                c.execute(upsert_sql(len(fazer[lado][1](i))), [x for o in fazer[lado][1](i) for x in (o[0], o[1], json.dumps(o[2]))]); c.commit(); res.append('ok')
            except psycopg.Error as e:
                c.rollback(); res.append(e.sqlstate)
            finally:
                c.close()
        ts = [threading.Thread(target=um, args=(k,)) for k in (0, 1)]
        [t.start() for t in ts]; [t.join(15) for t in ts]
        out.append(res)
    return out

def baixa(pid, venc_novo, ref='2026-12-10', al='a1'):
    return [('alunos', al, aluno(al)), ('alunosFin', al, dict(fin(al), venc=venc_novo)),
            ('pagamentos', pid, {'aluno': al, 'ref': ref, 'prox': venc_novo, 'valor': '150', 'data': '2026-12-14'})]

def corridas(migrada):
    tag = 'MIGRADA' if migrada else 'BASE'
    print(f'\n== Corridas ({tag}) ==')
    # 1) duas baixas da mesma parcela, dois aparelhos admin com o mesmo estado (venc 10/12)
    ops_a, ops_b = baixa('pA', '2027-01-10'), baixa('pB', '2027-01-10')
    esperou, ra, rb = corrida(ADMIN, ops_a, ADMIN, ops_b)
    pags = linhas("select id from dados where tabela='pagamentos' and dados->>'aluno'='a1' and dados->>'ref'='2026-12-10' order by id")
    if migrada:
        ok('baixa dupla: 2º aparelho fica esperando o 1º no banco', esperou)
        ok('baixa dupla: 2º aparelho recebe erro de parcela já paga', isinstance(rb, tuple) and rb[1] == '23505' and 'dados_pagamento_parcela_uniq' in rb[2], rb)
        ok('baixa dupla: só uma baixa gravada para a parcela', pags == [('pA',)], pags)
        ok('baixa dupla: vencimento avançou uma vez só', fin('a1')['venc'] == '2027-01-10')
        # idempotência: o mesmo aparelho reenviando a mesma baixa (mesmo id) não falha
        with conn() as c:
            como(c, ADMIN); c.execute(upsert_sql(3), [x for o in ops_a for x in (o[0], o[1], json.dumps(o[2]))]); c.commit()
        ok('baixa: reenvio do mesmo pagamento (retry) não duplica nem falha', linhas("select count(*) from dados where tabela='pagamentos' and dados->>'aluno'='a1' and dados->>'ref'='2026-12-10'")[0][0] == 1)
        # próxima parcela normal continua
        with conn() as c:
            como(c, ADMIN); o = baixa('pC', '2027-02-10', ref='2027-01-10'); c.execute(upsert_sql(3), [x for k in o for x in (k[0], k[1], json.dumps(k[2]))]); c.commit()
        ok('baixa da parcela seguinte continua normal', fin('a1')['venc'] == '2027-02-10')
        # estorno libera a parcela de novo
        with conn() as c:
            como(c, ADMIN); c.execute("delete from dados where tabela='pagamentos' and id='pC'"); c.execute(upsert_sql(1), ('alunosFin', 'a1', json.dumps(dict(fin('a1'), venc='2027-01-10')))); c.commit()
        with conn() as c:
            como(c, ADMIN); o = baixa('pD', '2027-02-10', ref='2027-01-10'); c.execute(upsert_sql(3), [x for k in o for x in (k[0], k[1], json.dumps(k[2]))]); c.commit()
        ok('depois de desfazer, a parcela pode ser recebida de novo', linhas("select id from dados where tabela='pagamentos' and dados->>'ref'='2027-01-10'") == [('pD',)])
        livre = corrida_livre({0: (ADMIN, lambda i: [('pagamentos', f'L{i}a', {'aluno': 'a2', 'ref': f'2030-{i+1:02d}-05' if i < 12 else f'2031-{i-11:02d}-05'})]),
                               1: (ADMIN, lambda i: [('pagamentos', f'L{i}b', {'aluno': 'a2', 'ref': f'2030-{i+1:02d}-05' if i < 12 else f'2031-{i-11:02d}-05'})])})
        ok('baixa dupla disparada junto, 20 rodadas: sempre 1 sucesso e 1 recusa', all(sorted(r) == ['23505', 'ok'] for r in livre), livre)
    else:
        ok('BASE baixa dupla: os dois aparelhos gravam (problema)', ra == 'ok' and rb == 'ok', rb)
        ok('BASE baixa dupla: ficam 2 baixas para a mesma parcela (problema)', len(pags) == 2, pags)

    # 2) duas matrículas na última vaga (t1 cap 2, já tem a1): uma pela equipe, outra pelo admin
    vazio = {'turma': 't1', 'ativo': 'TRUE'}
    esperou, ra, rb = corrida(EQUIPE, [('alunos', 'm1', dict(vazio, nome='Matrícula Um'))], ADMIN, [('alunos', 'm2', dict(vazio, nome='Matrícula Dois'))])
    n = linhas("select count(*) from dados where tabela='alunos' and dados->>'turma'='t1' and dados->>'ativo'='TRUE'")[0][0]
    if migrada:
        ok('última vaga: 2ª matrícula espera a 1ª no banco', esperou)
        ok('última vaga: 2ª matrícula recusada com TURMA_LOTADA', isinstance(rb, tuple) and 'ZUNART_TURMA_LOTADA' in rb[2], rb)
        ok('última vaga: turma fica com 2 de 2', n == 2, n)
        livre = corrida_livre({0: (ADMIN, lambda i: [('alunos', f'v{i}a', dict(vazio, turma=f'tv{i}', nome='X'))]),
                               1: (EQUIPE, lambda i: [('alunos', f'v{i}b', dict(vazio, turma=f'tv{i}', nome='Y'))])}) if prepara_turmas_livres() else []
        ok('última vaga disparada junto, 20 rodadas: sempre 1 sucesso e 1 recusa', livre and all(sorted(r) == ['P0001', 'ok'] for r in livre), livre)
    else:
        ok('BASE última vaga: as duas matrículas passam (problema)', ra == 'ok' and rb == 'ok', rb)
        ok('BASE última vaga: turma fica com 3 de 2 (problema)', n == 3, n)

def prepara_turmas_livres():
    with conn(auto=True) as c:
        for i in range(20):
            c.execute('insert into dados(tabela,id,dados) values (%s,%s,%s)', ('turmas', f'tv{i}', json.dumps({'faixa': f'V{i}', 'cap': '1'})))
    return True

def politicas():
    return linhas("select tablename||'.'||policyname||' '||cmd||' using='||coalesce(qual,'-')||' check='||coalesce(with_check,'-') from pg_policies where schemaname='public' and tablename='comprovantes' order by 1")

if __name__ == '__main__':
    prepara()
    print('Políticas de comprovantes na base presumida:'); [print('  ', p[0]) for p in politicas()]
    permissoes_base(); corridas(False)

    prepara()
    with conn(auto=True) as c: roda_arquivo(c, MIG)
    permissoes_migrada(); corridas(True)

    print('\n== Rollback e reaplicação ==')
    with conn(auto=True) as c: roda_arquivo(c, RBK)
    r = tenta(EQUIPE, "select id from comprovantes where id='p1'")
    ok('rollback: volta ao estado presumido (equipe lê comprovante de novo)', r == ('ok', [('p1',)]), r)
    ok('rollback: financeiro volta para dentro da ficha e alunosFin some', aluno('a1').get('venc') and aluno('a1').get('valor') and linhas("select count(*) from dados where tabela='alunosFin'")[0][0] == 0, aluno('a1'))
    r = tenta(EQUIPE, "select id from dados where tabela='config' and id='pix'")
    ok('rollback: equipe volta a ler a config pix (estado presumido)', r == ('ok', [('pix',)]), r)
    ok('rollback: índice e gatilhos removidos', linhas("select count(*) from pg_indexes where indexname='dados_pagamento_parcela_uniq'")[0][0] == 0
       and linhas("select count(*) from pg_trigger where tgname in ('dados_trava_vaga','dados_guarda_financeiro','dados_ficha_sem_financeiro','dados_apaga_fin_do_aluno')")[0][0] == 0)
    # a base agora tem a1 com 2 baixas para 2026-12-10? não: estado migrado não deixou duplicata -> reaplica
    with conn(auto=True) as c: roda_arquivo(c, MIG); roda_arquivo(c, MIG)
    r = tenta(EQUIPE, "select id from comprovantes where id='p1'")
    r2 = tenta(EQUIPE, "select count(*) from dados where tabela='alunos' and dados ?| array['valor','venc','isento','dia','cobrado']")
    r3 = tenta(EQUIPE, "select id from dados where tabela='config' and id in ('pix','valorPadrao')")
    ok('migração reaplicada (2x seguidas) sem erro e protegendo de novo', r == ('ok', []) and r2 == ('ok', [(0,)]) and r3 == ('ok', []), (r, r2, r3))
    # pré-checagem: base com baixa duplicada recusa a migração
    prepara()
    with conn(auto=True) as c:
        c.execute("insert into dados(tabela,id,dados) values ('pagamentos','dup',%s)", (json.dumps({'aluno': 'a1', 'ref': '2026-11-10'}),))
        try:
            roda_arquivo(c, MIG); falhou = None
        except psycopg.Error as e:
            falhou = str(e).splitlines()[0]
    pol = linhas("select count(*) from pg_policies where policyname='comp_ler' and qual like '%%foto%%'")[0][0]
    ok('pré-checagem: com parcela duplicada a migração para e não aplica nada', falhou and 'parcela(s) com mais de uma baixa' in falhou and pol == 0, falhou)

    print(f"\n{R['ok']}/{R['tot']} testes de banco passaram")
    sys.exit(0 if R['ok'] == R['tot'] else 1)
