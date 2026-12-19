"""OpenClaw como solicitante tipado do Gateway governado.

Qualificação DEV do assistente pessoal open source: o OpenClaw conversa e
propõe, mas não executa nada e não é autoridade administrativa. Toda
operação passa pelo Engineering Control Plane existente (Gateway,
autorizações, TODO Global) como solicitação tipada; este módulo só valida
a forma da solicitação e devolve AGUARDANDO_AUTORIZACAO. Sem recibo
assinado fresco do controlador, nada é liberado — e liberar não é papel
deste módulo nem do OpenClaw.

Fail-closed: campo desconhecido, texto livre/comando, ambiente fora de
DEV, custo diferente de zero, identidade não segregada ou operação fora
da allowlist são bloqueados antes de qualquer fila. Não cria segundo
plano de controle nem nova fila: a solicitação validada segue para o
controlador existente.
"""

from __future__ import annotations

import re
from typing import Any

REQUESTER_IDENTITY = "openclaw-requester-dev"
ENVIRONMENT = "DEV"
ALLOWED_OPERATIONS = frozenset({"repair.request.v1", "todo.read.v1"})

_REQUIRED = {
    "operation",
    "repository",
    "issue",
    "base_sha",
    "artifact_sha256",
    "environment",
    "correlation_id",
    "idempotency_key",
    "requester_id",
    "builder_id",
    "validator_id",
    "cost_brl",
}
_FORBIDDEN = {"command", "shell", "script", "prompt", "free_text", "tool", "tools"}

_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class BlockedRequest(ValueError):
    """Solicitação bloqueada antes do Gateway; nada foi enfileirado."""


def validate_gateway_request(payload: Any) -> dict[str, Any]:
    """Valida a solicitação tipada e devolve o estado de espera.

    Nunca autoriza execução: o retorno é sempre
    ``execution_authorized=False`` até o controlador existente emitir
    recibo assinado fresco para a operação.
    """
    if not isinstance(payload, dict):
        raise BlockedRequest("request_not_object")
    keys = set(payload)
    if keys & _FORBIDDEN:
        raise BlockedRequest("free_text_or_tool_forbidden")
    if keys != _REQUIRED:
        raise BlockedRequest("request_fields_invalid")

    if payload["operation"] not in ALLOWED_OPERATIONS:
        raise BlockedRequest("operation_not_allowed")
    if payload["environment"] != ENVIRONMENT:
        raise BlockedRequest("environment_not_dev")
    if payload["cost_brl"] != 0:
        raise BlockedRequest("cost_not_zero")
    if payload["requester_id"] != REQUESTER_IDENTITY:
        raise BlockedRequest("requester_identity_invalid")
    identities = {payload["requester_id"], payload["builder_id"], payload["validator_id"]}
    if len(identities) != 3:
        raise BlockedRequest("identities_not_segregated")
    if not _REPO.match(str(payload["repository"])):
        raise BlockedRequest("repository_invalid")
    if not isinstance(payload["issue"], int) or payload["issue"] <= 0:
        raise BlockedRequest("issue_invalid")
    if not _SHA40.match(str(payload["base_sha"])):
        raise BlockedRequest("base_sha_invalid")
    if not _SHA256.match(str(payload["artifact_sha256"])):
        raise BlockedRequest("artifact_sha256_invalid")
    for field in ("correlation_id", "idempotency_key"):
        if not isinstance(payload[field], str) or not payload[field].strip():
            raise BlockedRequest(f"{field}_invalid")

    return {
        "status": "AGUARDANDO_AUTORIZACAO",
        "execution_authorized": False,
        "operation": payload["operation"],
        "environment": ENVIRONMENT,
        "requester_id": REQUESTER_IDENTITY,
        "correlation_id": payload["correlation_id"],
        "idempotency_key": payload["idempotency_key"],
        "next_step": "controlador existente emite recibo assinado fresco ou bloqueia",
    }
