"""Revisão da interface. Somente Chromium isolado, dataset fictício e Supabase simulado."""
import os
import re
from pathlib import Path
from test_redesign import sync_playwright, FIX, MOCK, URL

def testar(browser, largura):
    ctx = browser.new_context(viewport={'width':largura,'height':844 if largura==390 else 1100},
                              has_touch=True, locale='pt-BR', timezone_id='America/Sao_Paulo',
                              service_workers='block')
    ctx.route('**/*', lambda r: r.continue_() if r.request.url.startswith('http://127.0.0.1:') else r.abort())
    p = ctx.new_page()
    p.set_default_timeout(3000)
    erros = []
    p.on('pageerror', lambda e: erros.append(str(e)))
    p.clock.install(time='2026-12-17T12:00:00-03:00')
    p.add_init_script(FIX)
    script = re.compile('.*supabase-js.*')
    p.route(script,lambda r:r.fulfill(content_type='application/javascript',body=MOCK.replace('session:true','session:false')))
    p.goto(URL)
    p.wait_for_selector('#loginEmail')
    p.keyboard.press('Tab')
    assert p.evaluate('document.activeElement.name')=='email'
    assert p.locator('#interior').is_hidden()
    p.locator('.senha button').click()
    assert p.locator('#loginSenha').get_attribute('type')=='text'
    p.locator('.senha button').click()
    assert p.locator('#loginSenha').get_attribute('type')=='password'
    p.unroute(script)
    p.route(script,lambda r:r.fulfill(content_type='application/javascript',body=MOCK))
    p.reload()
    p.wait_for_function('carregado')
    ev=p.evaluate
    ev("""()=>{ S.alunos[0].nome='Maria Eduarda da Silva dos Santos Albuquerque';
      S.turmas.push({id:'antiga',ano:'2026',dias:'Ter/Qui',faixa:'Adultos',hora:'19:10',cap:'12'});
      S.config.calendario=[];FIN2=true;
      F$.cob=['aberta','aberta','prevista','paga','cancelada'].map((s,i)=>({
        id:'c'+i,aluno_id:'a1',responsavel_id:'r1',tipo:'mensalidade',competencia:i===2?'2027-01':'2026-12',
        situacao:s,saldo_centavos:i<3?14900:0,valor_final_centavos:14900,valor_original_centavos:14900,
        recebido_centavos:i===3?14900:0,vencimento:['2026-12-15','2026-12-17','2027-01-20','2026-12-04','2026-12-01'][i]}));
      F$.resp=[{id:'r1',nome:'Responsável Fictício',tel:'11999999999'}];FIN.recalcHoje();render()
    }""")
    def validar(nome):
        p.clock.run_for(400)
        p.wait_for_timeout(100)
        assert not erros, (nome,erros)
        assert ev('document.documentElement.scrollWidth<=innerWidth'),(largura,nome)
        assert ev("""[...document.querySelectorAll('main .tab,main .cobrar button,#bnav a')].filter(x=>x.offsetWidth)
              .every(x=>x.scrollWidth<=x.clientWidth+1 && x.offsetHeight>=40)"""),(nome,ev("""[...document.querySelectorAll('main .tab,main .cobrar button,#bnav a')].filter(x=>x.offsetWidth&&x.scrollWidth>x.clientWidth+1).map(x=>x.textContent)"""))
        if os.environ.get('CAPTURAS_UX'):
            destino=Path(os.environ['CAPTURAS_UX'])
            destino.mkdir(exist_ok=True,parents=True)
            p.screenshot(path=destino/f'{largura}-{nome}.png')
    def ir(pagina):
        ev("v=>{location.hash=v;scrollTo(0,0)}",pagina)
        p.wait_for_function("v=>R.page===v",arg=pagina)
        validar(pagina)
    assert p.locator('.bnav').is_visible()==(largura<700)
    assert p.locator('#side').is_visible()==(largura>=700)
    assert ev("anoTrabalho()") == 2027
    assert p.locator('main [data-a=novoAluno]').count()==1
    assert p.locator('main [data-a=assistente]').count()==1
    assert p.locator('.cobrar').count()==2
    assert ev("document.querySelector('.nav[href=\"#cobrancas\"] .cnt').textContent")=='2'
    ocupacao=ev("ocupacaoAno().pct")
    assert ocupacao in p.locator('main .kpi.hl').inner_text()
    p.locator('.cobrar').first.scroll_into_view_if_needed()
    validar('cobrar')
    if largura == 390:
        assert p.locator('.mlogo').bounding_box()['height'] < 90
    p.locator('.cobrar [data-a="finReceber|c1"]').click()
    validar('receber')
    assert p.locator('[data-cob]:checked').get_attribute('data-cob')=='c1'
    assert ev("document.querySelector('#ov .md').scrollWidth<=innerWidth"),ev("[...document.querySelectorAll('#ov *')].filter(x=>x.getBoundingClientRect().right>innerWidth+1).map(x=>[x.tagName,x.className,x.textContent.slice(0,14),x.offsetWidth]).slice(0,10)")
    ev("closeM();status('ok')")
    p.clock.run_for(2300)
    assert p.locator('#sync').is_hidden()
    assert p.locator('.fab:visible').count()==1
    p.locator('.fab:visible').click()
    assert p.locator('#ov .md').is_visible()
    ev('closeM()')
    ir('cobrancas')
    assert p.locator('main .lote').count()==3
    for aba in ('pagos','cancelados','previstas'):
        p.locator(f'[data-a="setTab|cobf|{aba}"]').click()
        assert p.locator('.frow').count()==1
        assert 'em aberto' not in p.locator('main .top .sub').inner_text().lower()
    ir('turmas')
    p.locator('[data-a="vistaGrade|grade"]').click()
    validar('grade')
    assert p.locator('.gcell').count()>0
    ir('agenda')
    p.locator('[data-a="agVer|mes"]').click()
    validar('mes')
    assert 'Natal' in p.locator('[data-a="agDia|2026-12-25"]').inner_text()
    ir('alunos')
    assert not p.locator('main .tag:text-is("Em dia")').count()
    ir('funil')
    assert str(p.locator('.exper').count()) in p.locator('[data-a="setTab|funil|exp"]').inner_text()
    ev("""()=>{
        F$.pag=['recibo001','recibo002'].map(id=>({id,valor_bruto_centavos:14900,liquido_centavos:14900,
            data_pagamento:HOJE,conciliacao:'pendente',forma:'pix',responsavel_id:'r1'}));
        F$.aloc=F$.pag.map(p=>({pagamento_id:p.id,valor_centavos:14900,cobranca_id:'c3'}));
    }""")
    ir('financeiro')
    for aba in ['indic','mens','concil','parc','eventos','fixo','var','extras','resumo']:
        p.locator(f'[data-a="setTab|fin|{aba}"]').click()
        validar(aba)
        if aba=='concil':
            linhas=p.locator('.conciliar').all_inner_texts()
            assert len(linhas)==2 and linhas[0]!=linhas[1] and all('Maria Eduarda' in l for l in linhas)
        if aba=='indic': assert ocupacao in p.locator('main').inner_text()
        if aba in ('concil','eventos'): assert not p.locator('main .mnav').count()
    ir('ajustes')
    assert not p.locator('#cardAsaas input').first.is_visible()
    p.locator('#cardAsaas summary').click()
    ev('render()')
    assert p.locator('#cardAsaas input').first.is_visible()
    ev("TAB_OK=true;F$.tab={itens:{}};render()")
    p.locator('[name=pv_matricula]').fill('95')
    assert p.locator('.prow.pendente').count()==1
    validar('precos')
    ev("A.novoAluno()")
    validar('cadastro')
    assert ev("document.querySelector('#ov .md').scrollWidth<=innerWidth"),ev("[...document.querySelectorAll('#ov *')].filter(x=>x.getBoundingClientRect().right>innerWidth+1).map(x=>[x.tagName,x.className,x.textContent.slice(0,14),x.offsetWidth]).slice(0,10)")
    # Banco anterior a 21–28. A matrícula continua com cobrança integral e taxa separada.
    ev("closeM();F$.bancoAnterior=true;A.novoAluno()")
    assert not p.locator('#ov [name=dia_venc]').count()
    chamadas=ev("""async()=>{
      closeM();const chamadas=[];
      F$.planos=[{id:'p1',nome:'Tabela 2x/semana',ativo:true,tipo:'mensalidade'}];
      FIN.carrega=async()=>{};
      rpc=async(fn,args)=>{
        chamadas.push([fn,args]);
        if(fn==='fin_calcular_preco')return {valor_final:14900};
        if(fn==='fin_cobrar_taxa')return {cobranca_id:'taxa'};
        return 'id';
      };
      await FIN.posMatriculaTabela({id:'novo',nome:'Teste',desde:HOJE},{freq:'2'});
      return chamadas
    }""")
    nomes=[x[0] for x in chamadas]
    assert nomes.count('fin_definir_contrato')==nomes.count('fin_criar_cobranca')==nomes.count('fin_cobrar_taxa')==1,nomes
    assert 'fin_mensalidade_inicial' not in nomes and 'fin_matricula_contrato' not in nomes
    mensal=chamadas[nomes.index('fin_criar_cobranca')][1]['p']
    assert mensal['valor_original_centavos']==14900 and mensal['vencimento']=='2026-12-17'
    ctx.close()
    print(f'PASSOU interface, cálculos e modais em {largura}px')

if __name__=='__main__':
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        for w in (390,820,1366):
            testar(browser,w)
        browser.close()
