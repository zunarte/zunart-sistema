// Edge Function asaas-cobrar (gerar link) com provedor SIMULADO e banco simulado. Nenhuma chamada externa.
// Uso: node tests/asaas/test_cobrar.mjs
import { ProvedorSimulado } from '../../supabase/functions/_shared/provedor.js';
import { trata } from '../../supabase/functions/asaas-cobrar/handler.js';

let ok = 0, tot = 0;
const t = (nome, cond, x = '') => { tot++; if (cond) ok++; console.log((cond ? 'PASSOU ' : 'FALHOU ') + nome + (cond ? '' : ' · ' + JSON.stringify(x))); };

function banco({ ativo = true, emissao = true, auto = false, doc = '123.456.789-09' } = {}) {
  const B = { cfg: { ativo, emissao, cobranca_auto: auto, ambiente: 'sandbox' }, links: [], clientes: {},
    cobs: { c1: { id: 'c1', tipo: 'mensalidade', competencia: '2027-02', vencimento: '2027-02-10', saldo_centavos: 14900, situacao: 'aberta', descricao: 'Mensalidade 2027-02 · Ana', resp: 'r1' },
            c2: { id: 'c2', tipo: 'mensalidade', competencia: '2027-02', vencimento: '2027-02-10', saldo_centavos: 0, situacao: 'paga', descricao: 'Paga', resp: 'r1' },
            c3: { id: 'c3', tipo: 'mensalidade', competencia: '2027-02', vencimento: '2026-12-01', saldo_centavos: 9900, situacao: 'vencida', descricao: 'Atrasada', resp: 'r2' } },
    resps: { r1: { id: 'r1', nome: 'Mãe Fictícia', documento: doc, email: null, tel: '(35) 99999-0000', asaas_customer_id: null },
             r2: { id: 'r2', nome: 'Pai Sem CPF', documento: null } } };
  const svc = async (fn, a) => {
    if (fn === 'fin_asaas_dados_cobranca_cfg') return B.cfg;
    if (fn === 'fin_asaas_dados_cobranca') { const c = B.cobs[a.cid]; const lk = B.links.find(l => l.cobranca_id === c.id && l.status === 'ativo');
      return { ...c, hoje: '2027-01-15', acrescimo_cartao: 750, responsavel: B.resps[c.resp], link_ativo: lk || null, config: B.cfg }; }
    if (fn === 'fin_asaas_salvar_cliente') { B.resps[a.rid].asaas_customer_id = a.customer; return null; }
    if (fn === 'fin_asaas_marcar_cancelado') { B.links.filter(l => l.asaas_payment_id === a.pid).forEach(l => l.status = 'cancelado'); return null; }
    if (fn === 'fin_asaas_registrar_link') { const ex = B.links.find(l => l.asaas_payment_id === a.p.asaas_payment_id); if (ex) return ex;
      B.links.filter(l => l.cobranca_id === a.p.cobranca_id && l.status === 'ativo').forEach(l => l.status = 'cancelado');
      const l = { ...a.p, status: 'ativo' }; B.links.push(l); return l; }
    if (fn === 'fin_asaas_lote_mes') return Object.values(B.cobs).filter(c => c.competencia === a.comp && c.saldo_centavos > 0 && B.resps[c.resp].documento && !B.links.some(l => l.cobranca_id === c.id && l.status !== 'cancelado')).map(c => c.id);
    throw new Error('rpc inesperada ' + fn);
  };
  return { B, svc };
}
const req = (corpo, h = {}) => new Request('http://x/', { method: 'POST', headers: { 'Content-Type': 'application/json', ...h }, body: JSON.stringify(corpo) });
const admin = async () => ({ email: 'admin@teste' }), negado = async () => { throw new Error('42501'); };
const chama = async (ctx, corpo, h) => { const r = await trata(req(corpo, h), ctx); return { s: r.status, j: await r.json() }; };

{ const { B, svc } = banco(); const prov = new ProvedorSimulado(); const ctx = { svc, comoUsuario: admin, prov };
  const r1 = await chama(ctx, { cobranca_id: 'c1', forma: 'pix_boleto' });
  t('gera link Pix/boleto com o saldo (R$ 149,00) e boleto com Pix', r1.s === 200 && r1.j.valor_centavos === 14900 && /^https:\/\//.test(r1.j.link) && [...prov.cobrancas.values()][0].billingType === 'BOLETO', r1);
  t('cria o cliente no Asaas uma vez e guarda o id no responsável', prov.clientes.size === 1 && B.resps.r1.asaas_customer_id && [...prov.clientes.values()][0].cpfCnpj === '12345678909');
  const r2 = await chama(ctx, { cobranca_id: 'c1', forma: 'pix_boleto' });
  t('repetir (toque duplo / timeout) devolve o MESMO link, sem nova cobrança no Asaas', r2.s === 200 && r2.j.link === r1.j.link && prov.cobrancas.size === 1 && r2.j.repetido, r2);
  const r3 = await chama(ctx, { cobranca_id: 'c1', forma: 'cartao' });
  const ps = [...prov.cobrancas.values()];
  t('cartão: valor = saldo + R$ 7,50 (taxa paga pelo responsável)', r3.s === 200 && r3.j.valor_centavos === 15650 && ps.some(p => p.billingType === 'CREDIT_CARD' && p.value === 156.5), r3);
  t('trocar para cartão CANCELA o link Pix/boleto no Asaas (nunca 2 links pagáveis)', ps.filter(p => p.status === 'PENDING').length === 1 && B.links.filter(l => l.status === 'ativo').length === 1);
  const r4 = await chama(ctx, { cobranca_id: 'c2' });
  t('cobrança sem saldo: não gera', r4.s === 409 && r4.j.erro === 'SEM_SALDO');
  const r5 = await chama(ctx, { cobranca_id: 'c3' });
  t('responsável sem CPF: 422 pedindo o CPF (não inventa dado)', r5.s === 422 && r5.j.erro === 'SEM_CPF' && r5.j.responsavel_id === 'r2');
}
{ const { B, svc } = banco(); B.resps.r2.documento = '98765432100'; const prov = new ProvedorSimulado();
  const r = await chama({ svc, comoUsuario: admin, prov }, { cobranca_id: 'c3' });
  t('vencimento passado: link vence hoje (Asaas não aceita data passada)', r.s === 200 && [...prov.cobrancas.values()][0].dueDate === '2027-01-15', r); }
{ const { svc } = banco({ emissao: false }); const r = await chama({ svc, comoUsuario: admin, prov: new ProvedorSimulado() }, { cobranca_id: 'c1' });
  t('emissão desligada em Ajustes: não gera nada', r.s === 409 && r.j.erro === 'DESLIGADO'); }
{ const { svc } = banco({ ativo: false }); const r = await chama({ svc, comoUsuario: admin, prov: new ProvedorSimulado() }, { cobranca_id: 'c1' });
  t('baixa automática (webhook) desligada: não gera link (senão o pagamento não daria baixa)', r.s === 409); }
{ const { svc } = banco(); const prov = new ProvedorSimulado(); const r = await chama({ svc, comoUsuario: negado, prov }, { cobranca_id: 'c1' });
  t('não admin (equipe/anônimo): 403 e nada no Asaas', r.s === 403 && prov.cobrancas.size === 0); }
{ const { svc } = banco(); const prov = new ProvedorSimulado({ falharProximas: 1 }); const ctx = { svc, comoUsuario: admin, prov };
  const a = await chama(ctx, { cobranca_id: 'c1' }); const b = await chama(ctx, { cobranca_id: 'c1' });
  t('queda depois de o Asaas criar + repetir = UMA cobrança no Asaas', a.s !== 200 && b.s === 200 && [...prov.cobrancas.values()].filter(p => p.billingType === 'BOLETO').length === 1, [a, b]); }
{ const TK = 'x'.repeat(40);
  const { svc } = banco({ auto: false }); const prov = new ProvedorSimulado();
  const r = await chama({ svc, comoUsuario: negado, prov, cronToken: TK }, { acao: 'lote_mes', competencia: '2027-02' }, { 'x-zunart-cron': TK });
  t('cobrança automática DESLIGADA: o agendador não gera nada', r.s === 409 && prov.cobrancas.size === 0);
  const b2 = banco({ auto: true }); const prov2 = new ProvedorSimulado();
  const r2 = await chama({ svc: b2.svc, comoUsuario: negado, prov: prov2, cronToken: TK }, { acao: 'lote_mes', competencia: '2027-02' }, { 'x-zunart-cron': TK });
  t('cobrança automática LIGADA: lote do mês gera só quem tem saldo e CPF (1 link)', r2.s === 200 && r2.j.gerados === 1 && prov2.cobrancas.size === 1, r2);
  const r3 = await chama({ svc: b2.svc, comoUsuario: negado, prov: prov2, cronToken: TK }, { acao: 'lote_mes', competencia: '2027-02' }, { 'x-zunart-cron': TK });
  t('lote rodando de novo no mesmo mês não duplica', r3.j.gerados === 0 && prov2.cobrancas.size === 1, r3);
  const r4 = await chama({ svc: b2.svc, comoUsuario: negado, prov: prov2, cronToken: TK }, { acao: 'lote_mes', competencia: '2027-02' }, { 'x-zunart-cron': 'errado' });
  t('agendador com token errado: 403', r4.s === 403); }
console.log(`\n${ok}/${tot} testes da geração de links Asaas passaram`); process.exit(ok === tot ? 0 : 1);
