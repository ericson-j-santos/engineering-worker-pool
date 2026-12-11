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


## Revisão de vínculo DEV (11/12/2026)

**Resultado: não apto para ativação.** Escopo revisado: PR #71
`56a2bb4757d0a35bbab145a9fbb990086b58205b`, PR #67 `92e62bf19b7eb5544a26d256506e8f1ad97d7c83`.

- O [readback do Environment 28785694978](https://github.com/ericson-j-santos/engineering-worker-pool/issues/62#issuecomment-7298191459)
  identificou `ewp61-validator-read-dev`, restrito à branch EWP #61,
  com revisor obrigatório, sem autoaprovação nem bypass. É evidência
  histórica, não confirmação atual de um ambiente #62. Não reaproveitar
  esse Environment ampliando a restrição. A interface consultada nesta
  revisão não retornou a política atual dos Environments. Não inferir que
  um Environment #62 existe, está protegido ou não existe.
- A #71 é um registro de revisão com job desabilitado. O arquivo da #67
  não declara `environment` nem solicita OIDC. O emissor aceita só o
  `workflow_ref` do arquivo antigo na branch da #67 e a primeira
  tentativa manual. Portanto, publicar a #71 não cria vínculo com DEV,
  não qualifica OIDC e não torna o disparo antigo elegível.
- Fixar separadamente a identidade do disparador revisado (repositório/ID,
  evento, ref, arquivo, SHA do workflow, execução/tentativa e Environment
  protegido) e o SHA imutável do código candidato #67. O disparador e o
  candidato podem ter SHAs distintos; não confundir os dois nem aceitar
  substituição do candidato pelo payload manual. O emissor deve validar
  as duas referências antes de emitir. O consumidor atual usa
  `EWP_CHECKED_OUT_SHA` como `source_sha`: qualquer mudança dessa
  semântica exige verificar o contrato ponta a ponta e rejeitar trocas
  de candidato, workflow, run ou tentativa. Não ampliar a lista por padrão.

**Condição para aprovar a próxima etapa:** comprovar em leitura autenticada
um Environment existente e adequado à #62 (nome e ID, regras atuais,
branch autorizada e revisor independente). Se não houver, tratar a criação
de proteção DEV dedicada como mudança administrativa separada, nunca usar
o ambiente #61 por conveniência. Só depois qualificar o OIDC com evidência
de leitura e validar o contrato do recibo, sem grant nem execução física
na etapa de revisão. A autorização anterior não é transferível ao novo SHA.

## Vínculo registrado no código (11/12/2026)

O [Environment `ewp62-cas-read-dev`](https://github.com/ericson-j-santos/engineering-worker-pool/settings/environments/30428456015/edit)
foi criado separadamente e relido no GitHub: aprovação obrigatória,
autoaprovação e bypass administrativo desabilitados, apenas a branch
`review/issue62-dev-admission-disabled-20261211`, sem tags, segredos ou variáveis.
O workflow de revisão agora referencia esse ambiente; o job continua com
`if: ${{ false }}`, sem checkout, token OIDC ou acesso ao CAS.

Identidades distintas para a revisão de ativação:

| Vínculo | Valor esperado |
| --- | --- |
| Repositório do disparador | `ericson-j-santos/engineering-worker-pool`, ID `1384155635` |
| Ref e arquivo | `refs/heads/review/issue62-dev-admission-disabled-20261211`, `.github/workflows/issue62-dev-admission-review.yml` |
| Ambiente | `ewp62-cas-read-dev`, ID observado `30428456015` |
| Candidato testado em CI, ainda não admitido em DEV | PR #67, `92e62bf19b7eb5544a26d256506e8f1ad97d7c83` |

Ainda falta fixar o SHA aprovado do disparador e acertar a composição do
broker para vincular essa identidade e o candidato separadamente. O emissor
original não aceita o ref desta PR; não foi afrouxado nem conectado. Não
enviar credenciais, não usar o OIDC de outro teste, e não despachar via
`workflow_dispatch` enquanto o arquivo estiver ausente da branch padrão.
Este registro não prova OIDC nem autoriza execução.

## Qualificação offline da identidade

O predicado isolado em `services/continuity_identity/review/` não é importado
pelo broker. Recebe somente claims já verificados e informações obtidas por
um controlador independente. Verifica escopo DEV, repositório, ref e arquivo
exatos, execução/tentativa, identidade técnica e validade. Compara o SHA do
workflow com o SHA autorizado para o disparador e, separadamente, o SHA
autorizado da #67 com aquele observado pelo controlador. Não autentica JWT,
não emite recibo, não lê CAS e não altera o runner. A documentação de
[claims do GitHub](https://docs.github.com/en/actions/reference/security/oidc)
distingue o SHA do workflow das referências de workflows reutilizáveis.

Resultado local: 32 testes com dados sintéticos. A qualificação operacional
segue pendente: estabelecer o controlador, ler a aprovação e o HEAD da PR
por fonte autenticada, fixar a versão revisada do disparador e verificar um
token real e efêmero sob autorização separada. Não usar este predicado como
única prova nem aceitar os dados do controlador do payload do chamador.

### Verificação criptográfica isolada

A etapa de revisão agora valida a assinatura RS256 com a versão de `jose`
fixada no lockfile antes de comparar a identidade. O resolvedor de chave e
os dados de autorização continuam sendo dependências de confiança do
controlador, nunca entradas HTTP. Foram 43 testes locais, com chaves RSA
de laboratório e sem OIDC do GitHub, incluindo rejeição de chave errada,
algoritmo incorreto, token vencido e candidato divergente. O módulo não é
importado pelo broker ativo e o workflow continua desabilitado.

## Prova independente da aprovação e execução

O verificador de leitura separa o produtor técnico `github-actions[bot]`
do revisor obrigatório. Exige execução bem-sucedida, primeira tentativa,
ID, branch, arquivo e SHA exatos, e aprovação única para o Environment
30428456015. A fonte de aprovação é o [histórico oficial da execução](https://docs.github.com/en/rest/actions/workflow-runs#get-the-review-history-for-a-workflow-run),
não o chat nem o resultado de CI. O job offline 150120134222 não tem essa
aprovação. Foram 19 testes sintéticos; nenhum disparo foi feito.

Para a checagem real, a topologia proposta é produtor dedicado na main
seguido de receptor isolado na branch DEV já permitida. Reusar o padrão
segregado da #61, jamais o disparador de escopo fixo da #61. O produtor deve
ter alvo fixo, SHA confirmado, reconciliação e dedupe antes do POST; somente
o receptor protegido pode pedir token para audiência de diagnóstico, não
a audiência do broker. Publicar na main e dar escrita de Actions ao produtor
exige revisão separada: até lá não há bootstrap apto nem token real.
