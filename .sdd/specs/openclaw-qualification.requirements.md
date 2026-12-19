# OpenClaw + OpenHands — qualificação DEV do assistente pessoal

Direção: OpenClaw como assistente e solicitante de operações, OpenHands
para código em incremento posterior isolado em VM Hyper-V. Tudo atrás do
Engineering Control Plane existente (Gateway, autorizações, TODO Global),
sem segundo plano de controle, sem nova fila, sem Docker, sem acesso
irrestrito, custo adicional zero, ambiente DEV.

## Escopo deste incremento

- `scripts/954/install-agent.ps1` (reaproveitado do PR #76): versão do
  OpenClaw fixada em 2026.12.15, sandbox ligado, modelo exclusivamente
  local via Ollama, ferramentas de execução desabilitadas e identidade
  segregada `openclaw-requester-dev`. Falha em qualquer dessas garantias
  aborta a qualificação.
- `agent/openclaw-qualification.json`: manifesto da qualificação.
- `app/openclaw_gateway_request.py`: validação da solicitação tipada ao
  Gateway existente; nunca autoriza execução.
- `docs/openhands-hyperv-isolation.md`: contrato de isolamento e aceites
  do incremento posterior do OpenHands, sem implementação agora.
- `tests/test_openclaw_qualification.py`: prova fora do host.

## Requisitos

1. Versão fixada; instalada divergente da fixada aborta. Atualizar é PR
   novo com requalificação.
2. Modelo exclusivamente local via Ollama; nenhuma API externa.
3. Sandbox ligado; ferramentas de execução desabilitadas neste incremento.
4. Identidade de solicitante segregada de Builder, Validator e assinador;
   OpenClaw não é autoridade administrativa.
5. Integração ao Gateway só como solicitação tipada da allowlist, DEV,
   custo zero, sem texto livre, comando ou ferramenta embutida.
6. Solicitação válida fica AGUARDANDO_AUTORIZACAO; liberação só com recibo
   assinado fresco do controlador existente.
7. Operação não autorizada é bloqueada antes de qualquer fila.
8. OpenHands só em VM Hyper-V isolada, como incremento posterior.

## Fora de escopo / estado

- Sem merge, sem disparo de workflow e sem instalação neste passo;
  instalar no PC24x7 é decisão e ato físico da proprietária.
- Aceites operacionais em 0/10: viabilidade documental parcial não aprova
  aceite. Conversação local, memória após reinicialização, bloqueio no
  host, continuidade pelo TODO Global, OpenHands, validação independente,
  recuperação, acesso pelo celular e custo zero comprovado exigem prova
  no ambiente real.
