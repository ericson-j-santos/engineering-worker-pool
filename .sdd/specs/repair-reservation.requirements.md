# Reserva sem liberação — requisitos

- Reservar o TODO-75 em `AGUARDANDO_ASSINATURA`, com lease, fencing,
  `correlation_id` e `idempotency_key`, sem enfileirar job e sem
  entregar nada ao Builder. A entrada comum da fila não é usada.
- Instância DEV isolada do controlador: configuração e store próprios,
  sem tocar a fila comum nem o DEV compartilhado.
- Primeira prova: reler o mesmo item como `AGUARDANDO_ASSINATURA` e
  confirmar que o Builder não recebeu nada.
- Liberação somente pela transição explícita com recibo assinado válido
  dentro da validade, vinculado ao item, uma única vez.
- Acesso ao commit candidato pelo runner autenticado com permissão
  mínima; sem credencial em Git ou log. Passo físico nomeado quando
  depender de instalação/permissão no host.
- Sem merge, sem reserva real, sem job real neste PR.
