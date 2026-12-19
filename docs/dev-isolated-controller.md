# Instância DEV isolada do controlador — reserva sem liberação

## Por que isolada

A entrada comum da fila entrega o item a um executor; ela não garante o
bloqueio. A reserva do TODO-75 roda numa instância DEV isolada do
controlador, com configuração e store próprios, sem tocar a fila comum,
sem criar job real e sem liberar o Builder.

## Configuração da instância

- `INSTANCE=dev-isolated`
- Store de reservas: diretório dedicado fora do repositório
  (`C:\ProgramData\ReqSysSigner\dev-isolated\reservations` no 954),
  separado do store de recibos e de qualquer fila compartilhada.
- Operação: `reserve_without_release` grava o item em
  `AGUARDANDO_ASSINATURA` com lease, fencing, `correlation_id` e
  `idempotency_key`. Nada é enfileirado; `builder_inbox()` só lista
  itens `LIBERADO_PARA_BUILDER`.
- Liberação: transição explícita `release_with_receipt`, somente com
  recibo assinado válido dentro da validade de 5 minutos, vinculado ao
  mesmo item. Libera uma única vez; replay não duplica.

## Primeira prova

1. Reservar o TODO-75 na instância isolada.
2. Reler o mesmo item: estado `AGUARDANDO_ASSINATURA`.
3. Confirmar `builder_inbox()` vazio: o Builder não recebeu nada.
4. Só depois do recibo real, transicionar e reler `LIBERADO_PARA_BUILDER`.

## Acesso do Git do 954 ao commit candidato

O commit candidato do TODO-75 é `289344c14f6ae8436232d44752b87afffc92736d`
no `desktop-pc24x7-runtime`. Sem credencial em Git ou log, o caminho é
o runner self-hosted do 954 já autenticado pelo GitHub Actions
(`actions/checkout` com o token efêmero do job, permissão mínima
`contents: read`), buscando o SHA exato. Fora de um job, o Git local do
954 não tem essa credencial efêmera.

Passo físico exato, no host, se o checkout pelo runner não alcançar o
commit: confirmar que o repositório `desktop-pc24x7-runtime` está
selecionado na instalação do app/runner do 954 e que o runner está
registrado nesse repositório; sem isso, nenhum comando local resolve, e
não se deve colar token pessoal na máquina para contornar.

## Identidades e runbook

Identidades aprovadas em 19/12/2026: `signer-954`/`ReqSysSigner`,
`builder-954`/`ReqSysBuilder`, `validator-954`/`ReqSysValidator` e
`requester-todo-global` (no host, só a conta do runner escreve no inbox
do signer). A reserva nasce imediatamente antes da solicitação do
recibo, por causa do lease de 30 minutos. Sequência cronometrada
completa em `docs/runbook-todo75-954.md`; payload tipado em
`docs/todo75-receipt-request.template.json`.
