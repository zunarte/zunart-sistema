# Gestão Zunart: redesign, interatividade, assistente e tabela de preços

**Data:** 16/12/2026. **Branch:** `main` local. **HEAD:** `5a86b60`. Nada foi commitado, publicado ou aplicado em produção.

**Banco:** só Postgres local e pilha local (Auth + PostgREST), com dados fictícios.

**Versão do app:** `2026.12.16-2`. Este trabalho fica por cima da Etapa 1 do Asaas, que também está sem commit (`docs/financeiro-competencia.md`).

> **Atenção à ordem de publicação:** a `origin/main` já tem o hotfix `2026.12.15-5` (commit `aa6bcc2`, chave Pix numérica). As 3 linhas desse hotfix foram copiadas para o `index.html` local. O commit local continua em `5a86b60`, então é preciso rebasear antes de qualquer commit.

## 1. Resumo executivo

- **Tabela de preços.** Fica no banco, é editável só pelo administrador e guarda histórico e vigência.
  - Faixa etária calculada pela data de nascimento.
  - Regra de irmão configurável: o valor final é o **menor** entre o plano e o preço de irmão.
  - Taxa de matrícula e de rematrícula com registro próprio, sem duplicar.
  - Acréscimo do cartão separado da tarifa do banco.
  - Prévia antes de qualquer reajuste.
  - A equipe não recebe nenhum preço: o bloqueio está no banco.
- **Rotina.**
  - Tela inicial por horário e usuário, com aulas de hoje, próxima aula e indicadores clicáveis.
  - Atalhos favoritos, busca global, central de avisos (lido ≠ resolvido) e agenda (dia, semana e mês) com feriados e recessos.
- **Chamada.** Presente, falta ou justificada (com motivo), desfazer, progresso e "sem registro" separado de falta. O rascunho é preservado e há conferência de conflito.
- **Fotos.** Câmera ou galeria, recorte por arrasto, zoom e girar. Gera 512 px mais miniatura de 96 px, carregadas só quando aparecem na tela. Os metadados de localização saem no reprocessamento, e a foto antiga é preservada se o envio falhar.
- **Assistente Zunart.** Interpreta comandos em português **no próprio aparelho**: não é IA generativa e não envia dados para fora. Pergunta quando há ambiguidade e nunca grava sem confirmação: abre a mesma tela da interface já preenchida.
- **Visual e acessibilidade.**
  - Novas variáveis de design (espaçamento, raios, toque de 44 px e tipografia).
  - Foco visível no teclado.
  - Tema automático, claro ou escuro; texto maior; animações reduzidas (do aparelho ou da preferência).
  - Menu lateral compacto no iPad em pé.
  - O "voltar" do aparelho fecha a janela aberta, e a rolagem é restaurada ao voltar.
- **Testes.** Todos passam: **723 verificações**, entre as anteriores e as novas (item 13).

## 2. Auditoria visual e funcional (o que foi verificado)

Foi feita navegação automatizada em 8 tamanhos de tela, com as telas Início, Alunos, Turmas, Cobranças, Agenda e Ajustes, mais os modais de busca, avisos, preferências, matrícula, ficha e chamada. Os temas claro e escuro foram verificados em celular e iPad, e também a equipe no celular. As capturas estão em `capturas/antes` e `capturas/depois` no pacote. Nenhum erro de JavaScript apareceu em nenhuma das passagens: `erros-js.json` está vazio.

## 3. Problemas encontrados e corrigidos

| # | Problema | Correção |
|---|---|---|
| 1 | Na tela "Receber" (financeiro novo), as caixas de seleção ocupavam a linha inteira e espremiam o texto (`.fld input{width:100%}` valia também para checkbox) | Checkbox e radio dentro de `.fld` com largura automática |
| 2 | Linha do acréscimo do cartão quebrada no celular | Texto agrupado e valor em destaque |
| 3 | Chamada: "todos presentes" por padrão misturava "não registrado" com "presente" | Começa sem registro; salvar com pendentes pede confirmação; botão "Restantes presentes" |
| 4 | Chamada mostrava a saúde do aluno em texto aberto na versão nova | Volta ao botão "cuidados", de acesso restrito |
| 5 | Ficha: duas pessoas editando e a última sobrescrevia sem aviso | Compara `atualizado_em` do servidor entre a abertura e o salvar. Se mudou, mostra "Este cadastro foi alterado por outra pessoa" com as opções recarregar ou salvar mesmo assim |
| 6 | Botão "voltar" do celular saía da tela com uma janela aberta | Fecha a janela e mantém a tela; ao voltar de uma ficha, a rolagem da lista é restaurada |
| 7 | iPad em pé (768–900 px) usava a barra inferior do celular | Menu lateral compacto |
| 8 | Saudação fixa "Olá" | "Bom dia/Boa tarde/Boa noite, <nome do usuário logado>", nunca um nome fixo |
| 9 | Pendências espalhadas (risco de saída, aniversários) e páginas longas | Viraram indicadores clicáveis que abrem a lista filtrada |
| 10 | Taxa do cartão (`config/taxaCartao`) legível pela equipe | Agora só admin, no banco (`zunart_config_restrita`) e no app (`CFG_ADMIN`) |
| 11 | Tabela de preços no celular com o nome espremido em uma palavra por linha | Grade responsiva |

## 4. Inventário de funcionalidades novas

- **Tabela de preços** (Ajustes, só admin):
  - 8 itens com vigência e escolha de onde o novo preço vale: novas matrículas, próxima rematrícula ou contratos escolhidos.
  - Regra de irmão e modo do acréscimo do cartão.
  - Histórico com valor anterior, novo valor, vigência e quem alterou.
  - "Aplicar a contratos selecionados", com prévia de antes e depois.
  - Pendências comerciais: aluno que fez 14 anos, irmão que saiu, irmão que pode ter direito ao benefício, item não configurado e regra pendente.
- **Matrícula:**
  - Seções numeradas: dados essenciais, responsáveis, frequência e irmãos, financeiro, autorizações e saúde/emergência.
  - Botões 1x ou 2x e "Possui irmão matriculado".
  - Sugestão "São irmãos?" quando o WhatsApp é igual, sem nunca confirmar sozinha.
  - Vínculo manual com telefones diferentes.
  - Resumo financeiro em tempo real (faixa, plano, preço padrão, benefício, mensalidade, matrícula, total hoje, cartão e próximos meses).
  - Valor negociado só com justificativa; o sugerido fica guardado.
  - Aviso de possível cadastro duplicado.
  - Depois de salvar: Receber matrícula, Receber mensalidade, Receber os dois, Isentar matrícula ou Receber depois.
- **Ficha:** foto (adicionar, trocar ou remover), idade calculada, seções, frequência, irmãos e preço do contrato com origem e justificativa. A situação da matrícula vem com o botão de receber ou de gerar taxa.
- **Início:**
  - Saudação e aulas de hoje, com alunos esperados e botão de chamada.
  - Próxima aula, experimentais do dia e "Precisa de atenção", com 8 indicadores clicáveis.
  - Atalhos personalizáveis.
  - Resumo financeiro só para admin.
- **Busca global** (botão, `/` ou `Ctrl+K`):
  - Encontra por nome, parte do nome, responsável, telefone, turma, código, situação e, para admin, mês da cobrança.
  - Ignora acentos e maiúsculas.
  - Mostra resultados agrupados, com miniatura e ações rápidas.
- **Avisos:** chamada pendente, faltas seguidas, experimental hoje ou amanhã, aniversário, vaga liberada com lista de espera, rematrícula pendente, cadastro incompleto, backup e falha ao salvar. Para admin, aparecem também vencidos, divergência financeira e preço a revisar.
- **Agenda:** dia, semana e mês, com aulas, experimentais, aniversários, feriados, recessos, ensaios, eventos e compromissos. Para admin, mostra também os vencimentos. Feriado ou recesso tira as aulas do período.
- **Chamada:**
  - Presente, falta ou justificada (com motivo).
  - Desfazer, progresso e "Restantes presentes".
  - Rascunho preservado ao olhar a ficha.
  - Conflito se outra pessoa salvou a mesma chamada.
- **Fotos:** editor com câmera ou galeria, arrasto, zoom e girar. Arquivos inválidos são recusados (não é imagem, maior que 15 MB ou que não abre).
- **Preferências** (por aparelho): tema, texto, animações, sons, vibração e atalhos.
- **Assistente Zunart:** veja o item 12.

## 5. Matriz de cliques e navegação (resumo; tudo coberto por teste automatizado)

| Onde | Toque | Resultado verificado |
|---|---|---|
| Início · aula de hoje | nome da turma / "Chamada" | abre a turma / abre a chamada |
| Início · indicadores | qualquer número | lista filtrada; cada linha abre a ficha ou a ação |
| Início · atalhos | botão | ação correspondente; "personalizar" abre preferências |
| Busca | aluno / foto | ficha |
| Busca | turma, "Chamada", WhatsApp, ✓ (admin) | turma, chamada, conversa preparada (sem envio) ou recebimento |
| Avisos | texto / ✓ | ação de resolução / marcar como lido |
| Agenda | dia do mês | visão do dia |
| Agenda | aula, experimental, aniversário, vencimento | chamada ou turma / experimental / ficha / receber |
| Chamada | foto | dados autorizados e "voltar para a chamada" |
| Chamada | "cuidados" | saúde (acesso restrito) |
| Matrícula | "Sim, vincular" / "Não são irmãos" | vínculo / recusa registrada |
| Matrícula | "abrir ficha" no aviso de duplicado | ficha existente |
| Pós-matrícula | 4 botões | receber já com a(s) cobrança(s) marcada(s) |
| Ficha | "Trocar foto" | editor de foto |
| Ficha | "revisar pelo preço da tabela" | prévia e confirmação |
| Ajustes · tabela | Salvar (por item) | confirmação com antes, novo e vigência; aviso de conflito |
| Ajustes · tabela | Histórico / Aplicar a contratos | lista do histórico / prévia e confirmação |
| Assistente | resultados e sugestões | ficha, turma, chamada, receber |
| Voltar do aparelho | — | fecha a janela aberta e restaura a rolagem |

## 6. Arquivos alterados

- **Alterados:** `index.html` (+919/−65 linhas no conjunto), `tests/test_app.py`, `tests/homolog/homologar.py`, `tests/homolog/ensaio_troca.py` e `tests/README.md`.
- **Novos nesta etapa:**
  - Migração e rollback: `supabase/migrations/20261217_tabela_precos.sql` e `supabase/rollback/20261217_tabela_precos.rollback.sql`.
  - Testes: `tests/db/test_precos.py`, `tests/homolog/precos_app.py`, `tests/test_redesign.py` e `tests/visual/capturas.py`.
  - Este relatório.
- **Da Etapa 1 do Asaas** (continuam sem commit): `20261216_*`, `supabase/functions/*`, `tests/asaas/*`, `tests/db/test_financeiro.py`, `tests/homolog/financeiro_app.py` e `docs/financeiro-competencia.md`.

**Por que os 3 testes antigos mudaram** (nenhum teste foi removido nem afrouxado):
- `tests/test_app.py` e `homologar.py`: a chamada nova começa sem registro, então o teste agora toca "Restantes presentes" antes de salvar. Foi acrescentado um teste que confirma o pedido de confirmação.
- `homologar.py`: a foto passa pelo editor. Foi acrescentada a verificação da miniatura.

## 7 a 10. Capturas

- **Antes e depois:** `capturas/antes/*` e `capturas/depois/*`. São 8 tamanhos de tela (celular 360, 390 e 430; iPad 768 e 820, em pé e deitado; computador 1366 e 1920), modais em celular, iPad e computador, tema escuro em celular e iPad, e a visão da equipe.
- **Tabela de preços e matrícula:** `capturas/depois/zunart-precos-*.png`.
- **Fotos fictícias:** são imagens geradas pelo próprio teste (gradiente). Nenhuma foto de pessoa foi usada.

## 11 e 12. Assistente: demonstração e comandos

Fluxo testado: "recebi 150 reais da ana", com duas "Ana" cadastradas.
1. O assistente pergunta "Qual deles?".
2. Pergunta a forma de pagamento (Pix, Dinheiro, Crédito, Débito ou Transferência).
3. Mostra "Confira: R$ 150,00 de Ana Ficticia · Pix" e o botão "Confirmar e abrir".
4. Abre a **mesma** tela de recebimento já preenchida. Só grava quando a pessoa confirma ali.

Comandos reconhecidos, com variações:
- Quem está devendo (e em qual mês)
- Mensalidades atrasadas
- Quanto entrou (este mês, mês passado ou um mês pelo nome)
- Quanto temos para receber
- Despesas da semana ou do mês
- Abrir a ficha de <nome>
- Mostrar a turma de 7 a 9 anos
- Quantas vagas
- Aniversários (hoje, na semana ou no mês)
- Quem faltou três vezes
- Aulas de hoje
- Próxima aula
- Abrir a chamada de hoje
- Cadastrar aluno
- Agendar experimental
- Experimentais
- Lista de espera
- Recebi <valor> de <nome> (em etapas)
- Registrar despesa de <valor> (abre a tela preenchida)
- Rematrículas pendentes

O assistente **recusa** pedidos de exclusão. Para a equipe, nega qualquer informação financeira ("Essa informação é só para administradores"). Quando não entende, diz isso e mostra os comandos.

## 13. Resultados dos testes (todos em 16/12/2026, nesta máquina)

| Conjunto | Tipo | Resultado |
|---|---|---|
| `tests/test_app.py` | navegador Chromium + Supabase simulado | **112/112** |
| `tests/test_redesign.py` (novo) | navegador Chromium + Supabase simulado | **50/50** |
| `tests/db/test_precos.py` (novo) | Postgres 16 local | **90/90** |
| `tests/homolog/precos_app.py` (novo) | Auth + PostgREST + Postgres reais locais + Chromium | **41/41** |
| `tests/db/test_financeiro.py` | Postgres local | **107/107** |
| `tests/homolog/financeiro_app.py` | pilha local + Chromium | **53/53** |
| `tests/db/test_rls_corridas.py` | Postgres local | **91/91** |
| `tests/asaas/test_provedor.mjs` | Node | **16/16** |
| `tests/homolog/homologar.py` | pilha local + Chromium | **118/118** |
| `tests/homolog/restauracao.py` | pilha local | **26/26** |
| `tests/homolog/ensaio_troca.py` | pilha local + Chromium | **19/19** |
| **Total** | | **723 verificações** (mais capturas em 8 tamanhos sem erro de JS) |

**Ressalvas sobre o que foi testado:**
- **WebKit (Safari):** não foi testado. A instalação do navegador foi bloqueada pela rede deste ambiente (`playwright.download.prss.microsoft.com` e `cdn.playwright.dev` não são permitidos).
- **Aparelhos físicos (iPhone e iPad):** não foram testados.
- **Simulado x real:** "Simulado" é um Supabase falso em memória; "pilha local" são os serviços reais do Supabase rodando neste computador.

## 14. Desempenho

**Metodologia:** Chromium headless nesta máquina (2 núcleos, sem GPU), Supabase simulado, celular de 390×844. Para cada tamanho: média de 3 aberturas; tempo para desenhar Alunos e da busca global. Os números servem para comparar versões na mesma máquina.

| Alunos fictícios | Abrir (antes → depois) | Lista de alunos | Busca global |
|---|---|---|---|
| 55 | 118 → 130 ms | 3,7 → 4,3 ms | — → 1,0 ms |
| 150 | 117 → 125 ms | 5,0 → 7,0 ms | — → 0,3 ms |
| 500 | 137 → 154 ms | 10,7 → 11,0 ms | — → 1,3 ms |

O `index.html` passou de 261 KB para 348 KB (+87 KB, sem compressão; o GitHub Pages serve com gzip). As fotos não são baixadas ao abrir: cada miniatura é buscada quando aparece na tela, e a foto de 512 px só na ficha.

## 15. Limitações (o que não foi feito ou ficou parcial, e por quê)

1. **WebKit e aparelhos físicos:** não testados (veja o item 13). **Antes de publicar, testar no iPad e no iPhone de verdade.**
2. **Matrícula "passo a passo":**
   - **O que foi entregue:** seções numeradas na mesma tela, campos obrigatórios marcados, aviso de duplicado e financeiro opcional para completar depois.
   - **O que falta:** não virou um assistente com telas separadas e uma tela final de revisão antes de confirmar.
   - **Por quê:** os 300+ testes existentes preenchem a matrícula numa tela só, e trocar o fluxo agora arriscaria quebrar o cadastro em produção.
   - **Proposta:** fazer numa etapa própria.
3. **Ficha "editar por seção":**
   - **O que foi entregue:** a ficha foi reorganizada em seções, com conferência de conflito.
   - **O que falta:** salvar uma seção por vez (cada seção com seus próprios botões Editar, Salvar e Cancelar).
   - **Por quê:** fica para a mesma etapa do passo a passo da matrícula.
4. **Documentos e acompanhamento pedagógico na ficha:** não existem dados nem tabelas para isso hoje. Criar exige decisão do Sidnei sobre o que guardar.
5. **Professor responsável da turma:** a turma não tem esse campo. A agenda e a tela inicial não inventam professor.
6. **Rematrícula pendente:** é calculada como "aluno ativo em turma de ano anterior". A regra precisa ser confirmada.
7. **Busca por modalidade:** não existe o campo "modalidade".
8. **Conflito de edição:** é detectado por registro, para ficha e chamada. Quem decide é a pessoa (recarregar ou salvar mesmo assim); não há junção automática campo a campo.
9. **Fotos:** são guardadas na tabela privada `comprovantes` (`foto_<id>` e `foto_mini_<id>`, leitura só para a equipe autenticada). Não ficam na ficha do aluno nem em URL pública. O Supabase Storage não foi usado porque a pilha local de teste não tem esse serviço. Migrar para Storage privado é possível depois.
10. **Recorte livre:** a foto é sempre quadrada (enquadramento por arrasto e zoom). Não há recorte de formato livre.
11. **Rascunho de matrícula:** em caso de erro recuperável, o formulário mantém o que foi digitado. Por segurança, nada é guardado no navegador.
12. **Arquivo:** o `index.html` não foi dividido em módulos. Dividir exigiria mudar o cache do PWA e a publicação, então fica para uma etapa dedicada.

## 16. Pendências de negócio (dependem do Sidnei)

1. **Regra de irmão:** vale para 1x, 2x ou os dois? Para todos os irmãos ou só a partir do segundo? Está **pendente** no sistema: nenhum benefício é aplicado e aparece uma pendência em Ajustes.
2. **Taxa de rematrícula:** qual o valor (e se existe)? Hoje está **não configurada**.
3. **Acréscimo do cartão:** cobra uma vez por pagamento (o padrão atual, igual a antes) ou uma vez por aluno?
4. **Preços:** os valores carregados foram 1x R$100 e 2x R$150 nas duas faixas, irmão R$120 e matrícula R$90, informados pelo proprietário em 16/12. Confirmar que não há diferença entre "até 13" e "14+".
5. **Faixa etária:** confirmar a regra de "até 13 anos completos / 14 ou mais".
6. **Rematrícula pendente:** qual é o critério (ano da turma? data?).

## 17. Migrations locais necessárias

Ordem de aplicação: `20261215` (já está em produção), depois `20261216_financeiro_competencia.sql` e depois `20261217_tabela_precos.sql`.

Para desfazer, a ordem é a inversa: `rollback/20261217_*`, depois `rollback/20261216_*`.

As duas foram ensaiadas assim: aplicar, aplicar de novo (não duplica), desfazer (arquiva em `fin_arquivo_precos_<data>`) e reaplicar.

**Nenhuma foi aplicada em produção.**

## 18. Teste local

- **Sem servidor:**
  - `python3 tests/test_app.py`
  - `python3 tests/test_redesign.py`
- **Banco local:**
  - `PGHOST=/tmp/pgz PGPORT=54329 python3 tests/db/test_precos.py`
  - O mesmo para `test_financeiro.py` e `test_rls_corridas.py`.
- **Pilha local:** `PGHOST=127.0.0.1 PGPORT=54329 SBSTACK=/opt/sbstack python3 tests/homolog/precos_app.py`. O mesmo vale para `homologar.py`, `financeiro_app.py`, `restauracao.py` e `ensaio_troca.py`.
- **Navegar no resultado:**
  - Abra o `index.html` por um servidor local; sem Supabase, entra no modo demonstração.
  - Ou rode `tests/visual/capturas.py` para gerar as capturas.
  - Para ver com o banco local, use a pilha de `homologar.py`.

## 19. Git

- Branch `main`, HEAD `5a86b60`, sem commit nem push.
- `origin/main` = `aa6bcc2` (hotfix publicado em 16/12). Antes de commitar, é preciso **rebasear sobre `origin/main`**: o conteúdo do hotfix já está no arquivo local.
- `git status`: arquivos modificados e novos listados no item 6.

## 20. Pacote de revisão

O arquivo `zunart-redesign-precos-revisao.zip` contém:
- o patch dos arquivos alterados;
- os arquivos novos;
- este relatório;
- os registros dos testes;
- as capturas antes e depois (só dados fictícios).

**Não publicado. Sem commit. Sem push. Produção intocada. Pagamentos reais não ativados.**
