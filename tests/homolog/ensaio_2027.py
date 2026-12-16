"""Ensaio da TRANSIÇÃO REAL: versão publicada 2026.12.15-5 (commit aa6bcc2) + migração 20261215 → 16/17/18/19 + app 2026.12.16-4.
CHROMIUM (não é iPad físico), Auth + PostgREST + PostgreSQL LOCAIS, dados FICTÍCIOS (tests/homolog/seed.sql). Saídas externas bloqueadas.

Sequência: produção simulada (15 + aa6bcc2) aberta e logada → 16 e 17 com a aba antiga aberta → FALHA PARCIAL na 18 (transação
desfeita) → app novo publicado com o banco parado na 17 (continua funcionando, Receitas Extras desligadas) → aba antiga tenta
gravar o que ficou incompatível (baixa no legado: bloqueada; ficha: continua) → 18 e 19 aplicadas → Atualizar → app novo completo.

Uso: PGHOST=127.0.0.1 PGPORT=54329 SBSTACK=/opt/sbstack python3 tests/homolog/ensaio_2027.py   (ENSAIO_ANTIGA=aa6bcc2 por padrão)
"""
import json, os, re, subprocess, sys, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import homologar as H
import ensaio_troca as E
import psycopg

MIG = {n: os.path.join(H.SB, 'migrations', f) for n, f in (('16', '20261216_financeiro_competencia.sql'), ('17', '20261217_tabela_precos.sql'),
                                                             ('18', '20261218_grade_2027_regras.sql'), ('19', '20261219_correcoes_auditoria.sql'))}
ANTIGA = subprocess.run(['git', '-C', H.RAIZ, 'show', os.environ.get('ENSAIO_ANTIGA', 'aa6bcc2') + ':index.html'], capture_output=True, text=True, check=True).stdout
NOVA = E.NOVA
V = E.V

def tem(obj): return H.sql("select to_regclass(%s) is not null", (obj,))[0][0]

def main():
    from playwright.sync_api import sync_playwright
    F = 'ENSAIO 15-5 → 16-4 (Chromium)'
    ok = lambda perfil, nome, c, x='': H.ok(F, perfil, nome, c, x)
    H.sobe()
    srv = H.TS(('127.0.0.1', H.P_APP), lambda *a, **k: E.App(*a, directory=H.RAIZ, **k)); threading.Thread(target=srv.serve_forever, daemon=True).start()
    UMD = open(f'{H.STACK}/node/node_modules/@supabase/supabase-js/dist/umd/supabase.js', encoding='utf-8').read()
    prod, fora = [], []
    try:
        H.roda_arquivo(H.MIG)   # produção hoje: migração 20261215 aplicada
        with sync_playwright() as pw:
            b = pw.chromium.launch(); ctx = b.new_context(viewport={'width': 1024, 'height': 1366})
            ctx.route(re.compile(r'.*supabase\.co.*'), lambda r: (prod.append(r.request.url), r.abort()))
            ctx.route(re.compile(r'.*cdn\.jsdelivr\.net/npm/@supabase/supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=UMD))
            ctx.route(re.compile(r'.*(asaas|infinitepay|wa\.me|whatsapp|api\.)\S*'), lambda r: (fora.append(r.request.url), r.abort()))
            ctx.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
            ctx.add_init_script(f'window.__SB_KEY_LOCAL={json.dumps(H.SEG["anon"])};')
            p = ctx.new_page(); errs = []; p.on('pageerror', lambda e: errs.append(str(e)))
            ev = lambda js: p.evaluate(js)
            def pronto(): p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000); p.wait_for_timeout(500)
            def ocioso(): p.wait_for_function('typeof pend==="undefined"||pend===0', timeout=15000); p.wait_for_timeout(600)
            def atualiza():
                ev("checaVersao()"); p.wait_for_function("TEM_ATU===true", timeout=8000); p.wait_for_timeout(300)
                ev("typeof closeM==='function'&&closeM()"); p.click('button[onclick="atualizar()"]'); p.wait_for_load_state(); pronto()
            nome_a1 = lambda: H.sql("select dados->>'nome' from dados where tabela='alunos' and id='a1'")[0][0]

            E.SERVIDA['html'] = ANTIGA
            p.goto(f'http://127.0.0.1:{H.P_APP}/'); p.wait_for_selector('form.login')
            p.fill('form.login [name=email]', 'admin@exemplo.test'); p.fill('form.login [name=senha]', H.SENHA['admin@exemplo.test']); p.click('form.login .btn'); pronto()
            ok('admin', f'1. versão publicada ({V(ANTIGA)}) aberta e logada sobre a migração 15', ev('VERSAO') == V(ANTIGA) == '2026.12.15-5' and ev('PAPEL') == 'admin', ev('VERSAO'))

            H.roda_arquivo(MIG['16']); H.roda_arquivo(MIG['17'])
            ok('banco', '2. 16 e 17 aplicadas com a aba antiga aberta', tem('public.fin_cobrancas') and tem('public.fin_tabela_precos'))

            # falha parcial: a 18 cai no meio (erro antes do commit) → nada dela fica
            txt = open(MIG['18'], encoding='utf-8').read(); i = txt.rstrip().rfind('commit;')
            quebrada = txt[:i] + "\nselect 1/0;  -- falha simulada no meio do deploy\n" + txt[i:]
            with psycopg.connect(host=H.PGH, port=H.PGP, user='postgres', dbname=H.DB, autocommit=True) as c:
                try: c.execute(quebrada); falhou = False
                except psycopg.Error: falhou = True
                c.execute('rollback')
            H.sql("notify pgrst, 'reload schema'")
            ok('banco', '3. falha parcial na 18: transação inteira desfeita (sem meia migração)', falhou and not tem('public.fin_extras') and not H.sql("select count(*) from pg_proc where proname='zunart_destrancar'")[0][0])

            # aba antiga: gravação incompatível bloqueada; compatível continua
            p0 = H.sql("select count(*) from dados where tabela='pagamentos'")[0][0]
            ev("A.receber('a1')"); p.wait_for_timeout(300)
            if p.query_selector('#ov [name=valor]') and not p.input_value('#ov [name=valor]'): p.fill('#ov [name=valor]', '150')
            if p.query_selector('#ov .ft .btn:not(.g)'): p.click('#ov .ft .btn:not(.g)')
            p.wait_for_timeout(2500); ocioso()
            ok('admin', '4. aba antiga: baixa no formato legado é bloqueada pelo banco (sem pagamento novo)', H.sql("select count(*) from dados where tabela='pagamentos'")[0][0] == p0)
            n0 = nome_a1()
            ev("typeof closeM==='function'&&closeM()"); ev("A.editAluno('a1')"); p.wait_for_timeout(300); p.fill('#ov [name=nome]', 'Nome Aba Antiga 2027'); p.click('#ov .ft .btn:not(.g)'); p.wait_for_timeout(1500); ocioso()
            ok('admin', '5. aba antiga: a ficha da 15-5 grava o financeiro legado junto → recusada inteira, banco sem meia gravação, pede para atualizar',
               nome_a1() == n0 and ('versão antiga' in p.inner_text('body') or 'atualiz' in p.inner_text('body').lower()), nome_a1())

            # app novo publicado com o banco parado na 17
            E.SERVIDA['html'] = NOVA; atualiza()
            ok('admin', f'6. app novo ({V(NOVA)}) carrega com o banco parado na 17, logado', ev('VERSAO') == V(NOVA) and ev('PAPEL') == 'admin')
            ev("location.hash='financeiro'"); p.wait_for_timeout(400); ev("A.setTab&&A.setTab('fin','extras')"); p.wait_for_timeout(600)
            ok('admin', '7. sem a 18: Receitas Extras aparecem como desligadas (sem erro)', 'ainda não publicadas' in p.inner_text('main') or 'financeiro novo' in p.inner_text('main'))

            H.roda_arquivo(MIG['18']); H.roda_arquivo(MIG['19'])
            ok('banco', '8. 18 e 19 aplicadas depois da falha', tem('public.fin_extras') and H.sql("select count(*) from pg_proc where proname='zunart_retorno_previa'")[0][0] == 1)
            p.goto(f'http://127.0.0.1:{H.P_APP}/'); pronto()
            ok('admin', '9. reabrir: versão nova com financeiro completo', ev('VERSAO') == V(NOVA) and ev('FIN2') is True)
            ev("A.editAluno('a1')"); p.wait_for_timeout(300); p.fill('#ov [name=nome]', 'Nome Versao 16-4'); p.click('#ov .ft .btn:not(.g)'); ocioso()
            ok('admin', '10. versão nova grava a ficha depois de 16–19', nome_a1() == 'Nome Versao 16-4')
            r = H.sql("select count(*) from fin_cobrancas where tipo='rematricula'")[0][0]
            ok('banco', '11. nenhuma cobrança de rematrícula existe ou é criada na transição', r == 0)
            ok('-', '12. sem erros de JS (fora os recusados pelo banco)', not [e for e in errs if 'ZUNART_' not in e], errs)
            b.close()
    finally:
        srv.shutdown(); H.desce()
    ok('-', 'nenhuma requisição ao Supabase de produção, Asaas, InfinitePay ou WhatsApp', not prod and not fora, (prod, fora))
    ap = sum(1 for r in H.R if r[3]); print(f'\n{ap}/{len(H.R)} itens do ensaio 15-5 → 16-4 passaram (Chromium, não iPad)')
    return 0 if ap == len(H.R) else 1

if __name__ == '__main__':
    sys.exit(main())
