# Runs under the dedicated signer account (scheduled task ReqSysRepairSigner).
# Consumes typed requests from the inbox, signs via app/signer_host.py and
# writes only public evidence to the outbox. Never prints key material.
$ErrorActionPreference = "Stop"
$Root = "C:\ProgramData\ReqSysSigner"
$Repo = Join-Path $Root "repo"
$Python = Join-Path $Root "venv\Scripts\python.exe"

foreach ($file in Get-ChildItem "$Root\inbox\*.json" -ErrorAction SilentlyContinue) {
    $name = $file.BaseName
    $evidence = "$Root\outbox\$name.evidence.json"
    $blocked = "$Root\outbox\$name.blocked.txt"
    if ((Test-Path $evidence) -or (Test-Path $blocked)) { continue }
    try {
        $raw = Get-Content $file.FullName -Raw | ConvertFrom-Json
        $ttl = [int]$raw.ttl_seconds
        $raw.PSObject.Properties.Remove("ttl_seconds")
        $inputs = Join-Path $Root "inbox\$name.inputs.json"
        $raw | ConvertTo-Json | Set-Content -Encoding utf8 $inputs
        Push-Location $Repo
        try {
            & $Python -m app.signer_host --request-json $inputs `
                --evidence-out $evidence --root $Root --ttl-seconds $ttl
            if ($LASTEXITCODE -ne 0) { throw "signer_blocked" }
        } finally { Pop-Location }
    } catch {
        "signer_blocked" | Set-Content -Encoding utf8 $blocked
    } finally {
        Remove-Item $file.FullName -Force -ErrorAction SilentlyContinue
        Remove-Item (Join-Path $Root "inbox\$name.inputs.json") -Force -ErrorAction SilentlyContinue
    }
}
