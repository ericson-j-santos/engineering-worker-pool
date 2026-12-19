# Runbook do passo físico no 954 — TODO-75

Identidades aprovadas por Bi em 19/12/2026. Nenhum segredo sai do host:
a chave nasce, fica e assina no 954; o que sai é evidência pública e
readback. Merge, disparo da instalação e emissão do recibo dependem de
autorização nova de Bi — este runbook não autoriza nada sozinho.

## Mapeamento de identidades

| Identidade lógica | Conta/processo no 954 | Acesso |
| --- | --- | --- |
| `signer-954` | `ReqSysSigner` (dedicada) | única leitora da chave privada (DPAPI) e do store de recibos |
| `builder-954` | `ReqSysBuilder` (nova) | worktree exclusivo `C:\ProgramData\ReqSysBuilder\worktree`; sem leitura de chave, stores, inbox, chave pública ou diretório do Validator |
| `validator-954` | `ReqSysValidator` (nova) | checkout próprio `C:\ProgramData\ReqSysValidator\checkout`; só a chave pública do signer |
| `requester-todo-global` | processo controlador/TODO Global | no host, só a conta do runner escreve no inbox do signer |

Contas segregadas: sem logon interativo, remoto nem de rede, sem
privilégio administrativo; logon em lote apenas (tarefas agendadas).
Senhas são aleatórias, geradas no host, nunca impressas nem
versionadas; ficam só como blobs DPAPI em
`C:\ProgramData\ReqSysProvisioning` (ACL só administradores/SYSTEM),
para uma falha parcial ser retomável sem reset. **Nunca resetar a
senha do `ReqSysSigner` isoladamente**: reset administrativo destrói o
acesso ao blob DPAPI da chave privada; se a senha se perder, o caminho
é apagar blob + chave pública e gerar um par novo, redistribuindo a
pública. Builder e Validator não têm tarefa de execução ainda: quando
a execução deles for ligada, registrar as tarefas e popular
worktree/checkout entra na sequência, usando a senha do cofre na mesma
sessão elevada, sem a senha sair do host.
Limite residual: administrador do host pode resetar/impersonar
qualquer conta local e ler o cofre; a segregação protege as
identidades entre si e contra o runner, não contra o administrador.

## Sequência cronometrada

O lease da reserva é de 30 minutos e o TTL do recibo é de no máximo
5 minutos: a reserva nasce imediatamente antes da solicitação do
recibo, nunca antes da instalação.

1. **Disparo da instalação** (Bi autoriza; sessão elevada no 954):
   descobrir a conta do runner e rodar o provisionamento idempotente.

   ```powershell
   Get-CimInstance Win32_Service |
     Where-Object Name -like 'actions.runner*' |
     Select-Object Name, StartName
   .\scripts\954\install-signer.ps1 -RepoPath <checkout> -RunnerUser <StartName>
   ```

2. **Readback da instalação**: a saída declara identidades, raízes,
   caminho e SHA-256 da chave pública e `verification_mode`. Em
   o modo é por identidade (`builder=runtime_probe` etc.): só quem
   está em `runtime_probe` provou as negações em execução, e o signer
   também prova o vínculo blob↔chave pública assinando um desafio.
   Quem estiver em `acl_inspection` (conta pré-existente sem senha no
   cofre) só teve a matriz de ACL conferida — registrar o modo exato.
   Conferir o rótulo `reqsys-signer-954` do runner e, se faltar,
   rotular antes de criar a reserva; provar também que a conta do
   runner consegue iniciar a tarefa `ReqSysRepairSigner` com o inbox
   vazio (disparo seco, sem solicitação), para não descobrir a falta
   de permissão dentro do lease.
3. **Criação da reserva** (Muse, instância DEV isolada): item em
   `AGUARDANDO_ASSINATURA` com operation `repair.apply.v1`, repository
   `ericson-j-santos/desktop-pc24x7-runtime`, issue 75, base_sha
   `289344c14f6ae8436232d44752b87afffc92736d`, artifact_sha256
   `696b9d649dfe5f00884a1f1e7be03835ae4a157b863bea6de1e6bd93ffa02f58`
   (derivação `todo75-artifact-v1`), environment `DEV`, identidades
   acima e `correlation_id`/`idempotency_key` gerados nesta hora.
   Anotar o fim do lease (30 min).
4. **Prova do Builder vazio**: reler a reserva em processo separado e
   confirmar `builder_inbox()` vazio antes de qualquer recibo.
5. **Solicitação do recibo dentro do lease**: disparar o workflow
   `repair-signer-954` com o payload de
   `docs/todo75-receipt-request.template.json`, substituindo só
   `correlation_id` e `idempotency_key` pelos valores da reserva.
   O recibo precisa nascer depois da reserva e a liberação precisa
   ocorrer antes de `min(fim do lease, emissão do recibo + 300 s)`. Se o lease expirar,
   parar: nova geração de reserva invalida recibos anteriores.
6. **Liberação atômica**: `release_with_receipt` uma única vez,
   conferindo o recibo campo a campo contra a reserva vigente;
   replay deve ser rejeitado.
7. **Builder** (`ReqSysBuilder`, worktree exclusivo): executa sobre o
   artefato versionado, persiste e relê no CAS.
8. **Validator** (`ReqSysValidator`, checkout próprio, só chave
   pública): valida o mesmo SHA/hash de forma independente e emite o
   próprio readback, sem confiar no relato do Builder.
9. **Evidência no TODO**: SHA executado, run_id, hash do recibo,
   testes, readbacks e próxima ação única. Sem recibo fresco e
   vinculado, nada executa — parar e registrar o bloqueio exato.

## O que só a prova no Windows real confirma

ACLs efetivas e negações em runtime, DPAPI no escopo da conta do
signer, comportamento do store em Windows e a tarefa agendada sob a
conta dedicada. Testes de contrato no CI provam o desenho declarado,
não o host.
