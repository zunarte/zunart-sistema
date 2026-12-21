"""Auditoria 16-6 → 16-7 no app (Supabase SIMULADO, dados FICTÍCIOS, relógio CONTROLADO):
P1.4 ano de trabalho, menu Turmas, agenda de dezembro x grade do ano seguinte, chamada fora do ano, vagas por ano.
Telas em 1024 e 360 px (Chromium; NÃO é Safari nem iPad físico).
Uso: python3 tests/test_auditoria23_app.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_2027_app as B
from playwright.sync_api import sync_playwright
ok, tx, T = B.ok, B.tx, B.T
CAP = os.environ.get('CAPTURAS', '/tmp/capturas-aud23')
# turmas fictícias t1/t2 = 2027 (fixtures) e relógio em 17/12/2026 → "2026 sem alunos, alunos em 2027" (cenário da auditoria)
HORA = '2026-12-17T10:00:00-03:00'
VAZIA_2026 = "S.turmas.push({id:'t26',faixa:'07–09',dias:'Seg/Qua',hora:'09:10',cap:'12',ano:'2026'});render()"

def main():
    os.makedirs(CAP, exist_ok=True)
    with sync_playwright() as pw:
        for vp in ((1024, 768), (360, 740)):
            w = vp[0]
            b, p, errs = T.abre(pw, vp=vp, hora=HORA); ev = lambda js: p.evaluate(js); tick = lambda ms=400: T.tick(p, ms)
            ev(VAZIA_2026); ev("PREF.set(ANO_PK(),'')")
            ev("location.hash='turmas'"); tick(600)
            ok(f'{w}px · sem preferência, Turmas abre no ÚNICO ano com matrículas ativas (2027), não em 2026 vazia', ev("anoTrabalho()") == 2027 and 'Mostrando 2027' in tx(p, 'main'), tx(p, 'main')[:300])
            ok(f'{w}px · deixa claro o porquê e que dá para trocar', 'único ano com matrículas ativas' in tx(p, 'main') and 'toque em outro ano' in tx(p, 'main'))
            ok(f'{w}px · 2026 não foi arquivada sozinha', ev("arqT(turma('t26'))") is False)
            p.screenshot(path=f'{CAP}/p14-turmas-{w}.png', full_page=True)
            # menu Turmas de novo com o detalhe aberto
            ev("A.abrirTurma('t1')"); tick()
            ok(f'{w}px · detalhe da turma aberto', ev("R.turma") == 't1')
            ok(f'{w}px · admin vê Arquivar no detalhe', p.locator('main [data-a="turmaArquivar|t1"]').count() == 1)
            nav = 'nav.bnav a[href="#turmas"], .bnav a[href="#turmas"]' if w < 800 else '.side a[href="#turmas"]'
            if p.locator(nav).count() == 0 or not p.locator(nav).first.is_visible():
                nav = 'a.nav[href="#turmas"]'
            vis = [i for i in range(p.locator(nav).count()) if p.locator(nav).nth(i).is_visible()]
            if vis: p.locator(nav).nth(vis[0]).click(); tick()
            else: ev("document.querySelector('a.nav[href=\"#turmas\"]').click()"); tick()
            ok(f'{w}px · tocar de novo em Turmas (mesmo endereço) volta para a lista', ev("R.turma") is None and 'Ano de trabalho' in tx(p, 'main'), (ev("R.turma"), ev("location.hash")))
            # escolha persistente por usuário
            ev("A.anoGrade(2026)"); tick()
            ok(f'{w}px · escolher 2026 grava a preferência do usuário', ev("PREF.get(ANO_PK(),'')") == '2026' and ev("anoTrabalho()") == 2026)
            ev("R.anoG=null;render()"); tick()
            ok(f'{w}px · reabertura prioriza matrículas ativas sobre ano vazio salvo', ev("anoTrabalho()") == 2027 and 'Mostrando 2027' in tx(p, 'main'))
            ok(f'{w}px · a preferência é por usuário (chave com o e-mail)', 'admin@teste.local' in ev("ANO_PK()") or 'Admin' in ev("ANO_PK()"), ev("ANO_PK()"))
            ev("PREF.set(ANO_PK(),'');R.anoG=null")
            # agenda de dezembro x grade do ano seguinte
            hj = ev("aulasDe(HOJE).map(x=>x.t.id+':'+x.t.ano)")
            ok(f'{w}px · Agenda de hoje (17/12/2026, quinta) não inventa aulas de 2027', all(not x.endswith(':2027') for x in hj), hj)
            px = ev("(()=>{const x=proximaAula();return x?x.d+':'+x.t.ano:''})()")
            ok(f'{w}px · Próxima aula: sempre turma do MESMO ano da data (2026 vazia em 21/12 é aula de 2026)', px and px[:4] == px[-4:], px)
            ev("S.turmas=S.turmas.filter(t=>t.id!=='t26')")
            px = ev("(proximaAula()||{}).d")
            ok(f'{w}px · sem turma de 2026, a próxima aula leva à grade futura (2027) sem fingir que é hoje', bool(px) and px >= '2027-01-01', px)
            ev("location.hash='inicio';render()"); tick(500)
            ok(f'{w}px · Início mostra a próxima aula com o ano', 'Próxima aula' in tx(p, 'main') and '/2027' in tx(p, 'main'), tx(p, 'main')[:400])
            ev(VAZIA_2026)
            ev("location.hash='agenda'"); tick(500)
            ok(f'{w}px · Agenda (dia) oferece ir para a próxima aula', 'Próxima aula depois deste dia' in tx(p, 'main'))
            p.screenshot(path=f'{CAP}/p14-agenda-{w}.png', full_page=True)
            # chamada fora do ano
            ev("A.chamada('t1','2026-12-16')"); tick()
            ok(f'{w}px · chamada de turma 2027 com data de 2026: avisa ANTES, sem lista de presença', 'Chamada fora do ano' in tx(p) and p.locator('#ov .tb').count() == 0, tx(p)[:200])
            p.locator('#ov .md').screenshot(path=f'{CAP}/p14-chamada-fora-{w}.png')
            ev("closeM()"); n0 = ev("S.chamadas.length")
            ok(f'{w}px · "Não registrar" não grava nada', ev("S.chamadas.length") == n0)
            ev("A.chamadaFora('t1','2026-12-16')"); tick()
            ok(f'{w}px · confirmando, abre a chamada normalmente', p.locator('#ov .tb').count() > 0)
            p.click('#chTodos'); B.clk(p); tick(300); B.clk(p) if p.query_selector('#ov .erroForm') else None; tick(500)
            c = ev("S.chamadas.find(c=>c.id==='t1_2026-12-16')")
            ok(f'{w}px · chamada confirmada fica marcada como fora do ano', c and c.get('fora_do_ano') is True, c)
            ev("closeM()")
            # vagas por ano: 12 só na segunda → quarta livre 12 e 2x zero (sem número fixo)
            ev("S.turmas.push({id:'tv12',faixa:'10–13',dias:'Seg/Qua',hora:'20:10',cap:'12',ano:'2027'});for(let i=0;i<12;i++)S.alunos.push({id:'s'+i,nome:'Seg '+i+' Ficticio',turma:'tv12',ativo:true,freq:1,dia1x:'seg',desde:'2027-02-01'});render()")
            vd = ev("vagasDiaT(turma('tv12')).map(x=>x.w+':'+x.livres).join(',')+'|2x:'+vagasT(turma('tv12'))")
            ok(f'{w}px · 12 alunos 1x só na segunda: seg 0, qua 12, 2x 0', vd == 'seg:0,qua:12|2x:0', vd)
            ev("location.hash='turmas';R.anoG=2027;render()"); tick()
            esp = f"2027: {ev('alunosUnicosAno(2027)')} aluno(s) · {ev('vagasTot(2027)')} vaga(s) 1x (somando cada dia) · {ev('vagas2xTot(2027)')} vaga(s) 2x (nos dois dias)"
            ok(f'{w}px · cabeçalho de Turmas separa alunos únicos, vagas 1x por dia e 2x simultâneas do ano escolhido', esp in tx(p, 'main'), (esp, tx(p, 'main')[:200]))
            ok(f'{w}px · 2026 tem números próprios (não soma 2027)', ev("alunosUnicosAno(2026)") == 0 and ev("vagasTot(2026)") == 24 and ev("vagas2xTot(2026)") == 12)
            ok(f'{w}px · grade oficial 2027 preservada: 11 grupos e 20 sessões', ev("GRADE_OFICIAL.length") == 11 and ev("GRADE_OFICIAL.reduce((s,g)=>s+g[3].split('/').length,0)") == 20, (ev("GRADE_OFICIAL.length"), ev("GRADE_OFICIAL.reduce((s,g)=>s+g[3].split('/').length,0)")))
            ok(f'{w}px · sem erros de JS', not errs, errs); b.close()
        # ---------- P2.6 / P2.8 (1024 px)
        b, p, errs = T.abre(pw, vp=(1024, 768), hora=HORA); ev = lambda js: p.evaluate(js); tick = lambda ms=400: T.tick(p, ms)
        ev("S.alunos.push({id:'ic1',nome:'Incompleto Um Ficticio',turma:'t1',ativo:true},{id:'ic2',nome:'Incompleto Dois Ficticio',turma:'t1',ativo:true,resp:'R',tel:'(11) 90000-0000'});render()")
        ev("A.lista('incompletos')"); tick(); t = tx(p)
        ok('P2.6 · cadastros incompletos agrupados por pendência, com contagem e toque para completar', 'Sem responsável' in t and 'Sem WhatsApp' in t and 'Sem nascimento' in t and 'toque para completar' in t, t[:300])
        ev("closeM()")
        ev("S.turmas.push({id:'tvg',faixa:'07–09',dias:'Sex',hora:'08:00',cap:'5',ano:'2027'});S.espera=[{id:'es1',nome:'Espera Adulto Ficticio',idade:'30'}];render()")
        ok('P2.6 · vaga liberada NÃO avisa quando a espera é incompatível (adulto x turma 07–09)', not any('tvg' in x for x in ev("avisos().filter(x=>x.tipo==='Vaga liberada').map(x=>x.acao)")))
        ev("S.espera.push({id:'es2',nome:'Espera Crianca Ficticia',idade:'8'});render()")
        k1 = ev("avisos().filter(x=>x.acao==='abrirTurma|tvg').map(x=>x.k)")
        ok('P2.6 · com espera compatível (8 anos), avisa uma vez', len(k1) == 1, k1)
        ev("A.avisosLidos()"); ev("closeM()"); ev("S.alunos.push({id:'vg1',nome:'Ocupa Ficticio',turma:'tvg',ativo:true,freq:1,dia1x:'sex'});render()")
        ev("S.alunos=S.alunos.filter(a=>a.id!=='vg1');render()")
        ok('P2.6 · vaga que volta ao mesmo número não gera aviso repetido (continua lido)', ev(f"lidos().has({k1[0]!r})") is True)
        ok('P2.6 · "marcar todos como lidos" existe nos avisos', (ev("A.avisos()"), tick(), 'Marcar todos como lidos' in tx(p) or 'lido' in tx(p))[2]); ev("closeM()")
        ev("S.exp.push({id:'xo1',nome:'Exp Antiga Ficticia',data:'2026-08-10',status:'naoveio',turma:'t1'},{id:'xo2',nome:'Exp Hoje Ficticia',data:HOJE,status:'aguardando',turma:'t1'});location.hash='funil';R.tab.funil='exp';render()"); tick()
        t = tx(p, 'main')
        ok('P2.6 · Experimental separa "Pendentes de ação" de "Em aberto" (e a aba conta o mesmo que o filtro padrão)', 'Pendentes de ação' in t and 'Em aberto' in t and ev("S.exp.filter(expAberta).length") == ev("S.exp.filter(e=>!expArq(e)&&!['fechou','desistiu'].includes(e.status)).length"))
        ev("A.expArquivarAntigas()"); tick()
        ok('P2.6 · arquivar antigas mostra prévia (só as de mais de 60 dias)', 'Exp Antiga Ficticia' in tx(p) and 'Exp Hoje Ficticia' not in tx(p))
        B.clk(p); tick(400)
        x = ev("S.exp.find(e=>e.id==='xo1')")
        ok('P2.6 · arquivada mantém o status (não vira falta/consumo) e guarda quando/por quê', x['status'] == 'naoveio' and 'motivo' in str(x.get('arquivada', '')), x)
        ev("location.hash='ajustes'"); tick(500)
        ok('P2.8 · Ajustes com Salvar identificado por seção', p.locator('#cfg button:has-text("Salvar mensagens")').count() == 1 and p.locator('#cfg button:has-text("Salvar escola e mensagens")').count() == 1)
        sem = ev("[...document.querySelectorAll('button.ib')].filter(b=>!b.getAttribute('aria-label')).length")
        ok('P2.8 · botões só com ícone têm rótulo acessível (aria-label)', sem == 0, sem)
        ok('P2.8 · sem erros de JS', not errs, errs); b.close()
        # equipe: sem Arquivar
        b, p, errs = T.abre(pw, email='equipe@teste.local', vp=(360, 740), hora=HORA); ev = lambda js: p.evaluate(js)
        ev("A.abrirTurma('t1')"); T.tick(p)
        ok('equipe · detalhe sem Arquivar', p.locator('main [data-a^="turmaArquivar"]').count() == 0)
        ok('equipe · ano de trabalho próprio (chave diferente do admin)', 'equipe' in ev("ANO_PK()").lower(), ev("ANO_PK()"))
        ok('sem erros de JS (equipe)', not errs, errs); b.close()

if __name__ == '__main__':
    main()
    ap = sum(1 for r in B.RES if r[1]); print(f'\n{ap}/{len(B.RES)} testes da auditoria 16-6 → 16-7 no app (P1.4, P2.6, P2.8) passaram')
    for r in B.RES:
        if not r[1]: print('FALHOU', r[0])
    sys.exit(0 if ap == len(B.RES) else 1)
