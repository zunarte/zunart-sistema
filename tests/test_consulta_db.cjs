const fs=require('node:fs'),path=require('node:path'),A=require('node:assert/strict');
const {PGlite}=require(process.env.PGLITE_MODULE);
const root=path.resolve(__dirname,'..');
const read=p=>fs.readFileSync(path.join(root,p),'utf8');
(async()=>{
 const db=new PGlite();await db.waitReady;
 let n=0;const ok=(v,m)=>{A.ok(v,m);n++;console.log('OK '+m)};
 const q=async(s,p)=>db.query(s,p);
 const run=async(sql)=>db.exec(sql);
 const id='10000000-0000-4000-8000-000000000001',out='10000000-0000-4000-8000-000000000002',admin='10000000-0000-4000-8000-000000000003';
 await run(read('supabase/base-local/00_supabase_stub.sql'));
 await run("create role service_role nologin; create table auth.users(id uuid primary key);");
 await run(read('supabase/base-local/01_schema.sql'));await run(read('supabase/base-local/02_deltas_producao_presumidos.sql'));
 for(const f of fs.readdirSync(path.join(root,"supabase/migrations")).sort())await run(read("supabase/migrations/"+f));
 await q("insert into auth.users values ($1),($2),($3)",[id,out,admin]);
 await q("insert into equipe(email,nome,papel) values ('admin@exemplo.test','Admin','admin'),('equipe@exemplo.test','Equipe','equipe')");
 const row=(t,id,d)=>q("insert into dados(tabela,id,dados) values($1,$2,$3::jsonb)",[t,id,JSON.stringify(d)]);
 await row('turmas','t1',{grupo:'Turma A',dias:'Seg/Qua',hora:'17:10',ano:'2026',cap:12,segredo:'NAO_EXIBIR'});
 await row('alunos','a1',{nome:'Ana Fictícia',turma:'t1',ativo:'TRUE',tel:'TELEFONE_PRIVADO',saude:'SAUDE_PRIVADA',nasc:'2000-01-01',resp:'RESPONSAVEL_PRIVADO',doc:'DOC_PRIVADO'});
 await row('alunos','a2',{nome:'Bruno Fictício',turma:'t1',ativo:false});
 await row('chamadas','c1',{turma:'t1',data:'2026-12-22',presentes:'["a1","exp:123"]',ausentes:['a2'],justificadas:[],motivos:{a2:'MOTIVO_PRIVADO'}});
 await q("insert into fin_contas(nome,tipo) values ('CONTA_PRIVADA','banco')");
 await q("insert into comprovantes values ('p1','COMPROVANTE_PRIVADO',now(),'admin')");
 await run(read('supabase/consulta/01-perfil-consulta.sql'));
 await q('insert into zunart_consulta.perfis(uid,nome) values ($1,$2)',[id,'Professora Fictícia']);
 async function as(uid,email,sql){await run('begin; set local role authenticated');try{await q("select set_config('request.jwt.claims',$1,true)",[JSON.stringify({sub:uid,email,role:'authenticated'})]);const r=await q(sql);await run('rollback');return {ok:true,rows:r.rows,affectedRows:r.affectedRows}}catch(e){await run('rollback');return {ok:false,error:e.code}}}
 const call=()=>as(id,'consulta@exemplo.test','select public.zunart_consulta_leitura() as data');
 const result=await call();ok(result.ok,'consulta autorizada retorna somente visão');
 const d=result.rows[0].data;ok(Object.keys(d).sort().join(',')==='alunos,chamadas,nome,turmas','campos de alto nível allowlist');
 ok(Object.keys(d.alunos[0]).sort().join(',')==='ativo,id,nome,turma','ficha somente campos necessários');
 ok(d.chamadas[0].presentes.join(',')==='a1'&&d.chamadas[0].ausentes.join(',')==='a2','presença legada e inscrição normal');
 ok(!JSON.stringify(d).match(/PRIVAD|NAO_EXIBIR|pagamentos|valor|motivos|2000-01-01/),'nenhum dado sensível ou financeiro');
 for(const t of ['dados','equipe','comprovantes','log']){let r=await as(id,'consulta@exemplo.test','select count(*)::int as n from public.'+t);ok(r.ok&&r.rows[0].n===0,'sem leitura direta '+t)}
 for(const sql of ["insert into public.dados(tabela,id,dados) values('alunos','x','{}')","update public.dados set dados='{}' where tabela='alunos'","delete from public.dados where tabela='chamadas'","truncate public.dados","select public.limpar_log()","select * from zunart_consulta.perfis","update zunart_consulta.perfis set ativo=false"]){let r=await as(id,'consulta@exemplo.test',sql);ok(!r.ok||((sql.startsWith('update public.dados')||sql.startsWith('delete from public.dados'))&&r.affectedRows===0),'sem efeito: '+sql.split(' ').slice(0,3).join(' '))}
 ok(!(await as(out,'fora@exemplo.test','select public.zunart_consulta_leitura()')).ok,'outro login negado');
 ok(!(await as(admin,'admin@exemplo.test','select public.zunart_consulta_leitura()')).ok,'admin não é redirecionado ao perfil');
 ok((await as(admin,'admin@exemplo.test',"select count(*)::int n from fin_contas where nome='CONTA_PRIVADA'")).rows[0].n===1,'admin preserva acesso existente');
 await q('update zunart_consulta.perfis set ativo=false where uid=$1',[id]);ok(!(await call()).ok,'perfil revogado bloqueia consulta');
 await run('begin;set local role anon;');let denied=false;try{await q('select public.zunart_consulta_leitura()')}catch(e){denied=true}await run('rollback');ok(denied,'anônimo não executa RPC');
 await q("update zunart_consulta.perfis set ativo=true where uid=$1",[id]);await q("insert into public.equipe(email,nome,papel) values ('consulta@exemplo.test','Equipe','equipe')");
 ok(!(await call()).ok,'consulta falha se o mesmo e-mail ganhar equipe');
 for(const t of ['fin_cobrancas','fin_pagamentos','fin_responsaveis','fin_extras_v','fin_creditos_v','fin_pagamentos_v','fin_extra_parcelas_v','fin_cobrancas_v']){let r=await as(id,'consulta-sem-equipe@exemplo.test','select count(*)::int as n from public.'+t);ok(!r.ok||r.rows[0].n===0,'sem leitura financeira '+t)}
 for(const sql of ["select public.fin_painel('dec2026')","select public.fin_salvar_config('teste', null)","select public.zunart_sugerir_irmaos('','')","select public.fin_asaas_config()"]){const r=await as(id,'consulta-sem-equipe@exemplo.test',sql);ok(!r.ok,'RPC protegida: '+sql)}
 const check=await q("select count(*)::int n from dados where tabela='alunos'");ok(check.rows[0].n===2,'dados originais intactos');
 console.log(n+' verificações PostgreSQL isolado aprovadas');await db.close();
})().catch(e=>{console.error(e);process.exitCode=1});
