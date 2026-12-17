"""Asaas vinculado, ponta a ponta LOCAL: app (Chromium) → Edge Function asaas-cobrar rodando em Node → PostgREST/Auth/Postgres
locais → Asaas SIMULADO → webhook → baixa no banco. Nenhuma chamada ao Asaas, InfinitePay ou Supabase de produção.
Uso: PGHOST=127.0.0.1 PGPORT=54329 SBSTACK=/opt/sbstack python3 tests/homolog/asaas_app.py
"""
import json, os, re, subprocess, sys, threading, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import homologar as H
from precos_app import MIG as MIG19, clk
MIG = MIG19 + [os.path.join(H.SB, 'migrations', '20261220_asaas_vinculo.sql')]
FASE = 'ASAAS'
P_FN = 54390
def ok(perfil, nome, cond, extra=''): H.ok(FASE, perfil, nome, cond, extra)
sql = H.sql
def post(u, d): return json.loads(urllib.request.urlopen(urllib.request.Request(u, data=json.dumps(d).encode(), headers={'Content-Type': 'application/json'}), timeout=20).read())

def main():
    from playwright.sync_api import sync_playwright
    fn = subprocess.Popen(['node', os.path.join(H.RAIZ, 'tests/asaas/servidor_local.mjs'), str(P_FN), f'{H.GW}/rest/v1', H.SEG['service'], H.SEG['anon']], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    time.sleep(1.5)
    srv = H.TS((H.LOOP, H.P_APP), lambda *a, **k: H.AppH(*a, directory=H.RAIZ, **k)); threading.Thread(target=srv.serve_forever, daemon=True).start()
    UMD = open(f'{H.STACK}/node/node_modules/@supabase/supabase-js/dist/umd/supabase.js', encoding='utf-8').read()
    externos = []
    try:
        # fixture: cobrança aberta de R$ 149,00 com responsável SEM CPF
        rid = sql("insert into fin_responsaveis (nome, tel) values ('Mãe Asaas Fictícia', '(35) 99999-1234') returning id")[0][0]
        cid = sql("insert into fin_cobrancas (tipo, aluno_id, responsavel_id, competencia, vencimento, valor_original_centavos) values ('mensalidade','a1',%s,'2027-02','2027-02-10',14900) returning id", (rid,))[0][0]
        with sync_playwright() as pw:
            b = pw.chromium.launch(); ctx = b.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
            p = ctx.new_page(); errs = []; p.on('pageerror', lambda e: errs.append(str(e)))
            ctx.route(re.compile(r'.*(supabase\.co|asaas\.com|infinitepay|wa\.me).*'), lambda r: (externos.append(r.request.url), r.abort()))
            ctx.route(re.compile(r'.*cdn\.jsdelivr\.net/npm/@supabase/supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=UMD))
            ctx.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
            def fn_local(route):   # /functions/v1/asaas-cobrar → função rodando em Node
                rq = route.request
                if rq.method == 'OPTIONS': route.fulfill(status=200, headers={'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': '*', 'Access-Control-Allow-Methods': 'POST, OPTIONS'}, body='ok'); return
                req = urllib.request.Request(f'http://127.0.0.1:{P_FN}/', data=rq.post_data_buffer, method='POST', headers={'Content-Type': 'application/json', 'Authorization': rq.headers.get('authorization', '')})
                try: r = urllib.request.urlopen(req, timeout=20); st, body = r.status, r.read()
                except urllib.error.HTTPError as e: st, body = e.code, e.read()
                route.fulfill(status=st, headers={'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*'}, body=body)
            ctx.route(re.compile(r'.*/functions/v1/asaas-cobrar.*'), fn_local)
            p.add_init_script(f'window.__SB_KEY_LOCAL={json.dumps(H.SEG["anon"])};')
            p.goto(f'http://{H.LOOP}:{H.P_APP}/'); p.wait_for_selector('form.login', timeout=15000)
            p.fill('form.login [name=email]', 'admin@exemplo.test'); p.fill('form.login [name=senha]', H.SENHA['admin@exemplo.test']); p.click('form.login .btn')
            p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000); p.wait_for_timeout(800)
            ev = lambda js: p.evaluate(js); tx = lambda sel='#ov': p.inner_text(sel).replace('\xa0', ' ')
            ok('admin', 'Asaas desligado por padrão: sem botão "Asaas" nas cobranças', ev('ASA.ligado()') is False)
            ev("location.hash='ajustes'"); p.wait_for_timeout(800)
            ok('admin', 'Ajustes mostra o card Asaas (sandbox) com os 3 interruptores desligados', 'sandbox' in tx('#cardAsaas') and p.locator('#cardAsaas input[type=checkbox]:checked').count() == 0)
            p.locator('#cardAsaas input[type=checkbox]').nth(1).check(); p.wait_for_timeout(1200)
            ok('admin', 'ligar "gerar links" antes da baixa automática é recusado (com aviso)', sql("select (valor->>'emissao')::boolean from fin_config where chave='integracao'")[0][0] is False)
            p.locator('#cardAsaas input[type=checkbox]').nth(0).check(); p.wait_for_timeout(1200)
            p.locator('#cardAsaas input[type=checkbox]').nth(1).check(); p.wait_for_timeout(1500)
            ok('admin', 'liga baixa automática + links; cobrança automática continua desligada', sql("select valor->>'ativo', valor->>'emissao', valor->>'cobranca_auto' from fin_config where chave='integracao'")[0] == ('true', 'true', 'false'))
            p.screenshot(path='/tmp/zunart-asaas-ajustes.png', full_page=True)
            ev("FIN.carrega().then(render)"); p.wait_for_timeout(1500)
            ok('admin', 'com links ligados, a cobrança ganha o botão "Asaas"', ev('ASA.ligado()') is True)
            ev(f"A.finAsaas('{cid}')"); p.wait_for_timeout(500)
            ok('admin', 'modal: Pix/boleto R$ 149,00 e cartão R$ 156,50 (inclui a taxa)', 'R$ 149,00' in tx() and 'R$ 156,50' in tx(), tx()[:400])
            p.click('#ov .ft .btn:not(.g)'); p.wait_for_timeout(2500)
            ok('admin', 'responsável sem CPF: pede o CPF (o Asaas exige) e não gera nada', p.locator('#ov [name=cpf]').count() == 1 and sql("select count(*) from fin_asaas_links")[0][0] == 0)
            p.fill('#ov [name=cpf]', '123'); p.click('#ov .ft .btn:not(.g)'); p.wait_for_timeout(1000)
            ok('admin', 'CPF inválido recusado na tela', sql("select documento from fin_responsaveis where id=%s", (rid,))[0][0] is None)
            p.fill('#ov [name=cpf]', '123.456.789-09'); p.click('#ov .ft .btn:not(.g)'); p.wait_for_timeout(3000)
            ok('admin', 'com CPF: link gerado e mostrado com Copiar e WhatsApp', 'sandbox.asaas.com/i/' in tx() and 'Copiar mensagem' in tx() and 'WhatsApp' in tx(), tx()[:500])
            ok('banco', 'CPF salvo no responsável, cliente criado no Asaas (simulado), 1 link ativo de R$ 149,00',
               sql("select documento, asaas_customer_id is not null from fin_responsaveis where id=%s", (rid,))[0] == ('12345678909', True)
               and sql("select forma, valor_centavos, status from fin_asaas_links") == [('pix_boleto', 14900, 'ativo')])
            p.click('#ov .ft .btn:not(.g)'); p.wait_for_timeout(2500)
            ok('admin', 'tocar Gerar de novo: o MESMO link (nada novo no Asaas)', '(o mesmo de antes)' in tx() and len(json.loads(urllib.request.urlopen(f'http://127.0.0.1:{P_FN}/estado').read())['cobrancas']) == 1)
            p.select_option('#ov [name=forma]', 'cartao'); p.click('#ov .ft .btn:not(.g)'); p.wait_for_timeout(2500)
            est = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{P_FN}/estado').read())
            ok('admin', 'trocar para cartão: novo link R$ 156,50 e o de Pix/boleto CANCELADO no Asaas', [(c['billingType'], c['value'], c['status']) for c in est['cobrancas']] == [('BOLETO', 149, 'DELETED'), ('CREDIT_CARD', 156.5, 'PENDING')]
               and sql("select forma, status from fin_asaas_links order by criado_em") == [('pix_boleto', 'cancelado'), ('cartao', 'ativo')], est)
            p.locator('#ov .md').screenshot(path='/tmp/zunart-asaas-link.png')
            pay = [c for c in est['cobrancas'] if c['status'] == 'PENDING'][0]['id']
            r = post(f'http://127.0.0.1:{P_FN}/simular-pagamento', {'payment_id': pay, 'taxa': 5.5})
            ok('banco', 'pagou no cartão (Asaas simulado → webhook): baixa automática, acréscimo de R$ 7,50, quitada, link pago',
               r['r'].get('status') == 'processado' and sql("select situacao, saldo_centavos, acrescimo_centavos from fin_cobrancas_v where id=%s", (cid,))[0] == ('paga', 0, 750)
               and sql("select status from fin_asaas_links where forma='cartao'")[0][0] == 'pago', (r, sql("select situacao, saldo_centavos, acrescimo_centavos from fin_cobrancas_v where id=%s", (cid,))))
            ev("closeM();FIN.carrega().then(render)"); p.wait_for_timeout(1500)
            ok('admin', 'app mostra a cobrança paga (sem botão Asaas para ela)', ev(f"(F$.cob.find(c=>c.id==='{cid}')||{{}}).situacao") == 'paga')
            ok('-', 'sem erros de JS', not errs, errs)
            b.close()
            # equipe
            b = pw.chromium.launch(); ctx = b.new_context(); p = ctx.new_page()
            ctx.route(re.compile(r'.*cdn\.jsdelivr\.net/npm/@supabase/supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=UMD))
            ctx.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
            p.add_init_script(f'window.__SB_KEY_LOCAL={json.dumps(H.SEG["anon"])};')
            p.goto(f'http://{H.LOOP}:{H.P_APP}/'); p.wait_for_selector('form.login', timeout=15000)
            p.fill('form.login [name=email]', 'equipe@exemplo.test'); p.fill('form.login [name=senha]', H.SENHA['equipe@exemplo.test']); p.click('form.login .btn')
            p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000); p.wait_for_timeout(600)
            ok('equipe', 'equipe não vê Asaas nem Ajustes do Asaas', p.evaluate('ASA.ligado()') is False and p.locator('#cardAsaas').count() == 0)
            tk = H.tokens()['equipe']
            req = urllib.request.Request(f'http://127.0.0.1:{P_FN}/', data=json.dumps({'cobranca_id': str(cid)}).encode(), method='POST', headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tk})
            try: st = urllib.request.urlopen(req, timeout=20).status
            except urllib.error.HTTPError as e: st = e.code
            ok('equipe', 'função asaas-cobrar recusa a equipe (403)', st == 403, st)
            b.close()
    finally:
        fn.terminate(); srv.shutdown()
    ok('-', 'nenhuma requisição ao Asaas real, InfinitePay, WhatsApp ou Supabase de produção', not externos, externos)

if __name__ == '__main__':
    try:
        H.sobe()
        for m in MIG: H.roda_arquivo(m)
        main()
    finally:
        H.desce()
    R = [r for r in H.R if r[0] == FASE]
    ap = sum(1 for r in R if r[3]); print(f'\n{ap}/{len(R)} testes do Asaas vinculado (app + função + banco locais) passaram')
    for r in R:
        if not r[3]: print('FALHOU', r[1], r[2], r[4] if len(r) > 4 else '')
    sys.exit(0 if ap == len(R) else 1)
