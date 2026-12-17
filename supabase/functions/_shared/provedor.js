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
