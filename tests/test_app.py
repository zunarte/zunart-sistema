"""Testes locais do sistema Zunart com Supabase simulado e dados fictícios.
Rodar: python3 tests/test_app.py   (não acessa produção)"""
import http.server, threading, functools, os, sys, json, re, time
from playwright.sync_api import sync_playwright

def clk(p, sel='#ov .ft .btn:not(.g)'):
    """Clica em Salvar; se abriu a REVISÃO FINAL da matrícula (2026.12.16-4), confirma (mesmo fluxo de quem usa o app)."""
    p.click(sel)
    if p.query_selector('#ov .revFinal'): p.click(sel)
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H=functools.partial(http.server.SimpleHTTPRequestHandler,directory=ROOT)
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*a):pass
srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Q,directory=ROOT))
threading.Thread(target=srv.serve_forever,daemon=True).start()
URL=f'http://127.0.0.1:{srv.server_port}/index.html'
MOCK=open(os.path.join(ROOT,'tests','mock-supabase.js')).read()
FIX=open(os.path.join(ROOT,'tests','fixtures.js')).read()
RES=[]
def ok(nome,cond,extra=''):
    RES.append((nome,bool(cond),extra));print(('PASSOU ' if cond else 'FALHOU ')+nome+(' · '+str(extra) if extra and not cond else ''))

# 16-7 · calendário de teste coerente: o relógio é 15/12/2026, então as turmas fictícias t1/t2 são de 2026 (antes eram 2027 e só
# apareciam na agenda de dezembro por causa da regra antiga que "emprestava" turmas de outro ano — o defeito da auditoria P1.4).
# Suítes que testam a virada para 2027 passam ano_turmas=None (turmas de 2027 com relógio em 2026).
def abre(pw,email='admin@teste.local',vp=(1280,900),hora='2026-12-15T12:00:00-03:00',pre='',ano_turmas='2026'):
    if ano_turmas: pre=f"window.__FIX.dados.forEach(r=>{{if(r.tabela==='turmas'&&['t1','t2'].includes(r.id))r.dados.ano={json.dumps(ano_turmas)}}});"+pre
    b=pw.chromium.launch();ctx=b.new_context(viewport={'width':vp[0],'height':vp[1]})
    p=ctx.new_page();errs=[];p.on('pageerror',lambda e:errs.append(str(e)))
    p.clock.install(time=hora)
    p.route(re.compile(r'.*supabase-js.*'),lambda r:r.fulfill(status=200,content_type='application/javascript',body=MOCK))
    p.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'),lambda r:r.abort())
    p.add_init_script(FIX+f";window.__FIX.email={json.dumps(email)};"+pre)
    p.goto(URL);p.wait_for_function('typeof carregado!=="undefined"&&(carregado||document.querySelector("#load .lc b"))',timeout=10000)
    p.clock.run_for(500)
    return b,p,errs
def ev(p,js):return p.evaluate(js)
def fin(p,i):
    r=[x for x in db(p,'alunosFin') if x['id']==i];return r[0] if r else {}
def db(p,t):return p.evaluate(f"__mock.db.dados.filter(r=>r.tabela==={json.dumps(t)}).map(r=>r.dados)")
def tick(p,ms=400):p.clock.run_for(ms);p.wait_for_timeout(60)

with sync_playwright() as pw:
    # ---------- funções puras ----------
    b,p,errs=abre(pw)
    r=ev(p,"""({
      jan:addMonthDia('2027-01-31',1,31), fev:addMonthDia('2027-02-28',1,31), bis:addMonthDia('2028-01-31',1,31),
      dmF:diaMes('2027-02',31), dmB:diaMes('2028-02',31),
      p1:parseBRL('12,50'),p2:parseBRL('1.025,03'),p3:parseBRL('1025'),p4:parseBRL('12.5'),p5:parseBRL('1,2,3'),p6:parseBRL('12.5.0'),p7:parseBRL('abc'),p8:parseBRL('1.025'),
      f1:fone('99999-9999'),f2:fone('(35) 99999-9999'),f3:fone('5535999999999')})""")
    ok('dia 31: jan→fev vira 28/02',r['jan']=='2027-02-28',r['jan'])
    ok('dia 31: fev→mar volta pra 31/03',r['fev']=='2027-03-31',r['fev'])
    ok('dia 31: ano bissexto vira 29/02',r['bis']=='2028-02-29',r['bis'])
    ok('limite do mês em gastos/parceiros (diaMes)',r['dmF']=='2027-02-28' and r['dmB']=='2028-02-29')
    ok('parser: 12,50 / 1.025,03 / 1025 / 12.5',r['p1']==12.5 and r['p2']==1025.03 and r['p3']==1025 and r['p4']==12.5,r)
    ok('parser rejeita ambíguos (1,2,3 · 12.5.0 · abc)',r['p5'] is None and r['p6'] is None and r['p7'] is None,r)
    ok('parser: 1.025 = mil e vinte e cinco',r['p8']==1025)
    ok('telefone sem DDD não vira link',r['f1']=='' and r['f2']=='5535999999999' and r['f3']=='5535999999999',r)
    ok('carrega sem erro de JS',not errs,errs)
    b.close()

    # ---------- ordem: equipe antes dos dados / e-mail sem vínculo ----------
    b,p,errs=abre(pw,email='intruso@teste.local')
    calls=ev(p,'__mock.calls')
    ok('sem vínculo na equipe: não lê a tabela dados',not any(c.startswith('dados') for c in calls),calls)
    ok('sem vínculo na equipe: mostra erro',  'não foi liberado' in p.inner_text('#load'))
    b.close()
    b,p,errs=abre(pw)
    calls=ev(p,'__mock.calls');ie=calls.index('equipe:select');idd=calls.index('dados:select')
    ok('confere sessão e equipe antes de ler dados',ie<idd and calls.index('auth:getSession')<ie,calls[:6])
    b.close()

    # ---------- falha de rede com formulário preenchido + retry + clique duplo ----------
    b,p,errs=abre(pw)
    ev(p,"A.receber('a1')");tick(p)
    p.fill('#ov [name=valor]','150,00');p.fill('#ov [name=comp_txt]','texto ficticio do comprovante')
    ev(p,"__mock.fail=true");clk(p);tick(p,800)
    ok('falha de rede: formulário continua aberto',p.is_visible('#ov form [name=valor]'))
    ok('falha de rede: mostra erro e mantém o que foi digitado',p.is_visible('#ov .erroForm') and p.input_value('#ov [name=comp_txt]')=='texto ficticio do comprovante')
    ok('falha de rede: nada gravado e sem "Recebido"',len([x for x in db(p,'pagamentos') if x['aluno']=='a1'])==1 and 'Recebido' not in p.inner_text('body'))
    ok('falha de rede: vencimento do aluno não mudou na tela',ev(p,"S.alunos.find(a=>a.id==='a1').venc")=='2026-12-10')
    ev(p,"__mock.fail=false")
    p.evaluate("()=>{const b=document.querySelector('#ov .ft .btn:not(.g)');b.click();b.click()}");tick(p,800)
    pg=[x for x in db(p,'pagamentos') if x['aluno']=='a1']
    ok('retry + clique duplo: grava UMA baixa',len(pg)==2,len(pg))
    ok('sucesso só depois do banco: aparece "Recebido"','Recebido' in p.inner_text('#ov'))
    novo=[x for x in pg if x['id']!='p0'][0]
    ok('baixa grava próximo vencimento e referência',novo.get('prox')=='2027-01-10' and novo.get('ref')=='2026-12-10',novo)
    b.close()

    # ---------- resposta perdida (banco gravou, resposta falhou) ----------
    b,p,errs=abre(pw)
    ev(p,"A.receber('a1')");tick(p);p.fill('#ov [name=valor]','150')
    ev(p,"__mock.lost=true");clk(p);tick(p,800)
    ok('resposta perdida: formulário fica aberto com erro',p.is_visible('#ov .erroForm'))
    ev(p,"__mock.lost=false");clk(p);tick(p,800)
    pg=[x for x in db(p,'pagamentos') if x['aluno']=='a1']
    ok('resposta perdida + retry: não duplica a baixa',len(pg)==2,len(pg))
    b.close()

    # ---------- validação do Recebi ----------
    b,p,errs=abre(pw)
    ev(p,"A.receber('a1')");tick(p)
    for v,nome in [('-10','negativo'),('0','zero'),('abc','texto')]:
        p.fill('#ov [name=valor]',v);clk(p);tick(p)
        ok(f'Recebi recusa valor {nome}',p.is_visible('#ov .erroCampo') and len([x for x in db(p,'pagamentos') if x['aluno']=='a1'])==1)
    p.fill('#ov [name=valor]','100,00');clk(p);tick(p)
    erro=p.inner_text('#ov .erroCampo') if p.query_selector('#ov .erroCampo') else ''
    pa1=[x for x in db(p,'pagamentos') if x['aluno']=='a1']
    ok('Recebi parcial: recusado com mensagem clara',p.is_visible('#ov .erroCampo') and 'não aceita pagamento parcial' in erro,erro)
    ok('Recebi parcial: nenhuma baixa gravada e vencimento não avança (memória e banco)',len(pa1)==1 and ev(p,"S.alunos.find(a=>a.id==='a1').venc")=='2026-12-10' and fin(p,'a1').get('venc')=='2026-12-10')
    ok('Recebi parcial: não existe mais opção de quitar',p.query_selector('#ov [name=quitar]') is None and p.query_selector('#parcBox') is None)
    p.fill('#ov [name=valor]','150');p.fill('#ov [name=data]','2027-01-05');clk(p);tick(p)
    ok('Recebi recusa data futura',p.is_visible('#ov .erroCampo') and len([x for x in db(p,'pagamentos') if x['aluno']=='a1'])==1)
    b.close()

    # ---------- QR sem perder campos ----------
    b,p,errs=abre(pw)
    ev(p,"A.receber('a1')");tick(p)
    p.fill('#ov [name=valor]','123,45');p.check('#ov [name=forma][value="Dinheiro"]',force=True);p.fill('#ov [name=comp_txt]','abc')
    p.click('#btnQR');tick(p)
    ok('QR Pix aparece dentro do formulário',p.query_selector('#qrInline svg') is not None)
    ok('QR: campos continuam preenchidos',p.input_value('#ov [name=valor]')=='123,45' and p.input_value('#ov [name=comp_txt]')=='abc' and p.is_checked('#ov [name=forma][value="Dinheiro"]'))
    b.close()

    # ---------- estorno ----------
    b,p,errs=abre(pw)
    ev(p,"A.desfazerPag('p1')");tick(p)
    ok('desfazer baixa antiga é bloqueado',"Não dá pra desfazer" in p.inner_text('#ov'))
    ev(p,"closeM()");ev(p,"A.desfazerPag('p2')");tick(p)
    ok('desfazer a última pede confirmação com aluno, valor e referência','Bruno' in p.inner_text('#ov') and '15/11/2026' in p.inner_text('#ov'))
    clk(p);tick(p,800)
    ok('desfazer a última: vencimento volta e baixa some',ev(p,"S.alunos.find(a=>a.id==='a2').venc")=='2026-11-15' and not [x for x in db(p,'pagamentos') if x['id']=='p2'])
    b.close()

    # ---------- recibo histórico ----------
    b,p,errs=abre(pw)
    t1=ev(p,"textoRecibo(S.pagamentos.find(x=>x.id==='p1'))");t0=ev(p,"textoRecibo(S.pagamentos.find(x=>x.id==='p0'))")
    ok('recibo antigo usa o próximo vencimento gravado (15/11, não o atual)','15/11/2026' in t1 and '15/12/2026' not in t1,t1)
    ok('recibo sem a informação omite "Próximo vencimento"','Próximo vencimento' not in t0,t0)
    b.close()

    # ---------- dia 31: jan → fev → mar pelo fluxo Recebi ----------
    b,p,errs=abre(pw,hora='2027-02-01T10:00:00-03:00')
    for esperado in ['2027-02-28','2027-03-31']:
        ev(p,"A.receber('a3')");tick(p);p.fill('#ov [name=valor]','200');clk(p);tick(p,800);ev(p,"closeM()")
        ok(f'Recebi com dia 31 → {esperado}',ev(p,"S.alunos.find(a=>a.id==='a3').venc")==esperado,ev(p,"S.alunos.find(a=>a.id==='a3').venc"))
    ok('parceiro dia 31 em fevereiro usa 28/02',ev(p,"diaMes('2027-02',S.parceiros[0].dia)")=='2027-02-28')
    b.close()

    # ---------- meia-noite ----------
    b,p,errs=abre(pw,hora='2026-12-14T23:59:00-03:00')
    d0=ev(p,'HOJE');p.clock.run_for(90000);p.wait_for_timeout(100);d1=ev(p,'HOJE')
    ok('app aberto passa da meia-noite (São Paulo) e troca a data',d0=='2026-12-14' and d1=='2026-12-15',(d0,d1))
    b.close()

    # ---------- chamada ----------
    b,p,errs=abre(pw)
    ev(p,"S.alunos.find(a=>a.id==='a1').turma='t2'")
    ev(p,"A.chamada('t1','2026-12-01')");tick(p)
    txt=p.inner_text('#ov')
    ok('chamada antiga mantém aluno que mudou de turma','Ana Ficticia' in txt and 'Bruno Ficticio' in txt)
    ok('chamada não mostra diagnóstico em texto aberto','Orientacao ficticia' not in txt and 'Alergia ficticia' not in txt)
    ok('chamada tem acesso restrito aos cuidados (botão)',p.query_selector('#ov [data-a^="cuidados|a1"]') is not None)
    ev(p,"closeM()");ev(p,"S.alunos.find(a=>a.id==='a3').turma='t1'")
    ev(p,"A.chamada('t1','2026-12-05')");tick(p)
    ok('chamada retroativa não inclui aluno matriculado depois','Carla' not in p.inner_text('#ov'))
    ev(p,"closeM()");ev(p,"A.chamada('t1','2027-01-10')");tick(p)
    ok('chamada de data futura é bloqueada',ev(p,"document.getElementById('chData').value")=='2026-12-15')
    b.close()

    # ---------- turma cheia ----------
    b,p,errs=abre(pw)
    ev(p,"A.novoAluno('t1')");tick(p);p.fill('#ov [name=nome]','Novo Ficticio');p.select_option('#ov [name=turma]','t1')
    n0=len(db(p,'alunos'));clk(p);tick(p)
    ok('matrícula em turma lotada é bloqueada',len(db(p,'alunos'))==n0 and 'lotada' in p.inner_text('#ov'))
    p.select_option('#ov [name=turma]','');clk(p);tick(p)
    ok('matrícula exige escolher a turma',len(db(p,'alunos'))==n0 and 'Escolha a turma' in p.inner_text('#ov .erroCampo'))
    ok('autorização de imagem começa desmarcada',not p.is_checked('#ov [name=imagem]'))
    p.fill('#ov [name=tel]','991234567');p.select_option('#ov [name=turma]','t2');clk(p);tick(p)
    ok('telefone sem DDD é recusado no cadastro','DDD' in p.inner_text('#ov'))
    p.fill('#ov [name=tel]','(11) 99123-4567');clk(p);tick(p,800)
    ok('matrícula em turma com vaga funciona e só então confirma',len(db(p,'alunos'))==n0+1 and 'Matrícula feita' in p.inner_text('#ov'))
    ev(p,"closeM()")
    ev(p,"(()=>{const a=S.alunos.find(a=>a.id==='a3');a.ativo=false;a.turma='t1'})()");ev(p,"A.reativar('a3')");tick(p)
    ok('reativação em turma lotada é bloqueada',ev(p,"S.alunos.find(a=>a.id==='a3').ativo") is False)
    b.close()

    # ---------- experimental ----------
    b,p,errs=abre(pw)
    st0=ev(p,"S.exp[0].status");ev(p,"A.editExp('e1')");tick(p);p.click('#ov .ft [data-x]');tick(p)
    ok('abrir e cancelar experimental preserva o status',ev(p,"S.exp[0].status")==st0 and db(p,'exp')[0]['status']==st0,st0)
    b.close()

    # ---------- WhatsApp ----------
    b,p,errs=abre(pw)
    ev(p,"go('cobrancas')");tick(p)
    c0=ev(p,"JSON.stringify(S.alunos.find(a=>a.id==='a1').cobrado)")
    p.click('[data-a^="abreWA|"] >> nth=0');tick(p)
    ok('WhatsApp mostra o destinatário antes de abrir','Para:' in p.inner_text('#ov'))
    ok('abrir o WhatsApp não marca como avisado',ev(p,"JSON.stringify(S.alunos.find(a=>a.id==='a1').cobrado)")==c0)
    ev(p,"closeM()")
    ok('aluno sem DDD aparece como "sem DDD"',ev(p,"waBtn('92222-3333','x','')").find('sem DDD')>=0)
    ok('recibo/boas-vindas não marcam cobrança (sem marcar no clique)','marcar(' not in ev(p,"waAluno(S.alunos[0],'recibo','R')"))
    b.close()

    # ---------- gastos fixos recorrentes ----------
    b,p,errs=abre(pw)
    dez=[g for g in db(p,'gastos') if g['venc'].startswith('2026-12') and g['desc']=='Aluguel']
    ok('fixos recorrentes: copia pro mês com o dia contratual (31/12)',len(dez)==1 and dez[0]['venc']=='2026-12-31',dez)
    ev(p,"S.gastos.push({id:'gm1',tipo:'fixo',desc:'Internet',valor:90,venc:'2027-01-05',pago:false});R.mes='2027-01'")
    ev(p,"A.copiarFixos()");tick(p,800)
    jan=[g for g in db(p,'gastos') if g['venc'].startswith('2027-01')]
    ok('fixos: um lançamento manual não impede copiar os outros',any(g['desc']=='Aluguel' and g['venc']=='2027-01-31' for g in jan),jan)
    ev(p,"A.copiarFixos()");tick(p,800)
    jan2=[g for g in db(p,'gastos') if g['venc'].startswith('2027-01') and g['desc']=='Aluguel']
    ok('fixos: copiar de novo não duplica',len(jan2)==1,len(jan2))
    b.close()

    # ---------- perfis ----------
    for nome,vp in [('celular',(390,844)),('iPad retrato',(820,1180)),('iPad paisagem',(1180,820))]:
        b,p,errs=abre(pw,vp=vp)
        ev(p,"go('cobrancas')");tick(p)
        rb=p.query_selector('#main [data-a^="receber|"]')
        ok(f'admin/{nome}: "Recebi" visível com texto',rb is not None and rb.is_visible() and 'Recebi' in rb.inner_text())
        ev(p,"__mock.fail=true");ev(p,"S.gastos[0].desc='x';save()");tick(p,600)
        ok(f'admin/{nome}: erro de gravação fica na tela com "Tentar de novo"',p.is_visible('#sync') and 'Tentar de novo' in p.inner_text('#sync'))
        p.clock.run_for(10000);p.wait_for_timeout(50)
        ok(f'admin/{nome}: erro continua na tela depois de 10s (sem recarga automática)','Tentar de novo' in p.inner_text('#sync'))
        ev(p,"__mock.fail=false");p.click('#sync button');tick(p,600)
        ok(f'admin/{nome}: "Tentar de novo" grava e mostra Salvo','Salvo' in p.inner_text('#sync'))
        b.close()
    b,p,errs=abre(pw,email='equipe@teste.local',vp=(820,1180))
    nav=p.inner_text('#side')+p.inner_text('#bnav')
    ok('equipe: sem Cobranças, Financeiro e Ajustes no menu',all(x not in nav for x in ['Cobranças','Financeiro','Ajustes']))
    ok('equipe: Início sem valores',('R$' not in p.inner_text('#main')))
    ev(p,"A.abrirTurma('t1')");tick(p)
    ok('equipe: turma sem Recebi/vencimento/status',p.query_selector('#main [data-a^="receber|"]') is None and 'Vencimento' not in p.inner_text('#main'))
    ev(p,"A.verAluno('a1')");tick(p)
    ok('equipe: ficha sem mensalidade e sem pagamentos','Mensalidade' not in p.inner_text('#main') and 'R$' not in p.inner_text('#main'))
    ev(p,"A.receber('a1')");tick(p)
    ok('equipe: ação Receber é negada mesmo chamada direto',not p.is_visible('#ov [name=valor]'))
    for f in ["A.desfazerPag('p2')","A.recibo('p1')","A.verComp('p1')","pixQR(10,'x')","A.backup()"]:
        ev(p,"closeM()");ev(p,f);tick(p)
        ok(f'equipe: {f} negado',not p.is_visible('#ov .md') or 'Comprovante' not in p.inner_text('#ov'))
    ev(p,"closeM()");ev(p,"A.novoRapido()");tick(p)
    ok('equipe: menu rápido sem Receber','Receber' not in p.inner_text('#ov'))
    ev(p,"closeM()");ev(p,"A.editAluno('a1')");tick(p)
    ok('equipe: editar aluno sem valor/vencimento/isento',p.query_selector('#ov [name=valor]') is None and p.query_selector('#ov [name=venc]') is None)
    ev(p,"closeM()");ev(p,"A.chamada('t1')");tick(p);clk(p);tick(p,800)
    # 2026-12-16 (redesign): a chamada nova começa SEM registro (ausência de registro ≠ falta); salvar com gente sem registro pede confirmação
    ok('equipe: chamada com aluno sem registro pede confirmação antes de salvar','sem registro' in p.inner_text('#ov') and not any(x['id']=='t1_2026-12-15' for x in db(p,'chamadas')))
    p.click('#ov #chTodos');tick(p);clk(p);tick(p,800)
    ok('equipe: continua fazendo chamada',any(x['id']=='t1_2026-12-15' for x in db(p,'chamadas')))
    ok('equipe: sem erros de JS',not errs,errs)
    b.close()

    # ---------- campos financeiros separados da ficha (alunosFin) ----------
    FINK=['valor','venc','isento','dia','cobrado']
    b,p,errs=abre(pw)
    ok('admin: ficha carrega mensalidade/vencimento vindos de alunosFin',ev(p,"(()=>{const a=S.alunos.find(a=>a.id==='a1');return a.valor===150&&a.venc==='2026-12-10'})()"))
    ok('admin: aluno no formato antigo (financeiro na ficha) continua lido',ev(p,"S.alunos.find(a=>a.id==='a2').venc")=='2026-12-15')
    n0=len(ev(p,"__mock.calls.filter(c=>c==='dados:upsert')"))
    ev(p,"A.receber('a1')");tick(p);p.fill('#ov [name=valor]','150');clk(p);tick(p,800)
    a1=[x for x in db(p,'alunos') if x['id']=='a1'][0]
    ok('admin baixa: vencimento novo vai para alunosFin',fin(p,'a1').get('venc')=='2027-01-10',fin(p,'a1'))
    ok('admin baixa: linha da ficha sai sem campos financeiros',not any(k in a1 for k in FINK),a1)
    ok('admin baixa: ficha, financeiro e pagamento no mesmo envio',len(ev(p,"__mock.calls.filter(c=>c==='dados:upsert')"))==n0+1)
    ev(p,"closeM()");ev(p,"A.editAluno('a2')");tick(p);clk(p);tick(p,800)
    a2=[x for x in db(p,'alunos') if x['id']=='a2'][0]
    ok('admin: salvar aluno antigo migra o financeiro para alunosFin',fin(p,'a2').get('venc')=='2026-12-15' and not any(k in a2 for k in FINK),(a2,fin(p,'a2')))
    b.close()
    b,p,errs=abre(pw,email='equipe@teste.local')
    al=ev(p,"JSON.stringify(S.alunos.find(a=>a.id==='a1'))")
    ok('equipe: app não recebe alunosFin (sem valor e sem vencimento na memória)',ev(p,"(()=>{const a=S.alunos.find(a=>a.id==='a1');return !a.venc&&a.valor==null&&!a.dia&&!a.cobrado&&!a.isento})()"),al)
    ev(p,"A.editAluno('a1')");tick(p);p.fill('#ov [name=nome]','Ana Ficticia Editada');clk(p);tick(p,800)
    a1=[x for x in db(p,'alunos') if x['id']=='a1'][0]
    ok('equipe edita ficha: salva sem campos financeiros e sem tocar no financeiro',a1['nome']=='Ana Ficticia Editada' and not any(k in a1 for k in FINK) and fin(p,'a1').get('venc')=='2026-12-10',(a1,fin(p,'a1')))
    ev(p,"closeM()");ev(p,"A.novoAluno('t2')");tick(p)
    p.fill('#ov [name=nome]','Matricula Equipe');p.select_option('#ov [name=turma]','t2');p.fill('#ov [name=tel]','(11) 95555-5555');clk(p);tick(p,800)
    ok('equipe matricula aluno pelo formulário (sem campo de vencimento)',any(x.get('nome')=='Matricula Equipe' for x in db(p,'alunos')) and 'Matrícula feita' in p.inner_text('#ov'))
    ok('equipe: sem erros de JS na ficha',not errs,errs)
    b.close()

    # ---------- mensalidade padrão e chave Pix só para admin ----------
    b,p,errs=abre(pw,email='equipe@teste.local')
    ok('equipe: configuração carregada sem valorPadrao e sem pix',ev(p,"!('valorPadrao' in S.config)&&!('pix' in S.config)"),ev(p,"Object.keys(S.config)"))
    ok('equipe: configuração operacional (mensagens, nome da escola) carregada',ev(p,"!!S.config.msgs.boasvindas&&!!S.config.escola"))
    tudo=ev(p,"JSON.stringify({c:S.config,s:SNAP.config,m:Object.keys(S.config.msgs).map(k=>msgAluno(S.alunos[0],k))})")
    ok('equipe: chave Pix e mensalidade padrão não aparecem em config, snapshot nem mensagens prontas','teste@pix.local' not in tudo and 'valorPadrao' not in tudo,tudo[:300])
    ev(p,"A.editAluno('a1')");tick(p);p.fill('#ov [name=nome]','Ana Ficticia Dois');clk(p);tick(p,800)
    env=ev(p,"__mock.ups")
    ok('equipe: salvar ficha não envia configuração nem alunosFin',len(env)>0 and not any(r.get('tabela') in ('config','alunosFin') for r in env) and [x for x in db(p,'alunos') if x['id']=='a1'][0]['nome']=='Ana Ficticia Dois')
    ok('equipe: valores da escola intactos no banco',ev(p,"__mock.db.dados.filter(r=>r.tabela==='config'&&['valorPadrao','pix'].includes(r.id)).map(r=>r.dados).join('|')")=='150|teste@pix.local')
    ok('equipe: sem erros de JS com config restrita',not errs,errs)
    b.close()
    b,p,errs=abre(pw)
    ok('admin: lê mensalidade padrão e chave Pix',ev(p,"S.config.valorPadrao")==150 and ev(p,"S.config.pix")=='teste@pix.local')
    ev(p,"location.hash='ajustes'");tick(p,400)
    k0=ev(p,"Object.keys(S.config.msgs)[0]")
    p.fill('#cfg [name=valorPadrao]','175');p.fill('#cfg [name=pix]','nova@pix.local')
    p.fill(f'#cfg [name=m_{k0}]','Oi! Pix: nova@pix.local obrigado')
    p.click('#cfg button:has-text("Salvar escola e mensagens")');tick(p,800)   # 16-7: Salvar identificado por seção
    cfg={r['id']:r['dados'] for r in ev(p,"__mock.db.dados.filter(r=>r.tabela==='config')")}
    ok('admin: altera mensalidade padrão e chave Pix no banco',cfg.get('valorPadrao')==175 and cfg.get('pix')=='nova@pix.local',{k:cfg.get(k) for k in ('valorPadrao','pix')})
    ok('admin: mensagem com a chave escrita é salva com {pix}','nova@pix.local' not in json.dumps(cfg.get('msgs')) and '{pix}' in cfg['msgs'][k0],cfg.get('msgs',{}).get(k0))
    ev(p,"(()=>{const a=S.alunos.find(a=>a.id==='a1');a.valor=null})()");ev(p,"A.receber('a1')");tick(p)
    ok('admin: aluno sem preço próprio recebe a mensalidade padrão',p.input_value('#ov [name=valor]')=='175,00',p.input_value('#ov [name=valor]'))
    p.click('#btnQR');tick(p)
    ok('admin: QR Pix gerado com a chave nova',p.query_selector('#qrInline svg') is not None and 'nova@pix.local' in ev(p,"pixPayload(175)"))
    m=ev(p,"msgAluno(S.alunos.find(a=>a.id==='a1'),'vencido')")
    ok('admin: mensagem de cobrança sai com a chave e o Pix copia e cola',('nova@pix.local' in m) and ('br.gov.bcb.pix' in m),m[-300:])
    ok('admin: sem erros de JS nos ajustes',not errs,errs)
    b.close()

    # ---------- recusas do banco (travas da migração 20261215) ----------
    b,p,errs=abre(pw)
    ev(p,"""__mock.fail={code:'23505',message:'duplicate key value violates unique constraint "dados_pagamento_parcela_uniq"'}""")
    ev(p,"A.receber('a1')");tick(p);p.fill('#ov [name=valor]','150');clk(p);tick(p,800)
    t=p.inner_text('#ov .erroForm') if p.query_selector('#ov .erroForm') else ''
    ok('baixa recusada pelo banco (parcela já paga): aviso claro e vencimento não avança','já foi recebida' in t and ev(p,"S.alunos.find(a=>a.id==='a1').venc")=='2026-12-10',t)
    ev(p,"closeM()");ev(p,"""__mock.fail={code:'P0001',message:'ZUNART_TURMA_LOTADA: turma t2 com 5 de 5 vagas ocupadas'}""")
    n0=len(ev(p,"S.alunos"))
    ev(p,"A.novoAluno('t2')");tick(p);p.fill('#ov [name=nome]','Corrida Ficticia');p.select_option('#ov [name=turma]','t2');clk(p);tick(p,800)
    t=p.inner_text('#ov .erroForm') if p.query_selector('#ov .erroForm') else ''
    ok('matrícula recusada pelo banco (lotou): aviso claro, nada entra na lista','turma lotou' in t and len(ev(p,"S.alunos"))==n0,t)
    ev(p,"closeM()");ev(p,"""__mock.fail={code:'P0001',message:'ZUNART_APP_DESATUALIZADO: linha de aluno não aceita campos financeiros'}""")
    ev(p,"A.editAluno('a1')");tick(p);clk(p);tick(p,800)
    t=p.inner_text('#ov .erroForm') if p.query_selector('#ov .erroForm') else ''
    ok('recusa de app desatualizado: pede pra atualizar','versão antiga' in t,t)
    ok('recusas do banco: sem erros de JS',not errs,errs)
    b.close()

srv.shutdown()
falhas=[r for r in RES if not r[1]]
print(f"\n{len(RES)-len(falhas)}/{len(RES)} testes passaram")
sys.exit(1 if falhas else 0)
