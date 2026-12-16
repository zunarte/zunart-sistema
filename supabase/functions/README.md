# Edge Functions (NÃO publicadas)

Preparação para o Asaas (etapa 1). Nada aqui está no ar e a integração está desligada no banco
(`fin_config.integracao.ativo = false`): mesmo que o webhook fosse publicado, os eventos seriam só guardados como "ignorado".

| Arquivo | O que é |
|---|---|
| `_shared/provedor.js` | Interface de provedor (garantir cliente/cobrança pela referência interna, consultar, cancelar), `ProvedorSimulado` e `ProvedorAsaas` (endpoints `/v3/customers` e `/v3/payments`, cabeçalho `access_token`; recusa tudo se desativado) |
| `asaas-webhook/handler.js` | Valida `asaas-access-token` (tempo constante, falha fechada sem token), exige `id` e `event`, grava via `fin_webhook_registrar` e responde rápido |
| `asaas-webhook/index.ts` | Embrulho Deno para o Supabase |

Segredos (só nos segredos da função, nunca no `index.html`, no navegador, no GitHub Pages ou no repositório):
`ASAAS_API_KEY` (futura emissão), `ASAAS_WEBHOOK_TOKEN`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`.

Testes: `node tests/asaas/test_provedor.mjs` (sem rede) e os cenários de webhook em `tests/db/test_financeiro.py` e `tests/homolog/financeiro_app.py`.
