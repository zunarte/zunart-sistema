"""Teste de restauração com dados FICTÍCIOS.

Origem: banco `zunart_homolog` (homologação local, já migrada) no cluster A (127.0.0.1:54329).
Backup: pg_dump completo (formato custom) + papéis (pg_dumpall --roles-only).
Destino: cluster B NOVO e descartável (/tmp/pgr, 127.0.0.1:54339), banco `zunart_restaurado`.
Depois sobe PostgREST + Auth apontando para B (segredo JWT novo) e testa equipe/admin pela API.
Senhas novas são definidas pela API de administração do Auth; nada é impresso.

Uso: SBSTACK=/opt/sbstack python3 tests/homolog/restauracao.py
"""
import json, os, secrets, shutil, subprocess, sys, threading, time
import psycopg
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import homologar as H

BIN = '/usr/lib/postgresql/16/bin'
A = {'port': '54329', 'db': 'zunart_homolog'}
B = {'port': '54339', 'db': 'zunart_restaurado', 'dir': '/tmp/pgr'}
TMP = '/tmp/zunart-restore'
R = []
def ok(nome, cond, extra=''):
    R.append((nome, bool(cond))); print(('PASSOU ' if cond else 'FALHOU ') + nome + (f' · {str(extra)[:300]}' if extra and not cond else ''), flush=True)

def q(lado, sql, db=None):
    with psycopg.connect(host='127.0.0.1', port=lado['port'], user='postgres', dbname=db or lado['db'], autocommit=True) as c:
        return c.execute(sql).fetchall()

def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode: raise RuntimeError(f'{cmd[0]}: {r.stderr[-500:]}')
    return r

FOTOGRAFIA = {
    'dados por tabela': "select tabela, count(*), md5(string_agg(id || dados::text, '|' order by id)) from public.dados group by 1 order by 1",
    'comprovantes (inclui fotos)': "select count(*), count(*) filter (where id like 'foto\\_%'), md5(string_agg(id || imagem, '|' order by id)) from public.comprovantes",
    'equipe (vínculos)': "select count(*), md5(string_agg(email || papel || ativo, '|' order by email)) from public.equipe",
    'contas do Auth': "select count(*), md5(string_agg(email || coalesce(encrypted_password,''), '|' order by email)) from auth.users",
    'identidades do Auth': "select count(*) from auth.identities",
    'log': "select count(*) from public.log",
    'políticas': "select count(*), md5(string_agg(tablename || policyname || cmd || coalesce(qual,'') || coalesce(with_check,''), '|' order by tablename, policyname)) from pg_policies where schemaname = 'public'",
    'funções public': "select count(*), md5(string_agg(pg_get_functiondef(p.oid), '|' order by p.proname)) from pg_proc p join pg_namespace n on n.oid = p.pronamespace where n.nspname = 'public'",
    'gatilhos': "select count(*), md5(string_agg(pg_get_triggerdef(oid), '|' order by tgname)) from pg_trigger where not tgisinternal and tgrelid = 'public.dados'::regclass",
    'índices public': "select count(*), md5(string_agg(indexdef, '|' order by indexname)) from pg_indexes where schemaname = 'public'",
    'RLS ligado': "select string_agg(relname || '=' || relrowsecurity, ',' order by relname) from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public' and relkind = 'r'",
    'grants anon/authenticated': "select count(*) from information_schema.role_table_grants where table_schema = 'public' and grantee in ('anon','authenticated')",
}

def main():
    shutil.rmtree(TMP, ignore_errors=True); os.makedirs(TMP)
    antes = {k: q(A, v) for k, v in FOTOGRAFIA.items()}
    t0 = time.time()
    run([f'{BIN}/pg_dump', '-h', '127.0.0.1', '-p', A['port'], '-U', 'postgres', '-Fc', '-f', f'{TMP}/homolog.dump', A['db']])
    run([f'{BIN}/pg_dumpall', '-h', '127.0.0.1', '-p', A['port'], '-U', 'postgres', '--roles-only', '-f', f'{TMP}/papeis.sql'])
    t_dump = time.time() - t0
    tam = os.path.getsize(f'{TMP}/homolog.dump')
    # cluster B novo
    subprocess.run(['su', 'postgres', '-c', f'{BIN}/pg_ctl -D {B["dir"]}/data -m immediate stop'], capture_output=True)
    shutil.rmtree(B['dir'], ignore_errors=True); os.makedirs(B['dir']); shutil.chown(B['dir'], 'postgres'); shutil.chown(TMP, 'postgres')
    for f in os.listdir(TMP): shutil.chown(f'{TMP}/{f}', 'postgres')
    run(['su', 'postgres', '-c', f'{BIN}/initdb -D {B["dir"]}/data -U postgres --auth=trust -E UTF8'])
    run(['su', 'postgres', '-c', f'{BIN}/pg_ctl -D {B["dir"]}/data -o "-p {B["port"]} -k {B["dir"]} -c listen_addresses=127.0.0.1" -l {B["dir"]}/pg.log start'])
    time.sleep(1.5)
    t1 = time.time()
    subprocess.run([f'{BIN}/psql', '-h', '127.0.0.1', '-p', B['port'], '-U', 'postgres', '-d', 'postgres', '-q', '-f', f'{TMP}/papeis.sql'], capture_output=True, text=True)
    run([f'{BIN}/createdb', '-h', '127.0.0.1', '-p', B['port'], '-U', 'postgres', B['db']])
    run([f'{BIN}/pg_restore', '-h', '127.0.0.1', '-p', B['port'], '-U', 'postgres', '-d', B['db'], '--exit-on-error', f'{TMP}/homolog.dump'])
    t_rest = time.time() - t1
    print(f'backup: {tam/1024:.0f} KB em {t_dump:.1f}s · restauração: {t_rest:.1f}s')
    depois = {k: q(B, v) for k, v in FOTOGRAFIA.items()}
    for k in FOTOGRAFIA:
        ok(f'restaurado igual à origem: {k}', antes[k] == depois[k], (antes[k], depois[k]))
    ok('restauração em cluster separado (porta e pasta diferentes)', q(B, 'show port') == [('54339',)] and q(B, 'show data_directory')[0][0].startswith('/tmp/pgr'))

    # acessos pela API sobre o banco restaurado
    H.PGP, H.DB = B['port'], B['db']
    H.P_REST, H.P_AUTH, H.P_GW = 54341, 54342, 54340
    H.GW = f'http://127.0.0.1:{H.P_GW}'; H.REST = f'{H.GW}/rest/v1'
    H.SEG['jwt'] = secrets.token_urlsafe(48)
    H.SEG['anon'] = H.jwt({'role': 'anon', 'iat': int(time.time()), 'exp': int(time.time()) + 3600})
    H.SEG['service'] = H.jwt({'role': 'service_role', 'iat': int(time.time()), 'exp': int(time.time()) + 3600})
    env_r = {k: v for k, v in os.environ.items() if 'proxy' not in k.lower()}
    env_r.update(PGRST_DB_URI=f'postgres://authenticator@127.0.0.1:{B["port"]}/{B["db"]}', PGRST_DB_SCHEMAS='public', PGRST_DB_ANON_ROLE='anon',
                 PGRST_JWT_SECRET=H.SEG['jwt'], PGRST_SERVER_HOST='127.0.0.1', PGRST_SERVER_PORT=str(H.P_REST), PGRST_LOG_LEVEL='error')
    env_a = {k: v for k, v in os.environ.items() if 'proxy' not in k.lower()}
    env_a.update(GOTRUE_API_HOST='127.0.0.1', PORT=str(H.P_AUTH), API_EXTERNAL_URL=f'http://127.0.0.1:{H.P_AUTH}', GOTRUE_DB_DRIVER='postgres',
                 GOTRUE_DB_NAMESPACE='auth', GOTRUE_DB_DATABASE_URL=f'postgres://postgres@127.0.0.1:{B["port"]}/{B["db"]}?sslmode=disable&search_path=auth',
                 GOTRUE_SITE_URL='http://127.0.0.1:54333', GOTRUE_JWT_SECRET=H.SEG['jwt'], GOTRUE_JWT_EXP='3600', GOTRUE_JWT_AUD='authenticated',
                 GOTRUE_JWT_ADMIN_ROLES='service_role', GOTRUE_JWT_DEFAULT_GROUP_NAME='authenticated', GOTRUE_DISABLE_SIGNUP='true',
                 GOTRUE_EXTERNAL_EMAIL_ENABLED='true', GOTRUE_MAILER_AUTOCONFIRM='true', GOTRUE_LOG_LEVEL='error')
    procs = [subprocess.Popen([f'{H.STACK}/bin/postgrest'], env=env_r, stdout=open('/tmp/zr-postgrest.log', 'w'), stderr=subprocess.STDOUT),
             subprocess.Popen([f'{H.STACK}/bin/auth', 'serve'], cwd=f'{H.STACK}/bin', env=env_a, stdout=open('/tmp/zr-auth.log', 'w'), stderr=subprocess.STDOUT)]
    gw = H.TS(('127.0.0.1', H.P_GW), H.GWH); threading.Thread(target=gw.serve_forever, daemon=True).start()
    try:
        H.espera(f'http://127.0.0.1:{H.P_REST}/', 'PostgREST'); H.espera(f'http://127.0.0.1:{H.P_AUTH}/health', 'Auth')
        ids = dict(q(B, "select email, id::text from auth.users"))
        for e in ('admin@exemplo.test', 'equipe@exemplo.test', 'fora@exemplo.test'):
            H.SENHA[e] = secrets.token_urlsafe(18)
            s, r = H.chama('PUT', f'{H.GW}/auth/v1/admin/users/{ids[e]}', H.SEG['service'], {'password': H.SENHA[e]})
            assert s == 200, (s, r)
        ok('contas restauradas entram pelo Auth (login com token novo)', all(H.login(e) for e in ('admin@exemplo.test', 'equipe@exemplo.test')))
        E, Ad, F = H.login('equipe@exemplo.test'), H.login('admin@exemplo.test'), H.login('fora@exemplo.test')
        s, r = H.get(E, 'dados?tabela=eq.config&select=id'); ids_cfg = [x['id'] for x in r]
        ok('equipe (restaurado): config sem pix/valorPadrao, com msgs', s == 200 and 'pix' not in ids_cfg and 'valorPadrao' not in ids_cfg and 'msgs' in ids_cfg, ids_cfg)
        s, r = H.get(E, 'dados?tabela=eq.alunos&select=dados')
        ok('equipe (restaurado): fichas sem campos financeiros', s == 200 and r and all(not set(x['dados']) & set(H.FIN) for x in r))
        for qq, nome in (('dados?tabela=eq.alunosFin', 'alunosFin'), ('dados?tabela=eq.pagamentos', 'pagamentos'), ('comprovantes?id=eq.p1', 'comprovante financeiro')):
            s, r = H.get(E, qq); ok(f'equipe (restaurado): não lê {nome}', s == 200 and r == [], r)
        n_fotos = q(A, "select count(*) from public.comprovantes where id like 'foto\\_%'")[0][0]
        s, r = H.get(E, 'comprovantes?id=like.foto_*&select=id'); ok(f'equipe (restaurado): lê as {n_fotos} foto(s) da origem', s == 200 and len(r) == n_fotos and n_fotos >= 1, (n_fotos, r))
        s, r = H.upsert(E, 'dados', [H.linha('chamadas', 'rest_2026-12-15', {'id': 'rest_2026-12-15', 'turma': 't2', 'data': '2026-12-15'})])
        ok('equipe (restaurado): grava chamada', s in (200, 201), (s, r))
        s, r = H.get(Ad, 'dados?tabela=eq.config&id=in.(pix,valorPadrao)&select=id'); ok('admin (restaurado): lê pix e valorPadrao', s == 200 and len(r) == 2, r)
        s, r = H.get(Ad, 'dados?tabela=eq.alunosFin&select=id'); ok('admin (restaurado): lê alunosFin', s == 200 and len(r) >= 3, r)
        s, r = H.get(Ad, 'comprovantes?id=eq.p1&select=imagem'); ok('admin (restaurado): lê comprovante financeiro', s == 200 and len(r) == 1, r)
        s, r = H.get(F, 'dados?select=id'); ok('sem vínculo (restaurado): não lê nada', s == 200 and r == [], r)
        r1, r2 = H.corrida([Ad, H.login('admin@exemplo.test')], [[H.linha('pagamentos', 'rA', {'id': 'rA', 'aluno': 'a1', 'ref': '2035-01-10'})], [H.linha('pagamentos', 'rB', {'id': 'rB', 'aluno': 'a1', 'ref': '2035-01-10'})]])
        ok('trava de baixa dupla ativa no restaurado', sorted([r1[0], r2[0]]) == [201, 409], (r1, r2))
    finally:
        gw.shutdown()
        for p in procs: p.terminate(); p.wait(10)
        subprocess.run(['su', 'postgres', '-c', f'{BIN}/pg_ctl -D {B["dir"]}/data -m fast stop'], capture_output=True)
        shutil.rmtree(B['dir'], ignore_errors=True)
    print(f'\nbackup restaurado: pg_dump de {A["db"]} (fictício) · {tam/1024:.0f} KB · dump {t_dump:.1f}s · restauração {t_rest:.1f}s')
    ap = sum(1 for x in R if x[1]); print(f'{ap}/{len(R)} testes de restauração passaram')
    return 0 if ap == len(R) else 1

if __name__ == '__main__':
    sys.exit(main())
