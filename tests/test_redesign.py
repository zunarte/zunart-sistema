"""Redesign (16/12/2026): início, atalhos, busca, avisos, agenda, preferências, voltar, chamada, fotos e assistente.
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
# 16-7 · calendário coerente com o relógio (15/12/2026): turmas fictícias t1/t2 de 2026 (ver tests/test_app.py)
def _abre(pw, email='admin@teste.local', vp=(1280, 900), hora='2026-12-15T12:00:00-03:00', pre='', ano_turmas='2026'):
    if ano_turmas: pre = f"window.__FIX.dados.forEach(r=>{{if(r.tabela==='turmas'&&['t1','t2'].includes(r.id))r.dados.ano={json.dumps(ano_turmas)}}});" + pre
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
        # ---------------- admin, celular, terça 15/12/2026 16:30
        b, p, errs = T.abre(pw, vp=(390, 844), hora='2026-12-15T16:30:00-03:00')
        ev = lambda js: p.evaluate(js); tick = lambda ms=400: T.tick(p, ms)
        t = tx(p, 'main')
        ok('início: saudação pelo horário e nome do usuário (não fixo)', 'Boa tarde, Admin!' in t and 'Sidnei' not in t, t[:120])
        ok('início: "Veja o que temos para hoje na Zunart"', 'Veja o que temos para hoje na Zunart' in t)
        ok('início: aulas de hoje (Ter/Qui) com alunos esperados', '10–13' in t and 'esperado' in t, t[:600])
        ok('início: chamada pendente conta 1 (aula 16:10 já passou)', ev("chamadasPend().length") == 1)
        p.click('main .chipk:has-text("chamadas pendentes")'); tick()
        ok('indicador abre a lista filtrada (chamadas pendentes)', 'Chamadas pendentes' in tx(p) and 'Fazer chamada' in tx(p))
        ev('closeM()'); p.click('main .chipk:has-text("vagas 1x em")'); tick()
        ok('indicador de vagas abre turmas com vaga + matricular', 'Matricular' in tx(p))
        ev('closeM()')
        # atalhos
        n0 = p.locator('main .atl').count()
        ev("A.prefs('atalhos')"); tick(); p.uncheck('#ov [name="at_novoGasto"]'); clk(p); tick()
        ok('atalhos favoritos personalizáveis (salvos no aparelho)', p.locator('main .atl').count() == n0 - 1 and 'Registrar despesa' not in tx(p, 'main .atalhos'))
        # preferências
        ev("A.prefs()"); tick(); p.click('#ov .seg label:has-text("Escuro")'); p.click('#ov .seg label:has-text("Grande")'); p.click('#ov .seg label:has-text("Reduzidas")'); clk(p); tick()
        ok('preferências: tema escuro, texto grande e animações reduzidas', ev("[document.documentElement.dataset.tema,document.documentElement.dataset.texto,document.documentElement.dataset.mov].join()") == 'escuro,grande,reduzido')
        ev("A.prefs()"); tick(); p.click('#ov .seg label:has-text("Automático")'); p.click('#ov .seg label:has-text("Normal")'); p.click('#ov .seg label:has-text("Do aparelho")'); clk(p); tick()
        # busca
        ev("A.busca('ANA')"); tick(300)
        ok('busca: ignora maiúsculas/acentos e agrupa por categoria', 'Ana Ficticia' in tx(p) and 'ALUNOS' in tx(p).upper())
        p.fill('#bq', '1111'); tick(400)
        ok('busca: por parte do telefone', 'Ana Ficticia' in tx(p))
        p.fill('#bq', 'ficticia'); tick(400)
        ok('busca: ação rápida de WhatsApp e recebimento nos resultados (admin)', p.locator('#bres [data-a^="receber|"]').count() >= 1)
        ev('closeM()')
        # avisos
        n1 = ev('naoLidos()'); ev('A.avisos()'); tick()
        ok('avisos: lista chamada pendente e cadastro incompleto', 'Chamada pendente' in tx(p) and 'Cadastro incompleto' in tx(p))
        p.locator('#ov [data-a^="avisoLido|"]').first.click(); tick()
        ok('avisos: lido diminui o contador e o aviso continua na lista', ev('naoLidos()') == n1 - 1 and 'lido' in tx(p))
        ev('closeM()')
        # voltar do aparelho fecha a janela e fica na mesma tela
        ev("location.hash='alunos'"); tick(); ev("A.busca('x')"); tick(); ev('history.back()'); tick(600)
        ok('voltar do aparelho fecha a janela aberta e mantém a tela', not ev("document.getElementById('ov').innerHTML") and ev("location.hash") == '#alunos')
        # agenda
        ev("location.hash='agenda'"); tick()
        ok('agenda: dia com aula e vencimento (admin)', '10–13' in tx(p, 'main') and 'Vence' in tx(p, 'main'), tx(p, 'main')[:500])
        p.click('main .tab:has-text("Semana")'); tick(); ok('agenda: semana com 7 dias', p.locator('main .agsem .card').count() == 7)
        p.click('main .tab:has-text("Mês")'); tick(); ok('agenda: mês em grade (42 dias)', p.locator('main .agc').count() == 42)
        ev("A.calItem()"); tick(); p.fill('#ov [name=titulo]', 'Feriado fictício'); p.fill('#ov [name=data]', '2026-12-17'); clk(p); tick(800)
        ok('feriado cadastrado tira a aula do dia', ev("aulasDe('2026-12-17').length") == 0 and ev("aulasDe('2026-12-15').length") == 1)
        # chamada premium
        ev("A.chamada('t2')"); tick()
        ok('chamada: começa sem registro e mostra progresso', 'faltam' in tx(p) and p.locator('#ov .tb.on').count() == 0)
        p.locator('#ov .chl').first.locator('.tb[data-k=f]').click(); tick(100)
        ok('chamada: falta marcada com um toque', p.locator('#ov .tb.red.on').count() == 1)
        p.click('#chDesf'); tick(100)
        ok('chamada: desfazer volta para sem registro', p.locator('#ov .tb.on').count() == 0)
        p.once('dialog', lambda d: d.accept('consulta médica'))
        p.locator('#ov .chl').first.locator('.tb[data-k=j]').click(); tick(100)
        clk(p); tick(500)
        c = [x for x in T.db(p, 'chamadas') if x['id'] == 't2_2026-12-15']
        ok('chamada: justificada salva separada da falta (com motivo)', c and json.loads(c[0]['justificadas']) and not json.loads(c[0]['ausentes'] or '[]') and 'consulta' in c[0]['motivos'], c)
        # foto
        ev("A.fotoEditar('a1')"); tick()
        p.set_input_files('#feGal', files=[{'name': 'nao-foto.txt', 'mimeType': 'text/plain', 'buffer': b'abc'}]); tick(300)
        ok('foto: arquivo que não é imagem é recusado', 'não é uma foto' in tx(p))
        p.set_input_files('#feGal', files=[{'name': 'ficticia.png', 'mimeType': 'image/png', 'buffer': png()}]); p.wait_for_timeout(600); tick(200)
        ok('foto: pré-visualização com zoom e girar', p.locator('#fePrev canvas').count() == 1 and p.is_visible('#feZoom'))
        p.fill('#feZoom', '1.6'); p.click('#feRot'); p.click('#feOk'); p.wait_for_timeout(800); tick(800)
        g = ev("(()=>{const c=__mock.db.comprovantes||[];return c.filter(x=>/^foto_(mini_)?a1$/.test(x.id)).map(x=>[x.id,x.imagem.length])})()")
        ok('foto: salva 512px + miniatura 96px, sem base64 na ficha', len(g) == 2 and all(n < 400000 for _, n in g) and 'data:image' not in json.dumps(T.db(p, 'alunos')), g)
        ev("location.hash='alunos'"); tick(800)
        ok('foto: miniatura aparece na lista (carregada sob demanda)', p.locator('main .avw img').count() >= 1)
        ev("call=async(...a)=>{if(a[0]==='saveComp')throw new Error('rede fora');return ''}"); ev("A.fotoEditar('a1')"); tick()
        p.set_input_files('#feGal', files=[{'name': 'ficticia2.png', 'mimeType': 'image/png', 'buffer': png(300, 300)}]); p.wait_for_timeout(500); p.click('#feOk'); p.wait_for_timeout(500)
        ok('foto: falha no envio preserva a foto anterior', 'foto anterior continua' in tx(p) and ev("MINI['a1']&&MINI['a1'].length>100"))
        ev('closeM()')
        # assistente
        b.close(); b, p, errs2 = T.abre(pw, vp=(390, 844), hora='2026-12-15T16:30:00-03:00'); ev = lambda js: p.evaluate(js); tick = lambda ms=400: T.tick(p, ms)
        ev("S.alunos.push({id:'a9',nome:'Ana Segunda Ficticia',turma:'t2',ativo:true,resp:'Resp',tel:'(11) 99999-0009',desde:'2026-01-01'})")
        ev('A.assistente()'); tick()
        def diz(t): p.fill('#asIn', t); p.press('#asIn', 'Enter'); tick(300); return tx(p, '#asMsgs')
        ok('assistente: abre com ajuda e comandos', 'Como posso ajudar hoje?' in tx(p, '#asMsgs'))
        ok('assistente: quem está devendo (admin)', 'vencida' in diz('Quem está devendo?'))
        ok('assistente: quanto entrou este mês', 'entrou' in diz('quanto entrou este mês?'))
        ok('assistente: quantas vagas', 'vaga' in diz('quantas vagas temos?'))
        ok('assistente: aulas de hoje', 'aula' in diz('mostrar as aulas de hoje').lower())
        ok('assistente: nome repetido pede para escolher', 'Qual deles?' in diz('abrir a ficha da Ana'))
        r = diz('recebi 150 reais da ana')
        ok('assistente: recebimento com 2 "Ana" pergunta qual', 'Qual deles?' in r)
        p.locator('#asMsgs .asres').filter(has_text='Ana Ficticia').last.click(); tick()
        r = tx(p, '#asMsgs')
        ok('assistente: pergunta a forma de pagamento', 'forma de pagamento' in r, r[-300:])
        pag0 = len(T.db(p, 'pagamentos'))
        p.locator('#asMsgs .aschip:has-text("Pix")').last.click(); tick()
        ok('assistente: resume e pede confirmação (nada gravado ainda)', 'Confira' in tx(p, '#asMsgs') and len(T.db(p, 'pagamentos')) == pag0)
        p.locator('#asMsgs [data-a=asConfirmaRec]').last.click(); tick(800)
        ok('assistente: abre a tela de recebimento já preenchida (150,00)', p.input_value('#ov [name=valor]').replace('.', ',').startswith('150') and len(T.db(p, 'pagamentos')) == pag0, p.input_value('#ov [name=valor]'))
        ev('closeM()'); ev('A.assistente()'); tick()
        ok('assistente: não exclui por texto', 'não excluo' in diz('apagar a aluna Ana'))
        ok('assistente: pedido desconhecido → explica e sugere comandos', 'Não entendi' in diz('qual a cor do céu'))
        ok('sem erros de JS (admin)', not errs and not errs2, (errs, errs2)); b.close()

        # ---------------- equipe
        b, p, errs = T.abre(pw, email='equipe@teste.local', vp=(390, 844), hora='2026-12-15T16:30:00-03:00'); ev = lambda js: p.evaluate(js); tick = lambda ms=400: T.tick(p, ms)
        ok('equipe: início sem resumo financeiro', 'Caixa' not in tx(p, 'main') and 'Vencidos' not in tx(p, 'main'))
        ok('equipe: atalhos sem recebimento/cobrança/despesa', not [x for x in ('Registrar recebimento', 'Cobrar mensalidade', 'Registrar despesa') if x in tx(p, 'main')])
        ev("A.assistente()"); tick(); p.fill('#asIn', 'quem está devendo?'); p.press('#asIn', 'Enter'); tick()
        ok('equipe: assistente nega informação financeira', 'só para administradores' in tx(p, '#asMsgs'))
        p.fill('#asIn', 'recebi 100 da ana'); p.press('#asIn', 'Enter'); tick()
        ok('equipe: assistente não registra recebimento', tx(p, '#asMsgs').count('só para administradores') == 2)
        ev('closeM()'); ev("A.busca('dez')"); tick()
        ok('equipe: busca sem grupo de cobranças', 'COBRANÇAS' not in tx(p).upper())
        ev('closeM()'); ev("location.hash='agenda'"); tick()
        ok('equipe: agenda sem vencimentos', 'Vence' not in tx(p, 'main'))
        ev("A.avisos()"); tick(); ok('equipe: avisos sem mensalidade vencida', 'Mensalidade vencida' not in tx(p))
        ev('closeM()'); ev("A.novoAluno('t2')"); tick(); p.fill('#ov [name=nome]', 'ana ficticia'); p.locator('#ov [name=nome]').dispatch_event('change'); tick()
        ok('matrícula: avisa possível cadastro duplicado', 'Já existe' in tx(p))
        ok('sem erros de JS (equipe)', not errs, errs); b.close()

        # ---------------- iPad em pé: menu lateral compacto
        b, p, errs = T.abre(pw, vp=(820, 1180))
        ok('iPad em pé: menu lateral visível e sem barra inferior', p.is_visible('#side') and not p.is_visible('#bnav'))
        b.close()
    ap = sum(1 for r in RES if r[1]); print(f'\n{ap}/{len(RES)} testes do redesign passaram'); sys.exit(0 if ap == len(RES) else 1)

if __name__ == '__main__':
    main()
