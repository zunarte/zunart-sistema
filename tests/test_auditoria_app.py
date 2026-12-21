"""Correções da auditoria no app (Supabase SIMULADO, dados FICTÍCIOS de tests/fixtures.js). Não acessa produção.
Cada bloco falha na entrega 2026.12.16-3 e passa na 2026.12.16-4 (log antes: docs/auditoria-2027/app-antes.log).
Rodar: python3 tests/test_auditoria_app.py   (ANTES=1 não aborta no primeiro erro de função ausente)
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_2027_app as B
from playwright.sync_api import sync_playwright
T, ok, tx, RES = B.T, B.ok, B.tx, B.RES

def main():
    with sync_playwright() as pw:
        b, p, errs = T.abre(pw, vp=(1366, 900), hora='2026-12-15T16:30:00-03:00')
        def ev(js):
            try: return p.evaluate(js)
            except Exception as e: return 'ERRO:' + str(e).split('\n')[0][:120]
        tick = lambda ms=400: T.tick(p, ms)
        # ---------- B: sem rematrícula ----------
        ok('B · "Rematrícula" fora dos tipos de cobrança', ev("TIPOS_COB.every(x=>x[0]!=='rematricula')") is True)
        ev("location.hash='ajustes'"); tick(600)
        ok('B · Ajustes sem "Taxa de rematrícula"', 'Taxa de rematrícula' not in p.inner_html('main'))
        ev("S.alunos.find(a=>a.id==='a1').turma='tv';S.turmas.push({id:'tv',nome:'Turma 2025',ano:'2025',dias:'Seg',hora:'10:00',cap:'12'});location.hash='inicio'"); tick(600)
        ok('B · aviso de continuidade é "revisão de turma sem taxa" (não rematrícula)', 'rematrícula' not in tx(p, 'main').lower())
        r = ev("asResponde('rematrícula')")
        ok('B · assistente diz que não existe rematrícula', isinstance(r, dict) and 'Não existe rematrícula' in r.get('t', ''), r)
        ev("S.alunos.find(a=>a.id==='a1').turma='t1';S.turmas=S.turmas.filter(t=>t.id!=='tv')")
        # ---------- E: datas a partir do ano da turma, residência, feriado ----------
        ev("S.turmas.push({id:'f28',grupo:'Teste',faixa:'Adultos',ano:'2028',dias:'Qua',hora:'10:00',cap:'12'})")
        d = ev("primeiraData(turma('f28'),diasTurma(turma('f28'))[0])")
        ok('E · experimental/avulsa pela grade futura começam no ano da turma (não em HOJE)', d == '2028-01-05', d)
        ev("S.config.cidadeEscola='Itaú de Minas';S.config.calendario=[{id:'fx',tipo:'feriado',titulo:'Feriado fictício',data:'2026-12-16'}];turma('t2').ano='2026'")
        ev("A.novaAvulsa({turma:'t2',data:'2026-12-17'})"); tick(); p.fill('#ov [name=nome]', 'Morador Ficticio'); p.fill('#ov [name=cidade]', 'Itaú de Minas'); p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('E · morador da cidade-base não faz avulsa', 'não faz aula avulsa' in tx(p) and not ev("(S.avulsas||[]).some(x=>x.nome==='Morador Ficticio')"))
        ev('closeM()'); ev("A.novaAvulsa({turma:'t2',data:'2026-12-16'})"); tick(); p.fill('#ov [name=nome]', 'Visita Feriado'); p.fill('#ov [name=cidade]', 'Outra'); p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('E · avulsa em feriado recusada', 'Feriado ou recesso' in tx(p))
        ev('closeM()'); ev("A.novaAvulsa({turma:'t2',data:'2026-12-17'})"); tick(); p.fill('#ov [name=nome]', 'Menor Ficticio'); p.fill('#ov [name=cidade]', 'Outra'); p.fill('#ov [name=nasc]', '2015-03-03'); p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('E · menor de idade exige responsável', 'informe o responsável' in tx(p))
        ev("closeM();turma('t2').ano='2027'")
        # ---------- F: experimental por pessoa ----------
        ev("S.exp.push({id:'xa',nome:'Bia Teste',nasc:'2016-01-01',tel:'(35) 99999-0001',status:'veio',data:'2026-11-01'})")
        ev("A.novaExp({})"); tick(); p.fill('#ov [name=nome]', 'Caio Teste'); p.fill('#ov [name=tel]', '35999990001'); p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('F · irmão com o mesmo WhatsApp: pede confirmação (não bloqueia)', 'outra pessoa' in tx(p) and not ev("S.exp.some(x=>x.nome==='Caio Teste')"))
        p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('F · confirmado, o irmão agenda', ev("S.exp.some(x=>x.nome==='Caio Teste'&&x.outra_pessoa==='TRUE')") is True)
        ev("A.novaExp({})"); tick(); p.fill('#ov [name=nome]', 'Bia Teste'); p.fill('#ov [name=tel]', '35988887777'); p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('F · mesma pessoa com telefone trocado continua bloqueada', 'já fez a aula experimental' in tx(p))
        ev('closeM()'); ev("A.novaExp({})"); tick(); p.fill('#ov [name=nome]', 'Bia Teste'); p.fill('#ov [name=nasc]', '2019-05-05'); p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('F · homônimo com outro nascimento agenda', ev("S.exp.filter(x=>x.nome==='Bia Teste').length") == 2)
        ev("S.exp.push({id:'xn',nome:'Dani Teste',status:'naoveio',data:'2026-11-02'})")
        ev("A.novaExp({})"); tick(); p.fill('#ov [name=nome]', 'Dani Teste'); p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('F · faltou (não veio) não consome a gratuita', ev("S.exp.filter(x=>x.nome==='Dani Teste').length") == 2)
        ev("A.novaExp({})"); tick(); p.fill('#ov [name=nome]', 'Dani Teste'); p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('F · segunda reserva aberta da mesma pessoa recusada', 'já tem experimental agendada' in tx(p))
        ev('closeM()')
        # ---------- chamada: alerta 3 / revisão 4 ----------
        ev("S.chamadas=S.chamadas.filter(c=>c.turma!=='t2');['2026-11-24','2026-11-26','2026-12-01'].forEach(d=>S.chamadas.push({id:'t2_'+d,turma:'t2',data:d,presentes:[],ausentes:['a3'],justificadas:[]}))")
        ok('chamada · 3 faltas = alerta preventivo, ainda sem revisão', ev("alertaFaltas(S.alunos.find(a=>a.id==='a3'))&&!emRisco(S.alunos.find(a=>a.id==='a3'))") is True)
        ev("S.chamadas.push({id:'t2_2026-12-03',turma:'t2',data:'2026-12-03',presentes:[],ausentes:['a3'],justificadas:[],completa:false})")
        ok('chamada · chamada incompleta não conta', ev("faltasSeg(S.alunos.find(a=>a.id==='a3'))") == 3)
        ev("S.chamadas.find(c=>c.id==='t2_2026-12-03').completa=true;S.config.calendario=[{id:'r1',tipo:'recesso',titulo:'Recesso',data:'2026-12-03'}]")
        ok('chamada · aula em recesso (cancelada) não conta', ev("faltasSeg(S.alunos.find(a=>a.id==='a3'))") == 3)
        ev("S.config.calendario=[]")
        ok('chamada · 4ª falta → revisão', ev("emRisco(S.alunos.find(a=>a.id==='a3'))") is True)
        ok('chamada · registro novo marca completa', "completa:!falta.length" in open(os.path.join(B.ROOT, 'index.html'), encoding='utf-8').read())
        # ---------- vaga liberada sai da ocupação ----------
        w2 = ev("diasTurma(turma('t2'))[0]"); n0 = ev(f"ocupSessao(turma('t2'),{json.dumps(w2)})"); ev("S.alunos.find(a=>a.id==='a3').vaga_liberada='{\"data\":\"2026-12-15\"}'"); n1 = ev(f"ocupSessao(turma('t2'),{json.dumps(w2)})")
        ok('vaga liberada deixa de ocupar a sessão', isinstance(n0, int) and n1 == n0 - 1, (n0, n1))
        # ---------- trancamento: sessões decorridas ----------
        ev("S.alunos.find(a=>a.id==='a2').trancado=JSON.stringify({data:'2026-12-01',episodio:'e1'})")
        ok('trancamento gravado como JSON em texto é lido (data/episódio)', ev("trInfo(S.alunos.find(a=>a.id==='a2')).episodio") == 'e1' and ev("trancado(S.alunos.find(a=>a.id==='a2'))") is True)
        ok('trancado: sessões decorridas contadas', (ev("sessoesPerdidas(S.alunos.find(a=>a.id==='a2'))") or 0) > 0)
        # ---------- D: caixa reconciliado (uma fonte) ----------
        ev("S.parcPag.push({id:'pp',mes:'2026-12',valor:50});S.eventos.push({id:'evx',data:'2026-12-05',itens:[{desc:'Ingresso',qtd:2,preco:10},{desc:'Pipoca',qtd:1,preco:5}]});EXT.l=[{id:'x1',evento_ref:'evx',evento_item:'Ingresso',situacao:'quitada'}];EXT.movs=[{data:'2026-12-05',valor_centavos:2000},{data:'2026-12-06',valor_centavos:-500}]")
        c = ev("caixaMes('2026-12')"); r = ev("receitaMes('2026-12')")
        ok('D · evento: só o item vinculado sai (vendas da praça continuam)', isinstance(c, dict) and c.get('ev') == 500, c)
        ok('D · extras entram líquidos de estorno no caixa do mês', isinstance(c, dict) and c.get('ext') == 1500, c)
        ok('D · receitaMes (Início/indicadores/assistente) = caixaMes', isinstance(r, dict) and round(r['tot'] * 100) == c['total'], (r, c))
        # ---------- CAIXA: fechamento do Início = fin_resultado_mes (auditoria 2) ----------
        ev("EXT.desp=[{id:'dx1',extra_id:'x1',descricao:'Transporte',valor_centavos:3000,data:'2026-12-07',gasto_ref:null},{id:'dx2',extra_id:'x1',descricao:'Gasto geral vinculado',valor_centavos:9900,data:'2026-12-07',gasto_ref:'gzz'}]")
        ev("S.gastos.push({id:'gzz',tipo:'var',desc:'Gasto geral',valor:99,venc:'2026-12-07',data:'2026-12-07',pago:true})")
        fc = ev("(()=>{const c=caixaMes('2026-12'),d=despesaMes('2026-12');return {c:c.total,pago:Math.round(d.pago*100),ext:d.ext==null?null:Math.round(d.ext*100),saiu:d.saiu==null?null:Math.round(d.saiu*100)}})()")
        ok('caixa · despesa própria da receita extra (sem gasto) sai do caixa do mês; gasto vinculado conta uma vez', isinstance(fc, dict) and fc['ext'] == 3000 and fc['saiu'] == fc['pago'] + 3000, fc)
        ev("location.hash='inicio';render()"); tick(500); txt = p.inner_text('main')
        import re as _re
        esp = (fc['c'] - (fc['saiu'] or 0)) / 100 if isinstance(fc, dict) else None
        mm = _re.search(r'Caixa do mês ([^·\n]+)', txt)
        ok('caixa · "Caixa do mês" do Início = entradas − saídas pela mesma regra do banco', mm and esp is not None and mm.group(1).replace('\xa0', ' ').strip() == ('R$ ' if esp >= 0 else '-R$ ') + f"{abs(esp):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.'), (mm and mm.group(1), esp))
        mt = _re.search(r'Mensal\. [^\n]+', txt)
        ok('caixa · cartão "entrou" mostra também Eventos e Receitas extras (a soma bate com o total)', mt and 'Eventos' in mt.group(0) and 'Extras' in mt.group(0), mt and mt.group(0))
        # ---------- bug: "Abrir turma" pela sessão deixava o modal na frente ----------
        w0 = ev("diasTurma(turma('t2'))[0]"); ev(f"A.sessao('t2','{w0}')"); tick()
        p.click('#ov [data-a^="abrirTurma|"]'); tick(400)
        ok('sessão → Abrir turma fecha o modal e mostra a turma', not p.is_visible('#ov .md') and ev("R.turma") == 't2', ev("R.turma"))
        # ---------- grade ----------
        ev('closeM()'); ev("S.turmas.push({id:'manual29',nome:'Manual',ano:'2029',dias:'Seg/Qua',hora:'09:10',cap:'12'})"); ev("A.criarGrade(2029)"); tick()
        ok('grade · prévia de conflitos antes de criar', 'Prévia de conflitos' in tx(p) and 'Manual' in tx(p), tx(p)[:300])
        p.click('#ov .ft .btn:not(.g)'); tick(500)
        ok('grade · conflito associado, sem duplicar o horário', not ev("S.turmas.some(t=>t.id==='g2029-aa-0910')") and ev("turma('manual29').oficial") is True)
        ok('grade · sexta 19:10 = "Artistas de Circo | Adultos"', ev("GRADE_OFICIAL.find(g=>g[0]==='ad-1910').slice(1,3).join('|')") == 'Artistas de Circo|Adultos')
        # ---------- VAGAS: uma fonte só (auditoria 2) ----------
        ev("closeM();S.turmas=S.turmas.filter(t=>!['2028','2029'].includes(t.ano));delete R.anoG")
        ev("S.turmas.push({id:'vq',grupo:'Teste',faixa:'Adultos',ano:'2027',dias:'Seg/Qua',hora:'20:00',cap:'3'});"
           "S.alunos.push({id:'v1',nome:'Vaga Um',turma:'vq',ativo:true,freq:'1',dia1x:'seg'},{id:'v2',nome:'Vaga Dois',turma:'vq',ativo:true,freq:'1',dia1x:'qua'},"
           "{id:'v3',nome:'Vaga Tres',turma:'vq',ativo:true,freq:'1',dia1x:'qua',trancado:JSON.stringify({data:'2026-12-01'})},{id:'v4',nome:'Vaga Quatro',turma:'vq',ativo:true,freq:'2',vaga_liberada:'{}'})")
        # seg: v1 = 1/3; qua: v2 + v3 (trancado ocupa) = 2/3; v4 com vaga liberada não ocupa → 1 vaga garantida (dia mais cheio).
        vq = ev("(()=>{const t=turma('vq');return {seg:ocupSessao(t,'seg'),qua:ocupSessao(t,'qua'),opt:turmaOpts().find(o=>o[0]==='vq')[1],"
                "comVaga:turmasComVaga().some(x=>x.id==='vq'),vt:typeof vagasT==='function'?vagasT(t):null}})()")
        ok('vagas · ocupação por sessão: seg 1/3, qua 2/3 (vaga liberada fora, trancado dentro)', isinstance(vq, dict) and vq['seg'] == 1 and vq['qua'] == 2, vq)
        ok('vagas · lista de turmas conta pelo dia mais cheio (2/3), não pelo total de cadastros (4/3 LOTADA)', isinstance(vq, dict) and 'LOTADA' not in vq['opt'] and '(2/3)' in vq['opt'], vq)
        ok('vagas · turma aparece em "turmas com vaga" com 1 vaga', isinstance(vq, dict) and vq['comVaga'] is True and vq['vt'] == 1, vq)
        tot = ev("vagasTot(anoTrabalho())"); ev("location.hash='inicio';render()"); tick(500)
        txt = p.inner_text('main')
        import re as _re
        m1 = _re.search(r'Ocupação (\d+)% · (\d+)/(\d+) lugares semanais', txt); m2 = _re.search(r'\n(\d+)\nvagas 1x em \d{4}', txt)
        ok('vagas · sessões ocupadas + livres = capacidade no mesmo ano', m1 and m2 and int(m1[3])-int(m1[2]) == int(m2[1]) == tot and int(m1[1]) == ev('Math.round(100*ocupacaoAno().usadas/ocupacaoAno().capacidade)'), txt[:1200])
        r = ev("asResponde('vagas')")
        ok('vagas · assistente usa a mesma conta (vagas por sessão + 1 vaga para 2x na turma de teste)', isinstance(r, dict) and 'vq' in str(r.get('html', '')) and ev("vagasTxt(turma('vq'))") in str(r.get('html', '')) and '2x: 1' in str(r.get('html', '')), str(r)[:300])
        ev("S.alunos=S.alunos.filter(a=>!['v1','v2','v3','v4'].includes(a.id));S.turmas=S.turmas.filter(t=>t.id!=='vq')")
        # ---------- matrícula: revisão final, financeiro pendente, ficha por seção ----------
        ev("closeM();S.turmas=S.turmas.filter(t=>!['2028','2029'].includes(t.ano));delete R.anoG"); ev("A.novoAluno('t2')"); tick(); p.fill('#ov [name=nome]', 'Revisao Ficticia'); p.select_option('#ov [name=turma]', 't2'); p.fill('#ov [name=tel]', '(11) 97777-1111')
        n0 = ev("S.alunos.length"); p.click('#ov .ft .btn:not(.g)'); tick(300)
        ok('matrícula · revisão final aparece antes de gravar (nada salvo ainda)', 'Revisão final' in tx(p) and 'Confirmar matrícula' in tx(p) and ev("S.alunos.length") == n0)
        p.fill('#ov [name=nome]', 'Revisao Ficticia Corrigida'); tick(100)
        ok('matrícula · mudar um campo desfaz a revisão (precisa revisar de novo)', p.query_selector('#ov .revFinal') is None)
        p.click('#ov .ft .btn:not(.g)'); tick(300); p.click('#ov .ft .btn:not(.g)'); tick(800)
        ok('matrícula · confirmar grava', ev("S.alunos.some(a=>a.nome==='Revisao Ficticia Corrigida')") is True)
        ev('closeM()'); ev("FIN.posMatriculaTabela(S.alunos.find(a=>a.id==='a1'),{freq:1})"); tick(1500)
        ok('matrícula · financeiro falhou: NÃO mostra "Matrícula feita", mostra pendência com Tentar de novo', 'financeiro incompleto' in tx(p) and 'Matrícula feita' not in tx(p) and 'Tentar de novo' in tx(p), tx(p)[:200])
        ok('matrícula · sem conferir o servidor, NÃO afirma "nada foi cobrado"', 'nada foi cobrado' not in tx(p).lower() and 'Não consegui conferir' in tx(p), tx(p)[:400])
        # 16-7: a pendência NUNCA vai para a ficha do aluno (a equipe lê a ficha); fica só na área do admin
        pend = ev("!!(F$.pendLocal['a1']||F$.pendMat.find(x=>x.aluno_id==='a1'))"); naficha = ev("'fin_pendente' in S.alunos.find(a=>a.id==='a1')")
        ev('closeM()'); ev("A.avisos()"); tick()
        ok('matrícula · pendência fora da ficha, listada nos avisos do admin', pend and not naficha and 'Financeiro da matrícula incompleto' in tx(p), (pend, naficha, tx(p)[:300]))
        ev('closeM()'); nome0 = ev("S.alunos.find(a=>a.id==='a2').resp")
        ev("A.editSec('a2','Responsáveis')"); tick()
        vis = ev("[...document.querySelectorAll('#ov form [name]')].filter(e=>e.offsetParent!==null).map(e=>e.name)")
        ok('ficha · edição por seção mostra só a seção (Responsáveis)', 'resp' in vis and 'nome' not in vis and 'saude' not in vis, vis)
        p.fill('#ov [name=resp]', 'Responsavel Cancelado'); p.click('#ov .ft .btn.g[data-x]'); tick()
        ok('ficha · Cancelar descarta', ev("S.alunos.find(a=>a.id==='a2').resp") == nome0)
        ev("A.editSec('a2','Responsáveis')"); tick(); p.fill('#ov [name=resp]', 'Responsavel Salvo'); p.click('#ov .ft .btn:not(.g)'); tick(600)
        ok('ficha · Salvar grava a seção sem perder o resto', ev("(()=>{const a=S.alunos.find(a=>a.id==='a2');return a.resp==='Responsavel Salvo'&&!!a.nome&&!!a.turma})()") is True)
        ok('sem erros de JS', not errs, errs); b.close()
        # ---------- telas ----------
        for vp in ((360, 760), (390, 844), (430, 932), (820, 1180), (1366, 900)):
            b, p, errs = T.abre(pw, vp=vp); p.evaluate("location.hash='inicio'"); T.tick(p, 600)
            ok(f'{vp[0]}px · Início sem rolagem horizontal e sem erro', p.evaluate("document.documentElement.scrollWidth<=innerWidth+1") and not errs, (errs, p.evaluate("[...document.querySelectorAll('main *')].filter(e=>e.getBoundingClientRect().right>innerWidth+1).slice(0,3).map(e=>e.className+':'+e.textContent.slice(0,40))")))
            p.screenshot(path=os.path.join(B.ROOT, 'docs', 'auditoria-2027', f'inicio-{vp[0]}.png')); b.close()
    ap = sum(1 for r in RES if r[1]); print(f'\n{ap}/{len(RES)} testes da auditoria no app passaram'); sys.exit(0 if ap == len(RES) else 1)

if __name__ == '__main__':
    main()
