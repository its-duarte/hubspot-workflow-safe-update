#!/usr/bin/env python3
"""Altera Custom Codes de um workflow do HubSpot com simulação, backup e conferência.

Entradas: ID do workflow, plano em JSON e, para gravar, a opção --apply.
Saídas:   diferença do código e, ao gravar, o caminho do backup e a nova revisão.
APIs:     GET e PUT em /automation/v4/flows/{flowId}.
Erros:    para antes de gravar se o workflow não for exatamente o esperado.
          Se a conferência final falhar, informa onde está o backup.
"""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

API = "https://api.hubapi.com"
READ_ONLY_FIELDS = ("createdAt", "updatedAt")
VOLATILE_FIELDS = (*READ_ONLY_FIELDS, "revisionId")


class SafeUpdateError(Exception):
    """Erro esperado, com uma mensagem segura para exibir."""


class HubSpotClient:
    def __init__(self, token: str, opener: Callable[..., Any] = urllib.request.urlopen) -> None:
        self._token = token
        self._opener = opener

    def _request(self, method: str, flow_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{API}/automation/v4/flows/{flow_id}",
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        try:
            with self._opener(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise SafeUpdateError(f"{method} retornou HTTP {error.code}") from None
        except (OSError, ValueError):
            raise SafeUpdateError(
                f"{method} falhou sem uma resposta válida; leia o workflow antes de tentar de novo"
            ) from None

    def get(self, flow_id: str) -> dict[str, Any]:
        return self._request("GET", flow_id)

    def put(self, flow_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", flow_id, body)


def validate_plan(plan: Any) -> None:
    if not isinstance(plan, dict):
        raise SafeUpdateError("O plano precisa ser um objeto JSON")
    for field in ("expected_name", "expected_revision"):
        if not isinstance(plan.get(field), str) or not plan[field]:
            raise SafeUpdateError(f"O plano precisa de {field}")
    changes = plan.get("changes")
    if not isinstance(changes, list) or not changes:
        raise SafeUpdateError("O plano precisa de pelo menos uma alteração")
    for change in changes:
        valid = isinstance(change, dict) and all(isinstance(change.get(k), str) for k in ("action_id", "old", "new"))
        if not valid or not change["old"] or change["old"] == change["new"]:
            raise SafeUpdateError("Cada alteração precisa de action_id, old e new, com textos diferentes")


def check_target(flow: dict[str, Any], plan: dict[str, Any]) -> None:
    if flow.get("name") != plan["expected_name"]:
        raise SafeUpdateError("O nome do workflow é diferente do esperado")
    if str(flow.get("revisionId")) != plan["expected_revision"]:
        raise SafeUpdateError("A revisão do workflow é diferente da esperada")


def apply_changes(flow: dict[str, Any], changes: list[dict[str, str]]) -> dict[str, Any]:
    """Retorna uma cópia alterada. Cada texto antigo precisa aparecer uma única vez."""
    updated = copy.deepcopy(flow)
    for change in changes:
        matches = [a for a in updated.get("actions", []) if a.get("actionId") == change["action_id"]]
        if len(matches) != 1 or matches[0].get("type") != "CUSTOM_CODE":
            raise SafeUpdateError(f"A ação {change['action_id']} não é um único Custom Code")
        source = matches[0].get("sourceCode", "")
        count = source.count(change["old"])
        if count != 1:
            raise SafeUpdateError(f"Ação {change['action_id']}: o texto antigo aparece {count} vezes; esperado: 1")
        matches[0]["sourceCode"] = source.replace(change["old"], change["new"])
    return updated


def render_diff(before: dict[str, Any], after: dict[str, Any]) -> str:
    blocks = []
    for old, new in zip(before["actions"], after["actions"]):
        if old != new:
            action = f"action-{old['actionId']}"
            blocks.extend(difflib.unified_diff(
                old["sourceCode"].splitlines(), new["sourceCode"].splitlines(),
                f"{action}/atual", f"{action}/novo", lineterm="",
            ))
    return "\n".join(blocks)


def without(flow: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {key: value for key, value in flow.items() if key not in fields}


def save_backup(flow: dict[str, Any], flow_id: str, directory: Path) -> Path:
    """Cria um arquivo novo, que só o usuário atual pode ler. Nunca substitui um backup."""
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = directory / f"flow-{flow_id}-{stamp}.json"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(flow, file, ensure_ascii=False, indent=2)
    return path


def run(
    client: Any,
    flow_id: str,
    plan: dict[str, Any],
    apply: bool = False,
    backup_dir: Path = Path("backups"),
    output: Callable[[str], None] = print,
) -> dict[str, Any]:
    if not (flow_id.isascii() and flow_id.isdigit()):
        raise SafeUpdateError("O ID do workflow deve ter apenas números")
    validate_plan(plan)

    current = client.get(flow_id)
    check_target(current, plan)
    expected = apply_changes(current, plan["changes"])
    output(render_diff(current, expected))
    if not apply:
        output("Simulação concluída. Nada foi alterado.")
        return {"applied": False}

    backup = save_backup(current, flow_id, backup_dir)
    output(f"Backup: {backup}")
    if client.get(flow_id) != current:
        raise SafeUpdateError("O workflow mudou durante a execução; nada foi gravado")

    try:
        client.put(flow_id, without(expected, READ_ONLY_FIELDS))
        saved = client.get(flow_id)
    except SafeUpdateError as error:
        raise SafeUpdateError(f"{error}. Resultado incerto; confira o workflow. Backup: {backup}") from None

    if without(saved, VOLATILE_FIELDS) != without(expected, VOLATILE_FIELDS):
        raise SafeUpdateError(f"O resultado gravado é diferente do esperado. Backup: {backup}")
    if saved.get("revisionId") == current.get("revisionId"):
        raise SafeUpdateError(f"A revisão não mudou depois da gravação. Backup: {backup}")

    output(f"Alteração conferida. Nova revisão: {saved['revisionId']}")
    return {"applied": True, "revision": saved["revisionId"], "backup": backup}


def main() -> int:
    parser = argparse.ArgumentParser(description="Altera Custom Codes de um workflow com segurança.")
    parser.add_argument("--flow-id", required=True)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--apply", action="store_true", help="grava a alteração; sem esta opção, só simula")
    args = parser.parse_args()
    try:
        token = os.environ.get("HUBSPOT_TOKEN", "")
        if not token:
            raise SafeUpdateError("Defina a variável de ambiente HUBSPOT_TOKEN")
        try:
            plan = json.loads(args.plan.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise SafeUpdateError("Não foi possível ler o plano em JSON") from None
        run(HubSpotClient(token), args.flow_id, plan, args.apply)
    except (SafeUpdateError, OSError) as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
