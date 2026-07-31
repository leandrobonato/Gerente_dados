# Fonte / Referência original

Este projeto foi inspirado no template público de descrição de projeto
**n8n Data Manager**, colado pelo usuário no briefing original, que corresponde
ao projeto real e ativamente mantido **n8n-data-manager**
(`Automations-Project/n8n-data-manager`, licença MIT):

- Repositório: https://github.com/Automations-Project/n8n-data-manager
- README original: [`n8n-data-manager_README_original.md`](n8n-data-manager_README_original.md)
  (cópia baixada em 30/07/2026, mantida como material de referência/estudo)

## O que a ferramenta original faz

`n8n-manager.sh` é uma **ferramenta de linha de comando em Bash**, não um
workflow n8n. Ela roda no **host** (fora do n8n), usa `docker exec` para
entrar no container do n8n, chama o **n8n CLI** (`n8n export:workflow`,
`n8n export:credentials`, `n8n import:*`) dentro do container, e usa `git` +
a API REST do GitHub para versionar o resultado num repositório. Principais
recursos: modos interativo e não interativo, backup padrão ou com pasta
datada, restore seletivo (tudo / só workflows / só credenciais), backup
automático pré-restore com rollback em caso de falha, validação prévia do
token do GitHub (validade, escopo `repo`, existência do repositório/branch),
modo `--dry-run`, arquivo de configuração (`~/.config/n8n-manager/config`) e
log colorido com modos verbose/trace.

## O que foi construído neste projeto (adaptação para n8n nativo)

O briefing do usuário pedia explicitamente para **"construir um sistema
semelhante usando o próprio n8n"** — ou seja, não portar o script Bash, e sim
reimplementar o mesmo conceito (backup/restore de workflows e credenciais
para o GitHub, com segurança e transparência) como **workflows n8n nativos**,
substituindo `docker exec` + CLI local por chamadas HTTP à API REST do
próprio n8n e à API REST do GitHub.

| Original (`n8n-manager.sh`, Bash) | Adaptado neste projeto (n8n nativo) |
|---|---|
| Roda no host, fora do n8n | Roda **dentro do n8n**, como workflow agendado |
| Acessa o container via `docker exec` | Usa a **API REST do n8n** (`/api/v1/workflows`) para workflows |
| Exporta credenciais via `n8n export:credentials` (CLI) | Nó **Execute Command** chamando o mesmo `n8n export/import:credentials` — só possível porque o workflow roda no processo/host do próprio n8n (ver limitação na documentação técnica) |
| `git` + `curl` manual para GitHub | Nós **HTTP Request** para a API REST do GitHub (`/repos/{owner}/{repo}/contents/{path}`) |
| Formatação/compressão via `jq`/`gzip` no Bash | Nós **Code** (JavaScript) para formatar, datar pastas e codificar em base64 |
| Notificação: saída colorida no terminal + log em arquivo | Nós **Slack**/**Send Email** + nó de log, no final de cada execução |
| Rollback: reexporta estado atual antes do restore e reaplica se falhar | Mesmo princípio: sub-etapa "Backup Pré-Restore" antes de qualquer alteração + branch condicional de rollback se a importação falhar |
| Validação prévia do token do GitHub | Nó HTTP Request para `GET /user` do GitHub + nó IF checando o cabeçalho `X-OAuth-Scopes` |
| `--dry-run` | Nó IF "Dry run?" que interrompe antes de qualquer chamada que altere dados |
| `--dated` | Nó Code que monta o caminho `backups/AAAA-MM-DD_HHhMM/` quando a opção está ativa |

Créditos ao projeto original pela ideia, pelo conjunto de recursos e pelo
vocabulário de opções (`--dated`, `--dry-run`, `--restore-type`) replicado
nos parâmetros do workflow e do script Python de referência
([`../scripts/gerente_dados.py`](../scripts/gerente_dados.py)).
