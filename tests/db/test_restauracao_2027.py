"""Ensaio de backup + restauração com as migrações 20261215→20261218 e dados FICTÍCIOS (banco gerado por test_2027.py).

Usa pg_dump/pg_restore DA MESMA VERSÃO do servidor (confere antes). Falha de ferramenta/ambiente é marcada como
AMBIENTE e não como falha do app.
Uso: PGHOST=/tmp/pgz PGPORT=54329 python3 tests/db/test_restauracao_2027.py   (rode test_2027.py antes)
"""
import os, subprocess, sys
import psycopg
H, P = os.environ.get('PGHOST', '/tmp/pgz'), os.environ.get('PGPORT', '54329')
ORIG, REST = 'zunart_2027', 'zunart_2027_rest'
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RB = [os.path.join(RAIZ, 'supabase', 'rollback', f) for f in ('20261219_correcoes_auditoria.rollback.sql', '20261218_grade_2027_regras.rollback.sql', '20261217_tabela_precos.rollback.sql')]
MIG = [os.path.join(RAIZ, 'supabase', 'migrations', f) for f in ('20261217_tabela_precos.sql', '20261218_grade_2027_regras.sql', '20261219_correcoes_auditoria.sql')]
REC = os.path.join(RAIZ, 'supabase', 'recuperacao', 'recuperar_arquivo.sql')
R = {'ok': 0, 'tot': 0, 'amb': []}
def ok(n, c, x=''):
    R['tot'] += 1; R['ok'] += bool(c); print(('PASSOU ' if c else 'FALHOU ') + n + (f' · {x}' if x and not c else ''))
def q(db, sql):
    with psycopg.connect(host=H, port=P, user='postgres', dbname=db, autocommit=True) as c:
        cur = c.execute(sql); return cur.fetchall() if cur.description else None
TABS = ['dados', 'fin_contratos', 'fin_cobrancas', 'fin_pagamentos', 'fin_alocacoes', 'fin_pausas', 'fin_tabela_precos', 'fin_irmaos', 'fin_extras', 'fin_extra_parcelas', 'fin_extra_movs', 'fin_hist']
def foto(db): return {t: q(db, f'select count(*), md5(coalesce(string_agg(x::text, \'|\' order by x::text), \'\')) from public.{t} x')[0] for t in TABS}

srv = q('postgres', 'show server_version')[0][0].split('.')[0]
# binários parametrizáveis: PG_BIN=/caminho/bin (ou os do PATH); a versão é conferida abaixo
bin_ = os.environ.get('PG_BIN') or next((b for b in (f'/usr/lib/postgresql/{srv}/bin', f'/usr/pgsql-{srv}/bin', f'/opt/homebrew/opt/postgresql@{srv}/bin', f'/usr/local/opt/postgresql@{srv}/bin') if os.path.exists(b + '/pg_dump')), os.path.dirname(__import__('shutil').which('pg_dump') or '/'))
try:
    ver = subprocess.run([f'{bin_}/pg_dump', '--version'], capture_output=True, text=True, check=True).stdout
except Exception as e:
    print('AMBIENTE: pg_dump da versão', srv, 'não encontrado:', e); sys.exit(2)
ok(f'ferramentas da mesma versão do servidor (servidor {srv}; {ver.strip()})', f' {srv}.' in ver)
if not q('postgres', f"select 1 from pg_database where datname='{ORIG}'"):
    print('AMBIENTE: rode tests/db/test_2027.py antes (gera o banco fictício)'); sys.exit(2)
antes = foto(ORIG)
dump = '/tmp/zunart-2027-ensaio.dump'
r = subprocess.run([f'{bin_}/pg_dump', '-h', H, '-p', P, '-U', 'postgres', '-Fc', '-f', dump, ORIG], capture_output=True, text=True)
if r.returncode: print('AMBIENTE: pg_dump falhou:', r.stderr[:300]); sys.exit(2)
q('postgres', f'drop database if exists {REST} with (force)'); q('postgres', f'create database {REST}')
r = subprocess.run([f'{bin_}/pg_restore', '-h', H, '-p', P, '-U', 'postgres', '-d', REST, '--no-owner', dump], capture_output=True, text=True)
erros = [l for l in r.stderr.splitlines() if 'error' in l.lower()]
ok('pg_restore sem erros', not erros, erros[:5])
depois = foto(REST)
ok('todas as tabelas com o mesmo conteúdo (contagem + md5)', antes == depois, {t: (antes[t], depois[t]) for t in TABS if antes[t] != depois[t]})
ok('funções funcionam no banco restaurado (resultado do mês, vencimento em dia útil)', q(REST, "select public.fin_venc('2027-01',10)")[0][0].isoformat() == '2027-01-11')
ok('trava de vagas ativa no restaurado', q(REST, "select count(*) from pg_trigger where tgname='dados_trava_vaga'")[0][0] == 1)
arq0 = q(REST, "select count(*) from pg_namespace where nspname like 'fin_arquivo_%'")[0][0]
with psycopg.connect(host=H, port=P, user='postgres', dbname=REST, autocommit=True) as c:
    for f in RB: c.execute(open(f, encoding='utf-8').read())
pos = foto_rb = {t: q(REST, f'select count(*) from public.{t}')[0][0] for t in ['dados', 'fin_cobrancas', 'fin_pagamentos', 'fin_alocacoes']}
ok('rollback 18→17 no restaurado preserva dados, cobranças e pagamentos', all(pos[t] == antes[t][0] for t in pos), (pos, {t: antes[t][0] for t in pos}))
ok('rollback arquiva receitas extras e tabela de preços (não apaga)', q(REST, "select count(*) from pg_namespace where nspname like 'fin_arquivo_%'")[0][0] == arq0 + 2)
with psycopg.connect(host=H, port=P, user='postgres', dbname=REST, autocommit=True) as c:
    for f in MIG: c.execute(open(f, encoding='utf-8').read())
with psycopg.connect(host=H, port=P, user='postgres', dbname=REST, autocommit=True) as c:
    c.execute(open(REC, encoding='utf-8').read()); rec = c.execute('select public.zunart_recuperar_arquivo()').fetchone()[0]
ok('recuperação explícita: tabelas ativas voltam iguais ao restaurado (contagem + md5)', foto(REST) == depois, {t: (depois[t], foto(REST)[t]) for t in TABS if depois[t] != foto(REST)[t]})
ok('reaplicação 17→19 depois do rollback', q(REST, "select count(*) from pg_proc where proname='fin_resultado_mes'")[0][0] == 1 and q(REST, 'select count(*) from dados')[0][0] == antes['dados'][0])
print(f"\n{R['ok']}/{R['tot']} itens do ensaio de restauração 2027 passaram (PostgreSQL {srv}, local)")
sys.exit(0 if R['ok'] == R['tot'] else 1)
