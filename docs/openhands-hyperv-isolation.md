# OpenHands — contrato de isolamento (incremento posterior)

Estado: especificado, **não implementado** neste incremento. Nenhuma VM foi
criada ou alterada, nada foi instalado.

## Por que VM, e não o sistema operacional direto

Sem Docker, o OpenHands executado direto no Windows não oferece isolamento
equivalente: código gerado e comandos rodariam com os privilégios do
usuário do host. A alternativa selecionada é a máquina virtual Hyper-V
já existente na infraestrutura, sem provisionamento duplicado e sem
Docker.

## Contrato de isolamento

1. **Fronteira**: o OpenHands roda só dentro da VM Hyper-V isolada; o host
   954 não executa código produzido por ele fora da VM.
2. **Identidade segregada**: identidade própria de Builder dentro da VM,
   distinta do solicitante OpenClaw (`openclaw-requester-dev`), do
   assinador e do Validator. Nenhuma credencial do host entra na VM.
3. **Entrada tipada**: trabalho chega só como solicitação tipada admitida
   pelo Engineering Control Plane existente, com recibo assinado fresco,
   SHA e hash do artefato, lease e fencing. Sem recibo, a VM não recebe
   nada. Não há fila nova nem segundo plano de controle.
4. **Rede**: saída restrita ao necessário para o repositório e o modelo
   local; sem acesso irrestrito aos computadores da rede.
5. **Saída**: commit candidato e evidência pública saem da VM para o CAS;
   o Validator independente, fora da VM, confere o mesmo SHA antes de
   qualquer efeito no destino.
6. **Recuperação**: snapshot da VM antes de cada execução; falha ou
   interrupção restaura o snapshot e a retomada é idempotente pela
   `idempotency_key`, sem duplicar efeito.
7. **Custo**: zero adicional — VM e host existentes, modelo local via
   Ollama, nenhuma API externa.

## Critérios de aceite do incremento OpenHands

- Implementação e testes executados dentro da VM a partir de solicitação
  tipada com recibo válido, com evidência vinculada a SHA e run.
- Tentativa sem recibo, com recibo expirado ou fora do escopo é bloqueada
  e a VM não recebe o trabalho.
- Código produzido não executa no host em nenhum passo do fluxo.
- Validator independente aprova ou reprova o commit candidato no mesmo
  SHA, fora da VM.
- Recuperação após falha comprovada com restauração de snapshot e
  retomada sem duplicidade.

Enquanto esses critérios não tiverem prova no ambiente real, o aceite
operacional do OpenHands permanece aberto (parte dos 0/10).
