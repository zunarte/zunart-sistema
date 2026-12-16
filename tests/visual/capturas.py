"""Capturas de tela e medições de desempenho com Supabase SIMULADO e dados FICTÍCIOS (nada de produção).

Uso:
  python3 tests/visual/capturas.py --html index.html --saida /tmp/capturas/depois
  python3 tests/visual/capturas.py --html /caminho/index-antigo.html --saida /tmp/capturas/antes
  python3 tests/visual/capturas.py --desempenho            (55, 150 e 500 alunos fictícios)

Metodologia do desempenho: Chromium headless deste computador, sem rede (Supabase simulado em memória),
relógio do navegador real. Para cada tamanho: média de 3 aberturas de "carregou" (até a tela inicial pronta),
tempo para desenhar a lista de Alunos e tempo da busca global digitando 'fic'. Números servem para comparar
versões NA MESMA máquina, não para prever o tempo num celular específico.
"""
import argparse, functools, http.server, json, os, re, shutil, sys, tempfile, threading, time
from playwright.sync_api import sync_playwright

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MOCK = open(os.path.join(RAIZ, 'tests', 'mock-supabase.js'), encoding='utf-8').read()
FIX = open(os.path.join(RAIZ, 'tests', 'fixtures.js'), encoding='utf-8').read()
VPS = {'cel-360x800': (360, 800), 'cel-390x844': (390, 844), 'cel-430x932': (430, 932), 'ipad-768x1024': (768, 1024),
       'ipad-820x1180': (820, 1180), 'ipad-horizontal-1180x820': (1180, 820), 'desk-1366x768': (1366, 768), 'desk-1920x1080': (1920, 1080)}

class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

def servidor(html):
    d = tempfile.mkdtemp(prefix='zunart-cap-')
    for x in ('manifest.webmanifest', 'icons'):
        src = os.path.join(RAIZ, x)
        if os.path.isdir(src): shutil.copytree(src, os.path.join(d, x))
        elif os.path.exists(src): shutil.copy(src, d)
    shutil.copy(html, os.path.join(d, 'index.html'))
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Q, directory=d))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{srv.server_port}/index.html'

def extra_alunos(n):
    """Gera alunos fictícios adicionais (até n no total) direto no __FIX."""
    return f"""(()=>{{const F=window.__FIX,base=F.dados.filter(r=>r.tabela==='alunos').length,tt=F.dados.filter(r=>r.tabela==='turmas').map(r=>r.id);
     for(const t of tt){{const r=F.dados.find(x=>x.tabela==='turmas'&&x.id===t);r.dados.cap=String(Math.max(+r.dados.cap||0,{n}))}}
     for(let i=base;i<{n};i++){{const id='x'+i;F.dados.push({{tabela:'alunos',id,dados:{{id,nome:'Aluno Ficticio '+i,nasc:'20'+String(10+i%9).padStart(2,'0')+'-0'+(1+i%9)+'-1'+(i%9),resp:'Resp Ficticio '+i,tel:'(11) 9'+String(1000+i).slice(-4)+'-'+String(2000+i).slice(-4),turma:tt[i%tt.length],ativo:'TRUE',desde:'2026-01-10'}}}});
      F.dados.push({{tabela:'alunosFin',id,dados:{{id,venc:'2026-12-'+String(5+i%20).padStart(2,'0'),valor:'150',isento:'FALSE'}}}})}}}})();"""

def abre(pw, url, email, vp, tema=None, pre='', hora='2026-12-15T16:30:00-03:00'):
    b = pw.chromium.launch(); ctx = b.new_context(viewport={'width': vp[0], 'height': vp[1]}, has_touch=vp[0] < 1100, color_scheme=tema or 'light')
    p = ctx.new_page(); errs = []; p.on('pageerror', lambda e: errs.append(str(e)))
    p.clock.install(time=hora)
    p.route(re.compile(r'.*supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=MOCK))
    p.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
    p.add_init_script(FIX + f";window.__FIX.email={json.dumps(email)};" + pre + ("try{localStorage.setItem('zunart_som','0')}catch(e){}"))
    t0 = time.perf_counter(); p.goto(url)
    p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000)
    t1 = time.perf_counter(); p.clock.run_for(600); p.wait_for_timeout(120)
    return b, p, errs, (t1 - t0) * 1000

def capturas(url, saida):
    os.makedirs(saida, exist_ok=True); erros = {}
    telas = [('inicio', "location.hash='inicio'"), ('alunos', "location.hash='alunos'"), ('turmas', "location.hash='turmas'"),
             ('cobrancas', "location.hash='cobrancas'"), ('agenda', "location.hash='agenda'"), ('ajustes', "location.hash='ajustes'")]
    modais = [('busca', "A.busca&&A.busca('fic')"), ('avisos', "A.avisos&&A.avisos()"), ('prefs', "A.prefs&&A.prefs()"), ('novo-aluno', "A.novoAluno('t2')"),
              ('ficha', "A.editAluno('a1')"), ('chamada', "A.chamada('t1')")]
    with sync_playwright() as pw:
        for nome, vp in VPS.items():
            b, p, errs, _ = abre(pw, url, 'admin@teste.local', vp)
            for t, js in telas:
                p.evaluate(js); p.clock.run_for(400); p.wait_for_timeout(150)
                p.screenshot(path=f'{saida}/{nome}-{t}.png', full_page=nome.startswith('cel-390') or nome.startswith('ipad-820'))
            if nome in ('cel-390x844', 'ipad-820x1180', 'desk-1366x768'):
                for t, js in modais:
                    p.evaluate("location.hash='inicio'"); p.clock.run_for(300)
                    try:
                        p.evaluate(js); p.clock.run_for(500); p.wait_for_timeout(150)
                        if p.locator('#ov .md').count(): p.locator('#ov .md').screenshot(path=f'{saida}/{nome}-modal-{t}.png')
                        p.evaluate("closeM&&closeM()")
                    except Exception as e: errs.append(f'{t}: {e}')
            erros[nome] = errs; b.close()
        for tema in ('dark',):
            for nome in ('cel-390x844', 'ipad-820x1180'):
                b, p, errs, _ = abre(pw, url, 'admin@teste.local', VPS[nome], tema)
                for t, js in telas[:5]:
                    p.evaluate(js); p.clock.run_for(400); p.wait_for_timeout(150); p.screenshot(path=f'{saida}/escuro-{nome}-{t}.png')
                erros['escuro-' + nome] = errs; b.close()
        b, p, errs, _ = abre(pw, url, 'equipe@teste.local', VPS['cel-390x844'])
        for t, js in telas[:3] + [('agenda', "location.hash='agenda'")]:
            p.evaluate(js); p.clock.run_for(400); p.wait_for_timeout(150); p.screenshot(path=f'{saida}/equipe-cel-{t}.png', full_page=True)
        erros['equipe'] = errs; b.close()
    json.dump(erros, open(f'{saida}/erros-js.json', 'w'), ensure_ascii=False, indent=1)
    return erros

def desempenho(url, rotulo):
    res = {}
    with sync_playwright() as pw:
        for n in (55, 150, 500):
            ab, li, bu = [], [], []
            for _ in range(3):
                b, p, errs, t = abre(pw, url, 'admin@teste.local', (390, 844), pre=extra_alunos(n)); ab.append(t)
                li.append(p.evaluate("(()=>{const t=performance.now();location.hash='alunos';route();return performance.now()-t})()"))
                bu.append(p.evaluate("(()=>{if(!window.buscaRes)return null;const t=performance.now();buscaRes('fic');buscaRes('ficticio 1');return (performance.now()-t)/2})()") or 0)
                b.close()
            res[n] = {'abrir_ms': round(sum(ab) / 3), 'lista_alunos_ms': round(sum(li) / 3, 1), 'busca_ms': round(sum(bu) / 3, 1)}
    print(rotulo, json.dumps(res)); return res

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--html', default=os.path.join(RAIZ, 'index.html')); ap.add_argument('--saida', default='/tmp/capturas/depois')
    ap.add_argument('--desempenho', action='store_true'); a = ap.parse_args()
    url = servidor(a.html)
    if a.desempenho: desempenho(url, os.path.basename(a.html))
    else:
        e = capturas(url, a.saida); print('erros de JS:', {k: v for k, v in e.items() if v} or 'nenhum')
