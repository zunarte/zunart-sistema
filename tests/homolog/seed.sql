-- Dados 100% FICTÍCIOS para a homologação local. Formato da produção presumida
-- (financeiro dentro da ficha, mensagem com a chave Pix escrita).
insert into public.equipe(email,nome,papel,ativo) values
  ('admin@exemplo.test','Admin Homolog','admin',true),
  ('equipe@exemplo.test','Equipe Homolog','equipe',true),
  ('inativo@exemplo.test','Inativo Homolog','equipe',false);
-- fora@exemplo.test existe no Auth, mas não na equipe

insert into public.dados(tabela,id,dados) values
 ('config','valorPadrao','150'),
 ('config','pix','"chave.homolog@ficticia.test"'),
 ('config','pixNome','"ESCOLA FICTICIA"'),
 ('config','pixCidade','"CIDADE TESTE"'),
 ('config','escola','"Escola Ficticia"'),
 ('config','diasAntes','0'),
 ('config','taxaCartao','7.5'),
 ('config','fixosAuto','"2099-01"'),
 ('config','msgs','{"antes":"Oi {responsavel}! Pix: chave.homolog@ficticia.test","vencido":"Oi {responsavel}! Valor {valor}. Pix {pix}\n{pixcopia}"}'),
 ('turmas','t1','{"id":"t1","faixa":"07-09","dias":"Seg/Qua","hora":"17:10","cap":"2","ano":"2027"}'),
 ('turmas','t2','{"id":"t2","faixa":"10-13","dias":"Ter/Qui","hora":"16:10","cap":"12","ano":"2027"}'),
 ('alunos','a1','{"id":"a1","nome":"Ana Ficticia","resp":"Maria Ficticia","tel":"(11) 91111-1111","turma":"t1","ativo":"TRUE","desde":"2026-01-10","valor":"150","venc":"2026-12-10","dia":"10","isento":"FALSE","cobrado":""}'),
 ('alunos','a2','{"id":"a2","nome":"Bruno Ficticio","resp":"Joao Ficticio","tel":"(11) 92222-2222","turma":"t2","ativo":"TRUE","desde":"2026-02-01","valor":"","venc":"2026-12-15","isento":"FALSE"}'),
 ('alunos','a3','{"id":"a3","nome":"Carla Ficticia","resp":"Rita Ficticia","tel":"(11) 93333-3333","turma":"t2","ativo":"TRUE","desde":"2026-03-01","valor":"200","venc":"2026-12-20","dia":"20","isento":"FALSE"}'),
 ('pagamentos','p1','{"id":"p1","aluno":"a1","data":"2026-11-09","valor":"150","forma":"Pix","ref":"2026-11-10","prox":"2026-12-10"}');

insert into public.comprovantes(id,imagem) values
 ('p1','data:image/jpeg;base64,COMPROVANTE_FICTICIO'),
 ('foto_a1','data:image/jpeg;base64,FOTO_FICTICIA');
