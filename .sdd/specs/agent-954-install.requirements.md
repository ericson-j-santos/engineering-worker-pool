# Agente pessoal open source no 954 — instalação pelo runner

## Escopo

- `scripts/954/install-agent.ps1`: instalador idempotente do OpenClaw no host 954, sandbox ligado, modelo local via Ollama, erro claro e somente evidência pública na saída.
- `agent/memoria-inicial.md`: semente de memória em rascunho, sem dado sensível, aguardando revisão da proprietária antes de valer.
- `tests/test_agent_954_install.py`: contrato estático verificável fora do host.

## Requisitos

1. O instalador verifica Node, npm e Ollama e para com erro claro se algum pré-requisito faltar.
2. O instalador é idempotente: OpenClaw ou modelo já presentes são mantidos, sem duplicar instalação.
3. O sandbox é ligado na configuração; falha ao ligar aborta a instalação.
4. O modelo padrão é local, via Ollama; nenhuma API externa é configurada.
5. Nenhum segredo aparece no script, na memória inicial ou na saída; a evidência impressa é pública (host, versão, modelo, sandbox).
6. O instalador não pareia canal, não liga ferramenta de escrita, não gera chave e não envia nada a terceiros.
7. A memória inicial permanece marcada como rascunho até revisão explícita da proprietária.

## Fora de escopo

- O YAML do workflow manual entra pela interface web do GitHub antes do merge, porque o app não escreve em `.github/workflows/` pela API.
- O disparo do workflow é decisão da proprietária; nada é instalado sem esse disparo.
- Pareamento de canal, ferramentas com escrita, rotinas e assinador são fases seguintes do plano.
