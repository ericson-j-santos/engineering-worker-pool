<#
.SYNOPSIS
  One-time, idempotent provisioning of the segregated repair identities
  on the 954 host. Run elevated, on the host only.

  Approved identity mapping (Bi, 2026-12-19):
    signer-954            -> ReqSysSigner    (only reader of the private key)
    builder-954           -> ReqSysBuilder   (exclusive worktree)
    validator-954         -> ReqSysValidator (own checkout, public key only)
    requester-todo-global -> controller/TODO Global process; on the host
                             only the runner account writes the signer inbox

  Phase 1: Ed25519 private key generated inside the host and protected
  with DPAPI (CurrentUser scope of the dedicated signer account). The
  private key and the account passwords are never printed or logged.
  Generated passwords are persisted only as DPAPI (LocalMachine) blobs
  in an administrators-only vault, so a failed run can be resumed
  without resetting a password; an administrative password reset of
  the signer account would destroy access to its DPAPI key blob and
  must never be done in isolation. Phase 2 migrates to ECDSA P-256 in
  the TPM; see the spec in .sdd/specs.

  Residual limits, declared: whoever compromises the signer service
  account can decrypt and copy the private key, and a host
  administrator can reset or impersonate any local account and read
  the credential vault. Protection is account/ACL/DPAPI against the
  other segregated identities and the runner, not against the host
  administrator and not hardware, until the TPM phase.

  Idempotency: existing accounts are validated and kept, an existing
  key blob is never rotated, ACLs are reset to the declared matrix,
  the runtime copy is refreshed atomically and existing scheduled
  tasks are read back and reconciled.
#>
[CmdletBinding()]
param(
    [string]$Root = "C:\ProgramData\ReqSysSigner",
    [string]$SignerUser = "ReqSysSigner",
    [string]$BuilderRoot = "C:\ProgramData\ReqSysBuilder",
    [string]$BuilderUser = "ReqSysBuilder",
    [string]$ValidatorRoot = "C:\ProgramData\ReqSysValidator",
    [string]$ValidatorUser = "ReqSysValidator",
    [string]$VaultRoot = "C:\ProgramData\ReqSysProvisioning",
    # Account that runs the GitHub self-hosted runner service on this
    # host (the only writer of the signer inbox). Find it with:
    #   Get-CimInstance Win32_Service |
    #     Where-Object Name -like 'actions.runner*' |
    #     Select-Object Name, StartName
    [string]$RunnerUser = "",
    [string]$RepoPath = "",
    [string]$PythonExe = "python"
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Security

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "installer_requires_elevation"
}
if (-not $RepoPath) { throw "installer_repo_path_required" }
if (-not $RunnerUser) { throw "installer_runner_user_required" }

# --- Parameter validation: distinct, non-reserved accounts and roots.
$reserved = @("Administrator", "Guest", "DefaultAccount",
              "WDAGUtilityAccount", "SYSTEM", "LocalSystem")
$accountNames = @($SignerUser, $BuilderUser, $ValidatorUser)
if (@($accountNames | Sort-Object -Unique).Count -ne 3) {
    throw "installer_account_names_must_differ"
}
foreach ($name in $accountNames) {
    if ($reserved -contains $name) {
        throw "installer_account_name_reserved:$name"
    }
}
$roots = @($Root, $BuilderRoot, $ValidatorRoot, $VaultRoot)
foreach ($path in $roots) {
    if (-not [IO.Path]::IsPathRooted($path)) {
        throw "installer_root_must_be_absolute:$path"
    }
    if (Test-Path $path) {
        $item = Get-Item $path -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "installer_root_is_reparse_point:$path"
        }
    }
}
for ($i = 0; $i -lt $roots.Count; $i++) {
    for ($j = 0; $j -lt $roots.Count; $j++) {
        if ($i -ne $j -and $roots[$j].StartsWith(
                $roots[$i].TrimEnd("\") + "\",
                [StringComparison]::OrdinalIgnoreCase)) {
            throw "installer_roots_must_not_nest"
        }
    }
}
$pythonCommand = Get-Command $PythonExe -ErrorAction SilentlyContinue
if (-not $pythonCommand) { throw "installer_python_not_found" }
$PythonExe = $pythonCommand.Source

# --- Runner identity: resolved to a SID and rejected when privileged.
# The runner writes the inbox, so it must never be SYSTEM, a group, an
# administrator or one of the segregated accounts.
$AdminsSid = "S-1-5-32-544"
$SystemSid = "S-1-5-18"
try {
    $runnerSid = (New-Object Security.Principal.NTAccount($RunnerUser)).Translate(
        [Security.Principal.SecurityIdentifier]).Value
} catch {
    throw "installer_runner_user_not_found"
}
if ($runnerSid -eq $SystemSid -or $runnerSid -eq "S-1-1-0" -or
    $runnerSid -eq "S-1-5-11" -or $runnerSid -like "S-1-5-32-*") {
    throw "installer_runner_must_be_unprivileged_account"
}
function Get-GroupMemberSids([string]$GroupSid) {
    $sids = @()
    $group = Get-LocalGroup -SID $GroupSid -ErrorAction SilentlyContinue
    if (-not $group) { return $sids }
    foreach ($member in @(Get-LocalGroupMember -Group $group.Name `
            -ErrorAction SilentlyContinue)) {
        if ($member.SID) { $sids += $member.SID.Value }
        if ($member.ObjectClass -eq "Group") {
            $nested = Get-LocalGroup -Name ($member.Name -split "\\")[-1] `
                -ErrorAction SilentlyContinue
            if ($nested) {
                foreach ($sub in @(Get-LocalGroupMember -Group $nested.Name `
                        -ErrorAction SilentlyContinue)) {
                    if ($sub.SID) { $sids += $sub.SID.Value }
                }
            }
        }
    }
    return $sids
}
if ((Get-GroupMemberSids $AdminsSid) -contains $runnerSid) {
    throw "installer_runner_must_not_be_administrator"
}

# --- Validate pre-existing segregated accounts before creating any.
$privilegedGroups = @($AdminsSid, "S-1-5-32-551", "S-1-5-32-547",
                      "S-1-5-32-555")
foreach ($name in $accountNames) {
    $existing = Get-LocalUser -Name $name -ErrorAction SilentlyContinue
    if ($existing) {
        if (-not $existing.Enabled) {
            throw "installer_existing_account_disabled:$name"
        }
        foreach ($groupSid in $privilegedGroups) {
            if ((Get-GroupMemberSids $groupSid) -contains $existing.SID.Value) {
                throw "installer_existing_account_privileged:$name"
            }
        }
        if ($existing.SID.Value -eq $runnerSid) {
            throw "installer_runner_must_be_segregated"
        }
    }
}

# --- ACL helper: fresh ACL from declared SID rules only. No inherited
# or pre-existing rule survives, so broad groups never gain access.
function Rule([string]$Sid, [string]$Rights,
              [string]$Inherit = "ContainerInherit,ObjectInherit") {
    return @{ Sid = $Sid; Rights = $Rights; Inherit = $Inherit }
}
function Set-DeclaredAcl($Entry) {
    New-Item -ItemType Directory -Force -Path $Entry.Path | Out-Null
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true, $false)
    $acl.SetOwner([Security.Principal.SecurityIdentifier]$AdminsSid)
    foreach ($rule in $Entry.Allow) {
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule(
            [Security.Principal.SecurityIdentifier]$rule.Sid, $rule.Rights,
            $rule.Inherit, "None", "Allow")))
    }
    foreach ($rule in $Entry.Deny) {
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule(
            [Security.Principal.SecurityIdentifier]$rule.Sid, $rule.Rights,
            $rule.Inherit, "None", "Deny")))
    }
    Set-Acl -Path $Entry.Path -AclObject $acl
}

# --- Credential vault: administrators + SYSTEM only. Passwords are
# persisted here (DPAPI LocalMachine) immediately after each account
# is created, so any later failure is resumable without a reset.
Set-DeclaredAcl @{ Path = $VaultRoot
    Allow = @((Rule $AdminsSid "FullControl"), (Rule $SystemSid "FullControl"))
    Deny  = @() }
$vaultEntropy = [Text.Encoding]::UTF8.GetBytes("reqsys-provisioning-vault:v1")
function Save-VaultPassword([string]$Name, [string]$Password) {
    $plain = [Text.Encoding]::UTF8.GetBytes($Password)
    $protected = [Security.Cryptography.ProtectedData]::Protect(
        $plain, $vaultEntropy,
        [Security.Cryptography.DataProtectionScope]::LocalMachine)
    [IO.File]::WriteAllBytes((Join-Path $VaultRoot "$Name.dpapi"), $protected)
}
function Read-VaultPassword([string]$Name) {
    $path = Join-Path $VaultRoot "$Name.dpapi"
    if (-not (Test-Path $path)) { return $null }
    $protected = [IO.File]::ReadAllBytes($path)
    $plain = [Security.Cryptography.ProtectedData]::Unprotect(
        $protected, $vaultEntropy,
        [Security.Cryptography.DataProtectionScope]::LocalMachine)
    return [Text.Encoding]::UTF8.GetString($plain)
}

# --- Dedicated accounts. New password -> vault at once; existing
# account -> password recovered from the vault when present.
function New-DedicatedAccount([string]$Name, [string]$Description) {
    $user = Get-LocalUser -Name $Name -ErrorAction SilentlyContinue
    if ($user) { return (Read-VaultPassword $Name) }
    $bytes = New-Object byte[] 48
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $password = [Convert]::ToBase64String($bytes) + "aA1!"
    $secure = ConvertTo-SecureString $password -AsPlainText -Force
    New-LocalUser -Name $Name -Password $secure `
        -PasswordNeverExpires -UserMayNotChangePassword `
        -Description $Description | Out-Null
    Save-VaultPassword $Name $password
    return $password
}
$signerPassword = New-DedicatedAccount $SignerUser "ReqSys repair signer (dedicated)"
$builderPassword = New-DedicatedAccount $BuilderUser "ReqSys repair builder (dedicated)"
$validatorPassword = New-DedicatedAccount $ValidatorUser "ReqSys repair validator (dedicated)"
$SignerSid = (Get-LocalUser -Name $SignerUser).SID.Value
$BuilderSid = (Get-LocalUser -Name $BuilderUser).SID.Value
$ValidatorSid = (Get-LocalUser -Name $ValidatorUser).SID.Value
if (@($SignerSid, $BuilderSid, $ValidatorSid) -contains $runnerSid) {
    throw "installer_runner_must_be_segregated"
}
# Now that the accounts exist, deny them (and the runner) the vault.
Set-DeclaredAcl @{ Path = $VaultRoot
    Allow = @((Rule $AdminsSid "FullControl"), (Rule $SystemSid "FullControl"))
    Deny  = @((Rule $SignerSid "FullControl"), (Rule $BuilderSid "FullControl"),
              (Rule $ValidatorSid "FullControl"), (Rule $runnerSid "FullControl")) }

# --- Signer task registered immediately, before any fallible step, so
# the credential also lives in the Task Scheduler store from the start.
# Existing task is read back and reconciled, never trusted blindly.
$signerAction = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Root\repo\scripts\954\run-signer-task.ps1`""
$existingTask = Get-ScheduledTask -TaskName "ReqSysRepairSigner" `
    -ErrorAction SilentlyContinue
$taskMatches = $false
if ($existingTask) {
    $taskMatches = (
        $existingTask.Principal.UserId -like "*$SignerUser" -and
        @($existingTask.Actions)[0].Arguments -like "*run-signer-task.ps1*")
}
if (-not $taskMatches) {
    if (-not $signerPassword) {
        throw "installer_signer_password_unavailable_do_not_reset_dpapi_key_at_risk"
    }
    Register-ScheduledTask -TaskName "ReqSysRepairSigner" -Force `
        -Action $signerAction -User $SignerUser -Password $signerPassword `
        -RunLevel Limited | Out-Null
}
# The runner account must be able to start (not modify) the signer
# task; the task file ACL controls that. Host proof is still required
# before the reservation (see runbook).
$taskFile = "$env:SystemRoot\System32\Tasks\ReqSysRepairSigner"
if (Test-Path $taskFile) {
    $taskAcl = Get-Acl $taskFile
    $taskAcl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule(
        [Security.Principal.SecurityIdentifier]$runnerSid, "ReadAndExecute",
        "None", "None", "Allow")))
    Set-Acl -Path $taskFile -AclObject $taskAcl
}

# --- Logon rights: deny interactive, remote-interactive and network
# logon; allow batch (scheduled tasks). Verified by re-export.
function Set-SegregatedUserRights([string[]]$Sids) {
    $stamp = [guid]::NewGuid().ToString("N")
    $cfg = Join-Path $env:TEMP "reqsys-userrights-$stamp.inf"
    $db = Join-Path $env:TEMP "reqsys-userrights-$stamp.sdb"
    $rights = @("SeDenyInteractiveLogonRight",
                "SeDenyRemoteInteractiveLogonRight",
                "SeDenyNetworkLogonRight", "SeBatchLogonRight")
    try {
        & secedit /export /cfg $cfg /areas USER_RIGHTS | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "installer_secedit_export_failed" }
        $lines = @(Get-Content $cfg)
        foreach ($right in $rights) {
            $idx = -1
            for ($i = 0; $i -lt $lines.Count; $i++) {
                if ($lines[$i] -match "^\s*$right\s*=") { $idx = $i; break }
            }
            $entries = @()
            if ($idx -ge 0) {
                $entries = @(($lines[$idx] -split "=", 2)[1] -split "," |
                    ForEach-Object { $_.Trim() } | Where-Object { $_ })
            }
            foreach ($sid in $Sids) {
                if ($entries -notcontains "*$sid") { $entries += "*$sid" }
            }
            $line = "$right = " + ($entries -join ",")
            if ($idx -ge 0) {
                $lines[$idx] = $line
            } else {
                $section = -1
                for ($i = 0; $i -lt $lines.Count; $i++) {
                    if ($lines[$i] -match "^\s*\[Privilege Rights\]") {
                        $section = $i; break
                    }
                }
                if ($section -lt 0) {
                    $lines += "[Privilege Rights]"
                    $lines += $line
                } elseif ($section -eq $lines.Count - 1) {
                    $lines += $line
                } else {
                    $lines = @($lines[0..$section]) + $line +
                        @($lines[($section + 1)..($lines.Count - 1)])
                }
            }
        }
        Set-Content -Path $cfg -Value $lines -Encoding Unicode
        & secedit /configure /db $db /cfg $cfg /areas USER_RIGHTS | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "installer_secedit_configure_failed" }
        & secedit /export /cfg $cfg /areas USER_RIGHTS | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "installer_secedit_readback_failed" }
        $readback = Get-Content $cfg -Raw
        foreach ($right in $rights) {
            foreach ($sid in $Sids) {
                if ($readback -notmatch "(?m)^\s*$right\s*=.*\*$sid") {
                    throw "installer_user_right_not_applied:${right}:$sid"
                }
            }
        }
    } finally {
        Remove-Item $cfg, $db -Force -ErrorAction SilentlyContinue
    }
}
Set-SegregatedUserRights @($SignerSid, $BuilderSid, $ValidatorSid)

# --- Declared ACL matrix (by SID). Deny rules make the segregation
# explicit and inspectable.
$script:AclMatrix = @(
    @{ Path = $Root
       Allow = @((Rule $SignerSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"),
                 (Rule $ValidatorSid "ExecuteFile" "None"),
                 (Rule $runnerSid "ExecuteFile" "None"))
       Deny  = @((Rule $BuilderSid "FullControl")) },
    @{ Path = "$Root\keys"
       Allow = @((Rule $SignerSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"))
       Deny  = @((Rule $BuilderSid "FullControl"),
                 (Rule $ValidatorSid "FullControl"),
                 (Rule $runnerSid "FullControl")) },
    @{ Path = "$Root\store"
       Allow = @((Rule $SignerSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"))
       Deny  = @((Rule $BuilderSid "FullControl"),
                 (Rule $ValidatorSid "FullControl"),
                 (Rule $runnerSid "FullControl")) },
    @{ Path = "$Root\dev-isolated"
       Allow = @((Rule $SignerSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"))
       Deny  = @((Rule $BuilderSid "FullControl"),
                 (Rule $ValidatorSid "FullControl"),
                 (Rule $runnerSid "FullControl")) },
    @{ Path = "$Root\dev-isolated\reservations"
       Allow = @((Rule $SignerSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"))
       Deny  = @((Rule $BuilderSid "FullControl"),
                 (Rule $ValidatorSid "FullControl"),
                 (Rule $runnerSid "FullControl")) },
    @{ Path = "$Root\public"
       Allow = @((Rule $SignerSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"),
                 (Rule $ValidatorSid "ReadAndExecute"),
                 (Rule $runnerSid "ReadAndExecute"))
       Deny  = @((Rule $BuilderSid "FullControl")) },
    # Inbox: only the runner account writes new request files (this
    # folder only, so created files grant it nothing by inheritance;
    # as file owner it still holds implicit READ_CONTROL/WRITE_DAC, so
    # the signer must never trust inbox content beyond the typed
    # contract). Only the signer reads and deletes requests.
    @{ Path = "$Root\inbox"
       Allow = @((Rule $SignerSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"),
                 (Rule $runnerSid "Write" "None"))
       Deny  = @((Rule $BuilderSid "FullControl"),
                 (Rule $ValidatorSid "FullControl")) },
    @{ Path = "$Root\outbox"
       Allow = @((Rule $SignerSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"),
                 (Rule $runnerSid "ReadAndExecute"))
       Deny  = @((Rule $BuilderSid "FullControl"),
                 (Rule $ValidatorSid "FullControl")) },
    @{ Path = $BuilderRoot
       Allow = @((Rule $BuilderSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"))
       Deny  = @((Rule $ValidatorSid "FullControl"),
                 (Rule $SignerSid "FullControl"),
                 (Rule $runnerSid "FullControl")) },
    @{ Path = "$BuilderRoot\worktree"
       Allow = @((Rule $BuilderSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"))
       Deny  = @((Rule $ValidatorSid "FullControl"),
                 (Rule $SignerSid "FullControl"),
                 (Rule $runnerSid "FullControl")) },
    @{ Path = $ValidatorRoot
       Allow = @((Rule $ValidatorSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"))
       Deny  = @((Rule $BuilderSid "FullControl"),
                 (Rule $SignerSid "FullControl"),
                 (Rule $runnerSid "FullControl")) },
    @{ Path = "$ValidatorRoot\checkout"
       Allow = @((Rule $ValidatorSid "FullControl"), (Rule $AdminsSid "FullControl"),
                 (Rule $SystemSid "FullControl"))
       Deny  = @((Rule $BuilderSid "FullControl"),
                 (Rule $SignerSid "FullControl"),
                 (Rule $runnerSid "FullControl")) }
)
foreach ($entry in $script:AclMatrix) { Set-DeclaredAcl $entry }
foreach ($dir in @("$BuilderRoot\tmp", "$ValidatorRoot\tmp")) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}

# --- Runtime copy (allowlist only: app + scripts, never .git or
# untracked files), refreshed atomically, plus venv with proof.
$staging = "$Root\repo.new-" + [guid]::NewGuid().ToString("N")
try {
    foreach ($sub in @("app", "scripts")) {
        Copy-Item -Recurse -Force (Join-Path $RepoPath $sub) `
            (Join-Path $staging $sub)
    }
    Get-ChildItem $staging -Recurse -Directory -Filter "__pycache__" |
        Remove-Item -Recurse -Force
    foreach ($required in @("app\signer_host.py", "app\repair_admission.py",
                            "scripts\954\run-signer-task.ps1")) {
        if (-not (Test-Path (Join-Path $staging $required))) {
            throw "installer_runtime_copy_incomplete:$required"
        }
    }
    $previous = "$Root\repo.old-" + [guid]::NewGuid().ToString("N")
    if (Test-Path "$Root\repo") { Move-Item "$Root\repo" $previous }
    Move-Item $staging "$Root\repo"
    if (Test-Path $previous) { Remove-Item $previous -Recurse -Force }
} finally {
    if (Test-Path $staging) { Remove-Item $staging -Recurse -Force }
}
if (-not (Test-Path "$Root\venv\Scripts\python.exe")) {
    & $PythonExe -m venv "$Root\venv"
    if ($LASTEXITCODE -ne 0) { throw "installer_venv_failed" }
}
& "$Root\venv\Scripts\python.exe" -c "import cryptography"
if ($LASTEXITCODE -ne 0) {
    & "$Root\venv\Scripts\python.exe" -m pip install --quiet cryptography
    if ($LASTEXITCODE -ne 0) { throw "installer_pip_failed" }
    & "$Root\venv\Scripts\python.exe" -c "import cryptography"
    if ($LASTEXITCODE -ne 0) { throw "installer_cryptography_unavailable" }
}
foreach ($path in @("$Root\repo", "$Root\venv")) {
    $entry = @{ Path = $path
        Allow = @((Rule $SignerSid "FullControl"),
                  (Rule $AdminsSid "FullControl"),
                  (Rule $SystemSid "FullControl"))
        Deny  = @((Rule $BuilderSid "FullControl"),
                  (Rule $ValidatorSid "FullControl"),
                  (Rule $runnerSid "FullControl")) }
    Set-DeclaredAcl $entry
    $script:AclMatrix += $entry
}

# --- Key generation inside the host, as the signer account. Skipped
# when the blob already exists (never rotates). Waits for the task to
# finish and for both blob and public key to exist.
$blobPath = "$Root\keys\signer.dpapi"
$publicKeyPath = "$Root\public\signer.pub.pem"
foreach ($path in @($blobPath, $publicKeyPath)) {
    if (Test-Path $path) {
        $item = Get-Item $path -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "installer_key_path_is_reparse_point:$path"
        }
    }
}
if (-not (Test-Path $blobPath)) {
    if (-not $signerPassword) {
        throw "installer_signer_password_unavailable_do_not_reset_dpapi_key_at_risk"
    }
    $genScript = Join-Path $Root "generate-key.py"
    $genBody = @'
import ctypes, sys
from ctypes import wintypes
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

root = Path(sys.argv[1])
blob_path = root / "keys" / "signer.dpapi"
if blob_path.exists():
    sys.exit(0)
key = Ed25519PrivateKey.generate()
raw = bytearray(key.private_bytes(serialization.Encoding.Raw,
                        serialization.PrivateFormat.Raw,
                        serialization.NoEncryption()))

class DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_byte))]

def blob(data):
    buf = ctypes.create_string_buffer(bytes(data), len(data))
    return DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))

src = blob(raw)
entropy = blob(b"reqsys-repair-signer-954:v1")
out = DataBlob()
CRYPTPROTECT_UI_FORBIDDEN = 0x1
ok = ctypes.windll.crypt32.CryptProtectData(
    ctypes.byref(src), None, ctypes.byref(entropy), None, None,
    CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out))
for i in range(len(raw)):
    raw[i] = 0
if not ok:
    sys.exit(2)
try:
    blob_path.write_bytes(ctypes.string_at(out.pbData, out.cbData))
finally:
    ctypes.windll.kernel32.LocalFree(out.pbData)
(root / "public" / "signer.pub.pem").write_bytes(key.public_key().public_bytes(
    serialization.Encoding.PEM,
    serialization.PublicFormat.SubjectPublicKeyInfo))
'@
    try {
        $genBody | Set-Content -Encoding utf8 $genScript
        $action = New-ScheduledTaskAction `
            -Execute "$Root\venv\Scripts\python.exe" `
            -Argument "`"$genScript`" `"$Root`""
        Register-ScheduledTask -TaskName "ReqSysRepairSignerKeygen" -Force `
            -Action $action -User $SignerUser -Password $signerPassword `
            -RunLevel Limited | Out-Null
        Start-ScheduledTask -TaskName "ReqSysRepairSignerKeygen"
        $deadline = (Get-Date).AddSeconds(60)
        do {
            Start-Sleep -Seconds 2
            $task = Get-ScheduledTask -TaskName "ReqSysRepairSignerKeygen"
        } while ($task.State -eq "Running" -and (Get-Date) -lt $deadline)
        $info = Get-ScheduledTaskInfo -TaskName "ReqSysRepairSignerKeygen"
        if ($info.LastTaskResult -ne 0) { throw "installer_keygen_failed" }
    } finally {
        Unregister-ScheduledTask -TaskName "ReqSysRepairSignerKeygen" `
            -Confirm:$false -ErrorAction SilentlyContinue
        Remove-Item $genScript -Force -ErrorAction SilentlyContinue
    }
}
if (-not (Test-Path $blobPath)) { throw "installer_keygen_failed" }
if (-not (Test-Path $publicKeyPath)) {
    throw "installer_public_key_missing_regenerate_pair_never_reset_password"
}

# --- Post-install verification (readback): full ACL comparison by SID
# for every matrix path, then runtime probes per identity when its
# password is available (new account or vault). Probes report booleans
# and a nonce only, never file contents.
function Test-DeclaredAcl($Entry) {
    $acl = Get-Acl $Entry.Path
    if (-not $acl.AreAccessRulesProtected) {
        throw "installer_acl_not_protected:$($Entry.Path)"
    }
    $ownerSid = $acl.GetOwner(
        [Security.Principal.SecurityIdentifier]).Value
    if ($ownerSid -ne $AdminsSid) {
        throw "installer_acl_owner_unexpected:$($Entry.Path)"
    }
    $expected = @{}
    foreach ($rule in $Entry.Allow) {
        $expected["Allow|$($rule.Sid)"] =
            [int][Security.AccessControl.FileSystemRights]$rule.Rights
    }
    foreach ($rule in $Entry.Deny) {
        $expected["Deny|$($rule.Sid)"] =
            [int][Security.AccessControl.FileSystemRights]$rule.Rights
    }
    $actual = @{}
    foreach ($rule in @($acl.Access)) {
        if ($rule.IsInherited) {
            throw "installer_acl_inherited_rule:$($Entry.Path)"
        }
        $sid = $rule.IdentityReference.Translate(
            [Security.Principal.SecurityIdentifier]).Value
        $actual["$($rule.AccessControlType)|$sid"] =
            [int]$rule.FileSystemRights
    }
    foreach ($key in $expected.Keys) {
        if (-not $actual.ContainsKey($key) -or
            $actual[$key] -ne $expected[$key]) {
            throw "installer_acl_mismatch:$($Entry.Path):$key"
        }
    }
    foreach ($key in $actual.Keys) {
        if (-not $expected.ContainsKey($key)) {
            throw "installer_acl_unexpected_rule:$($Entry.Path):$key"
        }
    }
}
foreach ($entry in $script:AclMatrix) { Test-DeclaredAcl $entry }

$probeBody = @'
param([string]$ResultPath, [string]$Nonce, [string]$DeniedCsv,
      [string]$AllowedRead, [string]$AllowedWrite)
$denied = @{}
foreach ($path in ($DeniedCsv -split ";")) {
    if (-not $path) { continue }
    try {
        Get-ChildItem $path -ErrorAction Stop | Out-Null
        if (Test-Path $path -PathType Leaf) {
            Get-Content $path -Raw -ErrorAction Stop | Out-Null
        }
        $denied[$path] = $false
    } catch {
        $denied[$path] = $true
    }
}
$allowed = $false
if ($AllowedRead) {
    try {
        $allowed = (Get-Content $AllowedRead -Raw -ErrorAction Stop).Length -gt 0
    } catch { $allowed = $false }
}
$wrote = $false
if ($AllowedWrite) {
    try {
        "probe" | Set-Content -Encoding utf8 $AllowedWrite -ErrorAction Stop
        Remove-Item $AllowedWrite -Force -ErrorAction Stop
        $wrote = $true
    } catch { $wrote = $false }
}
@{ nonce = $Nonce; denied = $denied; allowed_read = $allowed;
   allowed_write = $wrote } |
    ConvertTo-Json | Set-Content -Encoding utf8 $ResultPath
'@
function Invoke-IdentityProbe([string]$TaskName, [string]$User,
                             [string]$Password, [string]$WorkRoot,
                             [string[]]$DeniedPaths, [string]$AllowedRead,
                             [string]$AllowedWrite) {
    $probeScript = Join-Path $WorkRoot "probe.ps1"
    $resultPath = Join-Path $WorkRoot "probe-result.json"
    $nonce = [guid]::NewGuid().ToString("N")
    try {
        $probeBody | Set-Content -Encoding utf8 $probeScript
        Remove-Item $resultPath -Force -ErrorAction SilentlyContinue
        $action = New-ScheduledTaskAction -Execute "powershell.exe" `
            -Argument ("-NoProfile -ExecutionPolicy Bypass " +
                       "-File `"$probeScript`" " +
                       "-ResultPath `"$resultPath`" -Nonce $nonce " +
                       "-DeniedCsv `"$($DeniedPaths -join ';')`" " +
                       "-AllowedRead `"$AllowedRead`" " +
                       "-AllowedWrite `"$AllowedWrite`"")
        Register-ScheduledTask -TaskName $TaskName -Force -Action $action `
            -User $User -Password $Password -RunLevel Limited | Out-Null
        Start-ScheduledTask -TaskName $TaskName
        $deadline = (Get-Date).AddSeconds(60)
        do {
            Start-Sleep -Seconds 2
            $task = Get-ScheduledTask -TaskName $TaskName
        } while ($task.State -eq "Running" -and (Get-Date) -lt $deadline)
        $info = Get-ScheduledTaskInfo -TaskName $TaskName
        if ($info.LastTaskResult -ne 0 -or -not (Test-Path $resultPath)) {
            throw "installer_probe_failed:$User"
        }
    } finally {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false `
            -ErrorAction SilentlyContinue
        Remove-Item $probeScript -Force -ErrorAction SilentlyContinue
    }
    $result = Get-Content $resultPath -Raw | ConvertFrom-Json
    if ($result.nonce -ne $nonce) {
        throw "installer_probe_stale_result:$User"
    }
    foreach ($path in $DeniedPaths) {
        if (-not $result.denied.$path) {
            throw "installer_probe_not_denied:${User}:$path"
        }
    }
    if ($AllowedRead -and -not $result.allowed_read) {
        throw "installer_probe_allowed_read_failed:$User"
    }
    if ($AllowedWrite -and -not $result.allowed_write) {
        throw "installer_probe_allowed_write_failed:$User"
    }
}

# Key-binding proof: as the signer, decrypt, sign a challenge and
# verify against the published public key. Only a boolean leaves.
function Invoke-KeyBindingProbe([string]$Password) {
    $probeScript = Join-Path $Root "binding-probe.py"
    $resultPath = Join-Path $Root "binding-probe-result.json"
    $nonce = [guid]::NewGuid().ToString("N")
    $body = @'
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "repo"))
from app.signer_host import load_private_key, load_public_key

root = Path(sys.argv[1])
nonce = sys.argv[2]
private = load_private_key(root)
public = load_public_key(root)
message = ("reqsys-signer-binding-probe:v1:" + nonce).encode()
public.verify(private.sign(message), message)
Path(sys.argv[3]).write_text(json.dumps(
    {"nonce": nonce, "binding_verified": True}))
'@
    try {
        $body | Set-Content -Encoding utf8 $probeScript
        Remove-Item $resultPath -Force -ErrorAction SilentlyContinue
        $action = New-ScheduledTaskAction `
            -Execute "$Root\venv\Scripts\python.exe" `
            -Argument "`"$probeScript`" `"$Root`" $nonce `"$resultPath`""
        Register-ScheduledTask -TaskName "ReqSysSignerBindingProbe" -Force `
            -Action $action -User $SignerUser -Password $Password `
            -RunLevel Limited | Out-Null
        Start-ScheduledTask -TaskName "ReqSysSignerBindingProbe"
        $deadline = (Get-Date).AddSeconds(60)
        do {
            Start-Sleep -Seconds 2
            $task = Get-ScheduledTask -TaskName "ReqSysSignerBindingProbe"
        } while ($task.State -eq "Running" -and (Get-Date) -lt $deadline)
        $info = Get-ScheduledTaskInfo -TaskName "ReqSysSignerBindingProbe"
        if ($info.LastTaskResult -ne 0 -or -not (Test-Path $resultPath)) {
            throw "installer_key_binding_unproven"
        }
    } finally {
        Unregister-ScheduledTask -TaskName "ReqSysSignerBindingProbe" `
            -Confirm:$false -ErrorAction SilentlyContinue
        Remove-Item $probeScript -Force -ErrorAction SilentlyContinue
    }
    $result = Get-Content $resultPath -Raw | ConvertFrom-Json
    if ($result.nonce -ne $nonce -or -not $result.binding_verified) {
        throw "installer_key_binding_unproven"
    }
}

$modes = @()
if ($builderPassword) {
    Invoke-IdentityProbe "ReqSysBuilderProbe" $BuilderUser $builderPassword `
        $BuilderRoot @($blobPath, "$Root\store", "$Root\dev-isolated",
                       "$Root\inbox", "$Root\outbox", $publicKeyPath,
                       $ValidatorRoot, $VaultRoot) `
        "" "$BuilderRoot\worktree\probe-write.tmp"
    $modes += "builder=runtime_probe"
} else { $modes += "builder=acl_inspection" }
if ($validatorPassword) {
    Invoke-IdentityProbe "ReqSysValidatorProbe" $ValidatorUser `
        $validatorPassword $ValidatorRoot `
        @($blobPath, "$Root\store", "$Root\dev-isolated", "$Root\inbox",
          "$Root\outbox", $BuilderRoot, $VaultRoot) `
        $publicKeyPath "$ValidatorRoot\checkout\probe-write.tmp"
    $modes += "validator=runtime_probe"
} else { $modes += "validator=acl_inspection" }
if ($signerPassword) {
    Invoke-IdentityProbe "ReqSysSignerProbe" $SignerUser $signerPassword `
        $Root @($BuilderRoot, $ValidatorRoot, $VaultRoot) `
        $publicKeyPath "$Root\store\probe-write.tmp"
    Invoke-KeyBindingProbe $signerPassword
    $modes += "signer=runtime_probe+key_binding"
} else { $modes += "signer=acl_inspection" }
$signerPassword = $null
$builderPassword = $null
$validatorPassword = $null

$publicKeySha256 = (Get-FileHash $publicKeyPath -Algorithm SHA256).Hash.ToLower()
Write-Host "identities_provisioned:signer-954=$SignerUser,builder-954=$BuilderUser,validator-954=$ValidatorUser,requester-todo-global=runner:$RunnerUser"
Write-Host "signer_root:$Root"
Write-Host "builder_worktree:$BuilderRoot\worktree"
Write-Host "validator_checkout:$ValidatorRoot\checkout"
Write-Host "public_key:$publicKeyPath"
Write-Host "public_key_sha256:$publicKeySha256"
Write-Host "verification_mode:$($modes -join ',')"
Write-Host "next: label the runner reqsys-signer-954; merge and dispatch need fresh authorization"
