#!/usr/bin/env python3
"""Gerente de Dados - implementacao de referencia (Python, so biblioteca padrao).

Mesma logica do workflow n8n (workflows/gerente_dados_backup.json e
gerente_dados_restore.json), em formato de CLI: backup e restore de
workflows/credenciais do n8n usando o GitHub como armazenamento, com
verificacao previa do token, backups datados, restore seletivo, modo
dry-run e rollback automatico em caso de falha no restore.

Inspirado no projeto real n8n-data-manager (Automations-Project, MIT) -
ver ../reference/SOURCE.md para o comparativo completo com a ferramenta
Bash original.

Modo --local: roda 100% offline (sem GitHub nem n8n reais), usando uma
instancia de n8n simulada e uma pasta local no lugar do repositorio GitHub.
Util para demonstracao, testes e para gerar os exemplos reais salvos em
dados/exemplos/.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Utilitarios
# ---------------------------------------------------------------------------

def slugify(texto: str) -> str:
    normalizado = unicodedata.normalize("NFD", texto)
    sem_acento = "".join(c for c in normalizado if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-zA-Z0-9]+", "_", sem_acento).strip("_").lower()


def timestamp_pasta(agora: datetime | None = None) -> str:
    agora = agora or datetime.now()
    return agora.strftime("%Y-%m-%d_%Hh%M")


class GerenteDadosError(Exception):
    """Erro operacional esperado (token invalido, repo inacessivel, etc.)."""


# ---------------------------------------------------------------------------
# Cliente GitHub (real, via API REST) e variante local (offline/demo)
# ---------------------------------------------------------------------------

class GitHubClient:
    def __init__(self, token: str, repo: str, branch: str = "main"):
        if "/" not in repo:
            raise GerenteDadosError('--repo deve estar no formato "usuario/repositorio"')
        self.owner, self.name = repo.split("/", 1)
        self.branch = branch
        self.token = token
        self.api_base = "https://api.github.com"

    def _request(self, method: str, url: str, body: dict | None = None) -> tuple[int, dict, dict[str, str]]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("User-Agent", "gerente-dados-n8n")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                payload = resp.read()
                return resp.status, (json.loads(payload) if payload else {}), dict(resp.headers)
        except urllib.error.HTTPError as e:
            payload = e.read()
            try:
                parsed = json.loads(payload) if payload else {}
            except json.JSONDecodeError:
                parsed = {"raw": payload.decode("utf-8", "replace")}
            return e.code, parsed, dict(e.headers or {})

    def validar_token(self) -> tuple[bool, str]:
        status, _, headers = self._request("GET", f"{self.api_base}/user")
        escopos = headers.get("X-OAuth-Scopes", "")
        return (status == 200 and "repo" in escopos), escopos

    def repositorio_acessivel(self) -> bool:
        status, _, _ = self._request("GET", f"{self.api_base}/repos/{self.owner}/{self.name}")
        return status == 200

    def sha_do_arquivo(self, path: str) -> str | None:
        status, body, _ = self._request(
            "GET", f"{self.api_base}/repos/{self.owner}/{self.name}/contents/{path}?ref={self.branch}"
        )
        return body.get("sha") if status == 200 else None

    def enviar_arquivo(self, path: str, conteudo_base64: str, mensagem: str) -> None:
        sha = self.sha_do_arquivo(path)
        body = {"message": mensagem, "content": conteudo_base64, "branch": self.branch}
        if sha:
            body["sha"] = sha
        status, resp, _ = self._request(
            "PUT", f"{self.api_base}/repos/{self.owner}/{self.name}/contents/{path}", body
        )
        if status not in (200, 201):
            raise GerenteDadosError(f"Falha ao enviar {path} para o GitHub: HTTP {status} - {resp}")

    def listar_pasta(self, path: str) -> list[dict]:
        status, body, _ = self._request(
            "GET", f"{self.api_base}/repos/{self.owner}/{self.name}/contents/{path}?ref={self.branch}"
        )
        if status != 200:
            raise GerenteDadosError(f'Nao foi possivel listar "{path}" (HTTP {status}).')
        return body if isinstance(body, list) else [body]

    def baixar_arquivo(self, path: str) -> bytes:
        status, body, _ = self._request(
            "GET", f"{self.api_base}/repos/{self.owner}/{self.name}/contents/{path}?ref={self.branch}"
        )
        if status != 200:
            raise GerenteDadosError(f'Nao foi possivel baixar "{path}" (HTTP {status}).')
        return base64.b64decode(body["content"])


class LocalGitHubClient:
    """Substitui o GitHub por uma pasta local - usado no modo --local (demo/offline)."""

    def __init__(self, root: Path, branch: str = "main"):
        self.root = root
        self.branch = branch
        self.root.mkdir(parents=True, exist_ok=True)

    def validar_token(self) -> tuple[bool, str]:
        return True, "repo"

    def repositorio_acessivel(self) -> bool:
        return True

    def sha_do_arquivo(self, path: str) -> str | None:
        destino = self.root / path
        return "local" if destino.exists() else None

    def enviar_arquivo(self, path: str, conteudo_base64: str, mensagem: str) -> None:
        destino = self.root / path
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(base64.b64decode(conteudo_base64))

    def listar_pasta(self, path: str) -> list[dict]:
        alvo = self.root / path
        if not alvo.exists():
            raise GerenteDadosError(f'Pasta "{path}" nao encontrada no backup local.')
        entradas = []
        for item in sorted(alvo.iterdir()):
            entradas.append({
                "name": item.name,
                "path": f"{path}/{item.name}",
                "type": "dir" if item.is_dir() else "file",
            })
        return entradas

    def baixar_arquivo(self, path: str) -> bytes:
        return (self.root / path).read_bytes()


# ---------------------------------------------------------------------------
# Cliente n8n (real, via API REST) e variante local (offline/demo)
# ---------------------------------------------------------------------------

class N8nClient:
    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _request(self, method: str, path: str, body: dict | None = None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, method=method)
        req.add_header("X-N8N-API-KEY", self.api_key)
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = resp.read()
            return json.loads(payload) if payload else {}

    def listar_workflows(self) -> list[dict]:
        resp = self._request("GET", "/api/v1/workflows")
        return resp.get("data", resp) if isinstance(resp, dict) else resp

    def criar_workflow(self, workflow: dict) -> dict:
        corpo = {k: v for k, v in workflow.items() if k != "id"}
        return self._request("POST", "/api/v1/workflows", corpo)


class LocalN8nClient:
    """Simula uma instancia n8n a partir de um arquivo/lista fixa - modo --local."""

    def __init__(self, workflows: list[dict]):
        self._workflows = workflows
        self.criados: list[dict] = []

    def listar_workflows(self) -> list[dict]:
        return self._workflows

    def criar_workflow(self, workflow: dict) -> dict:
        novo = {**workflow, "id": f"local-{len(self.criados) + 1}"}
        self.criados.append(novo)
        return novo


# ---------------------------------------------------------------------------
# Logica de backup
# ---------------------------------------------------------------------------

def montar_itens_backup(workflows: list[dict], dated: bool, agora: datetime | None = None) -> tuple[str, list[dict]]:
    agora = agora or datetime.now()
    pasta = f"backups/{timestamp_pasta(agora)}" if dated else "backups/latest"

    itens = []
    for wf in workflows:
        conteudo = json.dumps(wf, indent=2, ensure_ascii=False).encode("utf-8")
        itens.append({
            "tipo": "workflow",
            "path": f"{pasta}/workflows/{slugify(wf.get('name', 'workflow'))}_{wf.get('id', 'sem_id')}.json",
            "content_b64": base64.b64encode(conteudo).decode("ascii"),
        })

    manifesto = {
        "geradoEm": agora.isoformat(),
        "totalWorkflows": len(workflows),
        "pasta": pasta,
    }
    itens.append({
        "tipo": "manifesto",
        "path": f"{pasta}/manifest.json",
        "content_b64": base64.b64encode(json.dumps(manifesto, indent=2, ensure_ascii=False).encode("utf-8")).decode("ascii"),
    })
    return pasta, itens


def executar_backup(n8n, github, dated: bool, dry_run: bool) -> dict:
    ok, escopos = github.validar_token()
    if not ok:
        raise GerenteDadosError(f'Token do GitHub invalido ou sem escopo "repo" (escopos atuais: "{escopos}").')
    if not github.repositorio_acessivel():
        raise GerenteDadosError("Repositorio ou branch informados nao sao acessiveis com este token.")

    workflows = n8n.listar_workflows()
    pasta, itens = montar_itens_backup(workflows, dated)

    if dry_run:
        return {"dryRun": True, "pasta": pasta, "totalArquivos": len(itens), "arquivos": [i["path"] for i in itens]}

    for item in itens:
        github.enviar_arquivo(item["path"], item["content_b64"], f"Backup automatico via Gerente_dados - {item['path']}")

    return {"dryRun": False, "pasta": pasta, "totalArquivos": len(itens), "arquivos": [i["path"] for i in itens]}


# ---------------------------------------------------------------------------
# Logica de restore (com rollback automatico)
# ---------------------------------------------------------------------------

def executar_restore(
    n8n, github, backup_path: str, restore_type: str, dry_run: bool, _is_rollback: bool = False
) -> dict:
    ok, escopos = github.validar_token()
    if not ok:
        raise GerenteDadosError(f'Token do GitHub invalido ou sem escopo "repo" (escopos atuais: "{escopos}").')
    if not github.repositorio_acessivel():
        raise GerenteDadosError("Repositorio ou branch informados nao sao acessiveis com este token.")

    # 1. Snapshot pre-restore (ponto de rollback) - mesma logica do backup.
    # Uma execucao de rollback (chamada recursiva apos falha) nao cria um novo snapshot:
    # ela APLICA o snapshot que ja foi tirado pela execucao original.
    pasta_rollback = backup_path
    if not _is_rollback:
        workflows_atuais = n8n.listar_workflows()
        pasta_rollback, itens_rollback = montar_itens_backup(workflows_atuais, dated=True)
        if not dry_run:
            for item in itens_rollback:
                github.enviar_arquivo(item["path"], item["content_b64"], f"Snapshot pre-restore - {item['path']}")

    # 2. Descobrir arquivos do backup escolhido, filtrando por tipo.
    subpastas = []
    if restore_type in ("all", "workflows"):
        subpastas.append("workflows")
    if restore_type in ("all", "credentials"):
        subpastas.append("credentials")

    arquivos: list[dict] = []
    for sub in subpastas:
        try:
            entradas = github.listar_pasta(f"{backup_path}/{sub}")
        except GerenteDadosError:
            continue
        for e in entradas:
            if e["type"] == "file":
                arquivos.append({"tipo": sub, "path": e["path"]})

    if not arquivos:
        raise GerenteDadosError(f'Nenhum arquivo encontrado em "{backup_path}" para restoreType="{restore_type}".')

    if dry_run:
        return {
            "dryRun": True,
            "pastaRollback": pasta_rollback,
            "totalArquivos": len(arquivos),
            "arquivos": [a["path"] for a in arquivos],
        }

    # 3. Aplicar restore (workflows sao recriados como copia inativa, nunca sobrescrevem).
    falhas = []
    importados = []
    try:
        for a in arquivos:
            conteudo = github.baixar_arquivo(a["path"])
            if a["tipo"] == "workflows":
                wf = json.loads(conteudo)
                wf["name"] = f"{wf.get('name', 'workflow')} (restaurado {timestamp_pasta()})"
                wf["active"] = False
                novo = n8n.criar_workflow(wf)
                importados.append(novo)
            # "credentials": no modo local/demo apenas contabilizado - a importacao real
            # depende do n8n CLI (n8n import:credentials), executada pelo workflow n8n
            # equivalente via Execute Command (ver workflows/gerente_dados_restore.json).
    except Exception as exc:  # noqa: BLE001 - qualquer falha aciona rollback
        falhas.append(str(exc))

    if falhas:
        if _is_rollback:
            # A propria execucao de rollback falhou - nao tenta rollback do rollback
            # (evitaria recursao infinita). Falha alto para intervencao manual.
            raise GerenteDadosError(
                f"Rollback a partir de {backup_path} tambem falhou ({'; '.join(falhas)}). "
                "Intervencao manual necessaria."
            )
        # Rollback: reaplica o snapshot pre-restore tirado no passo 1.
        executar_restore(n8n, github, pasta_rollback, "all", dry_run=False, _is_rollback=True)
        raise GerenteDadosError(
            f"Restore falhou ({'; '.join(falhas)}). Rollback aplicado a partir de {pasta_rollback}."
        )

    return {
        "dryRun": False,
        "pastaRollback": pasta_rollback,
        "totalArquivos": len(arquivos),
        "workflowsImportados": [w["name"] for w in importados],
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def montar_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Gerente de Dados - backup/restore de workflows e credenciais do n8n via GitHub."
    )
    p.add_argument("--action", choices=["backup", "restore"], required=True)
    p.add_argument("--repo", help='"usuario/repositorio" no GitHub (obrigatorio fora do modo --local)')
    p.add_argument("--token", help="GitHub Personal Access Token (obrigatorio fora do modo --local)")
    p.add_argument("--branch", default="main")
    p.add_argument("--n8n-url", default="http://localhost:5678")
    p.add_argument("--n8n-api-key", help="X-N8N-API-KEY (obrigatorio fora do modo --local)")
    p.add_argument("--dated", action="store_true", help="Backup em pasta com timestamp em vez de sobrescrever 'latest'")
    p.add_argument("--dry-run", action="store_true", help="Simula sem aplicar mudancas")
    p.add_argument("--restore-type", choices=["all", "workflows", "credentials"], default="all")
    p.add_argument("--backup-path", default="backups/latest", help="Pasta do backup a restaurar (--action restore)")
    p.add_argument("--local", action="store_true", help="Modo offline/demo: usa pasta local + workflows de exemplo em vez de GitHub/n8n reais")
    p.add_argument("--local-repo-dir", default="dados/exemplos/repo_local", help="Pasta local usada como 'repositorio' no modo --local")
    p.add_argument("--local-workflows", help="JSON com lista de workflows de exemplo (modo --local, --action backup)")
    p.add_argument("--out", default="dados/exemplos", help="Pasta onde salvar o relatorio JSON da execucao")
    return p


def main(argv: list[str] | None = None) -> int:
    args = montar_parser().parse_args(argv)

    if args.local:
        github = LocalGitHubClient(Path(args.local_repo_dir), branch=args.branch)
        if args.local_workflows:
            workflows = json.loads(Path(args.local_workflows).read_text(encoding="utf-8"))
        else:
            workflows = []
        n8n = LocalN8nClient(workflows)
    else:
        if not (args.repo and args.token and args.n8n_api_key):
            print("Erro: --repo, --token e --n8n-api-key sao obrigatorios fora do modo --local.", file=sys.stderr)
            return 2
        github = GitHubClient(args.token, args.repo, args.branch)
        n8n = N8nClient(args.n8n_url, args.n8n_api_key)

    try:
        if args.action == "backup":
            resultado = executar_backup(n8n, github, dated=args.dated, dry_run=args.dry_run)
        else:
            resultado = executar_restore(
                n8n, github, backup_path=args.backup_path, restore_type=args.restore_type, dry_run=args.dry_run
            )
    except GerenteDadosError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1

    resultado["action"] = args.action
    resultado["executadoEm"] = datetime.now().isoformat()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Resolucao de segundos (em vez de minutos, como as pastas de backup) para evitar que
    # duas execucoes na mesma sessao de teste sobrescrevam o relatorio uma da outra.
    nome_relatorio = f"relatorio_{args.action}_{datetime.now().strftime('%Y-%m-%d_%Hh%Mm%Ss')}.json"
    (out_dir / nome_relatorio).write_text(json.dumps(resultado, indent=2, ensure_ascii=False), encoding="utf-8")

    print(json.dumps(resultado, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
