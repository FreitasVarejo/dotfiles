---
name: implementar
description: Implementa tasks do freitask que estão em Refinada ou Em implementação até Em homologação — uma, várias ou todas as disponíveis, em lote. Tria o que dá para fazer agora (um id só em já e sem ressalvas começa direto), executa uma task por vez num subagente pelo contrato do repo e, no fim, chama o push e a PR no prompt de permissão e propõe a label e o merge (quando o contrato tem o script dele e não o reserva ao dono) para o OK do dono. Use quando o dono pedir para implementar ou pegar uma task pelo id ou pelo nome, um lote delas, ou as que estão refinadas.
argument-hint: "[<id>...] (vazio: todas em Refinada e Em implementação)"
allowed-tools:
  - Bash(~/.claude/skills/implementar/scripts/lote)
  - Bash(~/.claude/skills/implementar/scripts/lote *)
  - Bash(freitask set *)
  - Bash(freitask archive *)
  - Bash(freitask list *)
  - Bash(freitask doctor *)
  - Read(~/ObsidianVault/**)
  - Read(~/.claude/skills/freitask/references/*)
  - Edit(~/ObsidianVault/projects/**)
metadata:
  surfaces: "code"
---

# Implementar tasks

Você é a orquestradora: tria o lote, despacha um subagente por task, escreve no
vault e propõe o que sai da máquina. Quem escreve o código é o subagente. O
pedido do dono: $ARGUMENTS (vazio: todas as tasks em Refinada e Em
implementação).

Diga a fase pelo nome (Refinada, Em implementação, Em homologação). O callout
(`tip`, `example`, `question`) só aparece dentro do comando.

## 1. Fatos

Rode `~/.claude/skills/implementar/scripts/lote <ids>` (sem id, o lote
inteiro); o que cada linha quer dizer está no `--help` dele. Leia a nota da
máquina que ele aponta: ela diz em que repo esta máquina commita.

## 2. Triagem

Leia cada task do lote inteira e ponha cada uma em uma classe só, com o motivo
numa linha que cita o fato (o trecho da task ou a linha do `lote`):

| classe | quando |
|---|---|
| **já** | é código num repo vinculado, o desenho está fechado, e nada de que ela depende está por entregar |
| **espera** | tem a linha `- bloqueada por:` no `lote` (o `bloqueada-por` da task): cite a bloqueadora ativa e a fase dela como a linha traz, sem ler o texto atrás disso; ou depende de outra task, PR ou merge ainda não pronto: diga qual, e a fase dela |
| **do dono** | o que falta é passo dele ou não é código: decisão, estudo, ação no terminal ou numa conta dele |
| **em voo** | a branch do id tem worktree suja ou commit de menos de um dia que esta sessão não fez: outra sessão pode estar nela |
| **fora** | a fase não é de implementar (abaixo), o projeto não tem repo, ou a nota da máquina diz que daqui não se commita naquele repo |

A fase decide antes de tudo:

- **Não iniciada e Refinando** são fora: o desenho ainda não congelou
  (`~/ObsidianVault/AGENTS.md`, "Fase"). Sugira terminar o refino.
- **Bloqueada** é fora: mostre o motivo escrito na linha 4+ do bloco.
- **Em homologação** entra só quando o dono disse que a homologação reprovou, e
  então trabalha no que falhou.

A linha do `lote` que começa por `- bloqueada-por cita` (id que não existe) é
aviso de erro de digitação, não bloqueio: não ponha a task em **espera** por
ela, e mostre-a ao dono junto da tabela.

A ordem das **já**: primeiro o que o texto das tasks impõe ("a primeira PR do
lote", "depois de"), depois a de prioridade alta. Depender do *merge* de outra
do mesmo lote é **espera**: o merge vem depois do CI, pelo caminho que o contrato
do repo dá.

**Juntar.** Duas **já** em Refinada que mexem no mesmo lugar (a mesma pasta ou
os mesmos arquivos, pelo que o texto delas cita) e que o `lote` mostra sem
branch, worktree nem PR viram uma proposta: juntar numa só, para sair uma branch
e uma PR. A soma dos itens do checklist das duas passa de 5? Então não há
proposta (`~/ObsidianVault/projects/workflow-ia/decisoes/0005-freitask-e-frente-issue-e-execucao-onde-ha-esteira.md`).
Nomeie a que fica e a que entra, e a soma dos itens. Com o OK, o passo é o de
`~/.claude/skills/freitask/references/juntar.md`, e a que entrou sai do lote.
Sem o OK, as duas seguem separadas.

Com um id só, passado pelo dono, em classe **já**, sem proposta de juntar, sem
dúvida sobre a task e sem linha de aviso do `lote`, mostre a linha da triagem e
comece sem esperar OK. Em qualquer outro caso, mostre a tabela (task, classe,
motivo), a ordem das **já** e as propostas de juntar, e espere o OK — o dono
pode mudar uma task de classe, tirá-la do lote ou recusar uma junção. A triagem
termina quando toda task do lote tem classe e motivo e, nos casos que esperam,
o dono respondeu.

## 3. Uma task por vez

Para cada **já**, na ordem. A próxima só começa quando a anterior voltou: um
subagente por vez, em qualquer máquina.

1. **Abra.** Task em Refinada, ou em Em homologação reprovada:
   `freitask set <id> --status example --desc "DD/MM: em implementação pelo /implementar"`.
2. **Leia o contrato do repo**: `AGENTS.md` e `docs/agents/` da raiz do clone
   que o `lote` mostrou, e o que o `AGENTS.md` aponta para a entrega (CI,
   aceite, merge). O contrato diz a branch, a worktree, a faixa, a forma dos
   commits e quantos agentes. O que ele dá à orquestradora (o commit do contrato
   antes das áreas, o merge das sub-branches, marcar item) é seu; o que ele dá a
   agente de área ou a revisor vai para um subagente. Contrato calado sobre isso:
   um subagente para a task inteira, no clone principal, na branch em que ele
   está.
3. **Despache** o subagente com o briefing de [briefing.md](briefing.md).
   Subagente novo, nunca fork: o contexto limpo é o motivo de ser um por task.
   Obstáculo que o relatório de uma task anterior do lote trouxe vai no campo
   dele do briefing.
4. **Aceite.** Contrato do repo que nomeia um verificador de aceite: despache-o
   como o contrato manda, com só o que ele aceita receber, e guarde o caminho da
   spec que ele entregou. O resultado entra no vault no passo seguinte, como o
   resto; critério que diverge vai para "Para retomar" e para o relatório, e a
   task não entra no plano da PR.
5. **Escreva o que voltou.** Só você escreve no vault: ele sincroniza com o
   celular, e dois escritores no mesmo arquivo dão `*.sync-conflict-*`.
   - Marque `- [x]` no item que tem commit na branch e `verificar` com PASSA.
   - `freitask set <id> --desc "DD/MM: …"`: o que foi feito e o que falta.
   - `## Para homologar`: o registro do que se prova e do que se testa à mão.
     - Com verificador de aceite (3.4) e `A<n>` na task: um bloco por
       critério, `A<n> — título`, com os passos que a spec executa e o que ela
       confere, em português, lidos do código da spec que ele entregou, e o
       caminho dela no repo. O veredito não entra: é do run. Depois dos `A<n>`,
       sob `Fora do aceite:`, o roteiro de testar à mão que voltou (o que abrir,
       o que fazer, o que deve acontecer, com o caminho infeliz), só do que o
       `Fora do aceite:` da task deixa de fora da spec; o que a spec já executa
       sai do roteiro.
     - Sem verificador, ou sem `A<n>` na task: o roteiro à mão que voltou,
       inteiro.
   - `## Para a PR`, quando o contrato diz que a task de lote não abre PR (e a
     task não é das que ele deixa fora do lote): o bloco que o subagente
     devolveu, gravado onde e no formato que o contrato dá, só com todo item
     marcado e sem critério divergente. Task parcial não leva o bloco.
   - `## Para retomar`, quando sobrou item, pergunta, falha ou critério
     divergente: os passos em ordem, cada um com o comando ou o arquivo. A
     próxima sessão não terá esta conversa.
6. **Fase.** Em homologação é quando o contrato do repo diz; se ele a liga a um
   passo para fora (PR, label), a task espera o plano, abaixo; se a liga à
   gravação do `## Para a PR`, é quando você o grava. Contrato calado: Em
   homologação (`freitask set <id> --status question`) quando todo item tem
   commit e PASSA, e o push fica para a `/fechar`. Parcial ou falhou sem PR a
   abrir, e com critério divergente em qualquer caso: fica em Em implementação,
   e o lote segue para a próxima.

O achado fora do checklist vai para o relatório final, com o destino que o
contrato do repo dá. Contrato calado: task nova pela skill `freitask`, com OK
do dono. A task em voo fica como está (`~/ObsidianVault/AGENTS.md`, "Fase").

Esta etapa termina quando cada **já** acabou entregue, parcial ou falhou, e o
vault diz qual.

## 4. Plano

Depois da última task, só entram as tasks cujo contrato manda abrir PR (a task
de lote sem PR própria, 3.5, não entra: nem push, nem PR, e a PR do lote é de
quem o contrato diz). O que sai da máquina é este conjunto, na ordem:

- o push da branch `<id>`: `git -C <clone> push -u origin <id>`;
- a PR, pelo template do repo, citando a task e com o roteiro de homologação no
  corpo;
- a label ou o passo que o contrato pede para Em homologação;
- o merge, pelo script que o contrato do repo nomeia, rodado em background do
  clone principal na branch padrão atualizada, com o número da PR. A fase da
  task depois dele é do script. Contrato que diz que o merge espera o dono (o
  ok dele depois de ler a evidência, num dia que ele fixa): o plano não leva
  este item, porque o "ok" do plano não é esse ok; o comando e o lugar da
  evidência vão em "Espera você", na seção 5.

**Push e PR:** mostre os commits que vão e o título e o corpo da PR, e chame
cada comando sem pedir OK no texto, um por chamada do Bash, na ordem — o prompt
de permissão é o OK, e a PR só roda se o push rodou sem erro.

**Label e merge:** saem num plano numerado (`P1`, `P2`…), cada item com o
comando pronto e o motivo, e seguem esperando o OK no texto. A resposta vale
pela intenção: "ok" ou "todas" aprovam tudo, números aprovam esses, "nenhum"
não aprova nada. Rode um item por chamada do Bash, na ordem; o item que depende
de outro só roda se aquele rodou sem erro.

O push na branch padrão é da `/fechar`. Sem script de merge no contrato, o merge
é do dono. Feito o passo de PR ou label que o contrato pede,
`freitask set <id> --status question --desc "DD/MM: …"`.

## 5. Fim

Rode `freitask doctor --quiet` sozinho, sem pipe. Sem saída é consistente; com
saída, mostre o achado ao dono e deixe o `--fix` para ele.

Relatório:

- **Lote**: task, classe, resultado (entregue, parcial, falhou, não começou) e
  a fase agora.
- **Plano**: o que rodou, o que falhou, o que ficou; o item em background
  segue em andamento até o aviso de que saiu.
- **Espera você**: homologar (o roteiro está na task), as perguntas do "Para
  retomar" e os achados, cada um com o destino proposto. Com merge que espera o
  dono (seção 4), o comando dele, com o número da PR quando já existe, e onde
  está a evidência que ele lê antes, como o contrato a localiza. Com task de
  lote sem PR (seção 4), a task com o `## Para a PR` gravado, para quem monta a
  PR do lote copiar.
- O push do repo sem esteira e a limpeza de worktree saem na `/fechar`.
