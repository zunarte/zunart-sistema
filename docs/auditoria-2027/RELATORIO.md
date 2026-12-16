# Zunart · Correções da auditoria independente (versão 2026.12.16-4)

O trabalho foi feito só na **main local** de `zunarte/zunart-sistema`.

- Nada de commit, push, pull, rebase, reset, branch ou publicação.
- Supabase de produção, Asaas, InfinitePay, WhatsApp e NAS não foram acessados.
- Usei só dados fictícios e uma pilha local (PostgreSQL 16, PostgREST, Auth e Chromium), com as saídas externas bloqueadas.
- Asaas, Pix Automático, portal e MEI continuam desligados. A correção da chave Pix numérica foi mantida (`['pix',…].forEach(String)` continua no código).

## Estado do repositório

| | Início | Fim |
|---|---|---|
| Diretório | `/home/claude/zunart-sistema` | igual |
| Branch | `main` | `main` |
| HEAD | `5a86b60e9fda33864e9ad7005d371fabc695eaf6` | **igual** (sem commit) |
| origin/main (publicado) | `aa6bcc2` (2026.12.15-5) | igual (sem fetch nem pull) |
| VERSAO no app | 2026.12.16-3 | **2026.12.16-4** |

As evidências estão em dois arquivos:
- `estado-inicial.txt`: status, não rastreados e sha256 de tudo no início;
- `estado-final.txt`: o mesmo, no fim.

## Ordem de aplicação (quando for autorizado)

**Aplicar:**
1. `20261216_financeiro_competencia.sql`
2. `20261217_tabela_precos.sql`
3. `20261218_grade_2027_regras.sql`
4. `20261219_correcoes_auditoria.sql`

Depois de aplicar, publicar o `index.html` 2026.12.16-4.

**Reverter** (sempre na ordem inversa): `rollback/20261219` → `20261218` → `20261217` → `20261216`.

- Os rollbacks **não apagam**: movem os dados para os esquemas `fin_arquivo_*`. O nome agora vai até o milissegundo, porque dois rollbacks no mesmo segundo colidiam (o ensaio pegou isso).
- Para trazer de volta o que foi arquivado depois de reverter e reaplicar, rode `supabase/recuperacao/recuperar_arquivo.sql` e em seguida `select public.zunart_recuperar_arquivo();`.
  - O procedimento é explícito, repetível e reversível: o que ele substitui vai para `fin_recuperacao_descartados_*`.
  - Foi testado em base **não vazia**, comparando contagem e md5 de 8 tabelas.

## Matriz regra → evidência → pendência

| Item | O que mudou | Evidência (teste) | Pendência |
|---|---|---|---|
| **A** Retorno duplicado | `zunart_destrancar` com lock e episódio estável; idempotente por `retorno:<ep>`. Toque repetido ou paralelo gera 1 matrícula + 1 mensalidade. Sem trancamento: erro ou o resultado anterior. `zunart_retorno_previa` lista conflitos (sem vaga, sem contrato, competência já cobrada); o admin escolhe a competência e o sistema não avança sozinho. `zunart_reingresso` para cancelado → reativado. | `test_auditoria.py` A (9); `test_2027.py` ajustado; ficha → modal com prévia | — |
| **B** Rematrícula | Removida de `TIPOS_COB`, Ajustes, avisos, busca e assistente: virou "revisão de turma, continuidade sem taxa". O banco recusa (gatilho `ZUNART_SEM_REMATRICULA`), inclusive em insert direto. | `test_auditoria.py` B (2); `test_auditoria_app.py` B (4); ensaio 15-5 → 16-4 item 11 | — |
| **C** Extras duplicadas | Criar exige `op_id` + hash (`ZUNART_IDEM_DIVERGENTE` se o conteúdo for diferente). Editar exige o id de cada parcela; parcela nova entra por `fin_extra_parcela_add`. Estorno idempotente; `versao` → `ZUNART_FIN_CONFLITO`. No app, o `op_id` é estável por formulário (repetição após queda reenvia a mesma chave). | `test_auditoria.py` C (7) e H | — |
| **D** Caixa | Caixa pela data efetiva do pagamento ou estorno; competência separada. Pagamentos legados sem data são contados e sinalizados. Uma fonte só: `caixaMes`/`receitaMes` = `fin_resultado_mes` (Início, Financeiro, indicadores, assistente). Resultado regular, extras e consolidado, com marca de **estimativa**. | `test_auditoria.py` D (2) e H; `test_auditoria_app.py` D (3) | — |
| **E** Avulsa | Banco e tela validam situação, turma, ano, dia, feriado/recesso, lotação e residência. Residência: cidade-base em Ajustes, ou confirmação de que mora fora (nenhum município inventado). Responsável é obrigatório para menor; campo de emergência. Cancelar com dinheiro recebido abre revisão de estorno. `A.sessao`/`expEm`/`avulsaEm` partem do ano da turma. | `test_auditoria.py` E (9); `test_auditoria_app.py` E (5); `test_2027_app.py` (+2) | Sid informar a **cidade-base** em Ajustes (sem ela, toda avulsa pede a confirmação) |
| **F** Experimental | Por pessoa (nome normalizado + nascimento), não por telefone. Telefone igual com outro nome pede confirmação (irmãos). Faltou ou cancelou não consome a gratuita. Segunda reserva aberta é recusada. Trava no banco com lock (concorrência). | `test_auditoria.py` F (6); `test_auditoria_app.py` F (6) | — |
| **G** Recuperação | `recuperar_arquivo.sql` | `test_auditoria.py` G (4); `test_restauracao_2027.py` (9/9) | — |
| Grade 2027 | Sexta 19:10 = Artistas de Circo \| Adultos. Prévia de conflitos (banco e tela): a turma existente é **associada**, não duplicada. Reduzir capacidade abaixo da ocupação é barrado (`ZUNART_TURMA_CAPACIDADE`). Vaga liberada sai da ocupação. | `test_auditoria.py` Grade (5); `test_auditoria_app.py` grade (3); `precos_app` | — |
| Chamada | Alerta preventivo em 3 faltas e revisão em 4. Contam só sessões do plano do aluno, com chamada completa, sem feriado/recesso; justificada não conta. Ação explícita "liberar vaga" / "reocupar vaga" (confere capacidade). Trancado mostra sessões decorridas e "decisão pendente" quando há lista de espera. | `test_auditoria_app.py` chamada (5) e vaga (3) | — |
| Financeiro | Preços 99/149/89/30; irmãos 1x+2x+2x = 318,80; misto 99+125. Cartão: +7,50 por pagamento (250→257,50; 188→195,50; 238→245,50). | `test_auditoria.py` Irmãos (1) e cartão (3); `test_precos.py` (misto) | — |
| Receitas Extras | Lançamento rápido com conta de destino; adicionar parcela; vincular gasto já lançado uma vez; lista de anexos (só admin). Contrato × vendas da praça por `evento_item` (o resto do evento continua contando). Cenário 3000/1500/200/100 → caixa 1.300, saldo 1.700, resultado 1.200. Também cobertos: timeout, estorno no mês seguinte, gasto vencido em outro mês, evento independente e duplicado. | `test_auditoria.py` H (10) | — |
| **Despesa repetida** (2ª auditoria) | `fin_extra_despesa` não tinha chave de operação: repetir o lançamento depois de uma queda ou de um toque duplo **gravava outra despesa** e baixava o resultado do projeto. Agora a chave é obrigatória e o app mantém a mesma chave por formulário. Mesma chave com conteúdo diferente → `ZUNART_IDEM_DIVERGENTE`. Lock contra toques paralelos. Receita inexistente → erro claro. Gasto já vinculado não entra duas vezes. Rollback devolve a assinatura antiga. | `test_auditoria.py` H2 (6); `despesa-repetida-antes.log` × `-depois.log`; `precos_app` perfis (11 funções) | — |
| **Vagas** (2ª auditoria) | Cada tela contava de um jeito. A lista de turmas, "turmas com vaga", o assistente, a ocupação e o KPI do Início usavam o **total de cadastros**; o banco usa o **dia mais cheio**. Resultado: turma com alunos 1x em dias diferentes aparecia LOTADA (4/3) tendo vaga, e o Início mostrava 10 vagas num cartão e 11 no outro. Agora tudo usa uma fonte só (`ocupT`/`vagasT`/`vagasTot`), com a mesma regra de `zunart_ocupacao`: trancado ocupa, vaga liberada não, reservas futuras contam, turmas de anos antigos sem aluno ficam fora. Também: aluno 1x no "Sáb" (com acento) não ocupava o sábado nem no app nem no banco. | `test_auditoria_app.py` vagas (5); `test_auditoria.py` (1); `vagas-antes.log` × `vagas-depois.log` | — |
| **Fechamento do caixa** (2ª auditoria) | O "Caixa do mês" do Início e o resultado do Financeiro não descontavam as despesas próprias das Receitas Extras, e o Financeiro também deixava de fora Eventos e Extras nas entradas: o número não batia com `fin_resultado_mes`. Agora Início, Relatório e Financeiro usam `caixaMes` − `despesaMes().saiu`, a mesma conta do banco. Gasto geral vinculado conta uma vez. O cartão "entrou" mostra Mensalidades, Parceiros, Eventos e Extras. | `test_auditoria_app.py` caixa (3); `precos_app`: app = `fin_resultado_mes` pela API real (entradas, saídas, resultado); `caixa-antes.log` × `caixa-depois.log` | — |
| Matrícula | **Revisão final** antes de gravar; mudar um campo desfaz a revisão. Se o financeiro falha, **não** mostra "Matrícula feita": mostra "financeiro pendente" com "Tentar de novo" (a nova tentativa não duplica contrato nem mensalidade) e um aviso no Início. | `test_auditoria_app.py` matrícula (5) | — |
| Ficha | Edição por seção (Responsáveis, Saúde e cuidados) com Salvar/Cancelar; Cancelar descarta. | `test_auditoria_app.py` ficha (3) | — |
| Perfis | Equipe, inativo, sem vínculo e anônimo: negados nas 11 funções novas, pela API real. | `precos_app.py` (+4) | — |
| Telas | 360/390/430: a lista "Cobrar hoje" estourava a largura **antes** (409px); corrigido. | `test_auditoria_app.py` telas (5); `capturas/antes` × `capturas/depois` | — |
| Cópia JSON | Passa a levar Receitas Extras; o que fica de fora está documentado. | `copia-json-omite.md` | — |
| Restauração | `PG_BIN` parametrizável e versão do `pg_dump` conferida (sai com "AMBIENTE" se não bater). | `test_restauracao_2027.py` | — |
| Transição | Versão publicada **2026.12.15-5 (aa6bcc2) + migração 15** → 16 e 17 com a aba antiga aberta → **falha parcial na 18** (desfeita inteira) → app novo com o banco na 17 (Extras desligadas, sem erro) → aba antiga tenta gravar no formato incompatível (**bloqueado**, pede para atualizar) → 18 e 19 → app novo completo. | `ensaio_2027.py` 14/14 | — |

## Resultados por suíte (logs em `logs/`)

| Suíte | 16-3 (antes) | 16-4 (agora) | Motivo da diferença |
|---|---|---|---|
| app | 112 | 112 | Testes de matrícula confirmam a revisão final (helper `clk`); nenhuma verificação removida |
| redesign | 50 | 50 | idem |
| app2027 | 35 | **37** | Avulsa: +2 (residência; data fora do ano da turma) |
| auditoria_app (nova) | — | **50** | +8 da 2ª auditoria: vagas (5) e caixa (3) |
| asaas | 16 | 16 | |
| financeiro_db | 107 | 107 | |
| precos_db | 89 | 89 | |
| rls | 91 | 91 | |
| regras2027_db | 61 | 61 | 4 ajustes de API: `op_id`, `evento_item`, competência escolhida no retorno, grupo Artistas de Circo |
| restauracao2027 | 8 | **9** | +1: recuperação explícita |
| auditoria_db (nova) | — | **65** | antes: 36 falhas em 42 (`teste-antes.log`); +6 da despesa repetida (H2), +1 do dia 1x com acento |
| homologar | 118 | 118 | |
| restauracao | 26 | 26 | |
| ensaio | 19 | 19 | |
| ensaio_2027 (novo) | — | **14** | |
| financeiro_app | 53 | 53 | |
| precos_app | 60 | **65** | +4 perfis; +1 caixa app = banco pela API real; a grade agora devolve `{criados, associados, conflitos}` (o seed tem turma 2027 no mesmo horário: associa) |
| **Total** | **845** | **982** | **todas passando** |

Os logs de "antes" estão em `teste-antes.log` (banco) e `app-antes.log` (app, rodado contra o `index.html` da 16-3).

## Navegadores

- **Chromium:** todas as suítes de navegador, incluindo os tamanhos de iPad 820×1180 e 1180×820.
- **WebKit:** **não rodado**, porque o download do navegador é bloqueado pelo proxy deste ambiente (403). Nenhum resultado aqui vale como Safari.
- **iPad físico:** **não testado.** Roteiro para fazer no aparelho (Safari, conta de teste, **nunca** com dados reais antes da publicação autorizada):
  1. Abrir e logar. Girar a tela. Conferir que Início, Turmas (grade) e Financeiro não cortam conteúdo.
  2. Fazer uma chamada com "Restantes presentes", desfazer e salvar. Abrir de novo.
  3. Matricular aluno fictício: aparece a revisão final, depois "Confirmar matrícula" e então matrícula + mensalidade.
  4. Trancar e registrar retorno. Tocar duas vezes em "Confirmar": deve cobrar uma vez só.
  5. Aula avulsa sem confirmar residência: o app recusa. Com a confirmação: grava.
  6. Receitas Extras: lançamento rápido; tocar em "Registrar" duas vezes seguidas: deve gravar uma vez só.
  7. Foto pela câmera na ficha. Teclado numérico nos campos de valor.

## Decisões em aberto (sem repetir o que o Sid já confirmou)

- **Cidade-base** da escola para a regra da aula avulsa (Ajustes → Escola).
- Quando houver lista de espera e um trancado longo, quem decide liberar a vaga: o sistema só **avisa**, a ação é sempre manual.

## O que **não** foi feito (por limite desta etapa)

Publicação, migração em produção, Asaas, InfinitePay, WhatsApp, WebKit e iPad físico.
