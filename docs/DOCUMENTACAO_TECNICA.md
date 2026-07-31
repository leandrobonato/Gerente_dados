# Documentação Técnica — Gerente de Dados (Backup/Restore n8n ↔ GitHub)

## 1. Visão geral

O projeto tem duas implementações equivalentes da mesma lógica:

- **`workflows/gerente_dados_backup.json`** e **`workflows/gerente_dados_restore.json`** — workflows n8n (produção/automação).
- **`scripts/gerente_dados.py`** — implementação de referência em Python (stdlib apenas), usada para testes automatizados e para gerar os exemplos reais em `dados/exemplos/`.

Ambos implementam o mesmo fluxo: **validar token → verificar repositório → listar workflows/credenciais → formatar e enviar ao GitHub** (backup), e **snapshot de segurança → baixar do GitHub → (dry-run ou aplicar) → importar no n8n → rollback automático se algo falhar** (restore). Ver [`../reference/SOURCE.md`](../reference/SOURCE.md) para o comparativo completo com a ferramenta Bash original que inspirou o projeto (`n8n-data-manager`).

## 2. Workflow de backup — nó a nó

Arquivo: [`../workflows/gerente_dados_backup.json`](../workflows/gerente_dados_backup.json) (22 nós).

| Nó | Tipo | Função |
|---|---|---|
| **Agendamento Diario (2h)** / **Executar Manualmente** | Schedule Trigger / Manual Trigger | Dispara a rotina diariamente às 2h, ou sob demanda |
| **Configuracao** | Set | Define `repoOwner`, `repoName`, `branch`, `dated`, `n8nApiUrl`, `githubApiBase` |
| **Validar Token GitHub** | HTTP Request | `GET /user` com o PAT — pré-checagem antes de qualquer operação |
| **Token Valido e Com Escopo repo?** | IF | Confere `statusCode === 200` e cabeçalho `X-OAuth-Scopes` contém `repo` |
| **Alertar Falha de Validacao** → **Backup Abortado** | Slack → NoOp | Caminho de erro: notifica e encerra sem tocar em nada |
| **Verificar Repositorio** / **Repositorio Acessivel?** | HTTP Request / IF | `GET /repos/{owner}/{repo}` — confirma existência/permissão antes de prosseguir |
| **Listar Workflows n8n** | HTTP Request | `GET {n8nApiUrl}/api/v1/workflows` (API REST nativa do n8n) |
| **Preparar Itens de Backup** | Code | Monta 1 item por workflow (`path` + `content` em base64) + 1 manifesto, decidindo a pasta (`backups/latest` ou `backups/<timestamp>` se `dated=true`) |
| **Exportar Credenciais (n8n CLI)** | Execute Command | `n8n export:credentials --backup --output=/tmp/...` |
| **Ler Arquivo de Credenciais** → **Montar Item de Credenciais** | Read/Write File → Code | Lê o arquivo exportado e monta o item `credentials/credentials.json` em base64 |
| **Unir Arquivos do Backup** | Merge | Junta os itens de workflows + o item de credenciais numa lista única |
| **Para Cada Arquivo** | Split In Batches | Itera item a item (evita um payload gigante numa única chamada) |
| **Buscar SHA Atual no GitHub** | HTTP Request | `GET /repos/{owner}/{repo}/contents/{path}` — necessário para *atualizar* um arquivo existente na API do GitHub |
| **Definir SHA (Criar ou Atualizar)** | Code | Extrai o `sha` se o arquivo já existir; senão segue sem ele (a API cria o arquivo) |
| **Enviar Arquivo para GitHub** | HTTP Request | `PUT /repos/{owner}/{repo}/contents/{path}` com `{ message, content, branch, sha? }` |
| **Montar Resumo do Backup** → **Notificar Sucesso (Slack)** / **(Email, opcional)** | Code → Slack / Email | Relatório final: repositório, branch, total de arquivos, timestamp |

## 3. Workflow de restore — nó a nó

Arquivo: [`../workflows/gerente_dados_restore.json`](../workflows/gerente_dados_restore.json) (24 nós).

| Nó | Tipo | Função |
|---|---|---|
| **Executar Restore Manualmente** | Manual Trigger | Restore é sempre disparado manualmente (nunca agendado) |
| **Parametros do Restore** | Set | `repoOwner`, `repoName`, `branch`, `backupPath`, `restoreType` (`all`/`workflows`/`credentials`), `dryRun` (padrão `true`) |
| **Validar Token GitHub** / **Token Valido...?** | HTTP Request / IF | Mesma pré-checagem do backup |
| **Backup Pre-Restore (Ponto de Rollback)** | Execute Workflow | Chama o **próprio workflow de backup** para capturar o estado atual do n8n *antes* de qualquer alteração — é o snapshot usado pelo rollback se algo der errado |
| **Listar Arquivos do Backup** → **Selecionar Subpastas por Tipo** → **Listar Arquivos da Subpasta** → **Consolidar Lista de Arquivos** | HTTP Request → Code → HTTP Request → Code | A API "contents" do GitHub só lista 1 nível por chamada — por isso a subpasta (`workflows/`, `credentials/`, conforme `restoreType`) precisa de uma segunda chamada para listar os arquivos de fato |
| **Dry Run?** | IF | Se `dryRun=true`, desvia para **Simular Restore (Dry Run)** (só relata o que seria feito) sem baixar/aplicar nada |
| **Baixar Conteudo do Arquivo** | HTTP Request | Baixa o conteúdo real de cada arquivo (`download_url` do GitHub) |
| **E Workflow ou Credencial?** | IF | Roteia por tipo de arquivo |
| **Importar Workflow (como novo)** | HTTP Request | `POST {n8nApiUrl}/api/v1/workflows` — **por segurança, nunca sobrescreve** um workflow existente: cria sempre uma cópia **inativa**, com sufixo `(restaurado ...)` no nome |
| **Gravar Credenciais Temporarias** → **Importar Credenciais (n8n CLI)** | Read/Write File → Execute Command | Grava o JSON decodificado em disco e chama `n8n import:credentials --input=...` |
| **Unir Resultados do Restore** → **Verificar Falhas** | Merge → Code | Consolida os resultados de todas as importações e verifica se alguma retornou erro (via `continueOnFail`) |
| **Houve Falha no Restore?** | IF | Decide entre sucesso e rollback |
| **Rollback: Reaplicar Snapshot Pre-Restore** | Execute Workflow | Chama **este mesmo workflow de restore**, apontando `backupPath` para o snapshot criado no início da execução — reverte o n8n ao estado anterior |
| **Alertar Falha e Rollback** / **Notificar Sucesso do Restore** | Slack | Notificação final |

### Por que o restore nunca sobrescreve um workflow ativo

A ferramenta original (`n8n-manager.sh`) sobrescreve o workflow existente diretamente. Neste projeto, o restore por padrão **sempre cria uma cópia nova e inativa** (nome com sufixo `(restaurado <timestamp>)`), para que humano revise e ative manualmente. É uma escolha deliberada de segurança adicional: evita que um restore acidental substitua silenciosamente um workflow em produção. Para sobrescrever de fato, troque o nó **Importar Workflow (como novo)** por um `PUT /api/v1/workflows/{id}` usando o `id` original do workflow (presente no JSON baixado).

## 4. Contrato da API do GitHub usado

| Operação | Endpoint | Observações |
|---|---|---|
| Validar token | `GET /user` | Cabeçalho de resposta `X-OAuth-Scopes` deve conter `repo` |
| Verificar repositório | `GET /repos/{owner}/{repo}` | 404 = repositório inexistente ou sem permissão |
| Ler arquivo/pasta | `GET /repos/{owner}/{repo}/contents/{path}?ref={branch}` | Pasta → array de entradas (`type: "file"|"dir"`); arquivo → objeto com `content` (base64) e `sha` |
| Criar/atualizar arquivo | `PUT /repos/{owner}/{repo}/contents/{path}` | Body: `{ message, content (base64), branch, sha? }` — `sha` obrigatório apenas para *atualizar* um arquivo já existente |

Autenticação: **Personal Access Token clássico com escopo `repo`** (ou fine-grained token com permissão de leitura/escrita em Contents), enviado como `Authorization: Bearer <token>`.

## 5. Contrato da API do n8n usado

| Operação | Endpoint | Observações |
|---|---|---|
| Listar workflows | `GET /api/v1/workflows` | Requer header `X-N8N-API-KEY` (gerada em *Settings → API* no n8n) |
| Criar workflow | `POST /api/v1/workflows` | Body = JSON do workflow (sem o campo `id`) |

**Limitação conhecida:** a API REST pública do n8n **não expõe credenciais decriptadas** (por design de segurança). Por isso, a exportação/importação de credenciais usa o **n8n CLI** (`n8n export:credentials` / `n8n import:credentials`) via nó **Execute Command** — o que só funciona quando o workflow roda no mesmo processo/host/container do n8n (auto-hospedado). Em **n8n Cloud**, esse passo falha (tratado com `continueOnFail`) e o backup segue apenas com os workflows; o restore de credenciais não é possível nesse cenário.

**Paginação:** `GET /api/v1/workflows` pagina resultados grandes via `nextCursor`. O workflow atual busca apenas a primeira página — para instâncias com muitos workflows, adicione um laço de paginação (mesmo padrão do **Split In Batches** já usado no backup).

## 6. Credenciais necessárias no n8n (ao importar os workflows)

| Nome sugerido | Tipo | Usado em |
|---|---|---|
| `GitHub PAT (Header Auth)` | Header Auth (`Authorization: Bearer <token>`) | Todos os nós HTTP Request que falam com a API do GitHub |
| `n8n API Key (Header Auth)` | Header Auth (`X-N8N-API-KEY: <chave>`) | Nós que falam com a própria API REST do n8n |
| Credencial Slack | Slack API (OAuth2) | Nós de notificação |
| Credencial SMTP (opcional) | Email (SMTP) | Nó de notificação por e-mail (desligado por padrão) |

Após importar os workflows no n8n, é necessário: (1) recriar essas credenciais e vinculá-las aos nós (os workflows chegam com IDs de credencial placeholder), (2) editar o nó **Configuracao**/**Parametros do Restore** com o repositório real, e (3) para o restore, apontar os nós **Execute Workflow** (`Backup Pre-Restore` e `Rollback`) para os IDs reais dos workflows na instância.

## 7. Script de referência (`scripts/gerente_dados.py`)

CLI stdlib-only que implementa a mesma lógica, com dois modos:

- **Modo real** (`--repo`, `--token`, `--n8n-api-key`, `--n8n-url`): fala com o GitHub e um n8n reais via `urllib.request`.
- **Modo `--local`** (demo/offline): substitui o GitHub por uma pasta local (`LocalGitHubClient`) e o n8n por uma lista de workflows em memória (`LocalN8nClient`) — usado para gerar os exemplos em `dados/exemplos/` e para os testes automatizados, sem depender de credenciais reais.

```bash
# Backup datado, modo local (gera dados/exemplos/repo_local/backups/<timestamp>/...)
python scripts/gerente_dados.py --action backup --local \
  --local-workflows dados/exemplos/workflows_exemplo.json \
  --local-repo-dir dados/exemplos/repo_local --dated

# Restore em dry-run
python scripts/gerente_dados.py --action restore --local \
  --local-repo-dir dados/exemplos/repo_local \
  --backup-path backups/latest --restore-type workflows --dry-run

# Uso real (fora do modo --local)
python scripts/gerente_dados.py --action backup \
  --repo usuario/n8n-backups --token ghp_xxx \
  --n8n-url https://meu-n8n.exemplo --n8n-api-key xxx --dated
```

Opções de CLI (mesmo vocabulário da ferramenta original — ver [`../reference/SOURCE.md`](../reference/SOURCE.md)): `--action`, `--repo`, `--token`, `--branch`, `--dated`, `--dry-run`, `--restore-type`, `--backup-path`, `--n8n-url`, `--n8n-api-key`, `--local`, `--local-repo-dir`, `--local-workflows`, `--out`.

## 8. Testes automatizados

`tests/test_gerente_dados.py` — 15 testes com `unittest`, 100% offline (usa os clientes locais). Rodar:

```bash
python tests/test_gerente_dados.py -v
```

Cobertura:
- `slugify` (normalização de nomes de arquivo).
- `montar_itens_backup`: nome da pasta (`latest` vs. datada), conteúdo base64 decodifica de volta ao workflow original.
- Backup: dry-run não escreve nada; backup real grava os arquivos certos; token inválido aborta sem escrever.
- Restore: dry-run não importa nada; restore real importa como cópia inativa com sufixo; cria snapshot pré-restore; `restoreType="credentials"` sem pasta correspondente falha com erro claro; **falha simulada na importação aciona rollback automático** (teste mais importante — confirma que o mecanismo de segurança central do projeto funciona).
- CLI (`main()`): fluxo `--local` ponta a ponta grava relatório; faltando credenciais reais retorna erro amigável (exit code 2, não stack trace).

## 9. Estrutura de arquivos

```
Gerente_dados/
├── README.md                                  # Portfólio (comercial)
├── docs/
│   └── DOCUMENTACAO_TECNICA.md                # Este arquivo
├── workflows/
│   ├── gerente_dados_backup.json              # Workflow n8n de backup (22 nós)
│   └── gerente_dados_restore.json             # Workflow n8n de restore (24 nós)
├── scripts/
│   └── gerente_dados.py                       # Implementação de referência em Python
├── tests/
│   └── test_gerente_dados.py                  # 15 testes automatizados
├── dados/
│   └── exemplos/                              # Exemplos reais gerados rodando o script
│       ├── workflows_exemplo.json             # 3 workflows fictícios de entrada
│       ├── repo_local/                        # "Repositório GitHub" simulado (backups/latest, backups/<timestamp>)
│       └── relatorio_*.json                    # Relatórios de cada execução (backup/restore)
├── reference/
│   ├── SOURCE.md                              # Atribuição e comparativo com a ferramenta original
│   └── n8n-data-manager_README_original.md    # Cópia do README original (Automations-Project/n8n-data-manager, MIT)
└── .gitignore
```

## 10. Limitações e riscos conhecidos

- **Credenciais só via CLI, só em self-hosted**: ver seção 5. Em n8n Cloud, apenas workflows são cobertos.
- **Paginação de workflows**: só a primeira página da API é buscada (ver seção 5) — suficiente para instâncias pequenas/médias; adicionar loop de paginação para instâncias grandes.
- **Granularidade do timestamp**: pastas datadas usam resolução de minuto (`AAAA-MM-DD_HHhMM`), igual à ferramenta original. Duas execuções no mesmo minuto usam a mesma pasta.
- **Restore não sobrescreve automaticamente**: ver seção 3.3 — é uma escolha de segurança, não uma limitação técnica, mas muda o comportamento esperado por quem conhece a ferramenta Bash original.
- **Credenciais em trânsito**: o conteúdo exportado por `n8n export:credentials` inclui segredos (mesmo "criptografados" pela chave da instância) — o repositório GitHub de destino **deve ser privado**.
