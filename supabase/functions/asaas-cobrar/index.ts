// Supabase Edge Function (Deno) — gera links de pagamento do Asaas. Ver supabase/functions/README.md.
// Segredos (só no painel do Supabase → Edge Functions → Secrets): ASAAS_API_KEY, ASAAS_CRON_TOKEN (opcional, lote automático).
// SUPABASE_URL, SUPABASE_ANON_KEY e SUPABASE_SERVICE_ROLE_KEY o Supabase já injeta.
import { createClient } from 'npm:@supabase/supabase-js@2';
import { trata } from './handler.js';
import { ProvedorAsaas } from '../_shared/provedor.js';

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
