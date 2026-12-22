"""Visual local, sem banco de produção: python3 tests/test_privacidade.py."""
import http.server, threading, functools, pathlib, re, os
from playwright.sync_api import sync_playwright
ROOT=pathlib.Path(__file__).resolve().parents[1]
class Quiet(http.server.SimpleHTTPRequestHandler):
 def log_message(self,*a):pass
srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=ROOT))
threading.Thread(target=srv.serve_forever,daemon=True).start()
URL=f'http://127.0.0.1:{srv.server_port}/index.html'
FIX=(ROOT/'tests/fixtures.js').read_text()
MOCK=(ROOT/'tests/mock-supabase.js').read_text()
def start(b,role,w):
 p=b.new_page(viewport={'width':w,'height':900})
 p.clock.install(time='2026-12-21T10:00:00-03:00')
 errors=[]
 p.on('pageerror',lambda e:errors.append(str(e)))
 def route(r):
  if 'supabase-js' in r.request.url:return r.fulfill(content_type='application/javascript',body=MOCK)
  if r.request.url.startswith(URL.rsplit('/',1)[0]):return r.continue_()
  return r.abort()
 p.route('**/*',route)
 p.add_init_script(FIX+";window.__FIX.email='"+role+"@teste.local';")
 p.goto(URL);p.wait_for_function('typeof carregado!=="undefined"&&carregado',timeout=12000)
 p.clock.run_for(700)
 return p,errors
def expect_hidden(p):
 p.wait_for_function('document.documentElement.dataset.discreto==="sim"')
 assert p.locator('[data-discreto-valor]').count()>0
 assert p.locator('[data-discreto-valor]').first.evaluate("x=>getComputedStyle(x).fontSize")=='0px'
 assert p.locator('[data-discreto-valor]').first.evaluate("x=>getComputedStyle(x,'::after').content")=='"••••"'
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox'])
 for w in (390,820,1280):
  p,errors=start(b,'admin',w)
  # fixture-only probe exercises exact formatting and actual app render.
  assert p.get_by_role('button',name='Ocultar valores').is_visible()
  before=p.evaluate('JSON.stringify(S)')
  p.get_by_role('button',name='Ocultar valores').click()
  expect_hidden(p)
  p.evaluate("go('financeiro')")
  p.clock.run_for(300);expect_hidden(p)
  p.evaluate("modal('Teste de privacidade', F('valor','Valor (R$)','195,90')+'<p title=\"R$ 195,90\">R$ 195,90</p>',()=>{})")
  p.clock.run_for(100)
  inp=p.locator('#ov input[name=valor]')
  assert inp.evaluate("x=>x.value")=='195,90'
  assert inp.evaluate("x=>getComputedStyle(x).visibility")=='hidden'
  p.locator('#ov').get_by_role('button',name='Mostrar valores').click()
  assert inp.evaluate("x=>getComputedStyle(x).visibility")=='visible'
  assert inp.input_value()=='195,90'
  assert p.evaluate('JSON.stringify(S)')==before
  p.evaluate("closeM()")
  p.get_by_role('button',name='Ocultar valores').click()
  p.reload();p.wait_for_function('typeof carregado!=="undefined"&&carregado');p.clock.run_for(100)
  expect_hidden(p)
  assert not errors,errors
  assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
  p.close()
  print(w,'px: máscara, troca de tela, formulário, dados preservados, recarregamento')
 p,errors=start(b,'equipe',390)
 assert p.locator('[data-privacidade-toggle]').count()==0
 assert not errors,errors
 p.close()
 print('Equipe: nenhum botão de financeiro exposto')
