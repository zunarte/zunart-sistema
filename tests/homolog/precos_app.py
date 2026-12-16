"""Tabela de preços (20261217) pela pilha LOCAL real (Auth + PostgREST + Postgres) e pelo app no Chromium.

Aplica 20261215 + 20261216 + 20261217 sobre a base fictícia de homologar.py. Testa API (admin x equipe x anônimo)
e as telas: Ajustes → Tabela de preços, matrícula com simulador, sugestão de irmão, valor negociado com
justificativa, ações pós-matrícula, recebimento de matrícula + mensalidade no cartão, ficha.
**Chromium (e WebKit quando instalado), não iPad físico.**

Uso: PGHOST=127.0.0.1 PGPORT=54329 SBSTACK=/opt/sbstack python3 tests/homolog/precos_app.py
Capturas (dados fictícios): /tmp/zunart-precos-*.png
"""
import json, os, re, sys, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import homologar as H

def clk(p, sel='#ov .ft .btn:not(.g)'):
    """Clica em Salvar; se abriu a REVISÃO FINAL da matrícula (2026.12.16-4), confirma (mesmo fluxo de quem usa o app)."""
    p.click(sel)
    if p.query_selector('#ov .revFinal'): p.click(sel)

MIG = [os.path.join(H.SB, 'migrations', f) for f in ('20261215_financeiro_restrito_e_travas.sql', '20261216_financeiro_competencia.sql', '20261217_tabela_precos.sql', '20261218_grade_2027_regras.sql', '20261219_correcoes_auditoria.sql')]
FASE = 'PRECOS'
def ok(perfil, nome, cond, extra=''): H.ok(FASE, perfil, nome, cond, extra)
sql = H.sql
def rpc(token, fn, args): return H.chama('POST', f'{H.GW}/rest/v1/rpc/{fn}', token, args)
def get(token, caminho): return H.chama('GET', f'{H.GW}/rest/v1/{caminho}', token)

def api(T):
    s, r = rpc(T['admin'], 'fin_tabela_atual', {})
    ok('admin', 'API: admin lê a tabela de preços (confirmada: 2x 149, irmãos 125)', s == 200 and r['itens']['mens_2x_ate13']['valor'] == 14900 and r['itens']['irmao_2x_dois']['valor'] == 12500, (s, r))
    s, r = rpc(T['equipe'], 'fin_tabela_atual', {})
    ok('equipe', 'API: equipe não lê a tabela (função)', s >= 400, (s, r))
    s, r = get(T['equipe'], 'fin_tabela_precos?select=*')
    ok('equipe', 'API: equipe não lê a tabela (consulta direta)', (s == 200 and r == []) or s >= 400, (s, r))
    s, r = get(T['equipe'], "dados?tabela=eq.config&id=eq.taxaCartao")
    ok('equipe', 'API: equipe não lê a taxa do cartão antiga', s == 200 and r == [], (s, r))
    s, r = rpc(T['equipe'], 'fin_calcular_preco', {'p': {'freq': 1, 'faixa': 'ate13'}})
    ok('equipe', 'API: equipe não calcula preço', s >= 400, (s, r))
    s, r = rpc(T['equipe'], 'zunart_sugerir_irmaos', {'tel': '(11) 91111-1111', 'excluir': None})
    ok('equipe', 'API: equipe recebe sugestão de irmão (só nomes)', s == 200 and [x['aluno_id'] for x in r] == ['a1'] and set(r[0]) == {'aluno_id', 'nome'}, (s, r))
    s, r = rpc(None, 'zunart_sugerir_irmaos', {'tel': '(11) 91111-1111', 'excluir': None})
    ok('anon', 'API: anônimo não recebe sugestão', s >= 400, (s, r))
    for fn, args in (('zunart_criar_grade', {'ano': 2027}), ('fin_extra_salvar', {'p': {'op_id': 'api-1', 'categoria': 'Espetáculo', 'descricao': 'x', 'parcelas': [{'vencimento': '2027-03-10', 'valor_centavos': 100}]}}),
                     ('fin_resultado_mes', {'comp': '2027-03'}), ('zunart_trancar', {'aid': 'a1', 'motivo': 'x'}), ('fin_cobrar_avulsa', {'avid': 'x'})):
        s, r = rpc(T['equipe'], fn, args); ok('equipe', f'API: equipe não chama {fn}', s >= 400, (s, r))
        s, r = rpc(None, fn, args); ok('anon', f'API: anônimo não chama {fn}', s >= 400, (s, r))
    # correções da auditoria (20261219): funções novas negadas para equipe, inativo, sem vínculo e anônimo
    NOVAS = (('zunart_destrancar', {'aid': 'a1', 'p_comp': None}), ('zunart_retorno_previa', {'aid': 'a1'}), ('zunart_reingresso', {'aid': 'a1', 'episodio': 'x', 'p_comp': None}),
             ('zunart_liberar_vaga', {'aid': 'a1', 'motivo': 'x'}), ('zunart_reocupar_vaga', {'aid': 'a1'}), ('fin_extra_parcela_add', {'eid': '00000000-0000-0000-0000-000000000000', 'venc': '2027-03-10', 'valor': 100, 'op': 'x'}),
             ('fin_extra_rapido', {'p': {'op_id': 'x', 'descricao': 'x', 'valor_centavos': 100}}), ('fin_extra_despesa', {'eid': '00000000-0000-0000-0000-000000000000', 'descricao': 'x', 'valor': 100, 'dt': '2027-03-10', 'gasto_ref': '', 'op': 'x'}), ('fin_extra_vincular_gasto', {'eid': '00000000-0000-0000-0000-000000000000', 'gasto': 'x'}),
             ('zunart_reingresso_core', {'aid': 'a1', 'ep': 'x', 'comp': '2027-03'}), ('zunart_recuperar_arquivo', {}))
    for perfil in ('equipe', 'inativo', 'sem vínculo', 'anônimo'):
        tk = T.get(perfil) if perfil != 'anônimo' else None
        neg = [fn for fn, args in NOVAS if rpc(tk, fn, args)[0] < 400]
        ok(perfil, f'API: {perfil} não chama nenhuma das {len(NOVAS)} funções novas da auditoria', not neg, neg)
    s, r = get(T['equipe'], 'fin_extras?select=*'); ok('equipe', 'API: equipe não lê receitas extras', (s == 200 and r == []) or s >= 400, (s, r))
    s, r = rpc(T['admin'], 'zunart_criar_grade', {'ano': 2027}); ok('admin', 'API: admin cria a grade 2027 (11 grupos: cria os que faltam e associa a turma 2027 já existente no mesmo horário, sem duplicar)', s == 200 and r.get('criados') + r.get('associados') == 11 and [c['existente'] for c in r.get('conflitos')] == ['t2'], (s, r))
    tid = 't2' if any(c['existente'] == 't2' for c in r.get('conflitos', [])) else 'g2027-ja-1610'
    sql("update dados set dados = dados || '{\"cap\":\"12\"}' where tabela='turmas' and id=%s", (tid,))
    ja = sql("select count(*) from dados where tabela='alunos' and dados->>'turma'=%s and coalesce(dados->>'ativo','')<>'FALSE'", (tid,))[0][0]
    for i in range(12 - ja):
        s, r = H.chama('POST', f'{H.GW}/rest/v1/dados', T['equipe'], {'tabela': 'alunos', 'id': f'api{i}', 'dados': {'nome': f'Api {i}', 'turma': tid, 'ativo': 'TRUE', 'freq': '2'}}, {'Prefer': 'return=minimal'})
    s, r = H.chama('POST', f'{H.GW}/rest/v1/dados', T['equipe'], {'tabela': 'alunos', 'id': 'api13', 'dados': {'nome': 'Api 13', 'turma': tid, 'ativo': 'TRUE', 'freq': '2'}}, {'Prefer': 'return=minimal'})
    ok('equipe', 'API: a 13ª vaga é barrada pelo banco (não só pela tela)', s >= 400 and 'LOTADA' in str(r), (s, r))
    s, r = H.chama('POST', f'{H.GW}/rest/v1/dados', T['equipe'], {'tabela': 'exp', 'id': 'apiexp', 'dados': {'nome': 'Exp Api', 'turma': tid, 'data': '2027-02-02', 'status': 'aguardando'}}, {'Prefer': 'return=minimal'})
    ok('equipe', 'API: experimental em sessão lotada é barrada', s >= 400 and 'LOTADA' in str(r), (s, r))
    sql("delete from dados where tabela='alunos' and id like 'api%'")
    s, r = rpc(T['admin'], 'fin_salvar_config', {'k': 'regra_irmaos', 'v': {'planos': 'ambos', 'quem': 'todos'}})
    ok('admin', 'API: regra de irmão é fixa (confirmada), não é configuração editável', s >= 400, (s, r))

def navegador():
    from playwright.sync_api import sync_playwright
    srv = H.TS((H.LOOP, H.P_APP), lambda *a, **k: H.AppH(*a, directory=H.RAIZ, **k)); threading.Thread(target=srv.serve_forever, daemon=True).start()
    UMD = open(f'{H.STACK}/node/node_modules/@supabase/supabase-js/dist/umd/supabase.js', encoding='utf-8').read()
    reqs = []
    def abre(pw, email, vp, motor='chromium'):
        b = getattr(pw, motor).launch(); ctx = b.new_context(viewport=vp, has_touch=vp['width'] < 1100, is_mobile=vp['width'] < 500 and motor == 'chromium')
        p = ctx.new_page(); errs = []; p.on('pageerror', lambda e: errs.append(str(e)))
        p.on('request', lambda r: reqs.append((email, r.url)))
        ctx.route(re.compile(r'.*supabase\.co.*'), lambda r: r.abort())
        ctx.route(re.compile(r'.*cdn\.jsdelivr\.net/npm/@supabase/supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=UMD))
        ctx.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
        p.add_init_script(f'window.__SB_KEY_LOCAL={json.dumps(H.SEG["anon"])};')
        p.goto(f'http://{H.LOOP}:{H.P_APP}/'); p.wait_for_selector('form.login', timeout=15000)
        p.fill('form.login [name=email]', email); p.fill('form.login [name=senha]', H.SENHA[email]); p.click('form.login .btn')
        p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000); p.wait_for_timeout(500)
        return b, ctx, p, errs
    ev = lambda p, js: p.evaluate(js)
    tx = lambda p, sel: p.inner_text(sel).replace('\xa0', ' ')
    def espera_salvar(p): p.wait_for_function("!document.querySelector('#ov form') || !document.querySelector('#ov form').dataset.env", timeout=15000); p.wait_for_function('pend===0', timeout=15000); p.wait_for_timeout(600)
    CEL, IPAD = {'width': 390, 'height': 844}, {'width': 820, 'height': 1180}
    with sync_playwright() as pw:
        # ---------------- equipe
        b, ctx, p, errs = abre(pw, 'equipe@exemplo.test', CEL)
        ev(p, "A.novoAluno('t2')"); p.wait_for_timeout(400)
        ok('equipe', 'tela: equipe vê 1x/2x e "possui irmão" na matrícula', p.locator('#ov [name=freq]').count() == 2 and p.locator('#ov [name=irmao]').count() == 1)
        ok('equipe', 'tela: equipe não vê simulador nem preço', p.locator('#simPreco').count() == 0 and 'R$' not in tx(p, '#ov form'))
        p.fill('#ov [name=nome]', 'Irma Equipe Ficticia'); p.select_option('#ov [name=turma]', 't2'); p.fill('#ov [name=tel]', '(11) 92222-2222'); p.locator('#ov [name=tel]').dispatch_event('change')
        p.wait_for_selector('#irmBox [data-sim]', timeout=8000)
        ok('equipe', 'tela: mesmo WhatsApp → "São irmãos?" (não vincula sozinho)', 'São irmãos?' in tx(p, '#irmBox') and sql("select count(*) from fin_irmaos")[0][0] == 0)
        p.click('#irmBox [data-sim]'); p.click('#ov label.pill:has-text("1x")'); p.click('#diaBox .seg label >> nth=0')
        p.locator('#ov .md').screenshot(path='/tmp/zunart-precos-equipe-matricula.png')
        clk(p); espera_salvar(p)
        nid = sql("select id from dados where tabela='alunos' and dados->>'nome'='Irma Equipe Ficticia'")[0][0]
        ok('equipe', 'equipe matricula com frequência e vínculo de irmão', sql("select dados->>'freq' from dados where id=%s", (nid,))[0][0] == '1'
           and sql("select count(distinct grupo) from fin_irmaos where aluno_id in (%s,'a2')", (nid,))[0][0] == 1)
        ok('equipe', 'equipe não chamou nenhuma função de preço/financeiro', not [u for e, u in reqs if e.startswith('equipe') and ('/fin_' in u)], [u for e, u in reqs if e.startswith('equipe') and '/fin_' in u][:3])
        ok('equipe', 'equipe não tem a taxa do cartão no navegador', ev(p, "S.config.taxaCartao===undefined"))
        ok('equipe', 'sem erros de JS', not errs, errs); b.close()

        # ---------------- admin no celular
        b, ctx, p, errs = abre(pw, 'admin@exemplo.test', CEL)
        ok('admin', 'app: tabela de preços carregada', ev(p, 'FIN2&&TAB_OK') is True)
        ev(p, "location.hash='ajustes'"); p.wait_for_timeout(500)
        ok('admin', 'Ajustes: card "Tabela de preços" com os 9 itens', p.locator('#cardPrecos .prow').count() == 9)
        ok('admin', 'Ajustes: sem rematrícula e com as regras confirmadas', p.locator('#cardPrecos .prow:has-text("ematrícula")').count() == 0 and 'Regras confirmadas' in tx(p, '#cardPrecos'))
        p.locator('#cardPrecos').screenshot(path='/tmp/zunart-precos-ajustes-tabela.png')
        p.fill('#cardPrecos [name=pv_avulsa]', '35,00'); p.once('dialog', lambda d: d.accept()); p.click('#cardPrecos [data-a="precoSalvar|avulsa"]'); p.wait_for_timeout(1500)
        ok('admin', 'Ajustes: mudar a aula avulsa grava histórico (anterior, novo, quem alterou)', sql("select valor_anterior_centavos, valor_centavos, criado_por from fin_tabela_precos where item='avulsa' order by id desc limit 1") == [(3000, 3500, 'admin@exemplo.test')])
        # conflito: outro admin muda o mesmo item enquanto a tela está aberta
        ult = sql("select max(id) from fin_tabela_precos where item='matricula'")[0][0]
        rpc(H.login('admin2@exemplo.test'), 'fin_salvar_preco', {'it': 'matricula', 'valor': 9500, 'vigente': sql("select public.fin_hoje()")[0][0].isoformat(), 'aplicacao': 'novas', 'esperado': ult, 'p_obs': 'outro admin'})
        p.fill('#cardPrecos [name=pv_matricula]', '80,00'); p.once('dialog', lambda d: d.accept()); p.click('#cardPrecos [data-a="precoSalvar|matricula"]'); p.wait_for_timeout(1500)
        ok('admin', 'Ajustes: dois admins no mesmo preço → o segundo é avisado e não sobrescreve', sql("select valor_centavos from fin_tabela_precos where item='matricula' order by id desc limit 1")[0][0] == 9500
           and 'R$ 95,00' in tx(p, '#cardPrecos'), tx(p, '#cardPrecos')[:400])
        # matrícula com irmão (mesmo WhatsApp da Ana) e simulador
        ev(p, "A.novoAluno('t1')"); p.wait_for_timeout(400)
        p.fill('#ov [name=nome]', 'Beto Ficticio'); p.select_option('#ov [name=turma]', 't1'); p.fill('#ov [name=nasc]', '2017-05-01')
        p.fill('#ov [name=tel]', '(11) 91111-1111'); p.locator('#ov [name=tel]').dispatch_event('change'); p.wait_for_selector('#irmBox [data-sim]', timeout=8000); p.click('#irmBox [data-sim]')
        p.click('#ov label.pill:has-text("2x")'); p.wait_for_function("document.querySelector('#simPreco')&&/Mensalidade/.test(document.querySelector('#simPreco').innerText)&&/125,00/.test(document.querySelector('#simPreco').innerText)", timeout=8000)
        t = tx(p, '#simPreco')
        ok('admin', 'simulador: até 13 anos, 2x, padrão 149, dois irmãos −24, mensalidade 125', all(x in t for x in ('até 13 anos', '2x por semana', 'R$ 149,00', 'R$ 24,00', 'R$ 125,00')), t)
        ok('admin', 'simulador: total hoje = matrícula 95 + 1ª mensalidade integral 125 = 220; cartão +7,50 por pagamento', 'R$ 220,00' in t and 'R$ 7,50' in t and 'R$ 227,50' in t, t)
        p.locator('#simPreco').screenshot(path='/tmp/zunart-precos-simulador.png'); p.locator('#ov .md').screenshot(path='/tmp/zunart-precos-matricula-simulador.png')
        p.fill('#ov [name=nasc]', ''); p.wait_for_timeout(700)
        ok('admin', 'simulador: sem nascimento pede a faixa manual', p.locator('#faixaMan').is_visible())
        p.fill('#ov [name=nasc]', '2017-05-01'); p.wait_for_timeout(700)
        clk(p); espera_salvar(p); p.wait_for_selector('#ov :text("Matrícula feita")', timeout=15000); p.wait_for_timeout(800)
        bid = sql("select id from dados where tabela='alunos' and dados->>'nome'='Beto Ficticio'")[0][0]
        k = sql("select valor_negociado_centavos, valor_sugerido_centavos, preco_origem, freq, faixa, irmao_aplicado from fin_contratos where aluno_id=%s and fim is null", (bid,))
        ok('admin', 'contrato pela tabela: 125, 2x, até 13, irmão aplicado', k == [(12500, 12500, 'tabela', 2, 'ate13', True)], k)
        ok('admin', 'entrada: 1ª mensalidade integral vence hoje; próximas no dia da entrada', sql("select count(*) from fin_cobrancas where aluno_id=%s and tipo='mensalidade' and vencimento=public.fin_hoje() and valor_original_centavos=12500", (bid,))[0][0] == 1
           and sql("select dia_venc from fin_contratos where aluno_id=%s and fim is null", (bid,))[0][0] == int(sql("select extract(day from public.fin_hoje())")[0][0]))
        ok('admin', 'taxa de matrícula: cobrança própria de R$ 95', sql("select valor_original_centavos from fin_cobrancas where aluno_id=%s and tipo='matricula'", (bid,)) == [(9500,)])
        txt = tx(p, '#ov')
        ok('admin', 'pós-matrícula: 4 opções de recebimento', all(x in txt for x in ('Receber matrícula R$ 95,00', 'Receber mensalidade', 'Receber matrícula + mensalidade', 'Receber depois')), txt)
        p.locator('#ov .md').screenshot(path='/tmp/zunart-precos-pos-matricula.png')
        p.click('#ov [data-a^="precoReceberJuntos"]'); p.wait_for_timeout(600)
        ok('admin', 'receber: matrícula + mensalidade já vêm marcadas', p.locator('#ov [data-cob]:checked').count() == 2)
        p.click('#ov label.pill:has-text("Crédito")'); p.wait_for_timeout(500)
        ok('admin', 'receber no cartão: composição 95 + 125 + 7,50 (uma vez) = 227,50', p.input_value('#ov [name=valor]') == '227,50' and 'R$ 227,50' in tx(p, '#resumoRec'), (p.input_value('#ov [name=valor]'), tx(p, '#resumoRec')))
        p.locator('#ov .md').screenshot(path='/tmp/zunart-precos-receber-cartao.png')
        p.click('#ov label.pill:has-text("Pix")'); p.wait_for_timeout(400)
        ok('admin', 'receber no Pix: sem acréscimo (220,00)', p.input_value('#ov [name=valor]') == '220,00')
        p.click('#ov label.pill:has-text("Crédito")'); p.wait_for_timeout(400)
        clk(p)
        p.wait_for_selector('#ov :text("Recebido")', timeout=15000); p.screenshot(path='/tmp/zunart-precos-recebido.png'); ev(p, 'closeM()'); p.wait_for_timeout(500)
        s = sql("select c.tipo, v.situacao, c.acrescimo_centavos from fin_cobrancas c join fin_cobrancas_v v on v.id=c.id where c.aluno_id=%s order by c.tipo", (bid,))
        ok('admin', 'recebido: matrícula e mensalidade pagas, acréscimo separado', [x[1] for x in s] == ['paga', 'paga'] and sum(x[2] for x in s) == 750, s)
        # repetir a taxa não duplica
        ev(p, f"FIN.taxa('{bid}','matricula')"); p.wait_for_timeout(1500)
        ok('admin', 'gerar matrícula de novo não duplica', sql("select count(*) from fin_cobrancas where aluno_id=%s and tipo='matricula'", (bid,))[0][0] == 1)
        ev(p, 'closeM()')
        # valor negociado exige justificativa
        ev(p, "A.novoAluno('t2')"); p.wait_for_timeout(400)
        p.fill('#ov [name=nome]', 'Cida Negociada'); p.select_option('#ov [name=turma]', 't2'); p.fill('#ov [name=nasc]', '2000-01-01'); p.fill('#ov [name=tel]', '(11) 97777-1234')
        p.click('#ov label.pill:has-text("1x")'); p.click('#diaBox .seg label >> nth=0'); p.wait_for_function("/99,00/.test(document.querySelector('#simPreco').innerText)", timeout=8000)
        p.fill('#ov [name=valor]', '90,00'); p.wait_for_timeout(600)
        ok('admin', 'valor diferente da tabela mostra campo de justificativa', p.locator('#justBox').is_visible())
        clk(p); p.wait_for_timeout(500)
        ok('admin', 'sem justificativa não salva', sql("select count(*) from dados where dados->>'nome'='Cida Negociada'")[0][0] == 0)
        p.fill('#ov [name=just]', 'combinado na visita'); clk(p); espera_salvar(p)
        try: p.wait_for_selector('#ov :text("Matrícula feita")', timeout=15000)
        except Exception: print('DEBUG', p.evaluate("[...document.querySelectorAll('.erroCampo,.erroForm,.toast')].map(x=>x.textContent).join(' | ')")); raise
        cid = sql("select id from dados where tabela='alunos' and dados->>'nome'='Cida Negociada'")[0][0]
        ok('admin', 'negociado 90 guarda sugerido 99 e a justificativa', sql("select valor_negociado_centavos, valor_sugerido_centavos, ajuste_justificativa, faixa from fin_contratos where aluno_id=%s", (cid,)) == [(9000, 9900, 'combinado na visita', '14mais')])
        ev(p, 'closeM()')
        # ficha
        ev(p, f"A.editAluno('{bid}')"); p.wait_for_timeout(1200)
        ft = tx(p, '#ov')
        ok('admin', 'ficha: mostra preço do contrato, irmão e matrícula paga', 'R$ 125,00' in ft and 'preço de irmão' in ft and 'Ana Ficticia' in ft, ft[:600])
        p.locator('#ov .md').screenshot(path='/tmp/zunart-precos-ficha.png')
        ok('admin', 'sem erros de JS (celular)', not errs, errs); b.close()

        # ---------------- admin no iPad: Ajustes e aplicar a contratos com prévia
        b, ctx, p, errs = abre(pw, 'admin@exemplo.test', IPAD)
        ev(p, "location.hash='ajustes'"); p.wait_for_timeout(600)
        p.locator('#cardPrecos').screenshot(path='/tmp/zunart-precos-ajustes-ipad.png')
        ev(p, f"FIN.revisar(['{cid}'])"); p.wait_for_timeout(500)
        p.fill('#ov [name=apl_mes]', ev(p, 'compAdd(HOJE.slice(0,7),2)'))
        clk(p); p.wait_for_timeout(1500)
        ok('admin', 'aplicar à seleção: prévia antes de gravar (90 → 100, avisa negociado)', '9' in tx(p, '#aplPrev') and 'negociado' in tx(p, '#aplPrev')
           and sql("select count(*) from fin_contratos where aluno_id=%s", (cid,))[0][0] == 1, tx(p, '#ov')[:500])
        p.locator('#ov .md').screenshot(path='/tmp/zunart-precos-aplicar-previa-ipad.png')
        clk(p); p.wait_for_timeout(2000)
        ok('admin', 'aplicar: confirmação cria nova versão do contrato a partir do mês escolhido', sql("select valor_negociado_centavos from fin_contratos where aluno_id=%s and fim is null", (cid,)) == [(9900,)])
        # conflito: outra pessoa altera a ficha enquanto ela está aberta
        ev(p, "A.editAluno('a2')"); p.wait_for_function("document.querySelector('#ov form').dataset.cbase&&document.querySelector('#ov form').dataset.cbase!=='?'", timeout=8000)
        sql("update dados set dados = dados || '{\"obs\":\"alterado por outra pessoa (fictício)\"}' where tabela='alunos' and id='a2'")
        p.fill('#ov [name=obs]', 'minha alteração'); clk(p); p.wait_for_timeout(1500)
        ok('admin', 'conflito: avisa que o cadastro foi alterado por outra pessoa (não sobrescreve calado)', 'alterado por outra pessoa' in tx(p, '#ov')
           and sql("select dados->>'obs' from dados where tabela='alunos' and id='a2'")[0][0].startswith('alterado'))
        p.click('#ov [data-r=meu]'); p.wait_for_function("!document.querySelector('#ov form')", timeout=15000); p.wait_for_timeout(800)
        ok('admin', 'conflito: "salvar a minha mesmo assim" grava conscientemente', sql("select dados->>'obs' from dados where tabela='alunos' and id='a2'")[0][0] == 'minha alteração')
        # Receitas Extras (contratado ≠ recebido; parcial; estorno; resultado por origem)
        ev(p, "location.hash='financeiro'"); p.wait_for_timeout(400); ev(p, "A.setTab('fin','extras')"); p.wait_for_timeout(1500)
        ok('admin', 'Receitas extras: aba com resultado do mês por origem', 'Resultado de' in tx(p, 'main') and 'Receitas extras' in tx(p, 'main'))
        ev(p, 'A.extraNova()'); p.wait_for_timeout(400); p.fill('#ov [name=descricao]', 'Projeto social fictício'); p.fill('#ov [name=contratante]', 'Instituto Fictício')
        hoje = sql("select public.fin_hoje()")[0][0].isoformat()
        p.fill('#ov [name=parcelas]', f"{hoje}; 1000,00\n{hoje[:8]}28; 500,00"); clk(p); p.wait_for_timeout(2000)
        ok('admin', 'receita extra criada com 2 parcelas (contratado R$ 1.500, recebido 0)', sql("select contratado_centavos, recebido_centavos, situacao from fin_extras_v") == [(150000, 0, 'a_receber')])
        xid = sql("select id from fin_extras")[0][0]; ev(p, f"A.extraVer('{xid}')"); p.wait_for_timeout(500)
        p.locator('#ov [data-a^="extraReceber|"]').first.click(); p.wait_for_timeout(400); p.fill('#ov [name=valor]', '400,00'); clk(p); p.wait_for_timeout(2000)
        ok('admin', 'recebimento parcial: só o recebido entra no caixa', sql("select recebido_centavos, saldo_centavos, situacao from fin_extras_v") == [(40000, 110000, 'parcial')])
        ev(p, f"A.extraVer('{xid}')"); p.wait_for_timeout(500); p.locator('#ov [data-a^="extraEstorno|"]').first.click(); p.wait_for_timeout(400)
        p.fill('#ov [name=valor]', '100,00'); p.fill('#ov [name=motivo]', 'devolução fictícia'); clk(p); p.wait_for_timeout(2000)
        ok('admin', 'estorno parcial mantém o histórico (2 movimentos) e reduz o recebido', sql("select recebido_centavos from fin_extras_v")[0][0] == 30000 and sql("select count(*) from fin_extra_movs")[0][0] == 2)
        p.screenshot(path='/tmp/zunart-2027-receitas-extras-ipad.png', full_page=True)
        # CAIXA: o fechamento do app (Início/Financeiro) é o mesmo número do banco (fin_resultado_mes) — dados reais da API local
        ev(p, "closeM()"); p.wait_for_timeout(300); ev(p, f"A.extraDesp('{xid}')"); p.wait_for_timeout(400)
        p.fill('#ov [name=descricao]', 'Transporte fictício'); p.fill('#ov [name=valor]', '30,00'); clk(p); p.wait_for_timeout(2000)
        sql("insert into dados(tabela,id,dados) values ('gastos','gcx','{\"tipo\":\"var\",\"desc\":\"Gasto fictício\",\"valor\":\"45\",\"venc\":\"%s\",\"data\":\"%s\",\"pago\":true}') on conflict do nothing" % (hoje, hoje))
        p.goto(p.url.split('#')[0]); p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000); p.wait_for_timeout(1500)
        m_ = hoje[:7]
        app_ = ev(p, f"(async()=>{{await EXT.carrega();const c=caixaMes('{m_}'),d=despesaMes('{m_}');return {{entrou:c.total,saiu:Math.round(d.saiu*100),res:c.total-Math.round(d.saiu*100)}}}})()")
        s_, db_ = rpc(H.tokens()['admin'], 'fin_resultado_mes', {'comp': m_})
        ok('admin', 'CAIXA: entradas, saídas e resultado do mês no app = fin_resultado_mes (mesmos dados)', s_ == 200 and app_['entrou'] == db_['recebido_total'] and app_['saiu'] == db_['despesas_pagas'] and app_['res'] == db_['resultado'], (app_, s_, db_ and {k: db_.get(k) for k in ('recebido_total', 'despesas_pagas', 'resultado')}))
        ok('admin', 'sem erros de JS (iPad)', not errs, errs); b.close()

        # ---------------- WebKit (quando instalado)
        try:
            b, ctx, p, errs = abre(pw, 'admin@exemplo.test', CEL, 'webkit')
            ev(p, "A.novoAluno('t1')"); p.wait_for_timeout(500); p.click('#ov label.pill:has-text("2x")'); p.fill('#ov [name=nasc]', '2016-01-01')
            p.wait_for_function("/Mensalidade/.test((document.querySelector('#simPreco')||{}).innerText||'')", timeout=8000)
            ok('admin', 'WebKit: simulador funciona', 'R$ 150,00' in tx(p, '#simPreco')); p.locator('#ov .md').screenshot(path='/tmp/zunart-precos-webkit.png')
            ok('admin', 'WebKit: sem erros de JS', not errs, errs); b.close()
        except Exception as e:
            print('WebKit indisponível:', str(e).splitlines()[0])

if __name__ == '__main__':
    try:
        H.sobe()
        for m in MIG: H.roda_arquivo(m)
        T = H.tokens()
        api(T)
        navegador()
    finally:
        H.desce()
    R = [r for r in H.R if r[0] == FASE]
    ap = sum(1 for r in R if r[3]); print(f'\n{ap}/{len(R)} testes da tabela de preços pela API real + app passaram')
    for r in R:
        if not r[3]: print('FALHOU', r[1], r[2], r[4] if len(r) > 4 else '')
    sys.exit(0 if ap == len(R) else 1)
