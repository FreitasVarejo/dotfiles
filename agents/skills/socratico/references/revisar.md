# Modo revisar

O dono responde os cards de um livro a você, em vez de usar o `repeater drill`.
Você pergunta o card, ele digita, você corrige contra o card e o livro, e o
resultado de cada card vira estado no `revisao.md` da pasta do livro. O drill
deixa de valer para o livro: com dois agendadores, ele não sabe o que você
gravou.

Este é um percurso à parte da sessão de capítulo. Siga só este arquivo: sem
casos fictícios, sem termos intercalados, sem placar, sem proposta de card.

A skill roda no Claude Code e no claude.ai. O que muda no claude.ai está em
[No claude.ai](#no-claudeai).

## O estado e o script

`scripts/revisar.py`, nesta skill, é o único que lê e escreve o `revisao.md`. O
docstring dele é a referência completa (formato do arquivo, chave do card, regra
de intervalo); aqui está só o que você precisa para conduzir a sessão.

- `<livro>/revisao.md` é um arquivo por livro, ao lado do `placar.md`. Card sem
  linha ali é card novo.
- `vencidos` lista a fila do dia em JSON; `gravar` aplica os resultados;
  `conferir` valida o arquivo. Todos recebem `--estado <livro>/revisao.md` e as
  notas de capítulo.
- O resultado de cada card é uma destas três palavras, sem acento: `acerto`,
  `hesitacao`, `erro`. O script calcula o intervalo: acertou, ele dobra;
  hesitou, ele fica; errou, volta a 1 dia. Card novo começa em 1 dia, qualquer
  que seja o resultado.

## 1. Abrir

1. Leia o `README.md` do livro, seção **"Regras de estudo"**, como na
   sessão de capítulo: o idioma dos cards e onde está a fonte. Sem a seção, pare
   e diga isso ao dono.
2. As notas de capítulo são os `<NN>-<slug>.md` da raiz da pasta do livro: não
   entram o `README.md`, o `placar.md` nem o `revisao.md`. Rode, com todas elas:

   ```bash
   python3 <pasta desta skill>/scripts/revisar.py vencidos --estado <livro>/revisao.md <notas>
   ```

3. Do JSON, leia `fila` (cada item traz `chave`, `nota`, `tipo`, `pergunta`,
   `resposta`, `situacao` `vencido` ou `novo`, `intervalo`, `vence` e
   `ultimo_resultado`), `resumo`, `orfaos` e `avisos`. A fila já vem na ordem
   da sessão, embaralhada para misturar assuntos: siga-a. O limite de cards
   novos por dia já está nela.
4. Diga ao dono, em 2 linhas: quantos cards estão na fila (e quantos são
   novos) e que "fechar" encerra antes. Repasse os `avisos` que importam (card
   que o script não leu) e o número de `orfaos`, sem listá-los.
5. Com a fila vazia, diga quando vence o próximo (`resumo.proximo_vencimento`)
   e encerre: não há nada a gravar.
6. No Claude Code, confira a sugestão de prompt como manda o `SKILL.md` em 1.5
   ("Confira a sugestão de prompt") e avise do mesmo jeito: aqui o texto
   fantasma responderia o card no lugar do dono.
7. Faça a primeira pergunta.

## 2. Durante a sessão

**Uma pergunta por mensagem**, com o texto do card como está: o campo
`pergunta` do item. No card `C:` ele já vem com a lacuna da vez como `[...]` e
as outras preenchidas, e a `resposta` é o conteúdo da lacuna. Não reescreva a
pergunta, não monte caso e não acrescente contexto: o estado guarda o que o
dono respondeu àquele texto.

**Uma tentativa só, sem pista e sem aprofundar.** A revisão mede o que ele
recupera sozinho. Se ele disser "não sei", é `erro`: corrija e passe ao
próximo. Pista e "e o que isso custa?" são da sessão de capítulo.

**A nota segue as definições de acerto, hesitação e erro do `SKILL.md`** (§ 2,
"Registre de cabeça"), menos o "precisou de pista", que aqui não existe. Julgue
pelo `resposta` do card e, quando ele cita uma §, pelo livro. A formulação do
dono com outras palavras, mas certa, é `acerto`.

**Corrija só o que diverge**, em poucas linhas, citando a § que o card traz no
fim da resposta. Se o card não traz § ou você duvida do que o livro diz, leia a
§ na fonte do adaptador antes de corrigir: o card pode estar errado. Guarde a
nota (`acerto`, `hesitacao` ou `erro`) e a `chave` do item; nada é gravado
agora.

**Contestação da nota se resolve antes do próximo card.** Se o dono discordar
com argumento, confira o card e a § do livro. Se ele tiver razão, mude a nota;
se o card estiver errado, diga isso na hora, com a nota e a pergunta, para ele
corrigir depois (você não edita o card). Se não tiver, mantenha a nota e diga
em uma frase por quê.

**Card errado volta uma vez**, no fim da fila, para fixar. Vale a primeira
nota: acertar na volta não muda o que vai para o arquivo.

## 3. Fechar

Fechar é quando a fila acaba ou o dono escreve **"fechar"**. Grave **sem pedir
aprovação**: o `revisao.md` é estado mecânico, não conteúdo do dono. Só entram
os cards que ele respondeu; os que ficaram na fila continuam como estavam.

1. Grave, com um `--resultado` por card respondido e as mesmas notas do `vencidos`:

   ```bash
   python3 <pasta desta skill>/scripts/revisar.py gravar --estado <livro>/revisao.md \
     --resultado <chave>=<resultado> --resultado <chave>=<resultado> <notas>
   ```

   Com chave desconhecida ou resultado inválido o script sai com erro e não
   escreve nada: leia a mensagem, corrija a chamada e repita.
2. Confira, no mesmo arquivo:

   ```bash
   python3 <pasta desta skill>/scripts/revisar.py conferir --estado <livro>/revisao.md <notas>
   python3 <pasta desta skill>/scripts/count_cards.py <livro>/revisao.md
   ```

   O `conferir` tem de sair com 0, e o `count_cards.py` tem de dar 0 cards e
   nenhum aviso: o `revisao.md` fica fora do repeater, como o placar. Se algo
   falhar, ache e corrija antes de encerrar.
3. Termine com uma linha: acertos, hesitações, erros e quando vence o próximo.
   Para a data, rode `vencidos` de novo e leia `resumo.proximo_vencimento` (se
   `resumo.vencidos` não for 0, o próximo é hoje).

## O que este modo não faz

- **Não escreve** em nota de capítulo nem no `placar.md`, e não lê o `placar.md`:
  o placar é do modo de capítulo, e a revisão tem o estado dela.
- **Não cria card.** Erro na revisão volta amanhã com o mesmo card; card novo
  nasce no "fechar" da sessão de capítulo.
- **Não toca o banco do repeater** nem roda `repeater drill`.
- **Não reescreve card.** A chave vem da pergunta: corrigir só a resposta
  mantém o histórico, mas editar a pergunta cria um card novo e deixa a linha
  antiga órfã. Se o card precisa mudar, diga ao dono.

## No claude.ai

O conector grava o arquivo inteiro e o sandbox não vê o vault. O percurso é o
mesmo, com estes passos a mais:

1. Leia pelo conector as notas de capítulo e o `revisao.md` (se existir) e
   copie-os para o sandbox, numa pasta com o **nome da pasta do livro**: o `id`
   do frontmatter de um `revisao.md` novo sai desse nome. Se o `revisao.md` não
   existe, não crie cópia: aponte `--estado` para esse caminho no sandbox e o
   `gravar` o cria.
2. Passe `--hoje <AAAA-MM-DD>` em `vencidos` e em `gravar`, com a data do dono.
   O relógio do sandbox é UTC e erra o dia de quem estuda à noite ou de
   manhã cedo. Sem a data na conversa, pergunte.
3. No fechar, depois do `gravar`, grave pelo conector o `revisao.md` **inteiro**,
   tal como o script o deixou no sandbox.
4. Releia o `revisao.md` pelo conector, grave a releitura no sandbox e rode
   nela o `conferir` e o `count_cards.py`: o que conta é o que ficou no vault.
   O `repeater` não existe no claude.ai, e a revisão dispensa ele.
