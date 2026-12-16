/* Mock do supabase-js usado SÓ nos testes locais. Dados 100% fictícios. */
(function(){
 const M=window.__mock={fail:false,lost:false,calls:[],ups:[],db:{dados:[],equipe:[],comprovantes:[]},email:'admin@teste.local',session:true};
 const F=window.__FIX||{};M.db.dados=(F.dados||[]).map(r=>JSON.parse(JSON.stringify(r)));M.db.equipe=F.equipe||[];M.email=F.email||M.email;
 const err=()=>({error:{message:'Falha de rede simulada'}});
 /* imita a RLS da migração 20261215: tabelas restritas só para admin */
 const RESTR=['gastos','parceiros','parcPag','eventos','pagamentos','alunosFin'];
 const ehAdmin=()=>M.db.equipe.some(e=>e.email===M.email&&e.papel==='admin'&&e.ativo!==false);
 const CFG_ADMIN=['valorPadrao','pix'];const vePode=x=>ehAdmin()||(!RESTR.includes(x.tabela)&&!(x.tabela==='config'&&CFG_ADMIN.includes(x.id)));
 function q(table){const st={table,filters:[],op:'select',rows:null,range:null};
  const api={
   select(){st.op=st.op==='select'?'select':st.op;return api},order(){return api},
   range(a,b){st.range=[a,b];return api},eq(k,v){st.filters.push(r=>String(r[k])===String(v));return api},
   in(k,vs){st.filters.push(r=>vs.map(String).includes(String(r[k])));return api},
   upsert(rows){st.op='upsert';st.rows=Array.isArray(rows)?rows:[rows];return api},
   delete(){st.op='delete';return api},
   maybeSingle(){st.single=true;return api},
   then(res,rej){return Promise.resolve(run()).then(res,rej)}
  };
  function run(){M.calls.push(table+':'+st.op);const tb=M.db[table];
   if(st.op==='select'){if(M.failRead)return err();let r=tb.filter(x=>st.filters.every(f=>f(x))&&(table!=='dados'||vePode(x)));if(st.range)r=r.slice(st.range[0],st.range[1]+1);r=JSON.parse(JSON.stringify(r));return st.single?{data:r[0]||null,error:null}:{data:r,error:null}}
   if(M.fail)return M.fail===true?err():{error:M.fail};
   if(st.op==='upsert')M.ups.push(...st.rows.map(r=>({table,...JSON.parse(JSON.stringify(r))})));
   if(st.op==='upsert'&&table==='dados'&&!ehAdmin()&&st.rows.some(r=>RESTR.includes(r.tabela)||r.tabela==='config'))return {error:{code:'42501',message:'new row violates row-level security policy for table "dados"'}};
   if(st.op==='upsert'){st.rows.forEach(row=>{const key=table==='dados'?(x=>x.tabela===row.tabela&&x.id===row.id):(x=>x.id===row.id);const i=tb.findIndex(key);const c=JSON.parse(JSON.stringify(row));if(i>=0)tb[i]=c;else tb.push(c)});return M.lost?err():{error:null}}
   if(st.op==='delete'){for(let i=tb.length-1;i>=0;i--)if(st.filters.every(f=>f(tb[i])))tb.splice(i,1);return M.lost?err():{error:null}}
  }
  return api}
 const client={from:q,auth:{
   getSession:async()=>{M.calls.push('auth:getSession');return{data:{session:M.session?{user:{email:M.email}}:null}}},
   getUser:async()=>{M.calls.push('auth:getUser');return{data:{user:M.session?{email:M.email}:null},error:null}},
   onAuthStateChange(){},signOut:async()=>({}),signInWithPassword:async()=>({error:null}),
   resetPasswordForEmail:async()=>({}),updateUser:async()=>({error:null})}};
 window.supabase={createClient:()=>client};
})();
