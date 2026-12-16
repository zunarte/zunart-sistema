# Lacunas de backend (RLS) e o que falta homologar

Correções no `index.html` **escondem e bloqueiam no app** o que a equipe não deve ver. Isso não é segurança de backend: quem tiver login de equipe e usar a API do Supabase direto ainda consegue o que a RLS permitir. Situação de hoje (pelo `schema.sql` aplicado + política `comp_editar` criada em 14/12, forma presumida):

| Recurso | Anônimo | Logado sem vínculo | Equipe | Admin |
|---|---|---|---|---|
| `dados` alunos/turmas/chamadas/exp/espera | ✗ | ✗ | lê e grava | lê e grava |
| `dados` **pagamentos** | ✗ | ✗ | **lê e grava** ⚠️ | lê e grava |
| `dados` alunos → campos `valor`, `venc`, `isento`, `saude`, `acomp` | ✗ | ✗ | **lê e grava** (linha JSONB inteira) ⚠️ | lê e grava |
| `dados` config (Pix, mensagens) | ✗ | ✗ | lê (só admin grava) | lê e grava |
| `dados` gastos/parceiros/parcPag/eventos | ✗ | ✗ | ✗ | lê e grava |
| `comprovantes` (comprovantes **e** fotos dos alunos) | ✗ | ✗ | **lê, cria e altera** ⚠️ | lê, cria, altera, apaga |
| `equipe` | ✗ | ✗ | lê | lê e grava |
| `log` | ✗ | ✗ | ✗ | lê |

## Política `comp_editar` (criada em produção em 14/12)
O texto exato aplicado não ficou guardado. O registro diz "update para membros"; a forma reconstruída está em `supabase/base-local/02_deltas_producao_presumidos.sql`. **Conferir com `supabase/consulta-producao-somente-leitura.sql` antes de qualquer aplicação.**
Com essa forma, somada a `comp_ler`/`comp_gravar` (membros), qualquer membro da equipe consegue: ler qualquer comprovante financeiro, **sobrescrever** a imagem de qualquer comprovante (update ou upsert) e criar comprovante para qualquer id de pagamento. Não consegue apagar (`comp_apagar` = admin). Comprovado no teste de banco, fase BASE.

## Migração proposta (NÃO aplicada): `supabase/migrations/20261215_financeiro_restrito_e_travas.sql`
Rollback: `supabase/rollback/20261215_financeiro_restrito_e_travas.rollback.sql` (fora de `migrations/`, para nenhuma ferramenta aplicar sozinha) (devolve o financeiro para dentro da ficha e volta ao estado presumido acima).

**Implantação:** aplicar a migração e publicar o `index.html` novo juntos. App antigo aberto em algum aparelho continua lendo, mas não mostra valor/vencimento e toda gravação de aluno é recusada (`ZUNART_APP_DESATUALIZADO`) até tocar em 🔄. Não perde dado. Rollback do banco exige voltar o app junto, porque o app novo grava em `alunosFin`.

**Divergência a revisar:** a política vigente em produção continua desconhecida. Os testes partem da forma presumida (`02_deltas_producao_presumidos.sql`). Se a consulta de conferência mostrar outro texto para `comp_editar`, `comp_ler`, `comp_gravar` ou `tabela_restrita`, ou se `alunosFin` já tiver linhas, ou se as mensagens em produção tiverem a chave Pix escrita (a migração troca por `{pix}` e o rollback não volta o texto literal), a migração e o rollback precisam ser revistos antes.
| Recurso | Equipe depois da migração | Admin |
|---|---|---|
| `comprovantes` com id `foto_<aluno>` | lê, cria, troca | tudo |
| `comprovantes` financeiro (id do pagamento) | ✗ | tudo |
| `dados` pagamentos | ✗ (ler, criar, alterar, apagar) | tudo |
| aluno: `valor`, `venc`, `isento`, `dia`, `cobrado` | **não lê nem grava**: saem da ficha (`alunos`) para a linha `alunosFin`, restrita ao admin; ficha com esses campos é recusada | lê e grava (o app junta ficha + `alunosFin`) |
| `config` `valorPadrao` (mensalidade padrão) e `pix` (chave Pix) | **não lê** (nem listando, nem pedindo o registro); não grava | lê e grava |
| demais `config` (mensagens, nome da escola, dias, nome/cidade do Pix, taxa do cartão) | lê | lê e grava |
| Baixa | — | 1 por parcela (índice único aluno + ref) |
| Vaga | matrícula/troca/reativação travam a turma e conferem o limite | idem |

## Lacunas que continuam
1. ~~Equipe lê valor/vencimento na ficha~~ → resolvido na migração (separação em `alunosFin`). Mensalidade padrão e chave Pix também saíram do alcance da equipe. Continua legível para a equipe: `saude`/`acomp` (cuidados, usados na chamada) e, na `config`, `pixNome`, `pixCidade` e `taxaCartao` (não pedidos nesta etapa; decidir se restringe).
2. **Vínculo por e-mail** (`sou_membro()` usa o e-mail do JWT). Melhor `user_id uuid` ligado a `auth.uid()`.
3. **Última gravação vence** na linha do aluno entre dois admins (ex.: edição com cópia velha pode voltar o vencimento). Precisa de coluna `versao` (edição otimista). Não tratado.
4. Baixas antigas sem `ref` ficam fora do índice único.
5. Pagamento parcial: recusado no app (sem regra comercial aprovada). Se um dia for aceito, o índice único precisa virar regra de saldo.
6. Os testes de banco rodaram em **Postgres puro com `auth.jwt()` imitado**, não na pilha Supabase (PostgREST/GoTrue).

## O que precisa de homologação real
- Safari/iPad e app na tela inicial (testes rodaram em Chromium com viewport de celular e iPad).
- Supabase real: login, convite e a migração rodando num projeto de homologação antes da produção (os testes de app usam Supabase simulado; os de banco, Postgres local).
- Upload de foto/comprovante grande em rede móvel lenta.
- Autorizações de imagem antigas (sem data) precisam ser confirmadas com os responsáveis antes de divulgar.
- Valores de alunos com vencimento importado entre os dias 29 e 31: sem dia contratual gravado o sistema não adivinha. Informar o "Dia do vencimento no contrato" na ficha.
