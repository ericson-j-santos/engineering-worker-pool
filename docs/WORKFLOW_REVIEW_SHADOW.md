# Piloto: revisão de workflows em simulação

- A política começa com um repositório e um caminho explícito. Outros repositórios entram por adesão: adicionar a entrada ao JSON e configurar o gatilho desse repositório.
- Apenas nomes de etapas existentes são candidatos. Nome do workflow, comandos, permissões, segredos, eventos, condições, runners e mudanças fora da lista não se qualificam.
- Use objetos Git da base e do head, a lista completa de arquivos, e confirme novamente os dois SHAs após a análise. Em caso de erro ou diferença de identidade, registre resultado inconclusivo.
- `metadata-only` é classificação, não aprovação, check obrigatório ou permissão de merge. Não executar código do candidato, escrever no GitHub nem diminuir proteções.
- Execute os testes com Python 3.12 e PyYAML 6.0.2: `python -B -m unittest discover -s tests -p test_workflow_review_shadow.py` na raiz do repositório.
- A eventual promoção exige publicar a política e o validador em referência protegida, vincular as evidências à base/head, exigir CI aplicável e revisar os resultados do piloto antes de ativar escrita/merge.

- Conteúdo UTF-8 já existente pode ficar intacto. Os novos nomes continuam limitados a texto literal ASCII; mudanças no restante do arquivo e bytes UTF-8 inválidos ficam fora do piloto.
