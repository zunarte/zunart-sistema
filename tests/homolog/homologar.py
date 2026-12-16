"""Homologação LOCAL da Zunart pela API real: Supabase Auth v2.177.0 + PostgREST 12.2.3 + Postgres 16.

Tudo escuta só em 127.0.0.1. Banco descartável `zunart_homolog`. Dados e contas fictícios.
Segredos (JWT secret, senhas) são gerados a cada execução, ficam só em memória/arquivo fora do repo
e NÃO são impressos. O navegador bloqueia qualquer requisição a *.supabase.co.

Uso:
  PGHOST=127.0.0.1 PGPORT=54329 SBSTACK=/opt/sbstack python3 tests/homolog/homologar.py
"""
import base64, hashlib, hmac, http.server, json, os, re, secrets, socketserver, subprocess, sys, threading, time
import urllib.request, urllib.error
import psycopg

def clk(p, sel='#ov .ft .btn:not(.g)'):
    """Clica em Salvar; se abriu a REVISÃO FINAL da matrícula (2026.12.16-4), confirma (mesmo fluxo de quem usa o app)."""
    p.click(sel)
    if p.query_selector('#ov .revFinal'): p.click(sel)

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AQUI = os.path.dirname(os.path.abspath(__file__))
SB = os.path.join(RAIZ, 'supabase')
MIG = os.path.join(SB, 'migrations', '20261215_financeiro_restrito_e_travas.sql')
RBK = os.path.join(SB, 'rollback', '20261215_financeiro_restrito_e_travas.rollback.sql')
STACK = os.environ.get('SBSTACK', '/opt/sbstack')
PGH, PGP, DB = os.environ.get('PGHOST', '127.0.0.1'), os.environ.get('PGPORT', '54329'), 'zunart_homolog'
LOOP = '127.0.0.1'
P_REST, P_AUTH, P_GW, P_APP = 54331, 54332, 54330, 54333
GW = f'http://{LOOP}:{P_GW}'
PROD_HOST = 'sdqnclhpxkymdkkkuaqa.supabase.co'
CHAVE_ANTIGA, CHAVE_NOVA = 'chave.homolog@ficticia.test', 'nova.homolog@ficticia.test'
FIN = ['valor', 'venc', 'isento', 'dia', 'cobrado']
SEG = {'jwt': secrets.token_urlsafe(48)}
SENHA = {e: secrets.token_urlsafe(18) for e in ('admin@exemplo.test', 'admin2@exemplo.test', 'equipe@exemplo.test', 'fora@exemplo.test', 'inativo@exemplo.test')}
PROCS = []
R = []
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # nunca usa o proxy de saída

def ok(fase, perfil, nome, cond, extra=''):
    R.append((fase, perfil, nome, bool(cond)))
    print(('PASSOU ' if cond else 'FALHOU ') + f'[{fase}] [{perfil}] {nome}' + (f' · {str(extra)[:300]}' if extra and not cond else ''), flush=True)

# ----------------------------------------------------------------- utilidades
def b64(b): return base64.urlsafe_b64encode(b).rstrip(b'=').decode()
def jwt(payload):
    h = b64(json.dumps({'alg': 'HS256', 'typ': 'JWT'}).encode()); p = b64(json.dumps(payload).encode())
    s = b64(hmac.new(SEG['jwt'].encode(), f'{h}.{p}'.encode(), hashlib.sha256).digest()); return f'{h}.{p}.{s}'

def sql(q, args=None, db=DB, auto=True):
    with psycopg.connect(host=PGH, port=PGP, user='postgres', dbname=db, autocommit=auto) as c:
        cur = c.execute(q, args or None)
        return cur.fetchall() if cur.description else cur.rowcount

def roda_arquivo(caminho):
    with psycopg.connect(host=PGH, port=PGP, user='postgres', dbname=DB, autocommit=True) as c:
        c.execute(open(caminho, encoding='utf-8').read())
    sql("notify pgrst, 'reload schema'")

def chama(met, url, token=None, corpo=None, cab=None):
    assert url.startswith(f'http://{LOOP}:'), 'destino fora do 127.0.0.1'
    h = {'apikey': SEG['anon'], 'Content-Type': 'application/json'}
    if token: h['Authorization'] = 'Bearer ' + token
    h.update(cab or {})
    req = urllib.request.Request(url, method=met, headers=h, data=None if corpo is None else json.dumps(corpo).encode())
    try:
        with OPENER.open(req, timeout=20) as r:
            t = r.read().decode(); return r.status, (json.loads(t) if t else None)
    except urllib.error.HTTPError as e:
        t = e.read().decode()
        try: return e.code, json.loads(t)
        except Exception: return e.code, t

REST = f'{GW}/rest/v1'
def get(tok, q): return chama('GET', f'{REST}/{q}', tok)
def upsert(tok, tabela, linhas, conflito='tabela,id'):
    return chama('POST', f'{REST}/{tabela}?on_conflict={conflito}', tok, linhas, {'Prefer': 'resolution=merge-duplicates,return=minimal'})
def patch(tok, q, corpo): return chama('PATCH', f'{REST}/{q}', tok, corpo, {'Prefer': 'return=representation'})
def delete(tok, q): return chama('DELETE', f'{REST}/{q}', tok, None, {'Prefer': 'return=representation'})
def linha(t, i, d): return {'tabela': t, 'id': i, 'dados': d}

def login(email):
    s, r = chama('POST', f'{GW}/auth/v1/token?grant_type=password', None, {'email': email, 'password': SENHA[email]})
    assert s == 200, f'login {email}: {s} {r}'
    return r['access_token']

# ----------------------------------------------------------------- gateway (faz o papel do Kong: /rest/v1 e /auth/v1)
class GWH(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def cors(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'apikey,authorization,content-type,x-client-info,prefer,range,accept-profile,content-profile,x-supabase-api-version,x-upsert')
        self.send_header('Access-Control-Allow-Methods', 'GET,POST,PATCH,PUT,DELETE,OPTIONS,HEAD')
        self.send_header('Access-Control-Expose-Headers', 'content-range,x-total-count')
    def do_OPTIONS(self): self.send_response(204); self.cors(); self.end_headers()
    def fwd(self):
        if self.path.startswith('/rest/v1'): alvo = f'http://{LOOP}:{P_REST}' + self.path[len('/rest/v1'):]
        elif self.path.startswith('/auth/v1'): alvo = f'http://{LOOP}:{P_AUTH}' + self.path[len('/auth/v1'):]
        else: self.send_response(404); self.cors(); self.end_headers(); return
        n = int(self.headers.get('Content-Length') or 0); corpo = self.rfile.read(n) if n else None
        cab = {k: v for k, v in self.headers.items() if k.lower() not in ('host', 'content-length', 'connection', 'origin', 'referer')}
        req = urllib.request.Request(alvo, data=corpo, method=self.command, headers=cab)
        try: r = OPENER.open(req, timeout=30); st, hs, b = r.status, r.headers, r.read()
        except urllib.error.HTTPError as e: st, hs, b = e.code, e.headers, e.read()
        self.send_response(st); self.cors()
        for k, v in hs.items():
            if k.lower() in ('content-type', 'content-range', 'preference-applied', 'location'): self.send_header(k, v)
        self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = do_HEAD = fwd
class TS(socketserver.ThreadingMixIn, http.server.HTTPServer): daemon_threads = True

# ----------------------------------------------------------------- subir / descer
def espera(url, nome, seg=40):
    t0 = time.time()
    while time.time() - t0 < seg:
        try:
            OPENER.open(url, timeout=2); return
        except urllib.error.HTTPError: return
        except Exception: time.sleep(0.3)
    raise RuntimeError(f'{nome} não respondeu')

def prepara_banco():
    sql(f'drop database if exists {DB} with (force)', db='postgres'); sql(f'create database {DB}', db='postgres')
    env = dict(os.environ, GOTRUE_DB_DRIVER='postgres', GOTRUE_DB_NAMESPACE='auth',
               GOTRUE_DB_DATABASE_URL=f'postgres://postgres@{LOOP}:{PGP}/{DB}?sslmode=disable&search_path=auth',
               GOTRUE_JWT_SECRET=SEG['jwt'], GOTRUE_SITE_URL=f'http://{LOOP}:{P_APP}', API_EXTERNAL_URL=f'http://{LOOP}:{P_AUTH}')
    sql("create schema if not exists auth")
    m = subprocess.run([f'{STACK}/bin/auth', 'migrate'], cwd=f'{STACK}/bin', env=env, capture_output=True, text=True, timeout=120)
    assert m.returncode == 0, m.stderr[-800:]
    with psycopg.connect(host=PGH, port=PGP, user='postgres', dbname=DB, autocommit=True) as c:
        for f in (os.path.join(AQUI, 'roles_api.sql'), os.path.join(SB, 'base-local', '01_schema.sql'),
                  os.path.join(SB, 'base-local', '02_deltas_producao_presumidos.sql'), os.path.join(AQUI, 'seed.sql')):
            c.execute(open(f, encoding='utf-8').read())

def sobe():
    SEG['anon'] = jwt({'role': 'anon', 'iss': 'supabase-local', 'iat': int(time.time()), 'exp': int(time.time()) + 7200})
    SEG['service'] = jwt({'role': 'service_role', 'iss': 'supabase-local', 'iat': int(time.time()), 'exp': int(time.time()) + 7200})
    prepara_banco()
    env_r = dict(os.environ, PGRST_DB_URI=f'postgres://authenticator@{LOOP}:{PGP}/{DB}', PGRST_DB_SCHEMAS='public',
                 PGRST_DB_ANON_ROLE='anon', PGRST_JWT_SECRET=SEG['jwt'], PGRST_SERVER_HOST=LOOP, PGRST_SERVER_PORT=str(P_REST),
                 PGRST_LOG_LEVEL='error')
    env_a = dict(os.environ, GOTRUE_API_HOST=LOOP, PORT=str(P_AUTH), API_EXTERNAL_URL=f'http://{LOOP}:{P_AUTH}',
                 GOTRUE_DB_DRIVER='postgres', GOTRUE_DB_NAMESPACE='auth',
                 GOTRUE_DB_DATABASE_URL=f'postgres://postgres@{LOOP}:{PGP}/{DB}?sslmode=disable&search_path=auth',
                 GOTRUE_SITE_URL=f'http://{LOOP}:{P_APP}', GOTRUE_URI_ALLOW_LIST=f'http://{LOOP}:{P_APP}',
                 GOTRUE_JWT_SECRET=SEG['jwt'], GOTRUE_JWT_EXP='3600', GOTRUE_JWT_AUD='authenticated',
                 GOTRUE_JWT_ADMIN_ROLES='service_role', GOTRUE_JWT_DEFAULT_GROUP_NAME='authenticated',
                 GOTRUE_DISABLE_SIGNUP='true', GOTRUE_EXTERNAL_EMAIL_ENABLED='true', GOTRUE_MAILER_AUTOCONFIRM='true',
                 GOTRUE_RATE_LIMIT_TOKEN_REFRESH='1000', GOTRUE_RATE_LIMIT_VERIFY='1000', GOTRUE_LOG_LEVEL='error')
    for k in ('HTTPS_PROXY', 'HTTP_PROXY', 'https_proxy', 'http_proxy'):
        env_r.pop(k, None); env_a.pop(k, None)
    PROCS.append(subprocess.Popen([f'{STACK}/bin/postgrest'], env=env_r, stdout=open('/tmp/zh-postgrest.log', 'w'), stderr=subprocess.STDOUT))
    PROCS.append(subprocess.Popen([f'{STACK}/bin/auth', 'serve'], cwd=f'{STACK}/bin', env=env_a, stdout=open('/tmp/zh-auth.log', 'w'), stderr=subprocess.STDOUT))
    gw = TS((LOOP, P_GW), GWH); threading.Thread(target=gw.serve_forever, daemon=True).start(); PROCS.append(gw)
    espera(f'http://{LOOP}:{P_REST}/', 'PostgREST'); espera(f'http://{LOOP}:{P_AUTH}/health', 'Auth')
    for email, senha in SENHA.items():
        s, r = chama('POST', f'{GW}/auth/v1/admin/users', SEG['service'], {'email': email, 'password': senha, 'email_confirm': True})
        assert s in (200, 201), f'criar usuário fictício: {s} {r}'
    sql("insert into public.equipe(email,nome,papel,ativo) values ('admin2@exemplo.test','Admin 2 Homolog','admin',true)")
    portas = escutas()
    alvo = {P_REST, P_AUTH, P_GW, int(PGP)}
    achadas = [(ip, pt) for ip, pt in portas if pt in alvo]
    ok('ambiente', '-', 'Postgres, PostgREST, Auth e gateway escutando só em 127.0.0.1', {pt for _, pt in achadas} == alvo and all(ip == '127.0.0.1' for ip, _ in achadas), achadas)

def escutas():
    """Sockets TCP em escuta (lidos de /proc/net/tcp e tcp6, sem precisar de ss/netstat)."""
    out = []
    for f in ('/proc/net/tcp', '/proc/net/tcp6'):
        try: ls = open(f).read().splitlines()[1:]
        except OSError: continue
        for l in ls:
            c = l.split(); loc, st = c[1], c[3]
            if st != '0A': continue
            h, pt = loc.split(':')
            if len(h) == 8: ip = '.'.join(str(int(h[i:i+2], 16)) for i in (6, 4, 2, 0))
            else: ip = 'ipv6:' + h
            out.append((ip, int(pt, 16)))
    return out

def desce():
    for p in PROCS:
        try:
            if hasattr(p, 'shutdown'): p.shutdown()
            else: p.terminate(); p.wait(10)
        except Exception: pass

# ----------------------------------------------------------------- testes pela API
def tokens():
    return {'anônimo': SEG['anon'], 'sem vínculo': login('fora@exemplo.test'), 'inativo': login('inativo@exemplo.test'),
            'equipe': login('equipe@exemplo.test'), 'admin': login('admin@exemplo.test')}

def api_base(T):
    f = 'BASE (produção presumida)'
    s, r = get(T['equipe'], 'dados?tabela=eq.config&id=in.(pix,valorPadrao)&select=id')
    ok(f, 'equipe', 'LÊ pix e valorPadrao (problema a corrigir)', s == 200 and len(r) == 2, r)
    s, r = get(T['equipe'], 'dados?tabela=eq.alunos&id=eq.a1&select=dados')
    ok(f, 'equipe', 'LÊ valor/vencimento na ficha (problema)', s == 200 and r and r[0]['dados'].get('valor') == '150', r)
    s, r = get(T['equipe'], 'comprovantes?id=eq.p1&select=id')
    ok(f, 'equipe', 'LÊ comprovante financeiro (problema)', s == 200 and len(r) == 1, r)
    s, r = chama('PATCH', f'{REST}/comprovantes?id=eq.p1', T['equipe'], {'imagem': 'x'}, {'Prefer': 'return=representation'})
    ok(f, 'equipe', 'SOBRESCREVE comprovante via comp_editar (problema)', s == 200 and len(r) == 1, (s, r))
    sql("update comprovantes set imagem='data:image/jpeg;base64,COMPROVANTE_FICTICIO' where id='p1'")

def corrida(toks, tabela_linhas):
    res = [None, None]; bar = threading.Barrier(2)
    def um(i):
        bar.wait(); res[i] = upsert(toks[i], 'dados', tabela_linhas[i])
    ts = [threading.Thread(target=um, args=(i,)) for i in (0, 1)]; [t.start() for t in ts]; [t.join(30) for t in ts]
    return res

def api_corridas(fase, migrada):
    A, B = login('admin@exemplo.test'), login('admin2@exemplo.test')
    E = login('equipe@exemplo.test')
    # baixa dupla: mesma parcela, cada sessão com seu id de pagamento (como dois iPads)
    rodadas = 10 if migrada else 1
    res_b = []
    for i in range(rodadas):
        ref = f'2030-{i+1:02d}-20'; prox = f'2030-{i+2:02d}-20'
        sql("update dados set dados = dados || jsonb_build_object('venc', %s::text) where tabela = %s and id='a3'", (ref, 'alunosFin' if migrada else 'alunos'))
        if migrada:
            ficha = sql("select dados from dados where tabela='alunos' and id='a3'")[0][0]; fin = sql("select dados from dados where tabela='alunosFin' and id='a3'")[0][0]
            mk = lambda pid: [linha('alunos', 'a3', ficha), linha('alunosFin', 'a3', dict(fin, venc=prox)), linha('pagamentos', pid, {'id': pid, 'aluno': 'a3', 'ref': ref, 'prox': prox, 'valor': '200', 'data': '2026-12-15', 'forma': 'Pix'})]
        else:
            ficha = sql("select dados from dados where tabela='alunos' and id='a3'")[0][0]
            mk = lambda pid: [linha('alunos', 'a3', dict(ficha, venc=prox)), linha('pagamentos', pid, {'id': pid, 'aluno': 'a3', 'ref': ref, 'prox': prox, 'valor': '200', 'data': '2026-12-15', 'forma': 'Pix'})]
        r = corrida([A, B], [mk(f'hA{i}'), mk(f'hB{i}')])
        n = sql("select count(*) from dados where tabela='pagamentos' and dados->>'aluno'='a3' and dados->>'ref'=%s", (ref,))[0][0]
        venc = sql(f"select dados->>'venc' from dados where tabela=%s and id='a3'", ('alunosFin' if migrada else 'alunos',))[0][0]
        res_b.append((sorted(x[0] for x in r), n, venc, prox))
    if migrada:
        ok(fase, 'admin×admin', f'baixa dupla pela API, {rodadas} rodadas: sempre 201 + 409', all(x[0] == [201, 409] for x in res_b), res_b)
        ok(fase, 'admin×admin', 'estado final: 1 baixa por parcela e vencimento avançado 1 vez', all(x[1] == 1 and x[2] == x[3] for x in res_b), res_b)
    else:
        ok(fase, 'admin×admin', 'baixa dupla: as duas gravam (problema)', res_b[0][0] == [201, 201] and res_b[0][1] == 2, res_b)
    # matrícula na última vaga: equipe e admin ao mesmo tempo
    res_m = []
    for i in range(rodadas):
        tid = f'hv{fase[:4]}{i}'
        sql("insert into dados(tabela,id,dados) values ('turmas',%s,%s)", (tid, json.dumps({'id': tid, 'faixa': 'Vaga teste', 'dias': 'Sex', 'hora': '08:00', 'cap': '1', 'ano': '2027'})))
        mk = lambda aid: [linha('alunos', aid, {'id': aid, 'nome': 'Corrida ' + aid, 'turma': tid, 'ativo': 'TRUE', 'desde': '2026-12-15'})]
        r = corrida([E, A], [mk(f'{tid}e'), mk(f'{tid}a')])
        n = sql("select count(*) from dados where tabela='alunos' and dados->>'turma'=%s", (tid,))[0][0]
        res_m.append((sorted(x[0] for x in r), n, [x[1].get('message', '')[:40] if isinstance(x[1], dict) else '' for x in r]))
    if migrada:
        ok(fase, 'equipe×admin', f'última vaga pela API, {rodadas} rodadas: sempre 201 + recusa TURMA_LOTADA', all(x[0] == [201, 400] and any('ZUNART_TURMA_LOTADA' in m for m in x[2]) for x in res_m), res_m)
        ok(fase, 'equipe×admin', 'estado final: turma com 1 de 1', all(x[1] == 1 for x in res_m), res_m)
    else:
        ok(fase, 'equipe×admin', 'última vaga: as duas entram (problema)', res_m[0][0] == [201, 201] and res_m[0][1] == 2, res_m)

def limpa_base():
    """Remove o que a fase BASE criou de propósito (duplicatas), para a pré-checagem da migração passar."""
    sql("delete from dados where tabela='pagamentos' and id like 'h%'")
    sql("delete from dados where (tabela='alunos' and id like 'hv%') or (tabela='turmas' and id like 'hv%')")
    sql("update dados set dados = dados || '{\"venc\":\"2026-12-20\"}' where tabela='alunos' and id='a3'")

def api_migrada(fase, T):
    sem = ['anônimo', 'sem vínculo', 'inativo']
    for p in sem:
        tk = T[p]; neg = (401, 403)
        s1, r1 = get(tk, 'dados?select=tabela,id'); s2, r2 = get(tk, 'comprovantes?select=id'); s3, r3 = get(tk, 'equipe?select=email')
        ok(fase, p, 'não lê dados, config, comprovantes, fotos nem equipe', (s1, r1, s2, r2, s3, r3) == (200, [], 200, [], 200, []) or (s1 in neg and s2 in neg), (s1, r1, s2, r2, s3, r3))
        s, r = upsert(tk, 'dados', [linha('chamadas', 'x_2026-12-15', {'turma': 't2'})])
        s2, r2 = upsert(tk, 'comprovantes', [{'id': 'foto_a2', 'imagem': 'data:image/jpeg;base64,X'}], 'id')
        s3, r3 = upsert(tk, 'dados', [linha('config', 'pix', 'x@x.test')])
        ok(fase, p, 'não grava dados, foto nem config', s in neg and s2 in neg and s3 in neg, (s, s2, s3))
        s, r = patch(tk, 'dados?tabela=eq.alunos', {'dados': {}}); s2, r2 = delete(tk, 'dados?tabela=eq.alunos')
        ok(fase, p, 'não altera nem apaga fichas', (s in neg or r == []) and (s2 in neg or r2 == []), (s, r, s2, r2))

    E = T['equipe']
    s, r = get(E, 'dados?tabela=eq.config&select=id&order=id')
    ids = [x['id'] for x in r] if s == 200 else r
    ok(fase, 'equipe', 'lista config sem pix e sem valorPadrao', s == 200 and 'pix' not in ids and 'valorPadrao' not in ids, ids)
    ok(fase, 'equipe', 'config operacional continua legível (msgs, escola, diasAntes, pixNome)', s == 200 and all(k in ids for k in ('msgs', 'escola', 'diasAntes', 'pixNome')), ids)
    for i in ('pix', 'valorPadrao'):
        s, r = get(E, f'dados?tabela=eq.config&id=eq.{i}')
        ok(fase, 'equipe', f'GET config {i} por id: nada', s == 200 and r == [], (s, r))
        s, r = upsert(E, 'dados', [linha('config', i, 'x@x.test' if i == 'pix' else 999)])
        ok(fase, 'equipe', f'criar/sobrescrever {i}: recusado', s == 403, (s, r))
        s, r = patch(E, f'dados?tabela=eq.config&id=eq.{i}', {'dados': 1})
        ok(fase, 'equipe', f'alterar {i}: 0 linhas', s == 200 and r == [], (s, r))
        s, r = delete(E, f'dados?tabela=eq.config&id=eq.{i}')
        ok(fase, 'equipe', f'excluir {i}: 0 linhas', s == 200 and r == [], (s, r))
    s, r = upsert(E, 'dados', [linha('config', 'novaCfg', 1)])
    ok(fase, 'equipe', 'criar config nova: recusado', s == 403, (s, r))
    ok(fase, 'banco', 'pix e valorPadrao intactos após tentativas da equipe',
       sql("select id, dados::text from dados where tabela='config' and id in ('pix','valorPadrao') order by id") in
       ([('pix', f'"{CHAVE_ANTIGA}"'), ('valorPadrao', '150')], [('pix', f'"{CHAVE_NOVA}"'), ('valorPadrao', '180')]))
    s, r = get(E, 'dados?tabela=eq.config&id=eq.msgs&select=dados')
    ok(fase, 'equipe', 'template lido pela equipe sem a chave Pix escrita (virou {pix})', s == 200 and r and CHAVE_ANTIGA not in json.dumps(r) and '{pix}' in r[0]['dados']['antes'], r)
    s, r = get(E, 'dados?select=dados')
    txt = json.dumps(r)
    ok(fase, 'equipe', 'nenhuma resposta da API traz a chave Pix', s == 200 and CHAVE_ANTIGA not in txt and CHAVE_NOVA not in txt)
    # ficha e anexos
    s, r = get(E, 'dados?tabela=eq.alunos&select=id,dados')
    ok(fase, 'equipe', 'lê as fichas', s == 200 and {'a1', 'a2', 'a3'} <= {x['id'] for x in r}, r)
    ok(fase, 'equipe', 'ficha sem valor, vencimento, isento, dia e aviso de cobrança', s == 200 and all(not set(x['dados']) & set(FIN) for x in r), [x['dados'] for x in r][:2])
    for q, nome in (('dados?tabela=eq.alunosFin', 'alunosFin'), ('dados?tabela=eq.pagamentos', 'pagamentos'), ('comprovantes?id=eq.p1', 'comprovante financeiro')):
        s, r = get(E, q); ok(fase, 'equipe', f'não lê {nome}', s == 200 and r == [], (s, r))
    s, r = get(E, 'comprovantes?select=id'); ok(fase, 'equipe', 'vê só fotos de aluno', s == 200 and all(x['id'].startswith('foto_') for x in r) and r, r)
    s, r = chama('PATCH', f'{REST}/comprovantes?id=eq.p1', E, {'imagem': 'x'}, {'Prefer': 'return=representation'})
    ok(fase, 'equipe', 'não altera comprovante financeiro', s == 200 and r == [], (s, r))
    s, r = upsert(E, 'comprovantes', [{'id': 'p1', 'imagem': 'x'}], 'id'); ok(fase, 'equipe', 'não sobrescreve comprovante financeiro (upsert)', s == 403, (s, r))
    for t, d in (('alunosFin', {'id': 'a1', 'valor': '1'}), ('pagamentos', {'id': 'px', 'aluno': 'a1', 'ref': '2031-01-01'})):
        s, r = upsert(E, 'dados', [linha(t, 'a1' if t == 'alunosFin' else 'px', d)]); ok(fase, 'equipe', f'não grava {t}', s == 403, (s, r))
    s, r = upsert(E, 'dados', [linha('alunos', 'h_novo', {'id': 'h_novo', 'nome': 'Novo Homolog', 'turma': 't2', 'ativo': 'TRUE', 'desde': '2026-12-15'})])
    ok(fase, 'equipe', 'cadastro de aluno', s in (200, 201) and sql("select count(*) from dados where tabela='alunos' and id='h_novo'")[0][0] == 1, (s, r))
    ficha = sql("select dados from dados where tabela='alunos' and id='a1'")[0][0]
    s, r = upsert(E, 'dados', [linha('alunos', 'a1', dict(ficha, nome='Ana Ficticia Editada'))])
    ok(fase, 'equipe', 'edição operacional da ficha', s in (200, 201) and sql("select dados->>'nome' from dados where tabela='alunos' and id='a1'")[0][0] == 'Ana Ficticia Editada', (s, r))
    s, r = upsert(E, 'dados', [linha('alunos', 'a1', dict(ficha, valor='1'))])
    ok(fase, 'equipe', 'ficha com campo financeiro: recusada (APP_DESATUALIZADO)', s == 400 and 'ZUNART_APP_DESATUALIZADO' in json.dumps(r), (s, r))
    s, r = upsert(E, 'dados', [linha('chamadas', 't2_2026-12-15', {'id': 't2_2026-12-15', 'turma': 't2', 'data': '2026-12-15', 'presentes': '["a2"]', 'ausentes': '[]'})])
    ok(fase, 'equipe', 'chamada', s in (200, 201) and sql("select atualizado_por from dados where tabela='chamadas' and id='t2_2026-12-15'") == [('equipe@exemplo.test',)], (s, r))
    s, r = upsert(E, 'comprovantes', [{'id': 'foto_a2', 'imagem': 'data:image/jpeg;base64,FOTO_NOVA'}], 'id')
    s2, r2 = upsert(E, 'comprovantes', [{'id': 'foto_a1', 'imagem': 'data:image/jpeg;base64,FOTO_TROCADA'}], 'id')
    ok(fase, 'equipe', 'envio e troca de foto', s in (200, 201) and s2 in (200, 201) and sql("select imagem from comprovantes where id='foto_a2'")[0][0].endswith('FOTO_NOVA') and sql("select imagem from comprovantes where id='foto_a1'")[0][0].endswith('FOTO_TROCADA'), (s, r, s2, r2))
    # admin
    A = T['admin']
    s, r = get(A, 'dados?tabela=eq.config&id=in.(pix,valorPadrao)&select=id,dados&order=id')
    ok(fase, 'admin', 'lê pix e valorPadrao', s == 200 and len(r) == 2, r)
    s, r = get(A, 'dados?tabela=eq.alunosFin&id=eq.a1&select=dados')
    ok(fase, 'admin', 'lê ficha financeira (alunosFin)', s == 200 and r and all(k in r[0]['dados'] for k in ('valor', 'venc', 'dia', 'isento', 'cobrado')), r)
    s, r = get(A, 'comprovantes?id=eq.p1&select=imagem'); ok(fase, 'admin', 'lê comprovante financeiro', s == 200 and len(r) == 1, r)
    s, r = get(A, 'dados?tabela=eq.pagamentos&select=id'); ok(fase, 'admin', 'lê pagamentos', s == 200 and r, r)

def api_admin_altera(fase, T):
    A = T['admin']
    s, r = upsert(A, 'dados', [linha('config', 'valorPadrao', 180), linha('config', 'pix', CHAVE_NOVA)])
    s2, r2 = get(A, 'dados?tabela=eq.config&id=in.(pix,valorPadrao)&select=id,dados&order=id')
    ok(fase, 'admin', 'altera valorPadrao e pix pela API', s in (200, 201) and r2 == [{'id': 'pix', 'dados': CHAVE_NOVA}, {'id': 'valorPadrao', 'dados': 180}], (s, r2))
    s, r = get(T['equipe'], 'dados?tabela=eq.config&id=in.(pix,valorPadrao)')
    ok(fase, 'equipe', 'continua sem ver os valores novos', s == 200 and r == [], r)

def api_rollback(fase, T):
    E = T['equipe']
    s, r = get(E, 'dados?tabela=eq.config&id=eq.pix&select=id'); ok(fase, 'equipe', 'após rollback volta a ler pix (estado presumido)', s == 200 and len(r) == 1, r)
    s, r = get(E, 'dados?tabela=eq.alunos&id=eq.a1&select=dados'); ok(fase, 'equipe', 'após rollback o financeiro volta para a ficha', s == 200 and r and 'venc' in r[0]['dados'], r)
    s, r = get(E, 'dados?tabela=eq.config&id=eq.msgs&select=dados')
    ok(fase, 'equipe', 'após rollback o template continua com {pix} (não volta o texto literal)', s == 200 and '{pix}' in r[0]['dados']['antes'] and CHAVE_ANTIGA not in json.dumps(r), r)
    ok(fase, 'banco', 'após rollback não sobra alunosFin', sql("select count(*) from dados where tabela='alunosFin'")[0][0] == 0)

# ----------------------------------------------------------------- navegador (app servido localmente)
def app_html():
    s = open(os.path.join(RAIZ, 'index.html'), encoding='utf-8').read()
    s2 = re.sub(r"const SB_URL='[^']*';", f"const SB_URL='{GW}';", s, count=1)
    s2 = re.sub(r"const SB_KEY='[^']*';", "const SB_KEY=window.__SB_KEY_LOCAL;", s2, count=1)   # chave entra em tempo de execução
    assert s2 != s and GW in s2
    return s2.replace("const USA_SB=/^https:\\/\\//.test(SB_URL)&&SB_KEY.length>20;", "const USA_SB=true;")

class AppH(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.split('?')[0] in ('/', '/index.html'):
            b = app_html().encode(); self.send_response(200); self.send_header('Content-Type', 'text/html; charset=utf-8'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
        else:
            super().do_GET()

def navegador():
    from playwright.sync_api import sync_playwright
    srv = TS((LOOP, P_APP), lambda *a, **k: AppH(*a, directory=RAIZ, **k)); threading.Thread(target=srv.serve_forever, daemon=True).start()
    UMD = open(f'{STACK}/node/node_modules/@supabase/supabase-js/dist/umd/supabase.js', encoding='utf-8').read()
    prod_hits = []
    fase = 'NAVEGADOR (API real)'
    def abre(pw, email):
        b = pw.chromium.launch(); ctx = b.new_context(viewport={'width': 1280, 'height': 900})
        p = ctx.new_page(); errs = []; p.on('pageerror', lambda e: errs.append(str(e)))
        ctx.route(re.compile(r'.*supabase\.co.*'), lambda r: (prod_hits.append(r.request.url), r.abort()))
        ctx.route(re.compile(r'.*cdn\.jsdelivr\.net/npm/@supabase/supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=UMD))
        ctx.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
        p.add_init_script(f'window.__SB_KEY_LOCAL={json.dumps(SEG["anon"])};')
        p.goto(f'http://{LOOP}:{P_APP}/'); p.wait_for_selector('form.login', timeout=15000)
        p.fill('form.login [name=email]', email); p.fill('form.login [name=senha]', SENHA[email]); p.click('form.login .btn')
        p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000); p.wait_for_timeout(300)
        return b, p, errs
    ev = lambda p, js: p.evaluate(js)
    def espera_salvo(p):
        p.wait_for_function('typeof pend!=="undefined"&&pend===0', timeout=15000); p.wait_for_timeout(300)
    with sync_playwright() as pw:
        sql("delete from dados where tabela='chamadas' and dados->>'turma'='t2'")  # a chamada de hoje será feita pelo app
        b, p, errs = abre(pw, 'equipe@exemplo.test')
        ok(fase, 'equipe', 'login pelo Auth local e app carregado', ev(p, 'PAPEL') == 'equipe')
        tudo = ev(p, "JSON.stringify({c:S.config,a:S.alunos,s:SNAP.config,m:Object.keys(S.config.msgs).map(k=>msgAluno(S.alunos[0],k))})")
        ok(fase, 'equipe', 'app sem pix/valorPadrao, sem financeiro da ficha e mensagens sem a chave',
           ev(p, "!('pix' in S.config)&&!('valorPadrao' in S.config)&&S.alunos.every(a=>!a.venc&&a.valor==null)") and CHAVE_ANTIGA not in tudo and CHAVE_NOVA not in tudo)
        ev(p, "A.novoAluno('t2')"); p.wait_for_timeout(300)
        p.fill('#ov [name=nome]', 'Matricula Navegador'); p.select_option('#ov [name=turma]', 't2'); p.fill('#ov [name=tel]', '(11) 94444-4444')
        clk(p); espera_salvo(p)
        ok(fase, 'equipe', 'cadastro pelo app grava no banco', sql("select count(*) from dados where tabela='alunos' and dados->>'nome'='Matricula Navegador' and not dados ?| array['valor','venc','isento','dia','cobrado']")[0][0] == 1)
        ev(p, "closeM()"); ev(p, "A.editAluno('a3')"); p.wait_for_timeout(300); p.fill('#ov [name=nome]', 'Carla Editada Navegador'); clk(p); espera_salvo(p)
        ok(fase, 'equipe', 'edição operacional pelo app', sql("select dados->>'nome' from dados where tabela='alunos' and id='a3'")[0][0] == 'Carla Editada Navegador'
           and sql("select dados->>'valor' from dados where tabela='alunosFin' and id='a3'")[0][0] == '200')
        ev(p, "closeM()"); ev(p, "A.chamada('t2')"); p.wait_for_timeout(300)
        p.click('#ov #chTodos')  # 2026-12-16: chamada nova começa sem registro; "Restantes presentes" equivale ao antigo "todos presentes"
        clk(p); espera_salvo(p)
        ch = sql("select id, atualizado_por from dados where tabela='chamadas' and dados->>'turma'='t2'")
        ok(fase, 'equipe', 'chamada pelo app', len(ch) == 1 and ch[0][1] == 'equipe@exemplo.test', (ch, ev(p, "document.querySelector('#ov')?.innerText?.slice(0,300)")))
        ev(p, "closeM()"); ev(p, "A.verAluno('a2')"); p.wait_for_timeout(500)
        jpg = '/tmp/zh-foto-ficticia.jpg'
        subprocess.run(['python3', '-c', f"from PIL import Image; Image.new('RGB',(64,64),(200,120,40)).save('{jpg}')"], check=True)
        subprocess.run(['python3', '-c', f"from PIL import Image; Image.new('RGB',(320,240),(200,120,40)).save('{jpg}')"], check=True)
        # 2026-12-16: escolher foto na ficha abre o editor (recorte/zoom/girar); salvar envia 512px + miniatura 96px
        p.set_input_files('#fotoInput', jpg); p.wait_for_selector('#feGal', state='attached', timeout=8000); p.set_input_files('#feGal', jpg)
        p.wait_for_selector('#feOk:not([disabled])', timeout=8000); p.click('#feOk'); p.wait_for_function("FOTOS&&FOTOS['a2']", timeout=15000); espera_salvo(p)
        ok(fase, 'equipe', 'envio de foto pelo app', sql("select left(imagem,15) from comprovantes where id='foto_a2'") == [('data:image/jpeg',)])
        ok(fase, 'equipe', 'miniatura da foto gravada (privada, só equipe autenticada)', sql("select left(imagem,15) from comprovantes where id='foto_mini_a2'") == [('data:image/jpeg',)])
        ok(fase, 'equipe', 'sem erros de JS', not errs, errs)
        b.close()

        b, p, errs = abre(pw, 'admin@exemplo.test')
        ok(fase, 'admin', 'login e leitura de pix/valorPadrao no app', ev(p, 'S.config.pix') == CHAVE_NOVA and ev(p, 'S.config.valorPadrao') == 180)
        p.evaluate("location.hash='ajustes'"); p.wait_for_selector('#cfg'); p.fill('#cfg [name=valorPadrao]', '190'); p.fill('#cfg [name=pix]', 'ajuste.homolog@ficticia.test')
        p.click('#cfg button:has-text("Salvar ajustes")'); espera_salvo(p)
        ok(fase, 'admin', 'altera mensalidade padrão e chave Pix pelo app', sql("select id, dados::text from dados where tabela='config' and id in ('pix','valorPadrao') order by id") == [('pix', '"ajuste.homolog@ficticia.test"'), ('valorPadrao', '190')])
        p.evaluate("location.hash='inicio'"); p.wait_for_timeout(300)
        ev(p, "A.receber('a2')"); p.wait_for_timeout(300)
        ok(fase, 'admin', 'aluno sem preço próprio usa o padrão no Recebi', p.input_value('#ov [name=valor]') == '190,00', p.input_value('#ov [name=valor]'))
        p.click('#btnQR'); p.wait_for_timeout(300)
        pl = ev(p, 'pixPayload(190)')
        ok(fase, 'admin', 'QR Pix e copia e cola com a chave fictícia atualizada', p.query_selector('#qrInline svg') is not None and 'ajuste.homolog@ficticia.test' in pl and 'br.gov.bcb.pix' in pl)
        m = ev(p, "msgAluno(S.alunos.find(a=>a.id==='a2'),'vencido')")
        ok(fase, 'admin', 'mensagem de cobrança preenche {pix} e {pixcopia}', 'ajuste.homolog@ficticia.test' in m and 'br.gov.bcb.pix' in m)
        clk(p); espera_salvo(p)
        ok(fase, 'admin', 'baixa pelo app: pagamento + alunosFin no banco, ficha sem financeiro',
           sql("select count(*) from dados where tabela='pagamentos' and dados->>'aluno'='a2' and dados->>'ref'='2026-12-15'")[0][0] == 1
           and sql("select dados->>'venc' from dados where tabela='alunosFin' and id='a2'")[0][0] == '2027-01-15'
           and sql("select dados ?| array['valor','venc','isento','dia','cobrado'] from dados where tabela='alunos' and id='a2'")[0][0] is False)
        img = ev(p, "call('getComp','p1')")
        ok(fase, 'admin', 'acessa comprovante pelo app', str(img).startswith('data:image/jpeg'))
        ok(fase, 'admin', 'sem erros de JS', not errs, errs)
        b.close()
    srv.shutdown()
    ok(fase, '-', f'nenhuma requisição ao Supabase de produção ({PROD_HOST})', not prod_hits, prod_hits)

# ----------------------------------------------------------------- roteiro
if __name__ == '__main__':
    try:
        sobe()
        T = tokens()
        api_base(T); api_corridas('BASE (produção presumida)', False); limpa_base()

        roda_arquivo(MIG)
        F = 'MIGRADA'
        api_migrada(F, tokens()); api_corridas(F, True)

        roda_arquivo(RBK)
        api_rollback('ROLLBACK', tokens())

        roda_arquivo(MIG)
        F2 = 'REAPLICADA'
        T = tokens(); api_migrada(F2, T); api_admin_altera(F2, T)
        navegador()
        print('\nEstado final do banco local: migração aplicada (corrigido).')
    finally:
        desce()
    ap = sum(1 for r in R if r[3]); print(f'\n{ap}/{len(R)} testes de homologação (API HTTP + Auth local) passaram')
    sys.exit(0 if ap == len(R) else 1)
