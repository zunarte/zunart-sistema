> **Atualizado em 15/12:** ver `docs/parecer-prontidao-2026-12-15.md` (produção conferida em leitura, restauração e ensaio). Bloqueios atuais: backup restaurável da produção e ensaio no iPad real.

# Zunart · o que falta para publicar (15/12/2026, após homologação local pela API)

Situação: **pronto para revisão técnica, ainda não pronto para publicar.** O comportamento foi validado pela API real (Auth + JWT + PostgREST + RLS) numa pilha local. Faltam as conferências em produção, o backup e o ensaio no aparelho.

## Ambientes e resultados
| Suíte | Ambiente | Resultado |
|---|---|---|
| `tests/test_app.py` | Chromium + Supabase simulado (mock) | 111/111 |
| `tests/db/test_rls_corridas.py` | Postgres 16 direto, `auth.jwt()` imitado, sessões SQL | 91/91 |
| `tests/homolog/homologar.py` | **Supabase Auth v2.177.0 + PostgREST 12.2.3 + Postgres 16**, tudo em 127.0.0.1, tokens emitidos pelo Auth local por perfil, app servido localmente com supabase-js 2.45.4 | 117/117 |

Binários: releases oficiais do GitHub (`PostgREST/postgrest` v12.2.3 `postgrest-v12.2.3-linux-static-x64.tar.xz`, SHA-256 `9f71269e…527c`; `supabase/auth` v2.177.0 `auth-v2.177.0-x86.tar.gz`, SHA-256 `fa48b1c1…0428`). As releases não trazem arquivo de checksum e a API do GitHub (que mostraria o digest) está bloqueada aqui: **checksum oficial não conferido**.
Não é a pilha Supabase completa: sem Kong (substituído por um repasse local de `/rest/v1` e `/auth/v1`), sem Storage, Realtime e Studio. O app não usa nenhum dos três.

## Encontrado na homologação e corrigido
- **Equipe não conseguia matricular** (regressão desta rodada de correções, não publicada): o formulário da equipe não tem o campo de vencimento e `prepAluno` quebrava. Só apareceu no fluxo real da equipe. Corrigido e coberto por teste nas suítes de mock e de API.

## Bloqueios de publicação
1. **Conferir a produção** (com autorização), rodando `supabase/consulta-producao-somente-leitura.sql` (só leitura):
   - definição vigente de `comp_editar` (o texto aplicado em 14/12 não ficou guardado);
   - outras políticas que possam ampliar acesso (anon/public, `true`, sem `sou_membro`/`sou_admin`), tabelas sem RLS e funções `security definer`;
   - parcelas com mais de uma baixa (impedem o índice único) e turmas acima do limite;
   - nomes que a migração cria (`alunosFin`, `zunart_*`, índice) já em uso;
   - mensagens com a chave Pix escrita.
   Se algo divergir de `supabase/base-local/02_deltas_producao_presumidos.sql`, revisar a migração e o rollback antes.
2. **Backup restaurável antes da migração.** Ver no painel se há backup do dia (plano Free não tem restauração pontual), baixar o backup do app (sem fotos e comprovantes) e, de preferência, um `pg_dump` completo, **testando a restauração** numa base local. O backup automático no NAS ainda não existe.
3. **Ensaio de atualização e reversão no aparelho real.** Safari/iPad e app da tela inicial: abrir a versão antiga, aplicar a migração, ver a recusa `ZUNART_APP_DESATUALIZADO`, tocar em 🔄, confirmar a versão nova. Depois ensaiar o rollback (banco + app juntos).
4. **Checksum oficial dos binários** usados na homologação (opcional para publicar; necessário se a homologação for usada como evidência formal).

## Ordem segura
1. Backup e teste de restauração.
2. Consulta de conferência e comparação com a base presumida.
3. Migração em horário sem uso (à noite).
4. Publicar o `index.html` logo em seguida, com `VERSAO` nova (hoje `2026.12.15-4`, a publicada é `2026.12.15-3`).
5. Em cada aparelho, inclusive o app da tela inicial: tocar em 🔄 ou fechar e abrir.

Banco antes do app. O app novo num banco antigo gravaria `alunosFin` numa tabela que a equipe ainda lê.

## Abas antigas, app da tela inicial e cache
- O `sw.js` não guarda cache; o HTML vem da rede. O GitHub Pages manda `max-age=600`; o app checa a versão com `no-store` 4 s depois de abrir, a cada 10 min e ao voltar para a tela, e acende "🔄 Nova versão!". O `netlify.toml` (`no-cache`) só vale no Netlify.
- App antigo depois da migração não perde dado: lê a ficha sem financeiro e a configuração sem mensalidade padrão/Pix, e toda gravação de aluno é recusada (testado pela API).
- Risco: o app antigo mostra o erro cru e recarrega, descartando o que foi digitado, e em algumas ações mostrava "Recebido" antes da confirmação. Por isso migração e publicação ficam juntas, fora do horário de uso.

## Rollback coordenado
- Banco: `supabase/rollback/20261215_financeiro_restrito_e_travas.rollback.sql`, manual, **fora de `supabase/migrations/`** (nenhuma ferramenta aplica sozinha).
- App: voltar o `index.html` para o commit publicado (`ec78247`) **junto**.
- Testado pela API: o financeiro volta para dentro da ficha e `alunosFin` some; a equipe volta a ler `pix` (estado anterior).
- **Templates após reverter:** mensagens em que a chave estava escrita continuam com `{pix}` (não volta o texto literal). A mensagem enviada sai igual, porque o app preenche `{pix}` com a chave.

## O que só foi provado pela API (falta no navegador/iPad)
- Perfis anônimo, sem vínculo e inativo: só pela API (o app nem chega a carregar dados para eles).
- As duas corridas (baixa dupla e última vaga): pela API, com duas sessões HTTP; não com dois aparelhos.
- Rollback e reaplicação: pela API.
- Troca de foto já existente: pela API (no navegador, testado o primeiro envio de foto).
- Tudo no navegador rodou em **Chromium**. Safari no iPad e app instalado na tela inicial: **não testados**.
