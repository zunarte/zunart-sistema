"""Financeiro por competência pela pilha LOCAL real (Auth + PostgREST + Postgres 16) e pelo app no Chromium.

Reaproveita a infraestrutura de homologar.py (tudo em 127.0.0.1, contas e dados fictícios, segredos gerados
a cada execução). Aplica 20261215 + 20261216, testa a API (admin, equipe, anônimo, serviço/webhook) e os
fluxos de tela em tamanho de celular e de iPad. **Chromium, não Safari/iPad físico.**

Uso: PGHOST=127.0.0.1 PGPORT=54329 SBSTACK=/opt/sbstack python3 tests/homolog/financeiro_app.py
Capturas (dados fictícios): /tmp/zunart-fin-*.png
"""
import json, os, re, subprocess, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import homologar as H

def clk(p, sel='#ov .ft .btn:not(.g)'):
    """Clica em Salvar; se abriu a REVISÃO FINAL da matrícula (2026.12.16-4), confirma (mesmo fluxo de quem usa o app)."""
    p.click(sel)
    if p.query_selector('#ov .revFinal'): p.click(sel)

M15 = os.path.join(H.SB, 'migrations', '20261215_financeiro_restrito_e_travas.sql')
M16 = os.path.join(H.SB, 'migrations', '20261216_financeiro_competencia.sql')
FASE = 'FINANCEIRO'
def ok(perfil, nome, cond, extra=''): H.ok(FASE, perfil, nome, cond, extra)
sql = H.sql

def rpc(token, fn, args):
    return H.chama('POST', f'{H.GW}/rest/v1/rpc/{fn}', token, args)

def api(T):
    hoje = sql("select public.fin_hoje()")[0][0].isoformat(); comp = hoje[:7]
    s, r = rpc(T['admin'], 'fin_versao', {})
    ok('admin', 'API: fin_versao responde', s == 200 and '2026.12.16' in str(r), (s, r))
    for perfil in ('equipe', 'inativo', 'sem vínculo', 'anônimo'):
        s1, r1 = H.chama('GET', f'{H.GW}/rest/v1/fin_cobrancas_v?select=id', T[perfil])
        s2, r2 = rpc(T[perfil], 'fin_painel', {'mes': comp})
        s3, r3 = rpc(T[perfil], 'fin_receber', {'p': {'idem_chave': 'x-' + perfil, 'data': hoje, 'forma': 'pix', 'valor_bruto_centavos': 1, 'alocacoes': []}})
        s4, r4 = H.chama('POST', f'{H.GW}/rest/v1/fin_pagamentos', T[perfil], {'data_pagamento': hoje, 'forma': 'pix', 'valor_bruto_centavos': 1, 'idem_chave': 'y'})
        ok(perfil, 'API: não lê cobranças (vazio ou negado)', s1 in (401, 403) or r1 == [], (s1, r1))
        ok(perfil, 'API: painel, recebimento e gravação direta negados', s2 >= 400 and s3 >= 400 and s4 >= 400, (s2, s3, s4))
    s, r = H.chama('GET', f'{H.GW}/rest/v1/fin_cobrancas_v?select=aluno_id,competencia,situacao&order=aluno_id', T['admin'])
    ok('admin', 'API: admin lê as cobranças migradas (a1 nov paga, dez em aberto)', s == 200 and {'aluno_id': 'a1', 'competencia': '2026-11', 'situacao': 'paga'} in r, r)
    s, r = rpc(T['admin'], 'fin_webhook_registrar', {'prov': 'asaas', 'evento': {'id': 'e1', 'event': 'PAYMENT_RECEIVED'}})
    ok('admin', 'API: admin NÃO chama o webhook (só o serviço)', s >= 400, (s, r))
    s, r = rpc(H.SEG['service'], 'fin_webhook_registrar', {'prov': 'asaas', 'evento': {'id': 'evt-srv-1', 'event': 'PAYMENT_RECEIVED', 'payment': {'id': 'pay_x', 'value': 1}}})
    ok('serviço', 'API: serviço (service_role) registra evento; integração desligada → ignorado', s == 200 and r.get('status') == 'ignorado', (s, r))
    s, r = rpc(H.SEG['service'], 'fin_webhook_registrar', {'prov': 'asaas', 'evento': {'id': 'evt-srv-1', 'event': 'PAYMENT_RECEIVED', 'payment': {'id': 'pay_x', 'value': 1}}})
    ok('serviço', 'API: mesmo evento de novo = duplicado', s == 200 and r.get('status') == 'duplicado', (s, r))
    s, r = H.chama('GET', f'{H.GW}/rest/v1/fin_config?select=chave', T['admin'])
    ok('admin', 'API: configuração legível sem segredos; payload de webhook não', s == 200 and
       H.chama('GET', f'{H.GW}/rest/v1/fin_int_eventos?select=payload', T['admin'])[0] >= 400)
    return hoje, comp

def navegador(hoje, comp):
    from playwright.sync_api import sync_playwright
    srv = H.TS((H.LOOP, H.P_APP), lambda *a, **k: H.AppH(*a, directory=H.RAIZ, **k)); threading.Thread(target=srv.serve_forever, daemon=True).start()
    UMD = open(f'{H.STACK}/node/node_modules/@supabase/supabase-js/dist/umd/supabase.js', encoding='utf-8').read()
    prod = []; rpcs = []
    def abre(pw, email, vp):
        b = pw.chromium.launch(); ctx = b.new_context(viewport=vp, has_touch=vp['width'] < 1100, is_mobile=vp['width'] < 500)
        p = ctx.new_page(); errs = []; p.on('pageerror', lambda e: errs.append(str(e)))
        p.on('request', lambda r: rpcs.append((email, r.url)) if '/rpc/fin_' in r.url or '/fin_' in r.url else None)
        ctx.route(re.compile(r'.*supabase\.co.*'), lambda r: (prod.append(r.request.url), r.abort()))
        ctx.route(re.compile(r'.*cdn\.jsdelivr\.net/npm/@supabase/supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=UMD))
        ctx.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
        p.add_init_script(f'window.__SB_KEY_LOCAL={json.dumps(H.SEG["anon"])};')
        p.goto(f'http://{H.LOOP}:{H.P_APP}/'); p.wait_for_selector('form.login', timeout=15000)
        p.fill('form.login [name=email]', email); p.fill('form.login [name=senha]', H.SENHA[email]); p.click('form.login .btn')
        p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000); p.wait_for_timeout(400)
        return b, ctx, p, errs
    ev = lambda p, js: p.evaluate(js)
    def modal_fechado(p, t=15000): p.wait_for_function("!document.querySelector('#ov form') || !document.querySelector('#ov form').dataset.env", timeout=t); p.wait_for_timeout(400)
    CEL, IPAD = {'width': 390, 'height': 844}, {'width': 1024, 'height': 1366}
    with sync_playwright() as pw:
        # ---------------- equipe: nada financeiro
        b, ctx, p, errs = abre(pw, 'equipe@exemplo.test', CEL)
        ok('equipe', 'app: equipe não ativa o financeiro novo e não chama nenhuma função fin_', ev(p, 'FIN2') is False and not [u for e, u in rpcs if e.startswith('equipe')])
        ev(p, "A.novoAluno('t2')"); p.wait_for_timeout(300); p.fill('#ov [name=nome]', 'Aluno Equipe Fin'); p.select_option('#ov [name=turma]', 't2'); p.fill('#ov [name=tel]', '(11) 95555-5555')
        clk(p); p.wait_for_function('pend===0', timeout=15000); p.wait_for_timeout(300)
        ok('equipe', 'app: equipe continua matriculando aluno', sql("select count(*) from dados where tabela='alunos' and dados->>'nome'='Aluno Equipe Fin'")[0][0] == 1)
        ok('equipe', 'app: sem erros de JS', not errs, errs); b.close()

        # ---------------- admin no celular
        b, ctx, p, errs = abre(pw, 'admin@exemplo.test', CEL)
        ok('admin', 'app: admin carrega o financeiro novo', ev(p, 'FIN2') is True and ev(p, 'F$.cob.length') >= 3)
        p.evaluate("location.hash='cobrancas'"); p.wait_for_timeout(500)
        ok('admin', 'central: filtros e cobranças migradas aparecem', p.locator('text=Atrasados').count() >= 1 and p.locator('#main .row').count() >= 2)
        p.screenshot(path='/tmp/zunart-fin-cobrancas-celular.png', full_page=True)
        p.fill('#cq', 'Bruno'); p.wait_for_timeout(300)
        ok('admin', 'central: busca por aluno filtra', p.locator('#main .card .row').count() == 1)
        p.fill('#cq', ''); p.wait_for_timeout(200)
        # gerar mensalidades com prévia
        prox = sql("select public.fin_comp_add(%s,1)", (comp,))[0][0]
        ev(p, f"A.finGerar('{prox}')"); p.wait_for_selector('#ov form'); p.wait_for_timeout(500)
        txt = p.inner_text('#ov')
        ok('admin', 'gerar: prévia do mês seguinte aparece sem gravar nada', 'Prévia' in txt and 'Vão ser criadas 3' in txt and sql("select count(*) from fin_cobrancas where origem='geracao'")[0][0] == 0, txt[:300])
        ok('admin', 'celular: página e modal sem rolagem lateral', ev(p, "document.documentElement.scrollWidth<=innerWidth+1"), ev(p, "[document.documentElement.scrollWidth,innerWidth]"))
        clk(p); modal_fechado(p)
        n1 = sql("select count(*) from fin_cobrancas where origem='geracao'")[0][0]
        ok('admin', 'gerar: confirmou e criou 3 mensalidades', n1 == 3, n1)
        ev(p, f"A.finGerar('{prox}')"); p.wait_for_selector('#ov form'); p.wait_for_timeout(500)
        ok('admin', 'gerar: segunda vez não tem nada a gerar (sem duplicar)', 'Vão ser criadas <b>0</b>' in p.inner_html('#ov') or 'Nada a gerar' in p.inner_text('#ov'))
        ev(p, "closeM()")
        # Recebi integral pela central (toque duplo protegido)
        c_a2 = sql("select id from fin_cobrancas where aluno_id='a2' and competencia=%s and cancelada_em is null", (comp,))[0][0]
        ev(p, f"A.finReceber('{c_a2}')"); p.wait_for_selector('#ov [name=valor]'); p.wait_for_timeout(300)
        res = p.inner_text('#resumoRec')
        ok('admin', 'Recebi: mostra aluno, competência, valor e forma antes de confirmar', 'Bruno' in res and 'dezembro' in res.lower() and 'Pix' in res and 'R$' in res, res)
        p.screenshot(path='/tmp/zunart-fin-recebi-celular.png', full_page=True)
        btn = p.locator('#ov .ft .btn:not(.g)'); btn.click(); btn.click(force=True)
        p.wait_for_selector('#ov h3:has-text("Recebido")', timeout=15000)
        ok('admin', 'Recebi: toque duplo gera UM pagamento e quita', sql("select count(*) from fin_alocacoes where cobranca_id=%s", (c_a2,))[0][0] == 1
           and sql("select situacao from fin_cobrancas_v where id=%s", (c_a2,))[0][0] == 'paga')
        ok('admin', 'Recebi: oferece recibo e WhatsApp depois', p.locator('#ov button:has-text("Recibo em imagem")').count() == 1)
        ev(p, "closeM()")
        # parcial + falha de rede + repetição
        c_a3 = sql("select id from fin_cobrancas where aluno_id='a3' and competencia=%s and cancelada_em is null", (comp,))[0][0]
        ev(p, f"A.finReceber('{c_a3}')"); p.wait_for_selector('#ov [name=valor]'); p.fill('#ov [name=valor]', '80,00'); p.wait_for_timeout(200)
        ok('admin', 'Recebi parcial: avisa quanto vai faltar', 'parcial' in p.inner_text('#resumoRec').lower())
        estado = {'cair': True}
        def corta(r):
            if estado['cair']: estado['cair'] = False; r.abort()
            else: r.continue_()
        ctx.route(re.compile(r'.*/rpc/fin_receber.*'), corta)
        p.locator('#ov .ft .btn:not(.g)').click(); p.wait_for_selector('#ov .erroForm', timeout=15000)
        ok('admin', 'falha de rede no Recebi: aviso claro e nada some do formulário', 'conexão' in p.inner_text('#ov .erroForm').lower() and p.input_value('#ov [name=valor]') == '80,00'
           and sql("select count(*) from fin_alocacoes where cobranca_id=%s", (c_a3,))[0][0] == 0, p.inner_text('#ov .erroForm'))
        p.locator('#ov .ft .btn:not(.g)').click(); p.wait_for_selector('#ov h3:has-text("Recebido")', timeout=15000)
        ok('admin', 'repetir após a falha: uma baixa parcial só', sql("select coalesce(sum(valor_centavos),0) from fin_alocacoes where cobranca_id=%s", (c_a3,))[0][0] == 8000
           and sql("select situacao from fin_cobrancas_v where id=%s", (c_a3,))[0][0] == 'parcial')
        ctx.unroute(re.compile(r'.*/rpc/fin_receber.*'))
        ok('admin', 'parcial: oferece aviso de parcial no WhatsApp', p.locator('#ov button:has-text("parcial")').count() == 1)
        ev(p, "closeM()")
        # complemento + crédito
        ev(p, f"A.finReceber('{c_a3}')"); p.wait_for_selector('#ov [name=valor]')
        ok('admin', 'complemento: já sugere só o que falta', p.input_value('#ov [name=valor]') == '120,00', p.input_value('#ov [name=valor]'))
        p.fill('#ov [name=valor]', '130,00'); p.locator('#ov .ft .btn:not(.g)').click(); p.wait_for_selector('#ov h3:has-text("Recebido")', timeout=15000)
        ok('admin', 'complemento com sobra: quita e guarda R$ 10 de crédito', sql("select situacao from fin_cobrancas_v where id=%s", (c_a3,))[0][0] == 'paga'
           and sql("select sum(credito_centavos) from fin_creditos_v")[0][0] == 1000)
        ev(p, "closeM()")
        # estorno pelo histórico
        pid = sql("select pagamento_id from fin_alocacoes where cobranca_id=%s order by id limit 1", (c_a2,))[0][0]
        ev(p, f"A.finEstorno('{pid}')"); p.wait_for_selector('#ov [name=motivo]'); p.fill('#ov [name=valor]', '50,00'); p.fill('#ov [name=motivo]', 'teste fictício')
        p.locator('#ov .ft .btn:not(.g)').click(); modal_fechado(p)
        ok('admin', 'estorno parcial pelo app reabre só o estornado', sql("select situacao, saldo_centavos from fin_cobrancas_v where id=%s", (c_a2,))[0] in (('parcial', 5000),))
        # contrato pela ficha (muda plano a partir do mês que vem; histórico preservado)
        ev(p, "A.verAluno('a1')"); p.wait_for_timeout(500)
        ok('admin', 'ficha: card do financeiro com plano, responsável e cobranças', p.locator('text=Responsável financeiro').count() == 1)
        ev(p, "A.finContrato('a1')"); p.wait_for_selector('#ov [name=plano]'); p.fill('#ov [name=negociado]', '135,00'); p.fill('#ov [name=just]', 'desconto combinado (fictício)')
        p.locator('#ov .ft .btn:not(.g)').click(); modal_fechado(p)
        ok('admin', 'contrato: nova versão a partir do mês seguinte, anterior fechado', sql("select count(*), count(fim) from fin_contratos where aluno_id='a1'")[0] == (2, 1))
        # matrícula pelo admin cria responsável, contrato e 1ª mensalidade
        ev(p, "closeM()"); ev(p, "A.novoAluno('t2')"); p.wait_for_timeout(300)
        p.fill('#ov [name=nome]', 'Aluno Matricula Fin'); p.select_option('#ov [name=turma]', 't2'); p.fill('#ov [name=resp]', 'Mae Matricula Fin'); p.fill('#ov [name=tel]', '(11) 96666-6666')
        p.fill('#ov [name=venc]', hoje); p.fill('#ov [name=valor]', '160,00'); clk(p)
        p.wait_for_function("F$.contr.some(k=>S.alunos.find(a=>a.id===k.aluno_id&&a.nome==='Aluno Matricula Fin'))", timeout=20000); p.wait_for_timeout(500)
        m = sql("select k.dia_venc, k.valor_negociado_centavos, r.nome, (select count(*) from fin_cobrancas c where c.aluno_id=k.aluno_id and c.tipo='mensalidade' and c.valor_final_centavos=16000) from fin_contratos k join fin_responsaveis r on r.id=k.responsavel_id join dados d on d.tabela='alunos' and d.id=k.aluno_id where d.dados->>'nome'='Aluno Matricula Fin'")
        ok('admin', 'matrícula (admin): cria responsável, contrato com valor/dia e a 1ª mensalidade', m and m[0][0] == int(hoje[8:]) and m[0][1] == 16000 and m[0][2] == 'Mae Matricula Fin' and m[0][3] == 1, m)
        ok('admin', 'matrícula (admin): ficha no banco sem campos financeiros', sql("select dados ?| array['valor','venc','isento','dia','cobrado'] from dados where tabela='alunos' and dados->>'nome'='Aluno Matricula Fin'")[0][0] is False
           and sql("select count(*) from dados d join dados f on f.tabela='alunosFin' and f.id=d.id where d.tabela='alunos' and d.dados->>'nome'='Aluno Matricula Fin'")[0][0] == 0)
        ev(p, "closeM()")
        # painel: cliente bate com a função do banco
        tok = H.login('admin@exemplo.test')
        srv_p = rpc(tok, 'fin_painel', {'mes': comp})[1]
        cli = ev(p, f"(()=>{{const x=FIN.painel('{comp}');return {{c:x.competencia,x:x.caixa,p:x.proj}}}})()")
        campos_c = ['prevista', 'recebida', 'saldo', 'a_vencer', 'vencido', 'parciais_qtd', 'parciais_recebido', 'inadimplencia_pct']
        ok('admin', 'painel: competência no app = fin_painel no banco', all(cli['c'][k] == srv_p['competencia'][k] for k in campos_c), (cli['c'], srv_p['competencia']))
        ok('admin', 'painel: caixa no app = fin_painel no banco', all(cli['x'][k] == srv_p['caixa'][k] for k in ('recebido_bruto', 'estornos', 'taxas', 'permutas_nao_caixa')), (cli['x'], srv_p['caixa']))
        ok('admin', 'painel: projeção constituída 30/60/90 = banco', all(cli['p']['d' + n] == srv_p['projecao']['d' + n]['constituida'] for n in ('30', '60', '90'))
           and all(cli['p']['p' + n] == srv_p['projecao']['proj_' + n] for n in ('30', '60', '90')), (cli['p'], srv_p['projecao']))
        p.evaluate("R.tab.fin='mens';location.hash='financeiro'"); p.wait_for_timeout(500)
        ok('admin', 'painel: sem NaN/undefined na tela', not re.search(r'NaN|undefined|Infinity', p.inner_text('#main')))
        ev(p, "A.finVisao('caixa')"); p.wait_for_timeout(300)
        ok('admin', 'painel caixa: sem NaN/undefined', not re.search(r'NaN|undefined|Infinity', p.inner_text('#main')) and 'Resultado do mês' in p.inner_text('#main'))
        p.screenshot(path='/tmp/zunart-fin-painel-celular.png', full_page=True)
        p.evaluate("R.tab.fin='concil';render()"); p.wait_for_timeout(300)
        ok('admin', 'conciliação: lista pendentes e alertas sem erro', 'Pendentes de conferência' in p.inner_text('#main'))
        ok('admin', 'app (celular): sem erros de JS', not errs, errs); b.close()

        # ---------------- admin no iPad (horizontal e vertical)
        for nome, vp in (('ipad-vertical', IPAD), ('ipad-horizontal', {'width': 1366, 'height': 1024})):
            b, ctx, p, errs = abre(pw, 'admin@exemplo.test', vp)
            p.evaluate("location.hash='cobrancas'"); p.wait_for_timeout(500); p.screenshot(path=f'/tmp/zunart-fin-cobrancas-{nome}.png', full_page=True)
            larg = ev(p, "document.documentElement.scrollWidth<=innerWidth+1")
            ok('admin', f'{nome}: central sem rolagem lateral', larg)
            alvo = ev(p, "Math.min(...[...document.querySelectorAll('#main .row .btn')].map(b=>b.getBoundingClientRect().height).filter(h=>h>0))")
            ok('admin', f'{nome}: botões de ação com área de toque ≥ 30px', alvo >= 30, alvo)
            p.evaluate("R.tab.fin='mens';location.hash='financeiro'"); p.wait_for_timeout(400); p.screenshot(path=f'/tmp/zunart-fin-painel-{nome}.png', full_page=True)
            ok('admin', f'{nome}: sem erros de JS', not errs, errs); b.close()

        # ---------------- versão publicada anterior aberta num aparelho (antes de atualizar)
        antigo = subprocess.run(['git', 'show', os.environ.get('ENSAIO_ANTIGA', 'aa6bcc2') + ':index.html'], cwd=H.RAIZ, capture_output=True, text=True, check=True).stdout
        antigo = re.sub(r"const SB_URL='[^']*';", f"const SB_URL='{H.GW}';", antigo, count=1)
        antigo = re.sub(r"const SB_KEY='[^']*';", "const SB_KEY=window.__SB_KEY_LOCAL;", antigo, count=1).replace("const USA_SB=/^https:\\/\\//.test(SB_URL)&&SB_KEY.length>20;", "const USA_SB=true;")
        b = pw.chromium.launch(); ctx = b.new_context(viewport=IPAD); p = ctx.new_page(); errs = []; p.on('pageerror', lambda e: errs.append(str(e)))
        p.on('requestfailed', lambda r: errs.append('FALHOU ' + r.url[:120] + ' ' + str(r.failure)))
        ctx.route(re.compile(r'.*cdn\.jsdelivr\.net/npm/@supabase/supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=UMD))
        ctx.route(re.compile(r'.*supabase\.co.*'), lambda r: (prod.append(r.request.url), r.abort()))
        ctx.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
        class Antigo(H.http.server.BaseHTTPRequestHandler):   # servido de verdade (fulfill vira "rede pública" e o Chromium bloqueia o loopback)
            def log_message(self, *a): pass
            def do_GET(self):
                corpo = antigo.encode() if self.path.split('?')[0] in ('/', '/index.html') else b''
                self.send_response(200 if corpo else 404); self.send_header('Content-Type', 'text/html; charset=utf-8'); self.send_header('Content-Length', str(len(corpo))); self.end_headers(); self.wfile.write(corpo)
        srv2 = H.TS((H.LOOP, H.P_APP + 1), Antigo); threading.Thread(target=srv2.serve_forever, daemon=True).start()
        p.add_init_script(f'window.__SB_KEY_LOCAL={json.dumps(H.SEG["anon"])};')
        p.goto(f'http://{H.LOOP}:{H.P_APP + 1}/'); p.wait_for_selector('form.login', timeout=15000)
        p.fill('form.login [name=email]', 'admin@exemplo.test'); p.fill('form.login [name=senha]', H.SENHA['admin@exemplo.test']); p.click('form.login .btn')
        try: p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000)
        except Exception: print('DEBUG antigo:', p.evaluate("JSON.stringify([typeof carregado!=='undefined'&&carregado, typeof PAPEL!=='undefined'&&PAPEL, location.href, document.querySelector('form.login').innerText])"), errs); raise
        p.wait_for_timeout(300)
        antes = sql("select count(*) from dados where tabela='pagamentos'")[0][0]
        ev(p, "A.receber('a1')"); p.wait_for_selector('#ov [name=valor]'); p.locator('#ov .ft .btn:not(.g)').click(); p.wait_for_selector('#ov .erroForm', timeout=15000)
        ok('app antigo', 'versão anterior aberta: baixa recusada com pedido de atualizar, nada gravado no legado',
           'versão antiga' in p.inner_text('#ov .erroForm') and sql("select count(*) from dados where tabela='pagamentos'")[0][0] == antes, p.inner_text('#ov .erroForm'))
        b.close(); srv2.shutdown()
    srv.shutdown()
    ok('-', 'nenhuma requisição ao Supabase de produção', not prod, prod)

if __name__ == '__main__':
    try:
        H.sobe()
        H.roda_arquivo(M15); H.roda_arquivo(M16)
        T = H.tokens()
        hoje, comp = api(T)
        navegador(hoje, comp)
    finally:
        H.desce()
    R = [r for r in H.R if r[0] == FASE]
    ap = sum(1 for r in R if r[3]); print(f'\n{ap}/{len(R)} testes do financeiro pela API real + app passaram')
    sys.exit(0 if ap == len(R) and all(r[3] for r in H.R) else 1)
