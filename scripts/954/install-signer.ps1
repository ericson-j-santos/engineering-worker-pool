<#
.SYNOPSIS
  One-time, idempotent installer for the repair signer on the 954 host.
  Run elevated, on the host only. Phase 1: Ed25519 private key generated
  inside the host and protected with DPAPI (CurrentUser scope of the
  dedicated signer account). The private key and the account password are
  never printed, logged or written outside the DPAPI blob. Phase 2
  migrates to ECDSA P-256 in the TPM; see the spec in .sdd/specs.

  Residual limit, declared: whoever compromises the signer service
  account can decrypt and copy the private key. Protection is
  account/ACL/DPAPI, not hardware, until the TPM phase.
#>
[CmdletBinding()]
param(
    [string]$Root = "C:\ProgramData\ReqSysSigner",
    [string]$SignerUser = "ReqSysSigner",
    [string]$RepoPath = "",
    [string]$PythonExe = "python"
)
$ErrorActionPreference = "Stop"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "installer_requires_elevation"
}
if (-not $RepoPath) { throw "installer_repo_path_required" }

# 1. Dedicated local account; random password, never printed or stored.
$user = Get-LocalUser -Name $SignerUser -ErrorAction SilentlyContinue
$password = $null
if (-not $user) {
    $bytes = New-Object byte[] 48
    [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    $password = [Convert]::ToBase64String($bytes)
    $secure = ConvertTo-SecureString $password -AsPlainText -Force
    New-LocalUser -Name $SignerUser -Password $secure `
        -PasswordNeverExpires -UserMayNotChangePassword `
        -Description "ReqSys repair signer (dedicated)" | Out-Null
    $user = Get-LocalUser -Name $SignerUser
}

# 2. Directories outside any repository, ACL: signer full, admins full,
#    runner account write-only on inbox and read-only on outbox/public.
foreach ($dir in @($Root, "$Root\keys", "$Root\store", "$Root\public",
                   "$Root\inbox", "$Root\outbox")) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}
function Set-SignerAcl([string]$Path, [string]$RunnerRights) {
    $acl = Get-Acl $Path
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($rule in @(
        @{ Id = $SignerUser; Rights = "FullControl" },
        @{ Id = "BUILTIN\Administrators"; Rights = "FullControl" },
        @{ Id = "NT AUTHORITY\SYSTEM"; Rights = "FullControl" })) {
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule(
            $rule.Id, $rule.Rights, "ContainerInherit,ObjectInherit", "None", "Allow")))
    }
    if ($RunnerRights) {
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule(
            "BUILTIN\Users", $RunnerRights, "ContainerInherit,ObjectInherit", "None", "Allow")))
    }
    Set-Acl -Path $Path -AclObject $acl
}
Set-SignerAcl $Root $null
Set-SignerAcl "$Root\keys" $null
Set-SignerAcl "$Root\store" $null
Set-SignerAcl "$Root\public" "ReadAndExecute"
Set-SignerAcl "$Root\inbox" "Write"
Set-SignerAcl "$Root\outbox" "ReadAndExecute"

# 3. Runtime copy + venv for the signer account.
if (-not (Test-Path "$Root\repo\app\signer_host.py")) {
    Copy-Item -Recurse -Force $RepoPath "$Root\repo"
}
if (-not (Test-Path "$Root\venv\Scripts\python.exe")) {
    & $PythonExe -m venv "$Root\venv"
    & "$Root\venv\Scripts\python.exe" -m pip install --quiet cryptography
}

# 4. Key generation inside the host, as the signer account, via a one-shot
#    scheduled task. Skipped when the blob already exists (idempotent).
#    The generator writes only the DPAPI blob and the public key.
$genScript = Join-Path $Root "generate-key.py"
@'
import ctypes, sys
from ctypes import wintypes
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

root = Path(r"C:\ProgramData\ReqSysSigner")
blob_path = root / "keys" / "signer.dpapi"
if blob_path.exists():
    sys.exit(0)
key = Ed25519PrivateKey.generate()
raw = key.private_bytes(serialization.Encoding.Raw,
                        serialization.PrivateFormat.Raw,
                        serialization.NoEncryption())

class DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_byte))]

def blob(data):
    buf = ctypes.create_string_buffer(data, len(data))
    return DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))

src = blob(raw)
entropy = blob(b"reqsys-repair-signer-954:v1")
out = DataBlob()
ok = ctypes.windll.crypt32.CryptProtectData(
    ctypes.byref(src), None, ctypes.byref(entropy), None, None, 0,
    ctypes.byref(out))
if not ok:
    sys.exit(2)
try:
    blob_path.write_bytes(ctypes.string_at(out.pbData, out.cbData))
finally:
    ctypes.windll.kernel32.LocalFree(out.pbData)
(root / "public" / "signer.pub.pem").write_bytes(key.public_key().public_bytes(
    serialization.Encoding.PEM,
    serialization.PublicFormat.SubjectPublicKeyInfo))
'@ | Set-Content -Encoding utf8 $genScript

# 5. Scheduled tasks under the signer account: key generation once,
#    signer invocation on demand from the workflow.
$action = New-ScheduledTaskAction -Execute "$Root\venv\Scripts\python.exe" `
    -Argument "`"$genScript`""
if ($password) {
    Register-ScheduledTask -TaskName "ReqSysRepairSignerKeygen" -Force `
        -Action $action -User $SignerUser -Password $password `
        -RunLevel Limited | Out-Null
    Start-ScheduledTask -TaskName "ReqSysRepairSignerKeygen"
    Start-Sleep -Seconds 5
    Unregister-ScheduledTask -TaskName "ReqSysRepairSignerKeygen" -Confirm:$false
}
$signerAction = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Root\repo\scripts\954\run-signer-task.ps1`""
$existing = Get-ScheduledTask -TaskName "ReqSysRepairSigner" -ErrorAction SilentlyContinue
if (-not $existing) {
    if (-not $password) {
        throw "installer_signer_password_unavailable_rerun_after_account_reset"
    }
    Register-ScheduledTask -TaskName "ReqSysRepairSigner" `
        -Action $signerAction -User $SignerUser -Password $password `
        -RunLevel Limited | Out-Null
}
$password = $null
Remove-Item $genScript -Force -ErrorAction SilentlyContinue

Write-Host "signer_installed:$Root"
Write-Host "public_key:$Root\public\signer.pub.pem"
Write-Host "next: label the runner reqsys-signer-954 and dispatch repair-signer-954"
