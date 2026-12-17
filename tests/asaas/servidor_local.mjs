// Serve a Edge Function asaas-cobrar LOCALMENTE (Node) ligada ao PostgREST local e a um Asaas SIMULADO.
// Também expõe /simular-pagamento {payment_id, taxa} que gera o webhook do Asaas e entrega ao banco (fin_webhook_registrar).
// Uso: node tests/asaas/servidor_local.mjs <porta> <url_postgrest> <service_jwt> <anon_jwt>
import http from 'node:http';
import { ProvedorSimulado } from '../../supabase/functions/_shared/provedor.js';
import { trata } from '../../supabase/functions/asaas-cobrar/handler.js';
const [porta, rest, service, anon] = process.argv.slice(2);
const prov = new ProvedorSimulado();
const rpc = (token) => async (fn, args = {}) => {
  const r = await fetch(`${rest}/rpc/${fn}`, { method: 'POST', headers: { apikey: anon, Authorization: token, 'Content-Type': 'application/json' }, body: JSON.stringify(args) });
  const j = await r.json().catch(() => null); if (!r.ok) { const e = new Error(j && j.message || r.status); e.status = r.status; throw e; } return j;
};
http.createServer(async (req, res) => {
  const corpo = await new Promise(ok => { let b = ''; req.on('data', d => b += d); req.on('end', () => ok(b)); });
  if (req.url.startsWith('/simular-pagamento')) {
    const { payment_id, taxa = 0 } = JSON.parse(corpo || '{}');
    const ev = prov.pagar(payment_id, { taxa });
    const r = await rpc('Bearer ' + service)('fin_webhook_registrar', { prov: 'asaas', evento: ev }).catch(e => ({ erro: String(e.message) }));
    res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ evento: ev.id, r })); return;
  }
  if (req.url.startsWith('/estado')) { res.writeHead(200); res.end(JSON.stringify({ clientes: [...prov.clientes.values()], cobrancas: [...prov.cobrancas.values()] })); return; }
  const r = await trata(new Request('http://x' + req.url, { method: req.method, headers: req.headers, body: ['GET', 'HEAD', 'OPTIONS'].includes(req.method) ? undefined : corpo }),
    { svc: rpc('Bearer ' + service), comoUsuario: rpc(req.headers.authorization || ''), prov, cronToken: '' });
  res.writeHead(r.status, Object.fromEntries(r.headers)); res.end(await r.text());
}).listen(+porta, '127.0.0.1', () => console.log('asaas-cobrar local em', porta));
