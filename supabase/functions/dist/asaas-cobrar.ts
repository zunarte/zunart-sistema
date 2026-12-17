// GERADO por supabase/functions/build.py — arquivo único para colar no editor do Supabase. Não editar aqui.
// @ts-nocheck
// Interface de provedor de pagamentos (independente do Asaas) + implementação SIMULADA local
// + esqueleto do Asaas que NÃO roda enquanto a integração estiver desativada.
// Roda no Deno (Edge Functions) e no Node (testes). Nenhum segredo fica aqui: a chave vem do ambiente
// do servidor (ASAAS_API_KEY), nunca do navegador, do index.html ou do repositório.
//
// Contrato (todas as operações são idempotentes pela referência interna = id da cobrança/responsável):
//   garantirCliente({ref, nome, cpfCnpj, email, telefone}) -> {id}
//   garantirCobranca({ref, cliente, valor, vencimento, forma, descricao}) -> {id, status}
//   consultarCobranca(id) -> {id, status, value, netValue, ...}
//   cancelarCobranca(id) -> {id, status}
// "garantir" = procura pela externalReference antes de criar; repetir após timeout NÃO cria de novo.

export class IntegracaoDesativada extends Error {
  constructor() { super('integração de pagamentos desativada (fin_config.integracao.ativo = false)'); this.name = 'IntegracaoDesativada'; }
}

const FORMA_ASAAS = { asaas_pix: 'PIX', asaas_pix_automatico: 'PIX', asaas_cartao_recorrente: 'CREDIT_CARD', boleto: 'BOLETO',
                      pix_boleto: 'BOLETO',   // boleto do Asaas já sai com QR Code Pix: o responsável escolhe
                      cartao: 'CREDIT_CARD' };
const centavos = (v) => Math.round(Number(v) * 100);

// ------------------------------------------------------------------ simulado (só memória, dados fictícios)
export class ProvedorSimulado {
  constructor({ falharProximas = 0 } = {}) {
    this.clientes = new Map(); this.cobrancas = new Map(); this.seq = 0; this.falhar = falharProximas; this.chamadas = [];
  }
  #id(p) { return `${p}_sim_${(++this.seq).toString().padStart(6, '0')}`; }
  #talvezCaia(op, efeito) {          // simula timeout DEPOIS de o provedor ter gravado (o pior caso)
    this.chamadas.push(op); const r = efeito();
    if (this.falhar > 0) { this.falhar--; const e = new Error('timeout simulado'); e.name = 'TimeoutError'; throw e; }
    return r;
  }
  async garantirCliente({ ref, nome, cpfCnpj }) {
    if (!ref || !nome) throw new Error('ref e nome obrigatórios');
    for (const c of this.clientes.values()) if (c.externalReference === ref) return c;
    return this.#talvezCaia('cliente', () => { const c = { id: this.#id('cus'), name: nome, cpfCnpj: cpfCnpj || null, externalReference: ref }; this.clientes.set(c.id, c); return c; });
  }
  async garantirCobranca({ ref, cliente, valor, vencimento, forma, descricao }) {
    if (!ref || !cliente || !(valor > 0) || !vencimento) throw new Error('dados da cobrança incompletos');
    if (!FORMA_ASAAS[forma]) throw new Error('forma não suportada: ' + forma);
    for (const c of this.cobrancas.values())
      if (c.externalReference === ref && c.status === 'PENDING' && c.billingType === FORMA_ASAAS[forma] && centavos(c.value) === centavos(valor)) return c;
    return this.#talvezCaia('cobranca', () => {
      const id = this.#id('pay');
      const c = { id, customer: cliente, billingType: FORMA_ASAAS[forma], value: valor, netValue: valor, dueDate: vencimento,
                  description: descricao || null, externalReference: ref, status: 'PENDING', invoiceUrl: `https://sandbox.asaas.com/i/${id}` };
      this.cobrancas.set(c.id, c); return c;
    });
  }
  async consultarCobranca(id) { return this.cobrancas.get(id) || null; }
  async cancelarCobranca(id) { const c = this.cobrancas.get(id); if (c) c.status = 'DELETED'; return c; }
  // gera o evento de webhook que o Asaas mandaria (formato dos exemplos da documentação: {id, event, payment})
  pagar(id, { taxa = 0, data = new Date().toISOString().slice(0, 10) } = {}) {
    const c = this.cobrancas.get(id); c.status = 'RECEIVED'; c.netValue = +(c.value - taxa).toFixed(2); c.clientPaymentDate = data; c.creditDate = data;
    return { id: 'evt_' + this.#id('e'), event: 'PAYMENT_RECEIVED', payment: { ...c } };
  }
}

// ------------------------------------------------------------------ Asaas (preparado; desativado)
export class ProvedorAsaas {
  constructor({ apiKey, ambiente = 'sandbox', ativo = false, fetchFn = globalThis.fetch } = {}) {
    this.ativo = ativo === true; this.apiKey = apiKey; this.fetch = fetchFn;
    this.base = ambiente === 'producao' ? 'https://api.asaas.com/v3' : 'https://api-sandbox.asaas.com/v3';
  }
  async #req(metodo, caminho, corpo) {
    if (!this.ativo) throw new IntegracaoDesativada();
    if (!this.apiKey) throw new Error('ASAAS_API_KEY ausente no servidor');
    const r = await this.fetch(this.base + caminho, { method: metodo, headers: { 'access_token': this.apiKey, 'Content-Type': 'application/json', 'User-Agent': 'zunart-gestao' },
                                                      body: corpo ? JSON.stringify(corpo) : undefined });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(`Asaas ${r.status}: ${(j.errors || []).map(x => x.code + ' ' + x.description).join('; ')}`); e.status = r.status; throw e; }
    return j;
  }
  async garantirCliente({ ref, nome, cpfCnpj, email, telefone }) {
    const l = await this.#req('GET', `/customers?externalReference=${encodeURIComponent(ref)}`);
    if (l.data && l.data[0]) return l.data[0];
    if (!cpfCnpj) throw new Error('o Asaas exige CPF/CNPJ do responsável para criar o cliente');
    return this.#req('POST', '/customers', { name: nome, cpfCnpj, email: email || undefined, mobilePhone: telefone || undefined, externalReference: ref });
  }
  async garantirCobranca({ ref, cliente, valor, vencimento, forma, descricao }) {
    // procura antes de criar: mesma cobrança, mesma forma e mesmo valor, ainda pendente (repetir após timeout não duplica)
    const l = await this.#req('GET', `/payments?externalReference=${encodeURIComponent(ref)}&status=PENDING`);
    const viva = (l.data || []).find(p => !p.deleted && p.billingType === FORMA_ASAAS[forma] && centavos(p.value) === centavos(valor));
    if (viva) return viva;
    return this.#req('POST', '/payments', { customer: cliente, billingType: FORMA_ASAAS[forma], value: valor, dueDate: vencimento, description: descricao, externalReference: ref });
  }
  consultarCobranca(id) { return this.#req('GET', `/payments/${encodeURIComponent(id)}`); }
  cancelarCobranca(id) { return this.#req('DELETE', `/payments/${encodeURIComponent(id)}`); }
}

export function criaProvedor(cfg = {}, ambienteServidor = {}) {
  if (cfg.provedor === 'simulado') return new ProvedorSimulado();
  return new ProvedorAsaas({ apiKey: ambienteServidor.ASAAS_API_KEY, ambiente: cfg.ambiente, ativo: cfg.ativo === true });
}

// tentativa com repetição segura: só porque toda operação é "garantir" (procura antes de criar)
export async function comRepeticao(fn, { tentativas = 3, espera = 200 } = {}) {
  let ult;
  for (let i = 0; i < tentativas; i++) {
    try { return await fn(); } catch (e) { ult = e; if (e instanceof IntegracaoDesativada) throw e; await new Promise(r => setTimeout(r, espera * (i + 1))); }
  }
  throw ult;
}

// Gera (ou devolve) o link de pagamento do Asaas de UMA cobrança, ou o lote do mês (cobrança automática).
// Regras:
//  * só admin (verificado com o token do próprio usuário: fin_asaas_config exige admin) ou o agendador (header x-zunart-cron);
//  * desligado por padrão: precisa integracao.ativo (baixa pelo webhook) E integracao.emissao; o lote exige cobranca_auto;
//  * no máximo 1 link ativo por cobrança: gerar outra forma cancela o anterior no Asaas antes;
//  * Pix/boleto = valor do saldo; cartão = saldo + acréscimo do cartão (pago pelo responsável, igual à baixa manual);
//  * idempotente: repetir (timeout, toque duplo) devolve o mesmo link (procura no banco e no Asaas antes de criar);
//  * o Asaas exige CPF/CNPJ do responsável: sem ele, responde 422 pedindo o CPF (o app abre o campo).

const json = (status, corpo) => new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json', ...CORS } });
export const CORS = { 'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': 'authorization, x-client-info, apikey, content-type, x-zunart-cron',
                      'Access-Control-Allow-Methods': 'POST, OPTIONS' };
const so = (d) => String(d || '').replace(/\D/g, '');
const reais = (c) => Math.round(c) / 100;

export async function gerarLink({ cid, forma, svc, prov, quem }) {
  const d = await svc('fin_asaas_dados_cobranca', { cid });
  if (!d.config.ativo || !d.config.emissao) return { status: 409, corpo: { erro: 'DESLIGADO', msg: 'Geração de links do Asaas desligada em Ajustes.' } };
  if (!(d.saldo_centavos > 0) || ['cancelada', 'isenta'].includes(d.situacao))
    return { status: 409, corpo: { erro: 'SEM_SALDO', msg: 'Essa cobrança não tem saldo a receber.' } };
  if (!['pix_boleto', 'cartao'].includes(forma)) return { status: 400, corpo: { erro: 'FORMA' } };
  const valor = d.saldo_centavos + (forma === 'cartao' ? d.acrescimo_cartao : 0);
  const venc = d.vencimento < d.hoje ? d.hoje : d.vencimento;
  const lk = d.link_ativo;
  if (lk && lk.forma === forma && lk.valor_centavos === valor) return { status: 200, corpo: { link: lk.link, valor_centavos: valor, forma, repetido: true } };
  const r = d.responsavel;
  if (!r) return { status: 422, corpo: { erro: 'SEM_RESPONSAVEL', msg: 'Cobrança sem responsável financeiro.' } };
  if (![11, 14].includes(so(r.documento).length))
    return { status: 422, corpo: { erro: 'SEM_CPF', responsavel_id: r.id, msg: `O Asaas exige o CPF de ${r.nome}.` } };
  let cliente = r.asaas_customer_id;
  if (!cliente) {
    const c = await prov.garantirCliente({ ref: r.id, nome: r.nome, cpfCnpj: so(r.documento), email: r.email, telefone: so(r.tel) || undefined });
    cliente = c.id; await svc('fin_asaas_salvar_cliente', { rid: r.id, customer: cliente });
  }
  if (lk) {   // outra forma ou valor mudou: cancela o anterior no Asaas para não haver dois links pagáveis
    try { await prov.cancelarCobranca(lk.asaas_payment_id); } catch (e) { if (e.status !== 404) throw e; }
    await svc('fin_asaas_marcar_cancelado', { pid: lk.asaas_payment_id });
  }
  const p = await prov.garantirCobranca({ ref: d.id, cliente, valor: reais(valor), vencimento: venc, forma,
                                          descricao: (d.descricao + (forma === 'cartao' ? ' (cartão: inclui taxa do cartão)' : '')).slice(0, 500) });
  const salvo = await svc('fin_asaas_registrar_link', { p: { cobranca_id: d.id, forma, asaas_payment_id: p.id, link: p.invoiceUrl, valor_centavos: valor,
                                                         vencimento: venc, ambiente: d.config.ambiente, criado_por: quem } });
  return { status: 200, corpo: { link: salvo.link, valor_centavos: valor, forma, vencimento: venc } };
}

export async function trata(req, { svc, comoUsuario, prov, cronToken }) {
  if (req.method === 'OPTIONS') return new Response('ok', { headers: CORS });
  if (req.method !== 'POST') return json(405, { erro: 'método' });
  let corpo; try { corpo = await req.json(); } catch { return json(400, { erro: 'json' }); }
  const cron = cronToken && cronToken.length >= 32 && req.headers.get('x-zunart-cron') === cronToken;
  let quem = 'agendador';
  if (!cron) {
    try { const c = await comoUsuario('fin_asaas_config'); quem = c && c.email || 'admin'; }
    catch { return json(403, { erro: 'SEM_PERMISSAO', msg: 'Somente administradores.' }); }
  }
  try {
    if (corpo.acao === 'lote_mes') {
      const cfg = await svc('fin_asaas_dados_cobranca_cfg', {});
      if (cron && !cfg.cobranca_auto) return json(409, { erro: 'DESLIGADO', msg: 'Cobrança automática desligada em Ajustes.' });
      const ids = await svc('fin_asaas_lote_mes', { comp: corpo.competencia });
      const res = { gerados: 0, erros: [] };
      for (const cid of ids || []) {
        try { const r = await gerarLink({ cid, forma: 'pix_boleto', svc, prov, quem });
              if (r.status === 200) res.gerados++; else res.erros.push({ cid, erro: r.corpo.erro }); }
        catch (e) { res.erros.push({ cid, erro: String(e.message || e).slice(0, 200) }); }
      }
      return json(200, res);
    }
    if (!corpo.cobranca_id) return json(400, { erro: 'cobranca_id' });
    const r = await gerarLink({ cid: corpo.cobranca_id, forma: corpo.forma || 'pix_boleto', svc, prov, quem });
    return json(r.status, r.corpo);
  } catch (e) {
    if (e instanceof IntegracaoDesativada) return json(409, { erro: 'DESLIGADO', msg: 'Integração desligada.' });
    return json(502, { erro: 'ASAAS', msg: String(e.message || e).slice(0, 300) });
  }
}

// Supabase Edge Function (Deno) — gera links de pagamento do Asaas. Ver supabase/functions/README.md.
// Segredos (só no painel do Supabase → Edge Functions → Secrets): ASAAS_API_KEY, ASAAS_CRON_TOKEN (opcional, lote automático).
// SUPABASE_URL, SUPABASE_ANON_KEY e SUPABASE_SERVICE_ROLE_KEY o Supabase já injeta.
import { createClient } from 'npm:@supabase/supabase-js@2';

const url = Deno.env.get('SUPABASE_URL') ?? '';
const svcCli = createClient(url, Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? '', { auth: { persistSession: false } });
const rpcDe = (cli: any) => async (fn: string, args: unknown = {}) => {
  const { data, error } = await cli.rpc(fn, args as Record<string, unknown>); if (error) throw error; return data;
};

Deno.serve(async (req) => {
  const svc = rpcDe(svcCli);
  const cfg = await svc('fin_asaas_dados_cobranca_cfg', {}).catch(() => ({ ambiente: 'sandbox', ativo: false }));
  const prov = new ProvedorAsaas({ apiKey: Deno.env.get('ASAAS_API_KEY'), ambiente: cfg.ambiente, ativo: cfg.ativo === true && cfg.emissao === true });
  const userCli = createClient(url, Deno.env.get('SUPABASE_ANON_KEY') ?? '', {
    auth: { persistSession: false }, global: { headers: { Authorization: req.headers.get('Authorization') ?? '' } } });
  return trata(req, { svc, comoUsuario: rpcDe(userCli), prov, cronToken: Deno.env.get('ASAAS_CRON_TOKEN') ?? '' });
});
