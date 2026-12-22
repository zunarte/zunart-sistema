(()=>{'use strict';
const h=(tag,text,cls)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el};
const list=x=>Array.isArray(x)?x:[];
const lower=x=>String(x||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
const turmaTitle=(t)=>t?[t.grupo||t.faixa,t.dias,t.hora,t.ano].filter(Boolean).join(' · '):'Sem turma';
function render(data,actions){
 const alunos=list(data.alunos),turmas=list(data.turmas),chamadas=list(data.chamadas);
 const app=document.getElementById('load')||Object.assign(document.body.appendChild(document.createElement('div')),{id:'load'});
 app.replaceChildren();app.classList.add('consulta-screen');
 const main=h('main',undefined,'consult-wrap'),head=h('header',undefined,'consult-head'),title=h('div');
 title.append(h('small','ZUNART · EQUIPE'),h('h1','Consulta'),h('p','Olá, '+String(data.nome||'professora')+'. Apenas leitura.'));
 const buttons=h('div',undefined,'consult-buttons'),refresh=h('button','↻ Atualizar','btn s g'),exit=h('button','Sair','btn s g');
 refresh.type=exit.type='button';refresh.onclick=()=>actions.refresh();exit.onclick=()=>actions.exit();buttons.append(refresh,exit);head.append(title,buttons);main.append(head);
 const tabs=h('nav',undefined,'consult-tabs'),a=h('button','Alunos'),c=h('button','Chamadas');
 a.type=c.type='button';tabs.append(a,c);main.append(tabs);
 const body=h('section',undefined,'consult-panel');main.append(body);app.append(main);
 const turmaMap=new Map(turmas.map(t=>[t.id,t])),alunoMap=new Map(alunos.map(x=>[x.id,x]));
 let tab='alunos',q='',chosen='',date='';
 function filterOptions(){const sel=h('select');sel.setAttribute('aria-label','Turma');sel.append(new Option('Todas as turmas',''));for(const t of turmas)sel.append(new Option(turmaTitle(t),t.id));sel.value=chosen;sel.onchange=()=>{chosen=sel.value;draw()};return sel}
 function draw(){
  a.setAttribute('aria-pressed',String(tab==='alunos'));c.setAttribute('aria-pressed',String(tab==='chamadas'));body.replaceChildren();
  const f=h('div',undefined,'consult-filter');f.append(filterOptions());
  if(tab==='alunos'){
   const search=h('input');search.type='search';search.placeholder='Buscar aluno pelo nome';search.setAttribute('aria-label','Buscar aluno pelo nome');search.value=q;
   const results=h('div',undefined,'consult-list');
   function show(){results.replaceChildren();const found=alunos.filter(x=>(!chosen||x.turma===chosen)&&lower(x.nome).includes(lower(q)));results.append(h('p',found.length+' aluno(s) no filtro','consult-muted'));for(const x of found){const row=h('article',undefined,'consult-row');row.append(h('strong',String(x.nome||'Aluno')),h('span',turmaTitle(turmaMap.get(x.turma))),h('small',x.ativo?'Ativo':'Inativo'));results.append(row)}if(!found.length)results.append(h('p','Nenhum aluno encontrado.'))}
   search.oninput=()=>{q=search.value;show()};f.prepend(search);body.append(f,results);show();
  }else{
   const input=h('input');input.type='date';input.setAttribute('aria-label','Data da chamada');input.value=date;input.onchange=()=>{date=input.value;draw()};f.prepend(input);body.append(f);
   const calls=chamadas.filter(x=>(!chosen||x.turma===chosen)&&(!date||x.data===date));body.append(h('p',calls.length+' chamada(s) registrada(s)','consult-muted'));
   for(const x of calls){const panel=h('article',undefined,'consult-row'),title=h('h3',String(x.data||'').split('-').reverse().join('/')+' · '+turmaTitle(turmaMap.get(x.turma)));panel.append(title);
    const seen=new Set();for(const [key,label] of [['presentes','Presente'],['ausentes','Falta'],['justificadas','Justificada']]){for(const id of list(x[key])){if(seen.has(id))continue;seen.add(id);const stud=alunoMap.get(id);if(!stud)continue;const line=h('div',undefined,'consult-att');line.append(h('span',String(stud.nome||'Aluno')),h('b',label));panel.append(line)}}
    if(seen.size===0)panel.append(h('small','Sem presença registrada.'));body.append(panel)}
   if(!calls.length)body.append(h('p','Não há chamadas registradas neste filtro.'));body.append(h('small','Chamadas mostram somente os alunos cadastrados e registros existentes; sem motivos ou dados financeiros.'));
  }
 }
 a.onclick=()=>{tab='alunos';chosen='';draw()};c.onclick=()=>{tab='chamadas';chosen='';draw()};draw();
}
window.ZunartConsulta={render};
})();
