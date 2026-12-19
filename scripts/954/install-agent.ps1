# install-agent.ps1 — OpenClaw no 954, sandbox ligado, modelo local via Ollama
# Idempotente: pode rodar de novo sem duplicar instalação.
# Nenhum segredo neste script. Imprime só evidência pública.
# Para com erro claro se algum pré-requisito faltar.
# Disparo pelo workflow manual é decisão da proprietária; este script não
# pareia canal, não liga ferramenta de escrita e não gera chave.
param(
    [string]$Modelo = "qwen2.5:7b",
    # Versão fixada da qualificação DEV (18/12/2026). Atualizar é PR novo,
    # nunca "latest": o que foi qualificado é o que roda.
    [string]$VersaoOpenClaw = "2026.12.15"
)

$ErrorActionPreference = "Stop"

function Fail($msg) { Write-Host "ERRO: $msg" -ForegroundColor Red; exit 1 }
function Ok($msg)   { Write-Host "OK: $msg" -ForegroundColor Green }

Write-Host "== Pré-requisitos =="

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    Fail "Node.js não encontrado. Instale o Node.js LTS e rode de novo."
}
Ok "Node $(node --version)"

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Fail "npm não encontrado. Ele vem com o Node.js; reinstale o Node.js LTS."
}
Ok "npm $(npm --version)"

if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Fail "Ollama não encontrado. Instale o Ollama e rode de novo."
}
Ok "Ollama presente"

Write-Host "== Modelo local =="
if ($Modelo -notmatch '^[A-Za-z0-9._:/-]+$') {
    Fail "Nome de modelo inválido: $Modelo"
}
$modelos = ollama list
if ($modelos -notmatch [regex]::Escape($Modelo)) {
    Write-Host "Baixando modelo $Modelo (pode demorar)..."
    ollama pull $Modelo
    if ($LASTEXITCODE -ne 0) { Fail "Falha ao baixar o modelo $Modelo." }
}
Ok "Modelo $Modelo disponível"

Write-Host "== OpenClaw (versão fixada $VersaoOpenClaw) =="
if ($VersaoOpenClaw -notmatch '^\d{4}\.\d{1,2}\.\d{1,2}$') {
    Fail "Versão do OpenClaw inválida ou não fixada: $VersaoOpenClaw"
}
$versaoAtual = $null
if (Get-Command openclaw -ErrorAction SilentlyContinue) {
    $versaoAtual = "$(openclaw --version)".Trim()
}
if ($versaoAtual -ne $VersaoOpenClaw) {
    Write-Host "Instalando OpenClaw $VersaoOpenClaw (atual: $versaoAtual)..."
    npm install -g "openclaw@$VersaoOpenClaw"
    if ($LASTEXITCODE -ne 0) { Fail "Falha ao instalar o OpenClaw $VersaoOpenClaw via npm." }
} else {
    Ok "OpenClaw $VersaoOpenClaw já instalado, mantendo"
}
$versaoFinal = "$(openclaw --version)".Trim()
if ($versaoFinal -ne $VersaoOpenClaw) {
    Fail "Versão instalada ($versaoFinal) difere da fixada ($VersaoOpenClaw). Qualificação abortada."
}
Ok "OpenClaw $versaoFinal"

Write-Host "== Configuração =="
# Sandbox ligado e modelo local como padrão.
# Se a sintaxe de configuração mudar numa versão nova, o erro aparece aqui, sem efeito colateral.
openclaw config set sandbox.enabled true
if ($LASTEXITCODE -ne 0) { Fail "Não consegui ligar o sandbox. Confira a versão do OpenClaw." }
openclaw config set model.provider ollama
if ($LASTEXITCODE -ne 0) { Fail "Não consegui configurar o provedor local Ollama." }
openclaw config set model.name $Modelo
if ($LASTEXITCODE -ne 0) { Fail "Não consegui configurar o modelo local $Modelo." }
# Qualificação: nenhuma ferramenta de execução habilitada. O OpenClaw é
# assistente e solicitante tipado do Gateway, não autoridade administrativa.
# Se a chave de configuração não existir nesta versão, aborta: qualificar
# sem provar o bloqueio seria aprovação fictícia.
openclaw config set tools.execution.enabled false
if ($LASTEXITCODE -ne 0) { Fail "Não consegui desabilitar ferramentas de execução. Qualificação abortada." }
openclaw config set agent.identity "openclaw-requester-dev"
if ($LASTEXITCODE -ne 0) { Fail "Não consegui fixar a identidade segregada de solicitante." }
Ok "Sandbox ligado, modelo local $Modelo, execução desabilitada, identidade openclaw-requester-dev"

Write-Host "== Validação =="
$resposta = openclaw chat --message "Responda apenas: pronto" 2>&1
if ($LASTEXITCODE -ne 0) { Fail "O agente não respondeu. Saída: $resposta" }
Ok "Modelo local respondeu"

Write-Host ""
Write-Host "Instalação concluída. Evidência pública:"
Write-Host "  host: $env:COMPUTERNAME"
Write-Host "  openclaw: $(openclaw --version)"
Write-Host "  modelo: $Modelo (local, via Ollama)"
Write-Host "  sandbox: ligado"
Write-Host "  ferramentas de execução: desabilitadas"
Write-Host "  identidade: openclaw-requester-dev (solicitante, sem autoridade administrativa)"
Write-Host ""
Write-Host "Próximo passo: ligar um canal (WhatsApp ou Telegram) com pareamento no celular."
