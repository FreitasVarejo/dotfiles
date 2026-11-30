# Abrir as tasks de uma frente fatiada

O modo lote da skill: quem chama é a `to-tickets`, depois de o dono aprovar o
quiz. A decisão já foi tomada lá (que tasks, em que projeto, com que corpo, em
que ordem, o que acontece com a origem, e qual fatia foi junta a uma task
ativa). Aqui só se grava, e o corpo se grava como veio: não reescreva, não
acrescente requisito, não pergunte de novo. Só no Claude Code: no claude.ai o
`freitask` não roda.

O que chega do quiz, por task: projeto, id, título, corpo pronto, as
bloqueadoras (ids) e a descrição do estado. Mais a **origem**, a task que foi
fatiada (ou nenhuma, quando a fonte foi o fim de uma grilling).

Comando que recusar (id já usado, bloqueadora que não existe, ciclo) para o
passo: diga qual comando e o que já foi criado, e não improvise outro id.

## 1. A ordem

As bloqueadoras primeiro: o `freitask set --bloqueada-por` recusa id que ainda
não existe, e recusa ciclo. A origem já existe, então vale como criada.

## 2. Cada task nova

Na ordem do §1, uma de cada vez:

```bash
freitask new <projeto> <id> "<título>" --desc "<estado>"
```

Leia o arquivo criado e acrescente, depois do bloco (as linhas iniciais com
`>`), o corpo que veio. Havendo origem, ele abre com a linha
`Veio da [[projects/<projeto-da-origem>/tasks/<origem>|<origem>]].`

Depois a fase e as bloqueadoras, numa chamada só (sem bloqueadora, só o
`--status`):

```bash
freitask set <id> --status tip --bloqueada-por "<a>,<b>"
```

`--bloqueada-por` substitui a lista inteira, e a bloqueadora pode ser de outro
projeto: o id basta.

A fatia que o quiz mandou juntar numa task X não vira task. Antes, a fase da X:
com código (Em implementação em diante), não escreva nela, que o contrato dela
está congelado (`~/ObsidianVault/AGENTS.md`, "Fase"); pare e diga ao dono. Sem
código, ela entra na X como a task B de `references/juntar.md`: a seção
`## Veio de uma fatia da to-tickets (fundida em DD/MM)`, com o corpo que veio,
e os `- [ ]` dela contam na X. A fase da X não muda: o quiz já refinou a fatia.
Depois, `freitask set <X> --desc "DD/MM: ganhou a fatia <título>"`, e quem
depende dela cita a X no `--bloqueada-por`.

## 3. A origem

Há três casos, e o quiz disse qual é o da vez.

- **A origem é uma das fatias**, ou **tudo coube numa task só**: ela fica, com o
  id, o que já estava decidido nela e os links que apontam para ela. O corpo que
  veio traz o que muda nela (os itens e o `## Pronto quando` ou `## Aceite` que
  passa a ter): troque só esses trechos, e o resto fica. Havendo bloqueadoras
  (só no primeiro caso), grave-as depois de criadas as tasks do §2:

  ```bash
  freitask set <origem> --bloqueada-por "<a>,<b>"
  freitask set <origem> --desc "DD/MM: fatiada, fica com a fatia N; as outras em [[projects/<projeto>/tasks/<a>|<a>]], …"
  ```

  Tudo numa task só: a descrição diz "DD/MM: fatiada em itens".

- **Nenhuma fatia fica com ela** (outro projeto, outro repo): sai como a B de
  `references/juntar.md`, depois de as tasks do §2 existirem.

  ```bash
  freitask archive <origem> dropped
  freitask set <origem> --desc "DD/MM: fatiada em [[projects/<projeto>/tasks/<a>|<a>]], [[projects/<projeto>/tasks/<b>|<b>]]"
  ```

- **Sem origem** (fim de uma grilling): nada a fazer neste passo.

## 4. Fim

`freitask doctor --quiet`, uma vez, sozinho. Sem saída é 0. Se sair 1, rode
`freitask doctor` sem `--quiet` e mostre o achado; não use `--fix`.

Responda com uma linha por task: projeto, id, fase, `bloqueada-por`. Diga
também o que aconteceu com a origem.
