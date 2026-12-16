# Gestão Zunart 2027: relatório único (prompt mestre)

**Data:** 16/12/2026.

**Trabalho local:**
- Repositório `zunarte/zunart-sistema`, branch `main`, HEAD `5a86b60`.
- `origin/main` = `aa6bcc2`, o hotfix publicado; o conteúdo dele já está copiado no working tree.

**O que NÃO foi feito:** sem commit, push ou publicação. O Supabase de produção não foi consultado nem alterado. Asaas, Pix Automático e o portal dos responsáveis continuam desligados. O Pix atual (InfinitePay) não foi mexido. O Sleep Player não foi tocado.

**Versão do app:** `2026.12.16-3`. **Backup da base antes desta rodada:** `/tmp/backup-base/zunart-sistema-16dez-1500`.

## 0. Base conferida

| Item | Resultado |
|---|---|
| Pasta/repositório | `/home/claude/zunart-sistema`, remoto `github.com/zunarte/zunart-sistema`, branch `main` |
| `zunart-redesign-precos-revisao.zip` × working tree | `index.html` idêntico (md5 `4e01d8f6f1e1`) |
| `zunart-asaas-etapa1-revisao.zip` × working tree | Migração e rollback 20261216 idênticos (md5 `b1c0f597`/`e3904d3a`). O `index.html` do ZIP não tem as 3 linhas do hotfix 15-5, que foram adicionadas depois: diferença explicada |
| Diferença não explicada | Nenhuma |

## 1. Pente fino: matriz requisito → situação antes → evidência → correção

O log "antes" está em `docs/redesign-2027/teste-antes.log`. Os testes novos foram rodados contra a base anterior: **38 falhas**, e o teste parou nas Receitas Extras, que não existiam. Algumas verificações "passaram" antes só porque o banco ainda não barrava nada; elas valem como reprodução, não como prova de que já estava certo.

| Requisito | Antes (base anterior) | Correção / arquivo | Evidência (teste) |
|---|---|---|---|
| 1x R$ 99, 2x R$ 149, matrícula R$ 89 | Semeava 100/150/90 | `20261217` revisada: sementes 9900/14900/8900 | `test_2027` "preço 1x/2x/matrícula"; `test_precos` |
| Irmãos: dois = R$ 125, três = R$ 109,90, só no 2x | Um único valor (R$ 120) e uma "regra pendente" configurável | `fin_regra_irmao(plano,freq,n_total,n2,p_dois,p_tres)`; itens `irmao_2x_dois`/`irmao_2x_tres` | `test_2027` (9 combinações); `test_precos`; simulador em `precos_app` |
| Dois no 1x + um no 2x / 4+ irmãos | Não tratado | Marca **revisão do admin** (não adivinha) | `test_2027` "revisão do admin", "4 ou mais" |
| Sem rematrícula anual | Item e taxa de rematrícula | Item removido; `fin_cobrar_taxa` só aceita matrícula; retorno usa a referência `retorno:<data>` | `test_precos` "rematrícula anual não existe" |
| Revisão de preço e faixa em fevereiro, nada no aniversário | Alerta no aniversário de 14 | A pendência de faixa só aparece em fevereiro; o contrato nunca muda sozinho | `test_precos` "sem alerta fora de fevereiro" |
| Vencimento: dia original; último dia do mês; fim de semana/feriado → próximo dia útil | Só limitava ao último dia | `fin_venc` (banco) e `vencDe` (app) com os feriados da agenda; recesso não move | `test_2027` (domingo, fevereiro, ano bissexto, feriado, feriados consecutivos, virada de ano); `test_2027_app` |
| Entrada: matrícula + 1ª mensalidade integral e antecipada | 1º vencimento escolhido na tela | A 1ª mensalidade vence no dia da entrada; as próximas no mesmo dia do mês | `precos_app` "entrada: 1ª mensalidade integral vence hoje" |
| Alerta um dia após o vencimento efetivo | A visão já marcava `vencida` quando vencimento < hoje | Mantido (não é desta rodada) | `test_financeiro` (já existia) |
| Cartão +R$ 7,50 por pagamento (não por aluno) | Configurável por aluno ou por transação | Fixo por pagamento; a aula avulsa no cartão não leva o acréscimo automático | `test_2027`, `precos_app` "uma vez = 227,50" |
| Agenda isolada por ano | Misturava os anos | `turmaNoAno`: a grade oficial é estrita por ano; turma antiga sem grade no ano continua aparecendo | `test_2027_app` "agenda 2028 / 2026" |
| Grade 2027 (11 grupos, 20 sessões, 50 min, cap 12) | Não existia | `zunart_criar_grade(ano)` + botão "Criar grade oficial" + grade visual clicável | `test_2027`, `test_2027_app`, `precos_app` (API) |
| Vaga por sessão; 2x só com vaga nos dois dias; 1x escolhe o dia; sexta só 1x | Contava a turma inteira | Trigger `zunart_trava_vaga` por sessão (no banco) + escolha do dia no app | `test_2027`; `test_2027_app` |
| Banco barra a 13ª vaga; corrida pela última vaga | Contava a turma, sem experimental | Trava da linha da turma + contagem por sessão e por data | `test_2027` "4 disputando: só 1"; `precos_app` "13ª barrada pela API" |
| Experimental ocupa vaga na data e entra na capacidade | **Não ocupava** (não tinha turma) | Experimental com turma e data; o banco conta a reserva | `test_2027` (reserva, lotada, remarcação, conversão); `precos_app` (API) |
| Uma experimental gratuita por pessoa | Não havia controle | Banco (`ZUNART_EXPERIMENTAL_REPETIDA`) + aviso no app | `test_2027`, `test_2027_app` |
| Lotou → lista de espera; abriu vaga → alerta ao Sidnei | Lista de espera sem turma | A lista guarda a turma; o aviso "Vaga liberada" sai por turma, sem enviar mensagem | `test_2027_app` |
| Chamada começa sem registro, sem reposição | Já feito (redesign anterior) | Inclui experimental e avulsa da data; tira os trancados | `test_redesign`, `test_2027_app` |
| 4 faltas seguidas (justificada não conta) → histórico e revisão do admin, sem liberar vaga | 3 faltas | Conta 4, sem as justificadas; tela de histórico; vaga intocada | `test_2027_app` |
| Trancamento sem prazo: para cobranças futuras sem apagar e sem liberar vaga; retorno = matrícula + mensalidade | Não existia | `zunart_trancar`/`zunart_destrancar` + telas | `test_2027` (DB), `test_2027_app` (modo atual) |
| Aula avulsa R$ 30 (cadastro mínimo, vaga e chamada só na data, recebimento separado) | Não existia | Registro `avulsas`, `fin_cobrar_avulsa`, aba "Aulas avulsas" | `test_2027`, `test_2027_app` |
| Receitas Extras (contratado × recebido, parcelas, parcial, estorno, despesas, categorias, anexos privados) | Não existia | Tabelas e funções `fin_extra_*`, aba no Financeiro | `test_2027`, `precos_app` (tela) |
| Resultado do mês por origem, sem contar Evento duas vezes | Não existia | `fin_resultado_mes`: um Evento vinculado a uma Receita Extra sai da linha Eventos | `test_2027` "Evento vinculado conta uma vez só" |
| Achar pagamentos rápido | A busca não tinha pagamentos | Grupo "Pagamentos" na busca (nome, valor, data), só admin | `test_2027_app` |
| Permissões (equipe/anônimo) no banco e na API | Já existiam para o financeiro | Funções novas exigem admin; tabelas novas só admin | `test_2027` + `precos_app` (10 checagens de API) |
| Restauração com ferramentas da mesma versão; separar ambiente × app | Ensaio antigo só com a 20261215 | `test_restauracao_2027.py` confere a versão do `pg_dump` (sai como AMBIENTE se não bater) | `test_restauracao_2027` 8/8 |

## 2. Resumo do diff

- **`index.html`:** +1086/−79 linhas no conjunto desta rodada e da anterior (380 KB).
  - Preços confirmados, sem rematrícula e com a regra de irmão fixa.
  - Escolha do dia no 1x; vagas por sessão; grade por ano com criação da grade oficial.
  - Sessão clicável com chamada, matrícula, experimental, avulsa e lista de espera.
  - Experimental com turma e data; aula avulsa; chamada da data.
  - 4 faltas e histórico; trancar e retorno; vencimento em dia útil.
  - Receitas Extras e resultado do mês por origem; busca de pagamentos.
- **Migrações:**
  - `20261217_tabela_precos.sql`: revisada (não publicada).
  - `20261218_grade_2027_regras.sql`: nova.
- **Rollbacks:**
  - `20261218_grade_2027_regras.rollback.sql`: novo.
  - `20261217_tabela_precos.rollback.sql`: assinatura atualizada.
- **Testes novos:** `tests/db/test_2027.py`, `tests/db/test_restauracao_2027.py`, `tests/test_2027_app.py`.
- **Testes ajustados às regras confirmadas:**
  - `tests/db/test_precos.py` foi revisado. Nenhuma regra afrouxada; as substituições:
    - "R$ 100/150/120/90" → "R$ 99/149/125/109,90/89";
    - "regra pendente" → "regra fixa";
    - "rematrícula" → "sem rematrícula";
    - "alerta aos 14" → "só em fevereiro".
  - `tests/homolog/precos_app.py`: mesmas regras; ganhou testes de API, conflito e Receitas Extras.

## 3. Migrações e rollback

- **Ordem de aplicação:** `20261215` (já em produção) → `20261216` → `20261217` → `20261218`.
- **Ordem para desfazer:** `rollback/20261218` → `rollback/20261217` → `rollback/20261216`.
- **O rollback preserva dados:**
  - turmas da grade, avulsas, experimentais e o campo `trancado` ficam em `dados`;
  - tabela de preços e Receitas Extras vão para `fin_arquivo_*`;
  - cobranças e pagamentos não mudam.
- **Ensaio feito no PostgreSQL 16 local:** aplicar, aplicar de novo, desfazer, reaplicar; e backup com `pg_dump` 16 → restore → rollback → reaplicar.
- **Diferença de versão:** a produção é PostgreSQL 17.12. O ensaio no NAS (imagem 17.6) feito antes mostrou que um dump do 17.12 precisa limpar `SET (pg_attver…)` para restaurar no 17.6. Isso é problema de **ambiente**, não do app.

## 4. Resultados por suíte (16/12/2026)

| Suíte | Tipo | Resultado |
|---|---|---|
| `tests/test_app.py` | Chromium + Supabase simulado | 112/112 |
| `tests/test_redesign.py` | Chromium + simulado | 50/50 |
| `tests/test_2027_app.py` (nova) | Chromium + simulado (celular, iPad e computador) | 35/35 |
| `tests/db/test_2027.py` (nova) | Postgres 16 local | 61/61 |
| `tests/db/test_restauracao_2027.py` (nova) | Postgres 16 local + `pg_dump`/`pg_restore` 16 | 8/8 |
| `tests/db/test_precos.py` (revisada) | Postgres 16 local | 89/89 |
| `tests/db/test_financeiro.py` | Postgres local | 107/107 |
| `tests/db/test_rls_corridas.py` | Postgres local | 91/91 |
| `tests/asaas/test_provedor.mjs` | Node (esqueleto desativado) | 16/16 |
| `tests/homolog/precos_app.py` | Auth + PostgREST + Postgres **reais locais** + Chromium | 60/60 |
| `tests/homolog/homologar.py` | Pilha local + Chromium | 118/118 |
| `tests/homolog/financeiro_app.py` | Pilha local + Chromium | 53/53 |
| `tests/homolog/restauracao.py` | Pilha local | 26/26 |
| `tests/homolog/ensaio_troca.py` | Pilha local + Chromium | 19/19 |
| **Total** | | **845** |

**Ressalvas sobre o que foi testado:**
- O "Supabase simulado" roda em memória; a "pilha local" são os serviços reais rodando neste computador.
- **Safari/WebKit e iPad físico não foram testados:** a rede deste ambiente bloqueia o download do WebKit.
- As capturas em 8 tamanhos (incluindo os layouts de iPad), nos temas claro e escuro e nos perfis admin e equipe, rodaram sem erro de JavaScript.

## 5. Roteiro curto de teste no iPad e no Safari reais (antes de publicar)

1. Abrir o link de teste no Safari do iPad, em pé e deitado. Instalar na tela inicial e abrir pelo ícone.
2. **Turmas → 2027:** a grade rola de lado sem quebrar a página. Tocar numa sessão e testar as 5 ações.
3. **Matrícula:** escolher 1x, aparecer a escolha do dia e um dia lotado não poder ser escolhido. Escolher 2x com um dia lotado e aparecer o aviso. Tirar a foto pela câmera do iPad, dar zoom e girar. Salvar e conferir o resumo financeiro.
4. **Receber no cartão:** total com +R$ 7,50 uma vez só. No Pix, sem acréscimo.
5. **Chamada:** marcar presente, falta e justificada; desfazer; abrir "cuidados" e voltar sem perder o que foi marcado.
6. **Buscar um pagamento** pelo nome e pelo valor.
7. **Equipe:** entrar com um usuário da equipe e confirmar que não aparece nenhum valor, preço, "Trancar" ou Receitas Extras.
8. **Teclado e "voltar":** o teclado virtual não pode cobrir o campo ativo nas fichas e na matrícula. O "voltar" do iPad/Safari deve fechar a janela aberta.
9. **Modo escuro** do iPad: conferir o contraste nas telas acima.

## 6. Decisões em aberto (dependem do Sid)

1. **Faltas dos alunos antigos:** a regra das 4 faltas está gerando **só aviso** para todos. Definir se ela vale para os alunos matriculados antes da regra.
2. **Família mista dois no 1x + um no 2x** (e 4+ irmãos): está marcada como revisão manual.
3. **Aula avulsa no cartão:** o acréscimo não é aplicado sozinho (pode ser marcado na hora).
4. **Feriados:** só valem os que forem cadastrados na Agenda; nenhum feriado nacional ou local foi inventado. Falta definir quem cadastra e quais.
5. **Contas e saldos:** a conciliação InfinitePay/Asaas continua de fora. Pix e Asaas estão desligados.
6. **Retenção:** por quanto tempo guardar fotos, anexos e históricos de quem saiu.
7. **Rematrícula pendente** (indicador da tela inicial): sem rematrícula anual, ele hoje só aponta aluno em turma de ano anterior. Definir se continua.
8. **Revisão de fevereiro:** confirmar se os novos valores valem para todos os contratos ou só para os escolhidos. O sistema permite as duas coisas, sempre com prévia.

## 7. Pendências desta rodada (não declaradas prontas)

- **Validação física em iPad e Safari:** é o roteiro do item 5.
- **Grade: editar grupo e duração pela tela.** A tela de editar turma muda faixa, dias, horário, vagas e ano; "grupo" e "duração" só são definidos na criação da grade.
- **Receitas Extras:**
  - os anexos são enviados (privados, só admin), mas a tela ainda não lista os anexos já enviados;
  - a despesa vinculada é lançada direto na receita extra, sem escolher um gasto já lançado no Financeiro.
- **Modo atual da produção (sem o financeiro novo):** o trancamento só marca a ficha. Parar as cobranças futuras, a cobrança da aula avulsa, as Receitas Extras e o vencimento em dia útil nas cobranças dependem das migrações 20261216–20261218.
- **Matrícula em telas separadas com revisão final** e **edição da ficha por seção:** continuam como na rodada anterior (seções numeradas na mesma tela).
- **Asaas Sandbox e Pix Automático:** só com uma autorização própria, numa etapa separada.

## 8. O que precisa acontecer antes de qualquer publicação

Aprovação de vocês, backup atualizado da produção com restauração ensaiada (de preferência na mesma versão, 17.x) e validação física no iPad.

**Não publicado. Sem commit. Sem push. Produção intocada.**
