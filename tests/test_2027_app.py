"""Regras 2027 no app (Supabase SIMULADO, dados fictícios): grade por ano, vagas por sessão, 1x/2x, experimental,
avulsa, chamada da data, 4 faltas, trancamento, vencimento em dia útil, busca de pagamentos, perfis.
Supabase SIMULADO + dados FICTÍCIOS (tests/fixtures.js). Não acessa produção.
Rodar: python3 tests/test_redesign.py
"""
import base64, io, json, os, re, sys, struct, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright
import functools, http.server, threading, types

def clk(p, sel='#ov .ft .btn:not(.g)'):
    """Clica em Salvar; se abriu a REVISÃO FINAL da matrícula (2026.12.16-4), confirma (mesmo fluxo de quem usa o app)."""
    p.click(sel)
    if p.query_selector('#ov .revFinal'): p.click(sel)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
class _Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
_srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(_Q, directory=ROOT)); threading.Thread(target=_srv.serve_forever, daemon=True).start()
URL = f'http://127.0.0.1:{_srv.server_port}/index.html'
MOCK = open(os.path.join(ROOT, 'tests', 'mock-supabase.js'), encoding='utf-8').read(); FIX = open(os.path.join(ROOT, 'tests', 'fixtures.js'), encoding='utf-8').read()
def _abre(pw, email='admin@teste.local', vp=(1280, 900), hora='2026-12-15T12:00:00-03:00', pre=''):
    b = pw.chromium.launch(); ctx = b.new_context(viewport={'width': vp[0], 'height': vp[1]}, has_touch=vp[0] < 1100)
    p = ctx.new_page(); errs = []; p.on('pageerror', lambda e: errs.append(str(e))); p.clock.install(time=hora)
    p.route(re.compile(r'.*supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=MOCK))
    p.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
    p.add_init_script(FIX + f";window.__FIX.email={json.dumps(email)};" + pre)
    p.goto(URL); p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=10000); p.clock.run_for(500)
    return b, p, errs
def _tick(p, ms=400): p.clock.run_for(ms); p.wait_for_timeout(60)
def _db(p, t): return p.evaluate(f"__mock.db.dados.filter(r=>r.tabela==={json.dumps(t)}).map(r=>r.dados)")
T = types.SimpleNamespace(abre=_abre, tick=_tick, db=_db)

RES = []
def ok(nome, cond, extra=''):
    RES.append((nome, bool(cond))); print(('PASSOU ' if cond else 'FALHOU ') + nome + (' · ' + str(extra)[:300] if extra and not cond else ''))
def tx(p, sel='#ov'): return p.inner_text(sel).replace('\xa0', ' ')

def png(w=640, h=480):
    """PNG fictício gerado aqui (sem foto de pessoa real)."""
    raw = b''.join(b'\x00' + b''.join(bytes((x * 255 // w, y * 255 // h, 160)) for x in range(w)) for y in range(h))
    ch = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(raw, 6)) + ch(b'IEND', b'')

def main():
    with sync_playwright() as pw:
        b, p, errs = T.abre(pw, vp=(1366, 900), hora='2026-12-15T16:30:00-03:00'); ev = lambda js: p.evaluate(js); tick = lambda ms=400: T.tick(p, ms)
        ev("location.hash='turmas'"); tick()
        ev("A.anoGrade(2028)"); tick(); ok('ano sem turmas: oferece "Criar grade oficial"', 'Criar grade oficial 2028' in tx(p, 'main'))
        ev("A.criarGrade(2028)"); tick(); clk(p); tick(800)
        ts = ev("S.turmas.filter(t=>t.ano==='2028').length"); se = ev("S.turmas.filter(t=>t.ano==='2028').reduce((s,t)=>s+diasTurma(t).length,0)")
        ok('grade oficial: 11 grupos e 20 sessões, cap 12, 50 min', ts == 11 and se == 20 and ev("S.turmas.filter(t=>t.ano==='2028').every(t=>t.cap==='12'&&t.duracao==='50')"), (ts, se))
        ok('grade visual: 20 células clicáveis com ocupação', p.locator('main .gcell').count() == 20 and '0/12' in tx(p, 'main'))
        ok('grade: lugar semanal ≠ aluno único (texto explicativo)', 'alunos únicos' in tx(p, 'main') and '240 lugares' in tx(p, 'main'))
        p.locator('main .gcell').first.click(); tick()
        ok('sessão: ações de turma, matrícula, experimental, avulsa e lista de espera', all(x in tx(p) for x in ('Abrir turma', 'Matricular', 'Experimental', 'Aula avulsa', 'Lista de espera')))
        ev('closeM()')
        ok('grade de outro ano não mexe nas turmas antigas', ev("S.turmas.filter(t=>t.ano==='2027').length") == 2)
        # isolamento por ano na agenda/início
        ok('agenda 2028: só turmas de 2028 (oficial é estrita)', ev("aulasDe('2028-02-08').every(x=>x.t.ano==='2028')") and ev("aulasDe('2028-02-08').length") == 5)
        # 16-7 (auditoria P1.4): a data real manda. Em dezembro/2026 a agenda NÃO mostra turmas de 2027 (antes "emprestava" turmas de outro ano)
        ok('agenda 2026: sem turmas de 2026, a agenda de dezembro NÃO inventa aulas de 2027/2028', not ev("aulasDe('2026-12-14').some(x=>x.t.ano==='2027'||x.t.ano==='2028')"), ev("aulasDe('2026-12-14').map(x=>x.t.id+':'+x.t.ano)"))
        ok('agenda 2026: próxima aula aponta para a grade futura (2027), sem dizer que é hoje', (ev("(proximaAula()||{}).d") or '') >= '2027-01-01', ev("proximaAula()&&proximaAula().d"))
        # vagas por sessão: 1x escolhe o dia, 2x só com vaga nos dois
        tid = ev("S.turmas.find(t=>t.id==='g2028-aa-1810').id")
        ev(f"for(let i=0;i<12;i++)S.alunos.push({{id:'q'+i,nome:'Quarta '+i,turma:'{tid}',ativo:true,freq:1,dia1x:'qua',desde:'2026-01-01'}})")
        ev(f"A.novoAluno('{tid}')"); tick(); p.fill('#ov [name=nome]', 'Teste Sessao'); p.select_option('#ov [name=turma]', tid); p.click('#ov label.pill:has-text("2x")'); tick(200)
        ok('2x bloqueado quando um dos dias está lotado (aviso)', 'lotado' in tx(p, '#diaBox'))
        p.click('#ov label.pill:has-text("1x")'); tick(200)
        ok('1x: mostra os dias com vagas e marca o lotado', 'Seg · 12 vaga(s)' in tx(p, '#diaBox') and 'Qua · lotada' in tx(p, '#diaBox'), tx(p, '#diaBox'))
        clk(p); tick()
        ok('1x sem escolher o dia: pede o dia', 'escolha o dia' in tx(p))
        p.click('#diaBox label:has-text("Seg")'); clk(p); tick(800)
        ok('1x na segunda entra', ev("S.alunos.some(a=>a.nome==='Teste Sessao'&&a.dia1x==='seg'&&a.freq===1)"))
        ev('closeM()')
        ok('sexta (Adultos) só 1x: opção 2x desabilitada', (ev("A.novoAluno('g2028-ad-1910')"), tick(), p.is_disabled('#ov [name=freq][value=\"2\"]'))[2])
        ev('closeM()')
        # experimental ocupa a vaga na data; lotou → lista de espera; uma por pessoa
        ev(f"for(let i=0;i<12;i++)S.alunos.push({{id:'s'+i,nome:'Seg '+i,turma:'g2028-pa-1710s',ativo:true,freq:2,desde:'2026-01-01'}})")
        ev("A.novaExp({turma:'g2028-pa-1710s',data:'2028-02-07'})"); tick(); p.fill('#ov [name=nome]', 'Exp Lotada'); clk(p); tick()
        ok('experimental em sessão lotada: avisa e oferece lista de espera', 'Lotada nessa data' in tx(p) and p.locator('#ov button:has-text("lista de espera")').count() == 1)
        p.click('#ov button:has-text("lista de espera")'); tick(); clk(p); tick(500)
        ok('lista de espera guarda a turma desejada', ev("S.espera.some(e=>e.nome==='Exp Lotada'&&e.turma==='g2028-pa-1710s')"))
        ev("S.exp.push({id:'jaFez',nome:'Ja Fez',tel:'(11) 98888-7777',status:'veio',data:'2026-11-01'})")
        ev("A.novaExp({})"); tick(); p.fill('#ov [name=nome]', 'Ja Fez'); p.fill('#ov [name=tel]', '11988887777'); clk(p); tick()
        ok('experimental gratuita: uma por pessoa (mesmo WhatsApp)', 'já fez a aula experimental' in tx(p))
        ev('closeM()')
        # avulsa + chamada da data
        # regra da auditoria: a data precisa ser do ano da turma (fixture t2 é '2027' rodando em 2026) e a residência precisa ser confirmada
        ev("A.novaAvulsa({turma:'t2',data:'2026-12-15'})"); tick()
        # 16-7: com a data em 2026, a turma de 2027 nem é oferecida (antes era oferecida e recusada ao salvar)
        ok('avulsa: data fora do ano da turma → turma de 2027 não é oferecida para aula em 2026', p.locator("#ov [name=turma] option[value='t2']").count() == 0 and ev("(S.avulsas||[]).length") == 0)
        ev("closeM();turma('t2').ano='2026'")
        ev("A.novaAvulsa({turma:'t2',data:'2026-12-15'})"); tick(); p.fill('#ov [name=nome]', 'Visitante Ficticio'); p.fill('#ov [name=cidade]', 'Outra'); clk(p); tick(300)
        ok('avulsa: sem cidade-base configurada, exige confirmar que mora fora', 'mora fora' in tx(p) and ev("(S.avulsas||[]).length") == 0)
        ev("closeM()")
        ev("A.novaAvulsa({turma:'t2',data:'2026-12-15'})"); tick(); p.fill('#ov [name=nome]', 'Visitante Ficticio'); p.fill('#ov [name=cidade]', 'Outra'); p.check('#ov [name=nao_residente]'); clk(p); tick(500)
        ok('aula avulsa salva sem criar aluno', ev("(S.avulsas||[]).length") == 1 and not ev("S.alunos.some(a=>a.nome==='Visitante Ficticio')"))
        ev("location.hash='funil'"); tick(); ev("A.setTab('funil','avulsa')"); tick()
        ok('aba Aulas avulsas lista a aula', 'Visitante Ficticio' in tx(p, 'main'))
        ev("A.chamada('t2','2026-12-15')"); tick()
        ok('chamada da data inclui a avulsa (marcada)', 'Visitante Ficticio' in tx(p) and 'Avulsa' in tx(p))
        ev("closeM();turma('t2').ano='2027'")
        # 4 faltas seguidas
        ev("['2026-11-24','2026-11-26','2026-12-01','2026-12-03'].forEach((d,i)=>S.chamadas.push({id:'t2_'+d,turma:'t2',data:d,presentes:[],ausentes:['a3'],justificadas:[]}))")
        ok('4 faltas seguidas sem justificativa → revisão', ev("emRisco(S.alunos.find(a=>a.id==='a3'))") is True)
        ev("S.chamadas.find(c=>c.id==='t2_2026-12-03').ausentes=[];S.chamadas.find(c=>c.id==='t2_2026-12-03').justificadas=['a3']")
        ok('falta justificada não conta para as 4 seguidas', ev("emRisco(S.alunos.find(a=>a.id==='a3'))") is False)
        ev("S.chamadas.find(c=>c.id==='t2_2026-12-03').ausentes=['a3'];S.chamadas.find(c=>c.id==='t2_2026-12-03').justificadas=[]")
        ev("A.faltasHist('a3')"); tick()
        ok('histórico de faltas e aviso de que a vaga não é liberada sozinha', 'não</b> é liberada' in p.inner_html('#ov') and tx(p).count('falta') >= 4)
        ok('vaga não foi liberada', ev("S.alunos.find(a=>a.id==='a3').ativo") is True)
        ev('closeM()')
        # trancamento (modo atual, sem financeiro novo)
        ev("A.trancar('a3')"); tick(); clk(p); tick(600)
        ok('trancado: marcado na ficha e continua ocupando a vaga', ev("trancado(S.alunos.find(a=>a.id==='a3'))") and ev("S.alunos.find(a=>a.id==='a3').ativo") is True)
        # 16-7: t2 é de 2027 e a aula é de 2026 → primeiro o aviso "Chamada fora do ano" (sem lista de presença); só segue confirmando
        ok('chamada fora do ano: avisa antes e não mostra a lista de presença', (ev("A.chamada('t2','2026-12-17')"), tick(), 'Chamada fora do ano' in tx(p) and p.locator('#ov .tb').count() == 0)[2])
        ok('trancado não aparece na chamada (aviso de vaga reservada)', (ev("closeM();A.chamadaFora('t2','2026-12-17')"), tick(), 'Carla' not in tx(p) and 'trancado' in tx(p))[2])
        ev('closeM()')
        # vencimento em dia útil (mesma regra do banco)
        ev("S.config.calendario=[{id:'f',tipo:'feriado',data:'2027-01-01',titulo:'x'}]")
        ok('vencimento no app: domingo → segunda; feriado → próximo dia útil; fevereiro curto', ev("[vencDe('2027-01',10),vencDe('2027-01',1),vencDe('2027-02',31),vencDe('2028-02',30)].join()") == '2027-01-11,2027-01-04,2027-03-01,2028-02-29')
        # busca de pagamentos
        ev("S.pagamentos.push({id:'pgx',aluno:'a1',data:'2026-12-02',valor:149,forma:'Pix'})")
        ev("A.busca('ana')"); tick()
        ok('busca encontra pagamentos pelo nome (achar pagamento rápido)', 'PAGAMENTOS' in tx(p).upper() and '149,00' in tx(p))
        ok('sem erros de JS (admin)', not errs, errs); b.close()
        # equipe
        b, p, errs = T.abre(pw, email='equipe@teste.local', vp=(390, 844), hora='2026-12-15T16:30:00-03:00'); ev = lambda js: p.evaluate(js); tick = lambda ms=400: T.tick(p, ms)
        ev("location.hash='turmas'"); tick()
        ok('equipe vê a grade sem botão de criar grade', 'Criar grade' not in tx(p, 'main'))
        ev("A.editAluno('a1')"); tick()
        ok('equipe: ficha sem trancar/preço', 'trancar' not in tx(p).lower() and 'R$' not in tx(p))
        ev('closeM()'); ev("A.trancar('a1')"); tick()
        ok('equipe não tranca (financeiro)', not ev("trancado(S.alunos.find(a=>a.id==='a1'))"))
        ev("A.busca('ana')"); tick(); ok('equipe: busca sem pagamentos', 'PAGAMENTOS' not in tx(p).upper())
        ok('sem erros de JS (equipe)', not errs, errs); b.close()
        # iPad e celular: grade cabe/rola
        for vp in ((390, 844), (820, 1180)):
            b, p, errs = T.abre(pw, vp=vp); p.evaluate("S.turmas.push(...GRADE_OFICIAL.map(([k,g,f,d,h])=>({id:'g2027-'+k,grupo:g,faixa:f,dias:d,hora:h,cap:'12',duracao:'50',ano:'2027',oficial:true})));R.anoG=2027;location.hash='turmas'"); T.tick(p, 600)
            p.screenshot(path=f'/tmp/zunart-2027-grade-{vp[0]}.png', full_page=True)
            ok(f'grade {vp[0]}px: rola na horizontal sem quebrar a página', p.evaluate("document.documentElement.scrollWidth<=innerWidth+1") and p.locator('main .gcell').count() >= 20)
            b.close()
    ap = sum(1 for r in RES if r[1]); print(f'\n{ap}/{len(RES)} testes das regras 2027 no app passaram'); sys.exit(0 if ap == len(RES) else 1)

if __name__ == '__main__':
    main()
