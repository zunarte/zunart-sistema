// Testes locais da camada de provedor e do receptor de webhook. Nenhuma chamada externa:
// o Asaas é testado com um fetch falso que FALHA se for chamado.
// Uso: node tests/asaas/test_provedor.mjs
import { readFileSync } from 'node:fs';
import { ProvedorSimulado, ProvedorAsaas, IntegracaoDesativada, criaProvedor, comRepeticao } from '../../supabase/functions/_shared/provedor.js';
import { trata } from '../../supabase/functions/asaas-webhook/handler.js';

let ok = 0, tot = 0; const falhas = [];
const t = (cod, nome, cond) => { tot++; if (cond) ok++; else falhas.push(cod + ' ' + nome); console.log((cond ? 'PASSOU ' : 'FALHOU ') + `[${cod}] ${nome}`); };
const fetchProibido = async (u) => { throw new Error('CHAMADA EXTERNA NÃO PERMITIDA: ' + u); };

// --- simulado: idempotência e timeout
const s = new ProvedorSimulado();
const c1 = await s.garantirCliente({ ref: 'resp-1', nome: 'Responsável Fictício' });
const c2 = await s.garantirCliente({ ref: 'resp-1', nome: 'Responsável Fictício' });
t('14', 'cliente: mesma referência não cria dois', c1.id === c2.id && s.clientes.size === 1);
const s2 = new ProvedorSimulado({ falharProximas: 1 });
const cl = await s2.garantirCliente({ ref: 'r', nome: 'X' }).catch(() => null) || await s2.garantirCliente({ ref: 'r', nome: 'X' });
const cob = await comRepeticao(() => s2.garantirCobranca({ ref: 'cob-uuid-1', cliente: cl.id, valor: 150, vencimento: '2027-01-10', forma: 'asaas_pix' }), { espera: 1 });
t('33', 'cobrança: timeout depois de criar + repetição = UMA cobrança no provedor', s2.cobrancas.size === 1 && cob.externalReference === 'cob-uuid-1');
const s3 = new ProvedorSimulado({ falharProximas: 1 }); const cl3 = await s3.garantirCliente({ ref: 'r3', nome: 'Y' }).catch(() => s3.garantirCliente({ ref: 'r3', nome: 'Y' }));
await s3.garantirCobranca({ ref: 'c', cliente: cl3.id, valor: 10, vencimento: '2027-01-10', forma: 'asaas_pix' }).catch(() => null);
await s3.garantirCobranca({ ref: 'c', cliente: cl3.id, valor: 10, vencimento: '2027-01-10', forma: 'asaas_pix' });
t('33', 'repetição manual após falha também não duplica', s3.cobrancas.size === 1);
const ev = s2.pagar(cob.id, { taxa: 1.99 });
t('14', 'evento simulado no formato da documentação (id, event, payment.externalReference)', ev.event === 'PAYMENT_RECEIVED' && ev.payment.externalReference === 'cob-uuid-1' && ev.payment.netValue === 148.01 && ev.id.startsWith('evt_'));

// --- Asaas: desativado não chama nada
const a = new ProvedorAsaas({ apiKey: 'chave-ficticia', ativo: false, fetchFn: fetchProibido });
const e1 = await a.garantirCobranca({ ref: 'x', cliente: 'c', valor: 1, vencimento: '2027-01-01', forma: 'asaas_pix' }).catch(e => e);
t('14', 'Asaas desativado: recusa sem nenhuma chamada externa', e1 instanceof IntegracaoDesativada);
t('14', 'fábrica: configuração padrão (ativo=false) devolve Asaas desativado', criaProvedor({ ativo: false }).ativo === false);
const chamadas = []; const fetchFalso = async (u, o) => { chamadas.push([o.method, u, o.headers.access_token]); return { ok: true, status: 200, json: async () => (o.method === 'GET' ? { data: [] } : { id: 'pay_x' }) }; };
const a2 = new ProvedorAsaas({ apiKey: 'chave-ficticia', ativo: true, ambiente: 'sandbox', fetchFn: fetchFalso });
await a2.garantirCobranca({ ref: 'cob-1', cliente: 'cus_1', valor: 150, vencimento: '2027-01-10', forma: 'asaas_pix' });
t('14', 'Asaas (com fetch falso): procura por externalReference ANTES de criar, sandbox, chave só no header',
  chamadas.length === 2 && chamadas[0][0] === 'GET' && chamadas[0][1] === 'https://api-sandbox.asaas.com/v3/payments?externalReference=cob-1&status=PENDING' && chamadas[1][0] === 'POST' && chamadas[1][2] === 'chave-ficticia');
const e2 = await a2.garantirCliente({ ref: 'r', nome: 'Sem CPF' }).catch(e => e);
t('14', 'Asaas exige CPF/CNPJ para cliente: erro claro (não inventa dado)', /CPF\/CNPJ/.test(String(e2.message)));
t('14', 'produção usa api.asaas.com/v3', new ProvedorAsaas({ ambiente: 'producao' }).base === 'https://api.asaas.com/v3');

// --- webhook
const TOK = 'token-ficticio-com-mais-de-32-caracteres-1234';
const reg = []; const rpc = async (fn, a) => { reg.push([fn, a]); return { status: 'processado' }; };
const req = (h, b, m = 'POST') => new Request('http://local/webhook', { method: m, headers: h, body: m === 'POST' ? JSON.stringify(b) : undefined });
let r = await trata(req({ 'asaas-access-token': 'errado' }, ev), { tokenEsperado: TOK, rpc });
t('15', 'webhook: token errado = 401 e nada registrado', r.status === 401 && reg.length === 0);
r = await trata(req({}, ev), { tokenEsperado: TOK, rpc });
t('15', 'webhook: sem token = 401', r.status === 401);
r = await trata(req({ 'asaas-access-token': TOK }, ev), { tokenEsperado: '', rpc });
t('15', 'webhook: servidor sem token configurado = recusa (falha fechada)', r.status === 500 && reg.length === 0);
r = await trata(req({ 'asaas-access-token': TOK }, ev), { tokenEsperado: TOK, rpc });
t('34', 'webhook válido: repassa ao banco (fin_webhook_registrar) e responde 200', r.status === 200 && reg.length === 1 && reg[0][0] === 'fin_webhook_registrar' && reg[0][1].evento.id === ev.id);
r = await trata(req({ 'asaas-access-token': TOK }, { event: 'PAYMENT_RECEIVED' }), { tokenEsperado: TOK, rpc });
t('15', 'webhook sem id de evento = 400 (sem id não há idempotência)', r.status === 400);
r = await trata(req({ 'asaas-access-token': TOK }, ev), { tokenEsperado: TOK, rpc: async () => { throw new Error('banco fora'); } });
t('32', 'falha do banco = 500 (o Asaas reenvia; registro é idempotente)', r.status === 500);

// --- nenhum segredo no app público
const html = readFileSync(new URL('../../index.html', import.meta.url), 'utf8');
t('15', 'index.html sem chave do Asaas, token de webhook ou service_role', !/\$aact_|aact_prod|aact_hmlg|asaas-access-token|service_role|ASAAS_API_KEY/.test(html) && !/api(-sandbox)?\.asaas\.com/.test(html));

console.log(`\n${ok}/${tot} testes da camada de provedor/webhook passaram`);
if (falhas.length) console.log('FALHAS:\n  ' + falhas.join('\n  '));
process.exit(ok === tot ? 0 : 1);
