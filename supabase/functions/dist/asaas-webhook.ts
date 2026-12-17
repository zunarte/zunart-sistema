// GERADO por supabase/functions/build.py — arquivo único para colar no editor do Supabase. Não editar aqui.
// @ts-nocheck
// Recebe webhooks do Asaas. NÃO publicado (etapa 1). Regras:
//  * o token configurado no Asaas chega no header `asaas-access-token` (comparação em tempo constante);
//  * sem token configurado no servidor = recusa tudo (falha fechada);
//  * grava o evento pela função do banco fin_webhook_registrar (chave única = id do evento) e responde 200
//    rápido; processar de novo o mesmo evento não gera segunda baixa (idempotência no banco);
//  * com a integração desativada no banco, o evento é guardado como 'ignorado' e nada muda.

function iguais(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const ea = new TextEncoder().encode(a), eb = new TextEncoder().encode(b);
  let d = ea.length ^ eb.length;
  for (let i = 0; i < Math.max(ea.length, eb.length); i++) d |= (ea[i] ?? 0) ^ (eb[i] ?? 0);
  return d === 0;
}

const resp = (status, corpo) => new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } });

export async function trata(req, { tokenEsperado, rpc }) {
  if (req.method !== 'POST') return resp(405, { erro: 'método' });
  if (!tokenEsperado || tokenEsperado.length < 32) return resp(500, { erro: 'webhook sem token configurado' });
  if (!iguais(req.headers.get('asaas-access-token') || '', tokenEsperado)) return resp(401, { erro: 'token' });
  let evento;
  try { evento = await req.json(); } catch { return resp(400, { erro: 'json' }); }
  if (!evento || typeof evento.id !== 'string' || typeof evento.event !== 'string') return resp(400, { erro: 'evento sem id/event' });
  try {
    const r = await rpc('fin_webhook_registrar', { prov: 'asaas', evento });
    return resp(200, { ok: true, status: r && r.status });
  } catch (e) {
    // 5xx: o Asaas tenta de novo; como o registro é idempotente, repetir é seguro
    return resp(500, { erro: 'falha ao registrar' });
  }
}

// Supabase Edge Function (Deno) — NÃO PUBLICADA. Ver supabase/functions/README.md.
// Segredos só no ambiente da função: ASAAS_WEBHOOK_TOKEN, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY.
import { createClient } from 'npm:@supabase/supabase-js@2';

const url = Deno.env.get('SUPABASE_URL') ?? '';
const chave = Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? '';
const tokenEsperado = Deno.env.get('ASAAS_WEBHOOK_TOKEN') ?? '';
const sb = url && chave ? createClient(url, chave, { auth: { persistSession: false } }) : null;

Deno.serve((req) => trata(req, {
  tokenEsperado: sb ? tokenEsperado : '',   // sem cliente de serviço = falha fechada
  rpc: async (fn: string, args: unknown) => {
    const { data, error } = await sb!.rpc(fn, args as Record<string, unknown>);
    if (error) throw error;
    return data;
  },
}));
