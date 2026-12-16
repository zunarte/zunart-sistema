# Testes locais (dados fictícios)

Nenhum teste acessa o Supabase de produção.

## 1. App (Supabase simulado)
`python3 tests/test_app.py`
Sobe um servidor local, troca o supabase-js por `mock-supabase.js` e usa `fixtures.js` (nomes e telefones inventados). Roda no Chromium do Playwright (viewport de celular e iPad, **não é Safari**).
Requer `pip install playwright && playwright install chromium`.

## 2. Banco (Postgres local)
`PGHOST=/tmp/pgz PGPORT=54329 python3 tests/db/test_rls_corridas.py`
Postgres 16 puro + `supabase/base-local/00_supabase_stub.sql` (papéis `anon`/`authenticated` e `auth.jwt()` como no Supabase). **Não é a pilha Supabase** (sem PostgREST/GoTrue): cada "aparelho" é uma conexão que repete o que o PostgREST faz (`set local role` + `request.jwt.claims` + o mesmo `insert … on conflict`).
O teste recria o banco `zunart_teste`, aplica a base presumida da produção, mostra o que ela permite, aplica a migração, testa permissões e corridas, faz rollback e reaplica.
Requer `pip install psycopg[binary]` e um Postgres local, por exemplo:
```
initdb -D /tmp/pgz/data -U postgres --auth=trust
pg_ctl -D /tmp/pgz/data -o "-p 54329 -k /tmp/pgz" start
```

## 3. Homologação pela API real (Auth + PostgREST locais)
`PGHOST=127.0.0.1 PGPORT=54329 SBSTACK=/opt/sbstack python3 tests/homolog/homologar.py`
Sobe Supabase Auth v2.177.0 e PostgREST 12.2.3 (binários oficiais das releases do GitHub, em `$SBSTACK/bin`) contra o Postgres local, tudo em 127.0.0.1, com um repasse local fazendo o papel do Kong (`/rest/v1`, `/auth/v1`). Cria o banco descartável `zunart_homolog` no formato presumido da produção (`roles_api.sql`, `01_schema.sql`, `02_deltas…`, `seed.sql`), cria contas fictícias pelo Auth e testa cada perfil com o próprio token. Depois aplica a migração, faz rollback, reaplica e testa o app servido localmente (supabase-js 2.45.4 em `$SBSTACK/node`), bloqueando qualquer requisição a `*.supabase.co`. Senhas e o segredo JWT são gerados a cada execução e não são impressos. Ao terminar encerra PostgREST, Auth e os servidores locais; o banco fica com a migração aplicada.

## 4. Restauração e ensaio de troca (pilha local)
- `SBSTACK=/opt/sbstack python3 tests/homolog/restauracao.py`: `pg_dump` completo do `zunart_homolog` (fictício), restaura num cluster novo e descartável (127.0.0.1:54339), compara tudo e testa equipe/admin pela API. Apaga o cluster no fim.
- `PGHOST=127.0.0.1 PGPORT=54329 SBSTACK=/opt/sbstack python3 tests/homolog/ensaio_troca.py`: versão publicada (`git show HEAD:index.html`) e nova servidas localmente; ensaia migração com a aba antiga aberta, aviso de versão nova, Atualizar, reabrir, reversão e reaplicação. **Chromium, não iPad.**
