// Gera (ou devolve) o link de pagamento do Asaas de UMA cobrança, ou o lote do mês (cobrança automática).
// Regras:
//  * só admin (verificado com o token do próprio usuário: fin_asaas_config exige admin) ou o agendador (header x-zunart-cron);
//  * desligado por padrão: precisa integracao.ativo (baixa pelo webhook) E integracao.emissao; o lote exige cobranca_auto;
//  * no máximo 1 link ativo por cobrança: gerar outra forma cancela o anterior no Asaas antes;
//  * Pix/boleto = valor do saldo; cartão = saldo + acréscimo do cartão (pago pelo responsável, igual à baixa manual);
//  * idempotente: repetir (timeout, toque duplo) devolve o mesmo link (procura no banco e no Asaas antes de criar);
//  * o Asaas exige CPF/CNPJ do responsável: sem ele, responde 422 pedindo o CPF (o app abre o campo).
import { criaProvedor, IntegracaoDesativada } from '../_shared/provedor.js';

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
export { criaProvedor };
