// Supabase Edge Function (Deno) — NÃO PUBLICADA. Ver supabase/functions/README.md.
// Segredos só no ambiente da função: ASAAS_WEBHOOK_TOKEN, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY.
import { createClient } from 'npm:@supabase/supabase-js@2';
import { trata } from './handler.js';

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
