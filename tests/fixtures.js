/* Dados FICTÍCIOS para teste. Nenhum dado real de aluno. */
const R=(tabela,o)=>({tabela,id:o.id,dados:o});
window.__FIX={
 equipe:[{email:'admin@teste.local',nome:'Admin Teste',papel:'admin',ativo:true},{email:'equipe@teste.local',nome:'Equipe Teste',papel:'equipe',ativo:true}],
 dados:[
  {tabela:'config',id:'valorPadrao',dados:150},{tabela:'config',id:'diasAntes',dados:0},{tabela:'config',id:'taxaCartao',dados:7.5},{tabela:'config',id:'fixosAuto',dados:'2099-01'},{tabela:'config',id:'pix',dados:'teste@pix.local'},{tabela:'config',id:'pixNome',dados:'ESCOLA FICTICIA'},{tabela:'config',id:'pixCidade',dados:'CIDADE TESTE'},
  R('turmas',{id:'t1',faixa:'07–09',dias:'Seg/Qua',hora:'17:10',cap:'2',ano:'2027'}),
  R('turmas',{id:'t2',faixa:'10–13',dias:'Ter/Qui',hora:'16:10',cap:'12',ano:'2027'}),
  R('alunosFin',{id:'a1',venc:'2026-12-10',valor:'150',isento:'FALSE'}),
  R('alunos',{id:'a1',nome:'Ana Ficticia',nasc:'2018-03-10',resp:'Maria Ficticia',tel:'(11) 91111-1111',turma:'t1',ativo:'TRUE',desde:'2026-01-10',saude:'Alergia ficticia',acomp:'Orientacao ficticia'}),
  /* a2 no formato antigo (financeiro dentro da ficha), como antes da migração */
  R('alunos',{id:'a2',nome:'Bruno Ficticio',nasc:'2017-05-20',resp:'Joao Ficticio',tel:'(11) 92222-2222',turma:'t1',venc:'2026-12-15',valor:'150',isento:'FALSE',ativo:'TRUE',desde:'2026-02-01'}),
  R('alunosFin',{id:'a3',venc:'2027-01-31',dia:'31',valor:'200',isento:'FALSE'}),
  R('alunos',{id:'a3',nome:'Carla Ficticia',nasc:'2014-01-02',resp:'Rita Ficticia',tel:'92222-3333',turma:'t2',ativo:'TRUE',desde:'2026-12-10'}),
  R('pagamentos',{id:'p1',aluno:'a2',data:'2026-10-14',valor:'150',forma:'Pix',ref:'2026-10-15',prox:'2026-11-15'}),
  R('pagamentos',{id:'p2',aluno:'a2',data:'2026-11-14',valor:'150',forma:'Pix',ref:'2026-11-15',prox:'2026-12-15'}),
  R('pagamentos',{id:'p0',aluno:'a1',data:'2026-09-01',valor:'150',forma:'Pix',ref:'2026-09-10'}),
  R('chamadas',{id:'t1_2026-12-01',turma:'t1',data:'2026-12-01',presentes:'["a1","a2"]',ausentes:'[]'}),
  R('exp',{id:'e1',nome:'Exp Ficticio',tel:'(11) 93333-4444',resp:'Pai Ficticio',data:'2026-12-01',horario:'17:10',status:'remarcar'}),
  R('gastos',{id:'g1',tipo:'fixo',desc:'Aluguel',valor:'2100',venc:'2026-11-30',data:'2026-11-30',pago:'TRUE',dia:'31'}),
  R('parceiros',{id:'pa1',nome:'Parceiro Ficticio',valor:'100',dia:'31',ativo:'TRUE',permuta:'FALSE'})
 ]};
