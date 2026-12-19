# install-agent.ps1 — OpenClaw no 954, sandbox ligado, modelo local via Ollama
# Idempotente: pode rodar de novo sem duplicar instalação.
# Nenhum segredo neste script. Imprime só evidência pública.
# Para com erro claro se algum pré-requisito faltar.
# Disparo pelo workflow manual é decisão da proprietária; este script não
# pareia canal, não liga ferramenta de escrita e não gera chave.
param(
    [string]$Modelo = "qwen2.5:7b"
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

Write-Host "== OpenClaw =="
if (-not (Get-Command openclaw -ErrorAction SilentlyContinue)) {
    Write-Host "Instalando OpenClaw..."
    npm install -g openclaw
    if ($LASTEXITCODE -ne 0) { Fail "Falha ao instalar o OpenClaw via npm." }
} else {
    Ok "OpenClaw já instalado, mantendo"
}
Ok "OpenClaw $(openclaw --version)"

Write-Host "== Configuração =="
# Sandbox ligado e modelo local como padrão.
# Se a sintaxe de configuração mudar numa versão nova, o erro aparece aqui, sem efeito colateral.
openclaw config set sandbox.enabled true
if ($LASTEXITCODE -ne 0) { Fail "Não consegui ligar o sandbox. Confira a versão do OpenClaw." }
openclaw config set model.provider ollama
if ($LASTEXITCODE -ne 0) { Fail "Não consegui configurar o provedor local Ollama." }
openclaw config set model.name $Modelo
if ($LASTEXITCODE -ne 0) { Fail "Não consegui configurar o modelo local $Modelo." }
Ok "Sandbox ligado, modelo local $Modelo"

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
Write-Host ""
Write-Host "Próximo passo: ligar um canal (WhatsApp ou Telegram) com pareamento no celular."
