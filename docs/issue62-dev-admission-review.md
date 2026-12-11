# Rota DEV da #67: revisão sem ativação

A mudança separa o registro do disparador do merge de
[Worker Pool #67](https://github.com/ericson-j-santos/engineering-worker-pool/pull/67).
O candidato observado na preparação foi
`92e62bf19b7eb5544a26d256506e8f1ad97d7c83`. Ainda não foi autorizado
para esse SHA um novo despacho físico. O GitHub exige o arquivo do
disparador na branch padrão; sua presença isolada não autoriza execução.

O workflow deste rascunho tem o job desabilitado em código, não aceita
entradas, não recebe permissões, não acessa rede/CAS e não reserva o PC24x7.
Mesmo se alguém o integrar por engano, não materializa ou roda código da PR.
O emissor GET-only foi recuperado byte a byte do
[checkpoint original](https://github.com/ericson-j-santos/engineering-worker-pool/issues/62#issuecomment-7530848885).
Ele é revisado isoladamente, sem alterar o ponto de entrada do broker, o
empacotamento, o ambiente, as variáveis, as permissões ou a produção.
A suíte local mantém os vetores do emissor e exclui apenas os dois testes
de uma composição com o roteador que não faz parte deste rascunho.

## Critérios para uma ativação posterior e separada

1. Confirmar a PR aberta e o SHA autorizado; vincular tarefa, execução,
   tentativa, ambiente DEV protegido e identidade segregada por OIDC.
   O contrato original prende `workflow_ref` ao workflow da branch da #67.
   Um disparador em outro arquivo tem outra identidade: o controlador
   precisa reconhecer explicitamente a combinação exata sob revisão.
   Não ampliar o filtro para qualquer branch, evento ou workflow.
2. Conectar o emissor aos leitores de autoridade, reserva durável, assinador
   autorizado e leitor independente existentes. Verificar GET estrito no
   CAS, chave pública confirmada fora do recibo, vigência, lease, fencing,
   idempotência e custo incremental R$ 0,00. Não aceitar prova enviada pelo
   chamador nem trocar a identidade técnica pela conta do proprietário.
3. Autorizar e executar uma vez no PC24x7, em DEV. Comprovar execução, releitura
   independente e ausência de segundo efeito em replay; só então considerar
   a #67 para merge no SHA testado com os checks obrigatórios verdes.

Se qualquer condição faltar, a rota continua desligada. Testes com chaves
e portas de laboratório não são autorização técnica nem validação física.
