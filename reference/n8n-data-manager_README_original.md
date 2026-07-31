# n8n-manager: Backup & Restore for n8n Docker via GitHub

> Cópia de referência do README original do projeto **n8n-data-manager**
> (`Automations-Project/n8n-data-manager`, licença MIT), baixada em
> 30/07/2026 a partir de
> https://github.com/Automations-Project/n8n-data-manager
> Mantida apenas como material de estudo/atribuição — ver [`SOURCE.md`](SOURCE.md).

`n8n-manager` is a command-line tool that streamlines backing up and restoring n8n instances in Docker containers. The tool uses Git and GitHub as a secure storage backend for workflows, credentials, and environment variables.

## Key Capabilities

The tool operates in both interactive and automated modes. According to the documentation, it provides "user-friendly menus" for manual operation while supporting "fully automatable" non-interactive workflows.

Notable features include:

- **Backup variations**: Standard backups that overwrite previous data, or dated backups creating timestamped subdirectories
- **Selective restoration**: Users can restore everything or choose only workflows or credentials
- **Container support**: Works with both Alpine Linux and Ubuntu/Debian-based containers
- **Safety mechanisms**: Automatic pre-restore backups with rollback capability if restoration fails
- **Validation**: GitHub token verification, scope checking, and repository access confirmation before operations proceed

## Requirements

The host machine needs Linux, Docker, Git, curl, and bash. The n8n container must be running and include the n8n CLI tool. GitHub access requires a Personal Access Token with repository scope enabled.

## Setup & Operation

Installation uses a provided script. Configuration can be stored in `~/.config/n8n-manager/config`, though command-line arguments override file settings. Interactive mode guides users through selections, while non-interactive mode accepts arguments like `--action`, `--container`, `--token`, and `--repo`.

The project is actively maintained and licensed under MIT.

---

## Estrutura de arquivos do repositório original (para referência)

```
.github/
.windsurf/workflows/
.gitignore
CHANGELOG.md
install.sh
n8n-manager.sh
readme.md
```

## Opções de CLI documentadas (resumo)

**Obrigatórias (modo não interativo):**
- `--action`: `backup` ou `restore`
- `--container`: nome/ID do container Docker
- `--token`: GitHub Personal Access Token
- `--repo`: `usuario/repositorio`

**Opcionais:**
- `--branch`: branch do GitHub
- `--dated`: cria backup com pasta datada (timestamp)
- `--restore-type`: `all`, `workflows` ou `credentials`
- `--dry-run`: simula sem aplicar mudanças
- `--verbose`, `--trace`: modos de debug
- `--log-file`: caminho do log de auditoria
- `--config`: arquivo de configuração customizado

## Exemplos de uso documentados

```bash
# Modo interativo
n8n-manager.sh

# Backup não interativo, com pasta datada
n8n-manager.sh --action backup --container my-n8n \
  --token "ghp_YourToken" --repo "user/backup" --dated

# Restore seletivo (só workflows)
n8n-manager.sh --action restore --container my-n8n \
  --token "ghp_YourToken" --repo "user/backup" \
  --restore-type workflows
```
