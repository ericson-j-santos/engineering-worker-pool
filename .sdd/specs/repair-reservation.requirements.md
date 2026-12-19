# Reserva sem liberação — requisitos

- Reservar o TODO-75 em `AGUARDANDO_ASSINATURA`, com lease, fencing,
  `correlation_id` e `idempotency_key`, sem enfileirar job e sem
  entregar nada ao Builder. A entrada comum da fila não é usada.
- Instância DEV isolada do controlador: configuração e store próprios,
  sem tocar a fila comum nem o DEV compartilhado.
- Primeira prova: reler o mesmo item como `AGUARDANDO_ASSINATURA` e
  confirmar que o Builder não recebeu nada.
- Liberação somente pela transição explícita com recibo assinado válido
  dentro da validade de 5 minutos, vinculado à reserva vigente: mesmo
  repositório, issue, `correlation_id`, `idempotency_key`, `base_sha`,
  `artifact_sha256` e identidades segregadas; recibo emitido antes da
  geração atual da reserva (reserva substituída após expiração do
  lease) ou com lease expirado é rejeitado.
- Liberação atômica uma única vez entre processos concorrentes:
  compare-and-swap de (`state`, `fencing_token`) sob lock de arquivo
  entre processos no store durável; exatamente uma liberação vence e
  as demais recebem rejeição de replay, sem duplicar job.
- Acesso ao commit candidato pelo runner autenticado com permissão
  mínima; sem credencial em Git ou log. Passo físico nomeado quando
  depender de instalação/permissão no host.
- Sem merge, sem reserva real, sem job real neste PR.
