# O que a cópia JSON ("Baixar backup") NÃO leva

A cópia JSON serve para consultar e conferir os dados. **Não é uma restauração completa.** Para restaurar de verdade,
use o dump do PostgreSQL (`pg_dump`). O ensaio está em `tests/homolog/restauracao.py` e `tests/db/test_restauracao_2027.py`.

| Fica de fora | Por quê | Onde está de verdade |
|---|---|---|
| Fotos dos alunos e anexos (comprovantes, contratos, anexos de Receitas Extras) | São dados pesados e privados | Tabela `comprovantes` (dump) |
| Usuários, senhas e vínculo de equipe (`auth.users`, `equipe`) | Credenciais nunca saem em arquivo | Auth do Supabase |
| Políticas RLS, funções, gatilhos, permissões e grants | Fazem parte do esquema, não dos dados | Migrações `supabase/migrations` |
| Histórico imutável da tabela de preços (`fin_tabela_precos`) e vínculos de irmãos (`fin_irmaos`, recusas) | O app só lê a versão vigente | Dump. Depois de um rollback: `supabase/recuperacao/recuperar_arquivo.sql` |
| Chaves de idempotência das operações (`idem_chave`, `op_id`, `op_hash`) | São internas do banco | Dump |
| Alertas já resolvidos e a fila de integrações (`fin_int_*`: Asaas desligado) | O app só carrega os alertas abertos | Dump |
| Esquemas de arquivo criados por rollback (`fin_arquivo_*`) e os descartes da recuperação | Ficam fora do esquema público | Dump completo (`pg_dump` sem filtro de esquema) |
| Configurações só de admin, quando quem baixa é da equipe | A equipe não lê valores | — |

**O que a cópia leva:**
- cadastros e lançamentos (tabela `dados`): alunos, turmas, chamadas, experimentais, avulsas, lista de espera, gastos, eventos e parceiros;
- configuração da escola;
- financeiro por competência;
- a partir da 2026.12.16-4, também as Receitas Extras: receitas, parcelas, movimentos, despesas e categorias, sem os anexos.
