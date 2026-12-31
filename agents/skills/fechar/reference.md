# Para onde vai cada resíduo

O porquê: ADRs 0031, 0039 e 0040 em
`~/ObsidianVault/projects/workflow-ia/decisoes/supersedidas/`.

| Resíduo | Destino | Quem decide |
|---|---|---|
| trabalho que sobra de uma task, código inclusive | checklist e estado da task (`freitask set --desc`); o item que toca caminho do CODEOWNERS do repo leva "pede revisão do dono na PR" | você |
| passo que depende do dono | "Para retomar" na task, em ordem | você |
| decisão tomada na sessão | destino da tabela da skill `domain-modeling` | o dono |
| adiamento | task nova (skill `freitask`) ou "Algum dia" (`freitask set <id> --status quote`) | o dono |
| item de checklist largado de propósito | na própria task, `- [x] <item> · largado em DD/MM` | o dono |
| pesquisa respondida | nota em `research/`, pela skill `research` | o dono |
| regra para agentes | proposta de mudança no contrato | o dono |
| ponta solta sem task | task nova, pela skill `freitask` | o dono |
| task em `## arquivar sem perguntar` do script | `freitask archive <id> done`; no repo cujo contrato nomeia script de integração, esse script com o número da PR já mergeada, em background e depois do fast-forward do clone principal (ele confere o deploy antes de arquivar) | você |
| outra task terminada | `freitask archive <id> done`, depois do portão | o dono |

## O que não se escreve

- **O que o script ou o coletor recalcula:** commit, lista de arquivos, título
  de PR, contagem. Isso envelhece e passa a mentir.
- **`## Histórico`:** é do freitask.
- **`estado-<host>.md`:** a `fechar` só lê; quem escreve é a `current-project-state`.
- **`daily/`:** não se escreve.
- **`*.sync-conflict-*`:** não se resolve; aponta-se.

## O que nunca se faz aqui

Commit (é do dono, antes do `/fechar`), merge de PR (o script de integração só
roda na já mergeada) ou merge que não seja fast-forward, `--force`,
`branch -D`, `git push --delete`, `mv` ou `rm` em task. Push, fast-forward,
limpeza com ignorados ou branch solta e pull só pelo plano, abaixo; limpeza
automática de worktree e rede vazia só pela `faxina`.

## O plano

Os comandos vêm do `pendencias --plano`, nunca do modelo. Para o push, a trava
é o prompt de permissão (regra `ask` de `settings/claude.json` ou trava
`push-com-aprovacao`), e o motivo do item lista os commits que vão — o git não
é reserva aqui, porque aceita qualquer fast-forward, inclusive o commit de
outra sessão.

Para os demais itens, a trava é o OK do dono no texto; a de reserva é a própria
ferramenta: o git recusa árvore suja, branch não mergeada e merge que não seja
fast-forward. Para estes itens, não conte com o prompt de permissão: em repo
com `Bash(git *)` em allow, e em auto mode, ele não aparece.

Worktree já mergeada sem ignorado avulso e rede vazia do compose são da
`faxina`, sem perguntar (regras em `faxina --help`). A worktree que só esbarra
em arquivo ignorado avulso ou pasta ignorada que não se recria continua no
plano, porque o `worktree remove` os apaga junto sem recusar: o motivo nomeia
cada um e resume as pastas que se recriam.

A lista é fechada (o que entra e o que fica "fora do plano": `pendencias --help`):

- `git -C <repo ou worktree da sessão> push <remote> <branch>`, sem `--force`
  nem `-u`;
- `git -C <clone principal> merge --ff-only <upstream>`, com o principal na
  branch padrão;
- `git -C <clone principal> worktree remove <caminho>`, sem `--force`, junto do
  `git -C <clone principal> branch -d <branch>` dela, nunca `-D`, quando há
  arquivo ignorado avulso ou pasta ignorada fora das recriáveis;
- `git -C <clone principal> branch -d <branch>` de branch fora de worktree;
  este e o de cima dependem do fast-forward quando o `branch -d` só aceita
  depois dele;
- num host que só consome os dotfiles (ADR 0034), `ssh <alias> 'git -C
  ~/dotfiles pull --ff-only'`, que depende do push quando é ele que deixa o
  host atrás, e, quando o script o propõe, o `./setup.sh` de lá, em background.

Clone de outro repo noutro host nunca vira item. A worktree desta sessão é
sempre a última; a de outra sessão entra como as outras, e o "de outra
sessão" do motivo só informa.

**Como o plano cresce:** tipo novo de comando entra no gerador do
`pendencias --plano` e nesta lista, na mesma mudança. A `faxina` pode estar no
`allowed-tools` da skill; comando do plano, nunca. Para o prompt de permissão
valer como trava num deles, a regra é uma `ask` em `permissions`, como a do
`Bash(cf-write *)` em `~/.claude/settings.json` (ou uma trava `PreToolUse` que
devolva `ask`, como `push-com-aprovacao`).

## De qual sessão é a task

Quem diz é o script, pelo que as travas anotaram. Só escreva em task desta
sessão; a de outra sessão vai para o relatório. A exceção é arquivar a de
`## arquivar sem perguntar`, que pode ser de outra sessão.

## "Para retomar"

Escreva os passos que a próxima sessão roda, em ordem, começando pelo que
destrava os outros, cada um com o comando ou o arquivo. Ela não vai ter esta
conversa: o que não estiver escrito ali não existe.
