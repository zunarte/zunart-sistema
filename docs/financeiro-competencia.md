# Zunart · Financeiro por competência e preparação para o Asaas (etapa 1)

Relatório de 16/12/2026. **Nada foi publicado e a produção não foi alterada nesta etapa.** Sem commit, sem push.
Base: `main` = `5a86b60` (versão `2026.12.15-4`, publicada em 16/12 depois do backup, conferência e ensaio no NAS).
Tudo foi testado com dados fictícios em serviços locais (Postgres 16, Supabase Auth v2.177.0, PostgREST 12.2.3, Chromium).

## 1. Resumo executivo
- **Novo núcleo financeiro relacional** (migração `supabase/migrations/20261216_financeiro_competencia.sql`): responsáveis financeiros, planos com preço por vigência, contratos por aluno (com histórico), suspensão/trancamento, cobranças por competência (mensalidade e outras receitas), pagamentos separados das dívidas (alocações), crédito, estornos, contas, transferências, conciliação, alertas, histórico de ações, mensagens de cobrança e registro de eventos de integração.
- **Toda gravação passa por funções no banco que exigem admin**; a equipe, o usuário desativado, quem não está na equipe e o anônimo não leem nem gravam nada financeiro (testado pela API real).
- **App** (`index.html`, `2026.12.16-1`): central de cobranças com filtros e busca, "Gerar mensalidades" com prévia, Recebi com conferência antes de confirmar (integral, parcial, várias competências, irmãos, sobra vira crédito), histórico com estorno/ajuste/isenção/cancelamento, ficha com contrato e cobranças, painel por competência e por caixa com projeção 30/60/90 e saldo por conta, conciliação, planos/contas/regras em Ajustes.
- **Compatível nos dois sentidos**: o app novo detecta se a migração existe (`fin_versao`). Sem ela, roda exatamente como a versão publicada (todas as suítes anteriores passam). Com ela, o app antigo aberto em algum aparelho recebe "atualize o app" ao tentar dar baixa, sem gravar nada.
- **Asaas**: interface de provedor + implementação simulada + esqueleto do Asaas (só endpoints e eventos da documentação oficial) + receptor de webhook com token e idempotência. **Totalmente desativado**; nenhuma chamada externa.
- **Testes**: 107 de banco do financeiro, 53 pela API real + navegador, 16 da camada de provedor/webhook, e todas as suítes anteriores de novo (91 + 111 + 117 + 26 + 19). **Total 540/540.**

## 2. Matriz das auditorias anteriores (situação em 16/12)
| Tema | Situação | Evidência / observação |
|---|---|---|
| Datas e vencimentos (29/30/31, fevereiro, bissexto, virada de ano) | CORRIGIDO E TESTADO | `fin_venc` + testes 21–24; competência separada do vencimento |
| Valores monetários | CORRIGIDO E TESTADO | centavos inteiros no banco e no app (`centavos()`), sem ponto flutuante na lógica |
| Pagamentos duplicados | CORRIGIDO E TESTADO | chave de idempotência + trava por cobrança; teste 31 (4 aparelhos) e 33 (timeout) |
| Pagamentos parciais | CORRIGIDO E TESTADO | antes recusado; agora saldo por cobrança (testes 12, 13, app) |
| Concorrência entre usuários | CORRIGIDO E TESTADO | geração do mês (teste 30), recebimento (31), contrato (trava por aluno) |
| Perda de dados em falha de rede | CORRIGIDO E TESTADO (financeiro) | Recebi mantém o formulário e repete com a mesma chave sem duplicar (app, teste "falha de rede"). Demais telas: como antes |
| Falsas mensagens de salvamento | CORRIGIDO E TESTADO (financeiro) | "Recebido" só aparece depois da confirmação do banco |
| Histórico de chamada e frequência | SEM MUDANÇA | fora do escopo desta etapa; suítes anteriores passam |
| Limite de vagas | CORRIGIDO E TESTADO (15/12) | gatilho `zunart_trava_vaga`; suítes 91/117 |
| Segurança de dados financeiros | CORRIGIDO E TESTADO | RLS só admin + funções com `fin_exige_admin`; sem gravação direta; testes 43–45 e API |
| Informações de saúde | PARCIALMENTE CORRIGIDO | não entram em mensagens financeiras nem no provedor; `saude`/`acomp` continuam legíveis pela equipe (uso na chamada) — decisão pendente |
| Consentimento de imagem | CORRIGIDO SEM TESTE NOVO | data da autorização (15/12); sem mudança nesta etapa |
| Conteúdo inserido pelos usuários | CORRIGIDO E TESTADO | telas novas usam `esc()`; mensagens montadas em texto, não HTML |
| Separação admin × equipe | CORRIGIDO E TESTADO | equipe não carrega nem chama nada `fin_` (app) e é recusada (API) |
| Mensalidade padrão / chave Pix | CORRIGIDO E TESTADO (15/12) | preço agora vem do plano; `valorPadrao` vira o preço inicial do plano "Mensalidade padrão" |
| Comprovantes | CORRIGIDO E TESTADO | comprovante do recebimento novo usa id `pag_…` (só admin, política de 15/12) |
| Configurações financeiras visíveis à equipe | PARCIALMENTE CORRIGIDO | `pixNome`, `pixCidade`, `taxaCartao` e mensagens continuam legíveis pela equipe (não sensíveis) |
| Backup e restauração | CORRIGIDO E TESTADO | `pg_dump` + restauração com o financeiro (teste 48); backup do app inclui as tabelas novas; NAS faz dump completo |
| Acessibilidade e iPad | PARCIALMENTE | rótulos, alvos ≥ 30 px, sem rolagem lateral (celular 390 px, iPad vertical/horizontal) em **Chromium**. iPad físico **não testado** |
| Privacidade e retenção | PENDENTE | histórico financeiro sem dados pessoais além de e-mail do usuário; política de retenção das tabelas `fin_*` não definida |
| Vínculo por e-mail (não `user_id`) | PENDENTE | sem mudança |
| "Última gravação vence" na ficha entre dois admins | PENDENTE (ficha) / CORRIGIDO (financeiro) | dinheiro e contrato saíram da ficha; o resto da ficha continua como antes |
| Baixas antigas sem referência | CORRIGIDO E TESTADO | migram marcadas "revisar"; não viram dívida nem crédito; tela de distribuição |
| Safari / app da tela inicial | DEPENDENTE DE DISPOSITIVO REAL | não testado |
| Política `comp_editar` real da produção | DEPENDENTE DE PRODUÇÃO | conferida em leitura em 15 e 16/12 (igual à presumida) |

## 3. Arquivos
Modificados: `index.html` (+336/−21), `tests/homolog/ensaio_troca.py` (versão anterior fixada em `ec78247`).
Novos: `supabase/migrations/20261216_financeiro_competencia.sql`, `supabase/rollback/20261216_financeiro_competencia.rollback.sql`,
`supabase/functions/_shared/provedor.js`, `supabase/functions/asaas-webhook/{handler.js,index.ts}`, `supabase/functions/README.md`,
`tests/db/test_financeiro.py`, `tests/homolog/financeiro_app.py`, `tests/asaas/test_provedor.mjs`, este documento.

## 4. Tabelas e relações
```
fin_responsaveis 1─N fin_contratos N─1 fin_planos 1─N fin_plano_precos (vigente_desde)
                       │ 1─N fin_pausas (suspensão/trancamento)
fin_responsaveis 1─N fin_cobrancas N─1 fin_contratos (opcional) ; N─1 fin_cobranca_grupos (família)
fin_pagamentos 1─N fin_alocacoes N─1 fin_cobrancas        (pagamento ≠ dívida; sobra = crédito)
fin_pagamentos 1─N fin_estornos ; estorno gera alocações negativas
fin_contas 1─N fin_pagamentos ; fin_transferencias (conta → conta)
fin_cobrancas 1─N fin_mensagens (preparada / WhatsApp aberto / envio confirmado)
fin_alertas, fin_hist, fin_int_eventos (webhook, chave única por evento), fin_int_sync, fin_config, fin_migracao_relatorio
```
Visões (respeitam a RLS): `fin_cobrancas_v` (recebido, saldo, situação, vencida, dias de atraso, última cobrança), `fin_pagamentos_v` (estornado, alocado, crédito livre), `fin_creditos_v`.
**Fontes de verdade:** cobranças e recebimentos de aluno → `fin_*`; parceiros → `parcPag`; eventos → `eventos`; gastos → `gastos`. `pagamentos` e `alunosFin` ficam congelados como arquivo (gravação recusada = app antigo).

Integridade: mensalidade única por aluno+competência (índice), alocação nunca passa do valor da cobrança nem do pagamento, valor final nunca abaixo do recebido, cancelar/isentar exige estorno antes, contratos do mesmo aluno não se sobrepõem, **pagamento, alocação, estorno, cobrança, transferência e histórico não podem ser apagados** (nem pelo dono do banco).

## 5. Migrations
- `20261216_financeiro_competencia.sql` (exige a de 15/12). Repetível: rodar de novo não duplica nada (teste 47).
- Migra o legado com `fin_migrar_legado()` e grava `fin_migracao_relatorio` (quantidades e totais antes/depois, itens para revisão).
- Rollback separado, fora de `migrations/`: devolve ao formato antigo o que foi lançado no financeiro novo (pagamentos → `pagamentos`, vencimento em aberto → `alunosFin`), **arquiva** as tabelas num schema fora da API (nada é apagado) e lista o que o formato antigo não representa (parcial, crédito). Reaplicar depois do rollback migra de novo, inclusive o que voltou ao legado (teste 49).

## 6. Regras financeiras
- **Mensalidade** = preço do plano vigente na competência (ou valor negociado) − desconto fixo − desconto %; bolsa integral/isenção = cobrança isenta (não é receita); permuta = quitada por contrapartida que não entra no caixa.
- **Geração** só com prévia; até 2 meses à frente; respeita início/fim do contrato, meses de cobrança, suspensão/trancamento; nunca retroativa em massa. Mês anterior legítimo: cobrança manual (não duplica).
- **Reajuste** com data de vigência futura; prévia mostra quantos alunos mudam; recusado se já houver mensalidade gerada na vigência; valores negociados não mudam; cobranças existentes nunca mudam.
- **Situação**: prevista, em aberto, parcial, paga, isenta, cancelada; "vencida" é marcação à parte (parcial pode estar vencida).
- **Recebimento**: data não pode ser futura; formas Asaas recusadas até integrar; repetição com a mesma chave devolve o mesmo pagamento; chave igual com dados diferentes é recusada; sobra exige responsável (vira crédito); taxa do cartão repassada vira acréscimo na mesma transação.
- **Estorno** sempre com motivo; consome primeiro a sobra (crédito) do pagamento e depois desfaz alocações da competência mais recente; repetido com a mesma chave não estorna duas vezes.
- **Conciliação** só com data do extrato (sem evidência, recusa).
- **Webhook** (quando ligado): confirmação repetida não dá segunda baixa; manual + confirmação externa da mesma cobrança vira alerta de duplicidade e a sobra fica como crédito para conferência; evento sem vínculo vira alerta; estorno que chega antes da confirmação fica pendente e é reprocessado; vencido/atualizado depois de pago não regride.

## 7. Telas e fluxos alterados (só para admin com o financeiro novo)
Cobranças (central), Recebi, Histórico da cobrança, Estorno, Ajustar/Isentar/Cancelar, Gerar mensalidades, Ficha → Financeiro (contrato, trancar/retomar, nova cobrança), Matrícula (cria responsável, contrato e 1ª mensalidade), Saída (encerra contrato sem apagar dívida), Financeiro → Mensalidades (competência × caixa, projeção, contas, recebimentos), Financeiro → Conciliação, Ajustes → planos, contas, regras, integração (somente leitura). A equipe não vê diferença.

## 8. Capturas (dados fictícios)
No pacote de revisão: `capturas/` — central de cobranças no celular e no iPad (vertical/horizontal), Recebi no celular, painel no celular e no iPad.

## 9–12. Testes
| Suíte | Ambiente | Resultado |
|---|---|---|
| `tests/db/test_financeiro.py` (novo) | Postgres 16, sessões imitando o PostgREST | **107/107** |
| `tests/homolog/financeiro_app.py` (novo) | Auth + PostgREST + Postgres locais, Chromium celular/iPad | **53/53** |
| `tests/asaas/test_provedor.mjs` (novo) | Node, sem rede (fetch falso que falha se chamado) | **16/16** |
| `tests/db/test_rls_corridas.py` | Postgres 16 | 91/91 |
| `tests/test_app.py` | Chromium + Supabase simulado | 111/111 |
| `tests/homolog/homologar.py` | pilha local real | 117/117 |
| `tests/homolog/restauracao.py` | cluster separado | 26/26 |
| `tests/homolog/ensaio_troca.py` | Chromium, `ec78247` → app novo sem a migração 16 | 19/19 |
Falhos: 0. Não executados: nenhum dos listados; **iPad físico e Safari não testados**.
Cenários 01–50: 01–31, 33–49 no banco; 32 (falha de internet) no banco e no app; 50 (regressão) = suítes anteriores + app antigo recusado.
**Concorrência**: 3 sessões gerando o mesmo mês ao mesmo tempo → nenhuma duplicata; 4 sessões recebendo a mesma cobrança → 1 baixa, 3 recusas "já recebida".
**Permissões**: equipe, desativado, fora da equipe e anônimo — leitura das tabelas/visões vazia ou negada, painel/recebimento negados, gravação direta negada (banco e API HTTP); webhook só pelo papel de serviço.

## 13. Migração fictícia
Legado com irmãos, nome parecido com telefone diferente, isento, aluno inativo, dia 31, pagamento sem referência e forma desconhecida: totais conferem (valor + taxa), irmãos agrupados só com nome **e** telefone iguais, nada retroativo além da parcela em aberto, pagamento sem referência marcado para revisão.

## 14. Backup e restauração
`pg_dump` do banco com o financeiro → restauração em banco novo → cobranças (com recebido/saldo/situação) e pagamentos (com estornos/alocações/crédito) idênticos. O backup do app (Ajustes) passou a incluir as tabelas `fin_*`.

## 15. Pendências e limitações conhecidas
- Painel do app calcula no aparelho com as mesmas definições da função `fin_painel`; a igualdade foi conferida em teste, não em produção.
- Lembretes: periodicidade configurável, mas **não há envio automático** (de propósito). O app escolhe o modelo (antes, hoje, atraso, 2º atraso).
- Usar crédito é um botão separado no histórico (não dentro do Recebi).
- Cobrança familiar: agrupa e manda uma mensagem com todos os irmãos; um Pix único é gerado com o total, mas a baixa continua por cobrança (discriminada).
- Estorno parcial e chargeback vindos do Asaas viram alerta para lançamento manual (o valor exato do estorno parcial no evento não foi confirmado na documentação).
- O processamento do webhook roda na mesma chamada (sem fila em segundo plano); adequado ao volume da escola.
- Retenção de dados das tabelas `fin_*` não definida. Saúde/acompanhamento continuam visíveis para a equipe.
- Safari/iPad real e app na tela inicial não testados.

## 16. Decisões que precisam do dono
1. Preços oficiais de 1x e 2x por semana e quais alunos ficam em cada plano (a migração coloca todos em "Mensalidade padrão" com o valor de Ajustes; valores diferentes viram "negociado").
2. Meses de férias em que não se cobra (padrão: todos os meses).
3. Desconto de irmãos automático (desligado), percentual ou fixo e a partir de qual irmão.
4. Taxa de matrícula e rematrícula (desligadas).
5. Se a taxa do cartão continua sendo cobrada do responsável.
6. Quais contas existem de verdade e o saldo inicial de cada uma (a migração cria só as contas que já aparecem nos gastos).
7. CPF/CNPJ do responsável: o Asaas exige para criar o cliente; hoje o campo é opcional e vazio.
8. Política de retenção do histórico financeiro e de ex-alunos.

## 17. O que falta para o Asaas Sandbox
Conta sandbox da escola; chave sandbox e token do webhook (≥ 32 caracteres) guardados **só** nos segredos da Edge Function; publicar `asaas-webhook` e uma função de emissão (cliente + cobrança pelo `externalReference` = id da cobrança); CPF/CNPJ dos responsáveis que vão usar; ligar `fin_config.integracao` só no ambiente de teste; testar eventos reais do sandbox (inclusive estorno parcial e Pix Automático); job de reconciliação diário consultando `GET /v3/payments?externalReference=` para cobranças sem evento.

## 18. Antes de publicar esta etapa
Backup pelo NAS + conferência (`conferencia-producao-agregada.sql`) + ensaio da migração 16 na cópia do NAS (como em 16/12); revisar o relatório `fin_migracao_relatorio`; aplicar fora do horário de uso; publicar o `index.html` logo depois (a ordem inversa também é segura); 🔄 em cada aparelho; conferir as decisões do item 16 antes de gerar a primeira competência.

## 19. Git
Branch `main`, HEAD `5a86b60` (igual a `origin/main`). Alterações só no diretório de trabalho: 2 arquivos modificados, 10 novos. Sem commit.

## 20. Ações externas
Nenhuma nesta etapa: sem acesso à produção (nem leitura), sem commit/push, sem publicação, sem chamada ao Asaas (o único acesso externo foi leitura da documentação pública do Asaas), sem mensagens reais. Os binários do Supabase Auth/PostgREST e o supabase-js usados nos testes vieram das releases oficiais (GitHub/npm), como na rodada de 15/12.
