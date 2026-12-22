/* Modo visual e local. Não altera o banco, formatadores de valores nem cálculos. */
(()=>{'use strict';
 const root=document.documentElement;
 const key='zunart_modo_discreto';
 const eye='<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.7-7 10-7 10 7 10 7-3.7 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>';
 const shut='<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3l18 18M10 5.2a11 11 0 0 1 2-.2c6.3 0 10 7 10 7a15 15 0 0 1-3 3.7M6.2 6.2C3.5 8.2 2 12 2 12s3.7 7 10 7a11 11 0 0 0 4.8-1.1M10 10a2.8 2.8 0 0 0 4 4"/></svg>';
 const money=()=>/-?\s*R\$\s*[−-]?\s*\d+(?:[.,]\d+)*/g;
 const hidden=()=>root.dataset.discreto==='sim';
 const names=/^(?:valor|preco|taxa|saldo|desconto|acrescimo|ajuste|prop_manual|dfixo|dpct|tx_|mensalidade|pix|matricula|credito|juros|multa)/i;
 const titles=new Map();
 const wrap=node=>{
  if(!node.parentElement||node.parentElement.closest('[data-discreto-valor],button[data-privacidade-toggle],script,style,textarea,select,option,svg,canvas'))return;
  const s=node.nodeValue;if(!money().test(s))return;
  const fragment=document.createDocumentFragment();let end=0;
  const size=getComputedStyle(node.parentElement).fontSize;
  for(const m of s.matchAll(money())){
   fragment.append(document.createTextNode(s.slice(end,m.index)));
   const e=document.createElement('span');e.dataset.discretoValor='';e.style.setProperty('--discreto-tam',size);e.textContent=m[0];fragment.append(e);end=m.index+m[0].length;
  }
  fragment.append(document.createTextNode(s.slice(end)));node.replaceWith(fragment);
 };
 const observer=new MutationObserver(()=>{refresh()});
 function refresh(){
  observer.disconnect();
  try{
   const allowed=typeof podeFin==='function'&&podeFin();
   if(!allowed){root.removeAttribute('data-discreto');return}
   for(const b of document.querySelectorAll('[data-privacidade-toggle]')){
    const label=hidden()?'Mostrar valores':'Ocultar valores';b.setAttribute('aria-label',label);b.title=label;b.setAttribute('aria-pressed',String(hidden()));b.innerHTML=hidden()?shut:eye;
   }
   if(!hidden())return;
   for(const box of document.querySelectorAll('#main,#ov,.toast')){
    const walker=document.createTreeWalker(box,NodeFilter.SHOW_TEXT);const texts=[];while(walker.nextNode())texts.push(walker.currentNode);texts.forEach(wrap);
    for(const input of box.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea')){
      if(input.tagName==='TEXTAREA'||names.test(input.name||'')||input.inputMode==='decimal'||money().test(input.value||'')||money().test(input.placeholder||'')||(input.tagName==='SELECT'&&money().test(input.textContent||''))){
        input.dataset.discretoCampo='';input.closest('.fld')?.setAttribute('data-discreto-bloco','');
      }
    }
    for(const t of box.querySelectorAll('[title]'))if(money().test(t.title)){titles.set(t,t.title);t.removeAttribute('title')}
   }
   const ov=document.querySelector('#ov .md h3');
   if(ov&&!ov.querySelector('[data-privacidade-toggle]')){const b=document.createElement('button');b.type='button';b.className='ib olho-privacidade';b.dataset.privacidadeToggle='';b.setAttribute('aria-label','Mostrar valores');b.setAttribute('aria-pressed','true');b.title='Mostrar valores';b.innerHTML=shut;ov.appendChild(b)}
  }finally{observer.observe(document.body,{childList:true,subtree:true,characterData:true})}
 }
 function set(on){
  if(!(typeof podeFin==='function'&&podeFin()))return;
  if(on){root.dataset.discreto='sim';try{sessionStorage.setItem(key,'1')}catch(e){}}
  else{root.removeAttribute('data-discreto');try{sessionStorage.removeItem(key)}catch(e){}
   for(const [el,value] of titles)if(el.isConnected&&!el.hasAttribute('title'))el.title=value;
   titles.clear();document.querySelectorAll('[data-discreto-valor]').forEach(x=>x.replaceWith(document.createTextNode(x.textContent)));document.querySelectorAll('[data-discreto-campo]').forEach(x=>x.removeAttribute('data-discreto-campo'));document.querySelectorAll('[data-discreto-bloco]').forEach(x=>x.removeAttribute('data-discreto-bloco'));
  }
  refresh();
 }
 // A sessão só restaura a preferência quando o papel admin já foi comprovado pelo app.
 function init(){if(typeof podeFin==='function'&&podeFin()){try{if(sessionStorage.getItem(key)==='1')root.dataset.discreto='sim'}catch(e){}refresh()}}
 document.addEventListener('click',e=>{const b=e.target.closest?.('[data-privacidade-toggle]');if(b){e.preventDefault();e.stopPropagation();set(!hidden())}});
 // Espera a autenticação e reaplica após cada renderização.
 const boot=new MutationObserver(()=>{if(typeof podeFin==='function'&&podeFin()&&document.querySelector('[data-privacidade-toggle]')){boot.disconnect();init()}});
 boot.observe(document.body,{childList:true,subtree:true});init();
})();
