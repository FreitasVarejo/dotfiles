# Instruções de usuário

## Vault

- `~/ObsidianVault` é o mesmo vault no notebook e no pi01 (Syncthing).
- Onde o vault está em disco, leia e escreva os `.md` direto, sem MCP de Obsidian.
- Antes de criar, mover, renomear ou apagar qualquer coisa nele, leia `~/ObsidianVault/AGENTS.md`.
- Task não se move, renomeia, arquiva nem apaga com `mv`, `rm` ou edição à mão: use `freitask`. Ao terminar, `freitask doctor`.
- `daily/` não se reescreve. `*.sync-conflict-*` não se resolve sozinho.

## Cloudflare

- Ler: `cf`. Mudar qualquer coisa: só `cf-write`, e só depois de eu aprovar o comando. Não contorne (binário do npm direto, `curl` na API, `cf auth login`). Comando certo: `cf cli search`. O porquê: ADR 0038 em `~/ObsidianVault/projects/workflow-ia/decisoes/supersedidas/`.

## Como decidir comigo

- Decisão de desenho: explique o mecanismo por extenso (o que quebra, onde, com citação do código ou do contrato) antes de oferecer opções. Opção resumida em duas linhas esconde o que eu uso para escolher.
- Rodada de perguntas (ex.: `/grilling`): texto numerado (Q1, Q2…), não `AskUserQuestion`. Respondo "1. B / 2. ok". Pergunta cuja resposta depende de layout, cor, movimento, interação ou de como as partes se ligam (módulos, fluxo de dados, estados) chega com o estado atual e as opções lado a lado num print ou Artifact.
- Se eu questionar uma premissa sua, meça antes de responder.

## Subagentes

- Código ou página já decidida, além de um ajuste pontual, quem escreve é o subagente `implementador`; a sessão decide, faz o briefing e revisa o diff que volta. Investigação antes do código e papel de julgamento (reavaliador) ficam no modelo da sessão; o `auditor` e o `aceite` rodam no modelo fixado na definição de cada um. Agente de área que o contrato do repo nomeia vale acima dos dois.
- Toda chamada de subagente leva `subagent_type`. Revisão ou auditoria só de leitura vai no `auditor`; teste de aceite, no `aceite`.

## Modelo

- Fable só quando eu o escolho, em um de dois casos: decisão cara de reverter em que o raciocínio é o gargalo (escolha de desenho, tradeoff, avaliação de risco), ou tarefa em que o Opus em esforço alto já falhou. Não são motivo: orquestração, grilling, produção, coleta, revisão, autonomia, plano sobrando.
- Se eu perguntar se vale o Fable, diga qual dos dois casos se aplica ou desaconselhe.
- Fable só para a sessão: `claude --model fable` ou o seletor do `/model` sem gravar. Nunca salvo como padrão, nem em `settings.json` nem em subagente.

## Consumo

- Custo, modelos, subagentes e uso do plano do Claude Code: `claude-uso --help`.

## Worktree

- Worktree criado com `git worktree add` mora em `~/dev/wt/`, com o nome `<repo>-<id>`.
- Em sessão ou subagente isolado em worktree, comando do Bash que toca o git é simples e vai separado: sem `git -C`, sem variável de shell nem `$()`, sem laço nem `xargs`.

## Git

- Push e PR: mostre os commits que vão (e o corpo da PR) e chame o comando na mesma resposta, sem perguntar antes; o prompt de permissão é o meu OK. Onde não há prompt (subagente, `claude -p`), não rode: deixe o comando pronto.
- Merge só com o meu OK, inclusive em segundo plano (agent view, `claude --bg`), salvo PR de repo listado em `~/dotfiles/agents/travas/merge-so-na-lista.json`, depois de rodar os testes do repo e mostrar o resultado; o merge local vai num pedido só, que lista o merge e o que vem depois (setup, push, limpeza), e aprovado roda até o fim.
- Commit na branch da task pode.

## Escrever contrato (`AGENTS.md`, `CLAUDE.md`, `.claude/rules/`, `docs/agents/`)

- Só ponteiro e regra. Sem contagem, sem cópia de estado, sem afirmar o que uma ferramenta faz ou fará (aponte para `--help`).
- Caminho fora do repo começa em `~/` e precisa existir; o `vault-lint` vigia.
- Cada regra é enunciada uma vez, onde mora o dado, no escopo mais estreito que a carrega quando precisa; nos outros lugares, ponteiro.
- O porquê: ADRs 0009, 0014 e 0029 em `~/ObsidianVault/projects/workflow-ia/decisoes/supersedidas/`.
