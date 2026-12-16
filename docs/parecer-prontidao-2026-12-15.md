# Zunart · parecer de prontidão (15/12/2026)

**Parecer: NÃO PRONTO PARA PUBLICAR.** Dois bloqueios: não existe backup restaurável da produção e o ensaio no iPad real não foi feito. O código, a migração e o rollback estão compatíveis com a produção.

Nada foi publicado. Em produção só houve leitura (transação `READ ONLY`, encerrada com `ROLLBACK`). Nenhuma linha de aluno, imagem, contato, comprovante, chave Pix ou credencial foi copiada.

## 1. Produção, só leitura: **passou** (sem divergência que bloqueie a migração)
Destino conferido antes de consultar: projeto `zunart`, ref `sdqnclhpxkymdkkkuaqa`, organização da escola (URL e título do painel).
Consulta: `supabase/conferencia-producao-agregada.sql` (62 itens, `transaction_read_only = on`).

| Item | Produção | Homologação | Situação |
|---|---|---|---|
| `comp_editar` | UPDATE, authenticated, using `sou_membro()`, check `sou_membro()` | idêntica (forma presumida) | confere |
| `comp_ler`, `comp_gravar`, `comp_apagar` | membro / membro / admin | idênticas | confere |
| `dados_ler/inserir/editar/apagar` | iguais ao `schema.sql` | idênticas | confere |
| `equipe_ler`, `equipe_admin`, `log_ler` | iguais ao `schema.sql` | idênticas | confere |
| Outras políticas | nenhuma | — | nada amplia acesso |
| RLS | ligado em `comprovantes`, `dados`, `equipe`, `log` | igual | confere |
| `tabela_restrita` | gastos, parceiros, parcPag, eventos | igual | confere |
| `sou_membro`, `sou_admin`, `meu_email`, gatilhos | iguais | iguais | confere |
| Grants `anon`/`authenticated` | todos os privilégios nas 4 tabelas (padrão Supabase) | iguais | ver observação |
| Postgres | 17.12 | 16.15 | ver observação |

Contagens (sem conteúdo): alunos 55 (55 com campos financeiros a mover para `alunosFin`); pagamentos 18 (0 sem `ref`); **parcelas com baixa duplicada: 0**; turmas 20 (**0 acima do limite**, 0 com limite vazio); chamadas 4; espera 13; exp 7; eventos 1; gastos 190; parceiros 15; parcPag 30; log 1034.
Equipe: 2 admins ativos, **nenhuma conta de equipe** e nenhum inativo. Hoje ninguém da equipe consegue ver dado financeiro porque não existe conta de equipe.
Conflitos com a migração: `alunosFin` 0 linhas; funções `zunart_*` 0; índice `dados_pagamento_parcela_uniq` inexistente. **Nenhum.**
Config: só `diasAntes`, `fixosAuto`, `valorPadrao`. **Chave Pix não cadastrada e nenhuma mensagem salva** (o app usa as do código). **Chave Pix literal em template: não há.**
Fotos e comprovantes: ficam na tabela `comprovantes` (hoje 0 linhas). Storage: 0 buckets e 0 objetos.

Observações (não bloqueiam):
- `anon`/`authenticated` têm `TRUNCATE`, padrão do Supabase. A API não expõe TRUNCATE e a RLS cobre o resto. Revogar fica como higiene futura.
- Produção em Postgres 17; a homologação rodou em 16. A migração só usa recursos comuns às duas versões. Ensaiar em 17 antes seria o ideal (um projeto Supabase de homologação já seria 17).

## 2. Backup e restauração
| Evidência | Resultado |
|---|---|
| Backup da produção no painel | **falhou: não existe.** O painel diz "Free Plan does not include project backups". Sem backups agendados e sem restauração pontual. |
| Backup do app (Ajustes → Baixar backup) | Só JSON de cadastros e lançamentos, **sem fotos e comprovantes**, e o app **não tem função de restaurar**. Não serve como backup restaurável. |
| Restauração com dados fictícios | **passou (26/26).** Backup completo (`pg_dump` + papéis) do banco de homologação já migrado, 88 KB, gerado em 0,1 s e restaurado em 0,2 s num **cluster Postgres separado e descartável** (`/tmp/pgr`, 127.0.0.1:54339). Dados por tabela, fotos e comprovantes, vínculos da equipe, contas e identidades do Auth, log, políticas, funções, gatilhos, índices, RLS e grants iguais à origem. Pela API sobre o restaurado: equipe sem pix/valorPadrao/alunosFin/pagamentos/comprovante, com fotos e chamada; admin com tudo; sem vínculo sem nada; trava de baixa dupla ativa. Cluster apagado no fim. |
| Restauração da cópia da produção | **pendente.** Depende de um procedimento autorizado (dump com a senha do banco, guardado em local seguro, restaurado num ambiente isolado). |

Alcance: como fotos e comprovantes ficam dentro do banco (tabela `comprovantes`), um dump completo do banco os inclui. Contas de login ficam no schema `auth` e também precisam entrar no dump.

## 3. Ensaio de troca e reversão
| Ensaio | Resultado |
|---|---|
| Chromium, tela 1024×1366, Auth + PostgREST locais, versão publicada (`2026.12.15-3`) e nova (`2026.12.15-4`) | **passou (19/19).** Ver abaixo. |
| **iPad real** (Safari e ícone da tela inicial) | **pendente.** Não há como servir a homologação na rede local daqui. Ver "Para o iPad". |

No Chromium:
1. Versão anterior aberta e logada.
2. Migração aplicada com ela aberta.
3. A aba antiga tentou editar aluno e fazer baixa: o banco recusou as duas, sem pagamento novo e sem mexer no vencimento.
4. A aba antiga passou a mostrar a ficha sem valor/vencimento.
5. Versão nova publicada: a aba antiga mostrou "🔄 Nova versão!", o botão carregou a versão nova **sem pedir login**, e fechar e reabrir manteve versão e sessão.
6. Versão nova gravou ficha e baixa confirmada.
7. Reversão do banco e do app: a mesma aba voltou para `-3` pelo aviso, logada, com os registros de teste (ficha e vencimento da baixa) e voltou a gravar.
8. Templates: continuam com `{pix}` e a mensagem sai com a chave preenchida.
9. Migração reaplicada: estado final corrigido. 0 requisições ao Supabase de produção.

Achado do ensaio: depois da recusa, a aba antiga deixa a janela do "Recebi" aberta por cima do botão de atualizar. É preciso fechar a janela antes de tocar em 🔄. Vale para o aviso à equipe no dia.

## Testes (última execução)
| Suíte | Ambiente | Resultado |
|---|---|---|
| `tests/test_app.py` | Chromium + Supabase simulado | 111/111 |
| `tests/db/test_rls_corridas.py` | Postgres 16 direto | 91/91 |
| `tests/homolog/homologar.py` | Auth v2.177.0 + PostgREST 12.2.3 + Postgres 16 em 127.0.0.1 | 117/117 |
| `tests/homolog/restauracao.py` | backup e restauração em cluster separado + API | 26/26 |
| `tests/homolog/ensaio_troca.py` | Chromium + pilha local, versões `-3` e `-4` | 19/19 |

## Bloqueios que impedem publicar
1. **Backup restaurável da produção.** O plano Free não tem backup. Fazer um dump completo do banco (schemas `public` e `auth`), guardar em local seguro e testar a restauração num ambiente isolado autorizado. Precisa da senha do banco e de autorização.
2. **Ensaio no iPad real**, em Safari e pelo ícone da tela inicial: troca, aviso, Atualizar, fechar e reabrir, sessão, fluxos de equipe e admin e reversão.

## Ordem para a etapa de publicação (futura)
1. Dump completo da produção + teste de restauração (bloqueio 1).
2. Rodar de novo `supabase/conferencia-producao-agregada.sql`: duplicatas 0, conflitos 0, políticas iguais a este parecer.
3. Avisar a escola: fechar janelas abertas no app e não usar durante a troca.
4. Fora do horário de uso: aplicar `supabase/migrations/20261215_financeiro_restrito_e_travas.sql`.
5. Logo em seguida: publicar o `index.html` (`VERSAO` nova).
6. Em cada aparelho: tocar em "🔄 Nova versão!" (ou fechar e abrir) e conferir a versão.
7. Conferir: a equipe sem valores/Pix; o admin com mensalidade padrão, QR e baixa.

## Reversão (futura, coordenada)
1. Rodar `supabase/rollback/20261215_financeiro_restrito_e_travas.rollback.sql` (manual, fora de `migrations/`).
2. Publicar de volta o `index.html` do commit `ec78247` (`2026.12.15-3`).
3. Em cada aparelho: "🔄 Nova versão!". No ensaio, a sessão se manteve.
4. O financeiro volta para a ficha. Templates que viraram `{pix}` continuam `{pix}` (em produção hoje não há template salvo nem chave cadastrada, então nada muda).
