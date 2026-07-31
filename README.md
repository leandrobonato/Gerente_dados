# 🗄️ Gerente de Dados — Backup & Restore do n8n via GitHub

Automação em **n8n** (com implementação de referência em **Python**) que faz
backup agendado de todos os workflows e credenciais de uma instância n8n
para um repositório **privado no GitHub** — com verificação prévia do
token, backups datados, restore seletivo e **rollback automático** se algo
der errado na restauração.

> Projeto de portfólio inspirado no projeto real e open source
> [`n8n-data-manager`](https://github.com/Automations-Project/n8n-data-manager)
> (Automations-Project, licença MIT) — uma ferramenta de linha de comando em
> Bash. O briefing pedia explicitamente para reconstruir a mesma proposta
> **usando o próprio n8n**: este projeto reimplementa cada recurso da
> ferramenta original como workflow n8n nativo (Schedule Trigger, HTTP
> Request para as APIs do GitHub e do n8n, Code nodes, Slack/Email), em vez
> de portar o script Bash. Comparativo completo em
> [`reference/SOURCE.md`](reference/SOURCE.md).

---

## 💡 O problema que resolve

Perder workflows, credenciais ou variáveis de ambiente de uma instância n8n
em produção significa horas de trabalho de reconstrução — e em ambientes
Docker, um container recriado sem backup é dado perdido. Esta automação:

- Faz backup **agendado** (diário) de todos os workflows automaticamente, sem depender de alguém lembrar de exportar manualmente.
- Guarda tudo com **histórico versionado** no Git (cada backup datado vira um commit rastreável).
- Verifica o **token do GitHub antes** de qualquer operação, evitando falhas silenciosas.
- Em um restore, tira um **snapshot de segurança do estado atual antes de mudar qualquer coisa** — e se a restauração falhar no meio do caminho, **reverte sozinha** para esse snapshot.
- Nunca sobrescreve um workflow ativo sem revisão humana: todo restore entra como cópia **inativa**, pronta para conferência.

## ⚙️ Como funciona

```
Backup (agendado, diário às 2h)
────────────────────────────────
Validar token GitHub ──[inválido]──► alertar e abortar
        │
        ▼
Verificar repositório/branch ──[inacessível]──► alertar e abortar
        │
        ├──► Listar workflows (API do n8n) ──► preparar arquivos (base64, pasta datada opcional)
        └──► Exportar credenciais (n8n CLI) ──► preparar arquivo de credenciais
        │
        ▼
Para cada arquivo: buscar SHA atual → criar/atualizar no GitHub (API Contents)
        │
        ▼
Notificar resultado (Slack / e-mail)


Restore (sob demanda)
────────────────────────────────
Validar token GitHub ──[inválido]──► alertar e abortar
        │
        ▼
Snapshot do estado atual (ponto de rollback)
        │
        ▼
Baixar backup escolhido do GitHub (tudo / só workflows / só credenciais)
        │
        ├──[dry-run]──► apenas simula e relata, não aplica nada
        │
        └──► Importar workflows (como cópia inativa) + credenciais (n8n CLI)
                     │
                     ├──[falhou]──► ROLLBACK automático para o snapshot + alerta
                     └──[ok]──► notificar sucesso
```

Fluxos completos em [`workflows/gerente_dados_backup.json`](workflows/gerente_dados_backup.json) e [`workflows/gerente_dados_restore.json`](workflows/gerente_dados_restore.json) — prontos para importar em qualquer instância n8n.

## ✨ Principais recursos

- **Backup agendado ou manual**, com opção de pasta **datada** (`backups/2026-07-30_02h00/`) ou sobrescrita simples (`backups/latest/`).
- **Verificação prévia do token do GitHub** (validade + escopo `repo`) e do acesso ao repositório, antes de qualquer operação.
- **Restore seletivo**: tudo, só workflows ou só credenciais.
- **Modo dry-run** no restore: mostra exatamente o que seria restaurado, sem aplicar nada.
- **Rollback automático**: se a importação falhar no meio do caminho, o workflow reaplica sozinho o snapshot tirado no início da execução.
- **Restore seguro por padrão**: workflows restaurados nunca sobrescrevem os originais — entram como cópia nova, inativa, com sufixo `(restaurado ...)` no nome.
- **Notificação por Slack** (e e-mail, opcional) ao final de cada execução, com resumo do que foi feito.
- **Implementação de referência em Python** (só biblioteca padrão) com **15 testes automatizados**, incluindo o cenário de rollback.

## 🧱 Stack técnica

| Camada | Tecnologia |
|---|---|
| Orquestração | [n8n](https://n8n.io) (self-hosted ou cloud) |
| Armazenamento de backup | API REST do GitHub (`contents`) |
| Origem dos dados | API REST do n8n (`/api/v1/workflows`) + n8n CLI (`export/import:credentials`) |
| Notificação | Slack API (e-mail SMTP, opcional) |
| Implementação de referência | Python 3 (stdlib apenas) |

## 📁 Estrutura do projeto

```
Gerente_dados/
├── README.md                              # este arquivo
├── docs/DOCUMENTACAO_TECNICA.md           # documentação técnica (nós, contratos de API, limitações)
├── workflows/
│   ├── gerente_dados_backup.json          # workflow n8n de backup (22 nós)
│   └── gerente_dados_restore.json         # workflow n8n de restore (24 nós)
├── scripts/
│   └── gerente_dados.py                   # implementação de referência em Python
├── tests/
│   └── test_gerente_dados.py              # 15 testes automatizados (100% offline)
├── dados/exemplos/                        # exemplos reais gerados rodando o script
└── reference/
    ├── SOURCE.md                          # atribuição e comparativo com o projeto original
    └── n8n-data-manager_README_original.md
```

## 🚀 Como usar

1. Importe [`workflows/gerente_dados_backup.json`](workflows/gerente_dados_backup.json) e [`workflows/gerente_dados_restore.json`](workflows/gerente_dados_restore.json) na sua instância n8n.
2. Crie as credenciais **GitHub PAT** (Header Auth, escopo `repo`) e **n8n API Key** (gerada em *Settings → API*), e vincule-as aos nós HTTP Request correspondentes.
3. No nó **Configuracao** (backup) e **Parametros do Restore**, ajuste `repoOwner`, `repoName`, `branch` e, no restore, `backupPath`/`restoreType`/`dryRun`.
4. Ative o workflow de backup — ele roda automaticamente todo dia às 2h (ajustável no nó **Agendamento Diario**).
5. Para restaurar: execute manualmente o workflow de restore com `dryRun=true` primeiro para conferir o que seria aplicado, depois rode de novo com `dryRun=false`.

Passo a passo detalhado, contrato das APIs e explicação nó a nó em [`docs/DOCUMENTACAO_TECNICA.md`](docs/DOCUMENTACAO_TECNICA.md).

### Implementação de referência em Python

```bash
# Demo 100% offline (sem GitHub/n8n reais) - gera os exemplos de dados/exemplos/
python scripts/gerente_dados.py --action backup --local \
  --local-workflows dados/exemplos/workflows_exemplo.json \
  --local-repo-dir dados/exemplos/repo_local --dated

# Uso real
python scripts/gerente_dados.py --action backup \
  --repo usuario/n8n-backups --token ghp_xxx \
  --n8n-url https://meu-n8n.exemplo --n8n-api-key xxx --dated
```

Rodar os testes:

```bash
python tests/test_gerente_dados.py -v
```

## 🎯 Casos de uso

- Backup diário automatizado de instâncias n8n em produção (Docker ou cloud).
- Disaster recovery: recriar um container n8n do zero a partir do último backup no GitHub.
- Migração entre instâncias (staging → produção) restaurando workflows selecionados.
- Auditoria e histórico de mudanças em workflows críticos via commits do Git.

## 🙌 Créditos

Ideia e conjunto de recursos de referência:
[Automations-Project/n8n-data-manager](https://github.com/Automations-Project/n8n-data-manager)
(MIT). Comparativo completo do que foi adaptado em [`reference/SOURCE.md`](reference/SOURCE.md).

## ⚠️ Limitações conhecidas

- Exportação/importação de **credenciais** depende do **n8n CLI** rodando no mesmo host/container do n8n — não funciona em n8n Cloud (o backup segue apenas com workflows nesse caso).
- A listagem de workflows busca apenas a primeira página da API (suficiente para instâncias pequenas/médias).
- O repositório GitHub de destino **deve ser privado** — o backup de credenciais contém segredos da instância.

Detalhes completos em [`docs/DOCUMENTACAO_TECNICA.md`](docs/DOCUMENTACAO_TECNICA.md#10-limitações-e-riscos-conhecidos).

## 🛠️ Stack

`n8n` · `Python 3` · `GitHub REST API` · `n8n REST API` · `n8n CLI` · `Slack API` · opcionalmente `SMTP`

---

## 👤 Autor

**Leandro Miozzo Bonato**
Desenvolvedor sênior — bancos de dados, automações e IA aplicada.

- GitHub: [github.com/leandrobonato](https://github.com/leandrobonato)
- LinkedIn: [linkedin.com/in/leandro-miozzo-bonato](https://linkedin.com/in/leandro-miozzo-bonato)

> Projeto de portfólio — disponível para adaptação sob demanda (outro
> provedor de storage além do GitHub, outro canal de notificação, suporte a
> múltiplas instâncias n8n, etc.). Entre em contato pelos canais acima.
