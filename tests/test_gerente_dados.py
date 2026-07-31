"""Testes da implementacao de referencia (scripts/gerente_dados.py).

Roda 100% offline: usa LocalGitHubClient (pasta temporaria no lugar do
GitHub) e LocalN8nClient (lista de workflows em memoria no lugar de uma
instancia n8n real), a mesma dupla usada pelo modo --local da CLI.
"""

import base64
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import gerente_dados as gd  # noqa: E402


WORKFLOWS_EXEMPLO = [
    {"id": "1", "name": "Envio de E-mail de Boas-Vindas", "nodes": [], "connections": {}},
    {"id": "2", "name": "Sincronizacao CRM -> Kanban", "nodes": [], "connections": {}},
]


class TestSlugify(unittest.TestCase):
    def test_remove_acentos_e_espacos(self):
        self.assertEqual(gd.slugify("Sincronização CRM -> Kanban"), "sincronizacao_crm_kanban")

    def test_ja_normalizado(self):
        self.assertEqual(gd.slugify("workflow_1"), "workflow_1")


class TestMontarItensBackup(unittest.TestCase):
    def test_pasta_latest_quando_nao_datado(self):
        pasta, itens = gd.montar_itens_backup(WORKFLOWS_EXEMPLO, dated=False)
        self.assertEqual(pasta, "backups/latest")
        # 2 workflows + 1 manifesto
        self.assertEqual(len(itens), 3)

    def test_pasta_datada(self):
        agora = datetime(2026, 7, 30, 21, 5)
        pasta, itens = gd.montar_itens_backup(WORKFLOWS_EXEMPLO, dated=True, agora=agora)
        self.assertEqual(pasta, "backups/2026-07-30_21h05")
        caminhos = [i["path"] for i in itens]
        self.assertTrue(any("workflows/envio_de_e_mail_de_boas_vindas_1.json" in c for c in caminhos))

    def test_conteudo_base64_decodifica_para_o_workflow_original(self):
        _, itens = gd.montar_itens_backup(WORKFLOWS_EXEMPLO, dated=False)
        item_wf1 = next(i for i in itens if i["path"].endswith("_1.json"))
        decodificado = json.loads(base64.b64decode(item_wf1["content_b64"]))
        self.assertEqual(decodificado["id"], "1")
        self.assertEqual(decodificado["name"], WORKFLOWS_EXEMPLO[0]["name"])


class TestBackupComClientesLocais(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo_dir = Path(self.tmp.name) / "repo"
        self.github = gd.LocalGitHubClient(self.repo_dir)
        self.n8n = gd.LocalN8nClient(WORKFLOWS_EXEMPLO)

    def test_dry_run_nao_escreve_nada_no_repo(self):
        resultado = gd.executar_backup(self.n8n, self.github, dated=False, dry_run=True)
        self.assertTrue(resultado["dryRun"])
        self.assertEqual(resultado["totalArquivos"], 3)
        self.assertFalse(any(self.repo_dir.rglob("*.json")))

    def test_backup_real_escreve_arquivos_no_repo_local(self):
        resultado = gd.executar_backup(self.n8n, self.github, dated=False, dry_run=False)
        self.assertFalse(resultado["dryRun"])
        arquivos_no_disco = list(self.repo_dir.rglob("*.json"))
        self.assertEqual(len(arquivos_no_disco), 3)
        manifest = self.repo_dir / "backups" / "latest" / "manifest.json"
        self.assertTrue(manifest.exists())
        dados_manifest = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(dados_manifest["totalWorkflows"], 2)

    def test_token_invalido_aborta_sem_escrever(self):
        class GitHubTokenInvalido(gd.LocalGitHubClient):
            def validar_token(self):
                return False, ""

        github_ruim = GitHubTokenInvalido(self.repo_dir)
        with self.assertRaises(gd.GerenteDadosError):
            gd.executar_backup(self.n8n, github_ruim, dated=False, dry_run=False)
        self.assertFalse(any(self.repo_dir.rglob("*.json")))


class TestRestoreComClientesLocais(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo_dir = Path(self.tmp.name) / "repo"
        self.github = gd.LocalGitHubClient(self.repo_dir)
        self.n8n = gd.LocalN8nClient(WORKFLOWS_EXEMPLO)
        # Backup real prévio para existir algo em "backups/latest" antes do restore.
        gd.executar_backup(self.n8n, self.github, dated=False, dry_run=False)

    def test_dry_run_lista_arquivos_sem_importar(self):
        resultado = gd.executar_restore(
            self.n8n, self.github, backup_path="backups/latest", restore_type="workflows", dry_run=True
        )
        self.assertTrue(resultado["dryRun"])
        self.assertEqual(len(self.n8n.criados), 0)

    def test_restore_importa_workflows_como_copia_inativa(self):
        resultado = gd.executar_restore(
            self.n8n, self.github, backup_path="backups/latest", restore_type="workflows", dry_run=False
        )
        self.assertFalse(resultado["dryRun"])
        self.assertEqual(len(self.n8n.criados), 2)
        for wf in self.n8n.criados:
            self.assertFalse(wf["active"])
            self.assertIn("(restaurado", wf["name"])

    def test_restore_cria_snapshot_pre_restore_no_repo(self):
        pastas_antes = {p.name for p in (self.repo_dir / "backups").iterdir()}
        gd.executar_restore(
            self.n8n, self.github, backup_path="backups/latest", restore_type="workflows", dry_run=False
        )
        pastas_depois = {p.name for p in (self.repo_dir / "backups").iterdir()}
        novas_pastas = pastas_depois - pastas_antes
        self.assertEqual(len(novas_pastas), 1, "deveria ter criado exatamente 1 pasta de snapshot pre-restore")

    def test_restore_type_credentials_sem_pasta_falha_com_erro_claro(self):
        with self.assertRaises(gd.GerenteDadosError):
            gd.executar_restore(
                self.n8n, self.github, backup_path="backups/latest", restore_type="credentials", dry_run=False
            )

    def test_falha_na_importacao_aciona_rollback_automatico(self):
        chamadas = {"n": 0}
        n8n_original_criar = self.n8n.criar_workflow

        def criar_workflow_com_falha_na_primeira_vez(workflow):
            chamadas["n"] += 1
            if chamadas["n"] == 1:
                raise RuntimeError("falha simulada de importacao")
            return n8n_original_criar(workflow)

        self.n8n.criar_workflow = criar_workflow_com_falha_na_primeira_vez

        with self.assertRaises(gd.GerenteDadosError) as ctx:
            gd.executar_restore(
                self.n8n, self.github, backup_path="backups/latest", restore_type="workflows", dry_run=False
            )
        self.assertIn("Rollback aplicado", str(ctx.exception))


class TestCLI(unittest.TestCase):
    def test_main_local_backup_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflows_path = Path(tmp) / "workflows.json"
            workflows_path.write_text(json.dumps(WORKFLOWS_EXEMPLO), encoding="utf-8")
            out_dir = Path(tmp) / "out"
            repo_dir = Path(tmp) / "repo"

            codigo = gd.main([
                "--action", "backup",
                "--local",
                "--local-workflows", str(workflows_path),
                "--local-repo-dir", str(repo_dir),
                "--dated",
                "--out", str(out_dir),
            ])
            self.assertEqual(codigo, 0)
            relatorios = list(out_dir.glob("relatorio_backup_*.json"))
            self.assertEqual(len(relatorios), 1)
            relatorio = json.loads(relatorios[0].read_text(encoding="utf-8"))
            self.assertEqual(relatorio["totalArquivos"], 3)
            self.assertTrue(any(repo_dir.rglob("manifest.json")))

    def test_main_sem_credenciais_reais_retorna_erro_amigavel(self):
        codigo = gd.main(["--action", "backup"])
        self.assertEqual(codigo, 2)


if __name__ == "__main__":
    unittest.main()
