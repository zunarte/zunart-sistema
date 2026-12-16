"""Ensaio da troca e da reversão coordenadas (CHROMIUM, não iPad), com Auth + PostgREST locais.

Versão anterior = index.html do commit ec78247 (2026.12.15-3, antes da migração 20261215). Versão nova = index.html do
workspace (com o banco SEM a migração 20261216 ela roda no modo anterior: confere que o app novo é compatível).
O servidor local serve uma das duas; a troca acontece trocando o arquivo servido, como faria o GitHub Pages.
Sequência: app antigo aberto → migração → gravação da aba antiga → app novo publicado → aviso e botão
Atualizar → app novo → rollback do banco + volta do app → reaplica a migração (estado final corrigido).

Uso: PGHOST=127.0.0.1 PGPORT=54329 SBSTACK=/opt/sbstack python3 tests/homolog/ensaio_troca.py
"""
import json, os, re, subprocess, sys, threading, http.server
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import homologar as H

RAIZ = H.RAIZ
SERVIDA = {'html': ''}
ANTIGA = subprocess.run(['git', '-C', RAIZ, 'show', os.environ.get('ENSAIO_ANTIGA', 'ec78247') + ':index.html'], capture_output=True, text=True, check=True).stdout
NOVA = open(os.path.join(RAIZ, 'index.html'), encoding='utf-8').read()
V = lambda s: re.search(r"const VERSAO='([^']+)'", s).group(1)

def local(s):
    s2 = re.sub(r"const SB_URL='[^']*';", f"const SB_URL='{H.GW}';", s, count=1)
    s2 = re.sub(r"const SB_KEY='[^']*';", "const SB_KEY=window.__SB_KEY_LOCAL;", s2, count=1)
    assert H.GW in s2 and 'window.__SB_KEY_LOCAL' in s2
    return s2.replace("const USA_SB=/^https:\\/\\//.test(SB_URL)&&SB_KEY.length>20;", "const USA_SB=true;")

class App(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.split('?')[0] in ('/', '/index.html'):
            b = local(SERVIDA['html']).encode(); self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8'); self.send_header('Cache-Control', 'max-age=600')  # como o GitHub Pages
            self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
        else: super().do_GET()

def main():
    from playwright.sync_api import sync_playwright
    F = 'ENSAIO (Chromium)'
    ok = lambda perfil, nome, c, x='': H.ok(F, perfil, nome, c, x)
    H.sobe()
    srv = H.TS(('127.0.0.1', H.P_APP), lambda *a, **k: App(*a, directory=RAIZ, **k)); threading.Thread(target=srv.serve_forever, daemon=True).start()
    UMD = open(f'{H.STACK}/node/node_modules/@supabase/supabase-js/dist/umd/supabase.js', encoding='utf-8').read()
    prod = []
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(); ctx = b.new_context(viewport={'width': 1024, 'height': 1366})  # tamanho de iPad, mas é Chromium
            ctx.route(re.compile(r'.*supabase\.co.*'), lambda r: (prod.append(r.request.url), r.abort()))
            ctx.route(re.compile(r'.*cdn\.jsdelivr\.net/npm/@supabase/supabase-js.*'), lambda r: r.fulfill(status=200, content_type='application/javascript', body=UMD))
            ctx.route(re.compile(r'.*fonts\.(googleapis|gstatic)\.com.*'), lambda r: r.abort())
            ctx.add_init_script(f'window.__SB_KEY_LOCAL={json.dumps(H.SEG["anon"])};')
            p = ctx.new_page(); errs = []; p.on('pageerror', lambda e: errs.append(str(e)))
            ev = lambda js: p.evaluate(js)
            def pronto(): p.wait_for_function('typeof carregado!=="undefined"&&carregado', timeout=20000); p.wait_for_timeout(400)
            def ocioso(): p.wait_for_function('typeof pend==="undefined"||pend===0', timeout=15000); p.wait_for_timeout(600)
            nome_a1 = lambda: H.sql("select dados->>'nome' from dados where tabela='alunos' and id='a1'")[0][0]
            npag = lambda: H.sql("select count(*) from dados where tabela='pagamentos' and dados->>'aluno'='a1'")[0][0]

            # 1. versão anterior aberta, banco ainda no formato antigo
            SERVIDA['html'] = ANTIGA
            p.goto(f'http://127.0.0.1:{H.P_APP}/'); p.wait_for_selector('form.login')
            p.fill('form.login [name=email]', 'admin@exemplo.test'); p.fill('form.login [name=senha]', H.SENHA['admin@exemplo.test']); p.click('form.login .btn'); pronto()
            ok('admin', f'1. versão anterior ({V(ANTIGA)}) aberta e logada', ev('VERSAO') == V(ANTIGA) and ev('PAPEL') == 'admin')

            # 2. migração aplicada com a aba antiga aberta
            H.roda_arquivo(H.MIG)
            ok('banco', '2. migração aplicada com a aba antiga aberta', H.sql("select count(*) from dados where tabela='alunosFin'")[0][0] == 3)
            n0, p0 = nome_a1(), npag()
            ev("A.editAluno('a1')"); p.wait_for_timeout(300); p.fill('#ov [name=nome]', 'Nome Pela Aba Antiga'); p.click('#ov .ft .btn:not(.g)')
            p.wait_for_timeout(2500); ocioso()
            ok('admin', '3. aba antiga: edição de aluno recusada, banco sem mudança', nome_a1() == n0, nome_a1())
            ev("closeM&&closeM()"); ev("A.receber('a1')"); p.wait_for_timeout(300)
            if p.query_selector('#ov [name=valor]') and not p.input_value('#ov [name=valor]'): p.fill('#ov [name=valor]', '150')
            p.click('#ov .ft .btn:not(.g)'); p.wait_for_timeout(2500); ocioso()
            ok('admin', '4. aba antiga: baixa recusada, sem pagamento novo e sem vencimento alterado',
               npag() == p0 and H.sql("select dados->>'venc' from dados where tabela='alunosFin' and id='a1'")[0][0] == '2026-12-10', (npag(), p0))
            ok('admin', '5. aba antiga depois da recusa: não mostra mais valor/vencimento (lê o banco novo)', ev("!S.alunos.find(a=>a.id==='a1').venc"))

            # 3. publicação da versão nova
            SERVIDA['html'] = NOVA
            ev("checaVersao()"); p.wait_for_function("TEM_ATU===true", timeout=8000); p.wait_for_timeout(300)
            ok('admin', '6. aba antiga vê "Nova versão!" (checagem sem cache)', 'Nova versão' in p.inner_text('body'))
            ev("typeof closeM==='function'&&closeM()"); p.click('button[onclick="atualizar()"]'); p.wait_for_load_state(); pronto()
            ok('admin', f'7. botão Atualizar carrega a versão nova ({V(NOVA)}) sem pedir login de novo', ev('VERSAO') == V(NOVA) and ev('PAPEL') == 'admin' and p.query_selector('form.login') is None)
            ok('admin', '8. versão nova lê o financeiro de alunosFin', ev("S.alunos.find(a=>a.id==='a1').venc") == '2026-12-10')
            ev("A.editAluno('a1')"); p.wait_for_timeout(300); p.fill('#ov [name=nome]', 'Nome Versao Nova'); p.click('#ov .ft .btn:not(.g)'); ocioso()
            ok('admin', '9. versão nova grava a ficha', nome_a1() == 'Nome Versao Nova')
            ev("closeM()"); ev("A.receber('a1')"); p.wait_for_timeout(300); p.click('#ov .ft .btn:not(.g)'); ocioso()
            ok('admin', '10. versão nova: baixa confirmada (pagamento + alunosFin)', npag() == p0 + 1 and H.sql("select dados->>'venc' from dados where tabela='alunosFin' and id='a1'")[0][0] == '2027-01-10')
            p.goto(f'http://127.0.0.1:{H.P_APP}/'); pronto()
            ok('admin', '11. fechar e reabrir: continua na versão nova e logado', ev('VERSAO') == V(NOVA) and ev('PAPEL') == 'admin')

            # 4. reversão coordenada: banco + app
            H.roda_arquivo(H.RBK); SERVIDA['html'] = ANTIGA
            ev("checaVersao()"); p.wait_for_function("TEM_ATU===true", timeout=8000)
            ev("typeof closeM==='function'&&closeM()"); p.click('button[onclick="atualizar()"]'); p.wait_for_load_state(); pronto()
            ok('admin', f'12. reversão: o app volta para {V(ANTIGA)} pelo mesmo aviso, logado', ev('VERSAO') == V(ANTIGA) and ev('PAPEL') == 'admin')
            ok('admin', '13. reversão: registros de teste continuam (ficha editada e vencimento da baixa)', ev("(()=>{const a=S.alunos.find(a=>a.id==='a1');return a.nome==='Nome Versao Nova'&&a.venc==='2027-01-10'})()"))
            ev("A.editAluno('a1')"); p.wait_for_timeout(300); p.fill('#ov [name=nome]', 'Nome Depois Da Reversao'); p.click('#ov .ft .btn:not(.g)'); p.wait_for_timeout(1500); ocioso()
            ok('admin', '14. reversão: versão anterior volta a gravar', nome_a1() == 'Nome Depois Da Reversao')
            msg = H.sql("select dados->>'antes' from dados where tabela='config' and id='msgs'")[0][0]
            m = ev("msgAluno(S.alunos.find(a=>a.id==='a1'),'antes')")
            ok('admin', '15. templates: seguem com {pix} no banco e a mensagem sai com a chave preenchida', '{pix}' in msg and H.CHAVE_ANTIGA in m, (msg, m[-80:]))

            # 5. volta ao estado corrigido
            H.roda_arquivo(H.MIG); SERVIDA['html'] = NOVA
            ev("checaVersao()"); p.wait_for_function("TEM_ATU===true", timeout=8000); ev("typeof closeM==='function'&&closeM()"); p.click('button[onclick="atualizar()"]'); p.wait_for_load_state(); pronto()
            ok('admin', '16. reaplicada a migração e a versão nova: estado final corrigido', ev('VERSAO') == V(NOVA) and H.sql("select count(*) from dados where tabela='alunos' and dados ?| array['valor','venc','isento','dia','cobrado']")[0][0] == 0)
            ok('-', 'erros de JS', not [e for e in errs if 'ZUNART_' not in e], errs)
            b.close()
    finally:
        srv.shutdown(); H.desce()
    ok('-', 'nenhuma requisição ao Supabase de produção', not prod, prod)
    ap = sum(1 for r in H.R if r[3]); print(f'\n{ap}/{len(H.R)} itens do ensaio passaram (Chromium, não iPad)')
    return 0 if ap == len(H.R) else 1

if __name__ == '__main__':
    sys.exit(main())
