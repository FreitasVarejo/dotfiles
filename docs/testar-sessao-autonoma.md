# Testar a branch `teste-sessao-autonoma-13-12`

Branch de teste: não vai para a `main` como está. Junta seis frentes feitas
numa sessão autônoma em 13/12, cada uma com a sua branch de origem (o nome
está no título de cada seção). Se uma frente passar e outra não, funde-se
só a que passou.

Serve para qualquer máquina com o `~/dotfiles` instalado. O que depende do
Claude Code está marcado **[Claude Code]**; numa máquina sem ele, esses passos
ficam para outra.

## 0. Antes de trocar de branch

Anote o estado de agora; ele importa para a seção 3.

```bash
ls -ld ~/.ssh ~/.config/systemd ~/.config/systemd/user
cd ~/dotfiles && git status --short
```

Se `ls` mostra `~/.ssh -> .../dotfiles/ssh/.ssh` (uma seta), esta máquina
tem o problema que a seção 3 conserta: **não rode `git add -A` no
`~/dotfiles` até terminar a seção 3**, porque a chave ssh está dentro do
repo, que é público.

Pegue a branch (a árvore precisa estar limpa; se o `git status` acusar algo,
`git stash` antes):

```bash
cd ~/dotfiles
git fetch origin
git switch teste-sessao-autonoma-13-12
```

Para voltar a qualquer momento: seção 8.

## 1. Portões sem instalar nada

```bash
cd ~/dotfiles
./precommit.sh
```

Esperado: saída 0, todas as linhas `[OK]` (ferramenta ausente vira aviso,
não falha).

## 2. Suíte em paralelo (`portao-da-suite-em-paralelo`)

O portão de `agents/**` em `docs/agents/verificacao.md` passa a chamar
`agents/tests/paralelo`, que roda um processo por classe de teste. No
notebook: 110 s em série, 15 s em paralelo, mesmos testes.

```bash
cd ~/dotfiles
time python3 -I agents/tests/paralelo
time python3 -I -m unittest discover -s agents/tests 2>&1 | tail -3
```

Esperado:

- as duas terminam em `OK` (ou `OK (skipped=N)`);
- o `Ran N tests` é **o mesmo** nas duas. Testes que dependem de ferramenta
  ausente na máquina são pulados nas duas, então o N e os pulados podem
  diferir de outra máquina (918 no notebook), mas não entre si;
- a paralela leva uma fração da serial. O padrão de `-j` é o menor entre 16 e
  o número de núcleos (`nproc`).

Falha de propósito, para ver a saída de erro:

```bash
sed -i 's/assertTrue(SCRIPT.is_file()/assertTrue(not SCRIPT.is_file()/' agents/tests/test_padrao_sem_fable.py
python3 -I agents/tests/paralelo; echo "saída: $?"
git checkout -- agents/tests/test_padrao_sem_fable.py
```

Esperado: saída 1, um bloco `FALHOU: test_padrao_sem_fable.py::<Classe>`
por classe afetada, com a saída inteira dela, nenhuma saída das classes
verdes, e `FAILED (unidades=…)` na última linha.

## 3. Instalação sem dobrar pasta de estado (`instalacao-do-zero-em-container`)

O problema: quando `~/.ssh` não existe antes do primeiro `./setup.sh`, o stow
cria um link para a pasta inteira do pacote (`~/.ssh -> dotfiles/ssh/.ssh`).
Daí em diante a chave gerada, o `known_hosts` e o `config.local` moram dentro
do repo. O mesmo vale para `~/.config/systemd`.

O que mudou:

- `setup.sh` cria `~/.ssh` (modo 700), `~/.config/systemd/user` e
  `~/.config/bookorbit` como diretório real **antes** do stow (mapa
  `STATE_DIRS`). Se a pasta já é link para o repo, só avisa e não mexe;
- `.gitignore` ignora `ssh/.ssh/*` fora `config` e `lan-probe.sh`, e os
  `*.wants/` do systemd do pacote `vault`;
- `ssh/hooks/check.sh` e `vault/hooks/check.sh` falham quando a pasta é
  link para dentro do repo.

### 3a. Se a seção 0 mostrou a seta (pasta dobrada)

Primeiro, veja o aviso novo sem mudar nada:

```bash
cd ~/dotfiles
./healthcheck.sh 2>&1 | grep -i "dobrou\|não é link"
```

Esperado: `[ERROR] /home/<você>/.ssh é link para dentro do repo (o stow
dobrou a pasta): chaves e known_hosts caem nele.`

Desfazer a dobra (os arquivos não saem do disco em momento nenhum):

```bash
cd ~/dotfiles
git status --short --ignored ssh/.ssh       # o que não é versionado é da máquina: anote
rm ~/.ssh                                    # apaga só o link
mkdir -m 700 ~/.ssh
mv ssh/.ssh/<cada arquivo anotado> ~/.ssh/   # id_*, known_hosts, config.local…
./setup.sh
```

O mesmo para `~/.config/systemd`, se ele também era link (lá os arquivos da
máquina são os `*.wants/`).

### 3b. Conferir (com ou sem dobra antes)

```bash
ls -ld ~/.ssh                   # diretório, drwx------
ls -l ~/.ssh/config             # link para ~/dotfiles/ssh/.ssh/config
ls -ld ~/.config/systemd/user   # diretório, sem seta
cd ~/dotfiles && git status --short --ignored ssh/
./healthcheck.sh 2>&1 | grep -i "\.ssh\|dobrou"
```

Esperado: `~/.ssh` é diretório real com modo 700; `~/.ssh/config` é link;
`git status` não lista chave nenhuma em `ssh/`; o healthcheck diz
`[OK] /home/<você>/.ssh não é link para o repo` e não tem linha "dobrou".
`ssh` para um host conhecido continua funcionando.

### 3c. Opcional, se a máquina tem podman ou docker

```bash
cd ~/dotfiles
./tests/instalacao-do-zero.sh               # esperado: sete "ok:" e "TUDO VALE"
./tests/instalacao-do-zero.sh --ref origin/main   # esperado: "FALHARAM 5", com ssh/.ssh/id_ed25519 no git status
```

Ele roda o `setup.sh` numa cópia do repo dentro de um Fedora limpo; o repo
vivo não é montado. A primeira vez baixa a imagem.

## 4. `portoes` com raiz e `--desde` (`verificar-alcanca-outra-raiz`)

O script da skill `verificar` aceita a raiz do repo como argumento e
`--desde REF` para contar o que já foi commitado. Antes, de dentro de uma
worktree ou com tudo commitado, ele respondia "Nada mudou", gravava o
carimbo e não rodava portão nenhum.

Rode de fora do repo, para provar que o argumento vence o diretório atual:

```bash
P=~/dotfiles/agents/skills/verificar/scripts/portoes
cd /tmp
$P --help
$P ~/dotfiles --desde origin/main
$P ~/dotfiles
$P ~/dotfiles --desde nao-existe; echo "saída: $?"
```

Esperado, na ordem:

1. uso com `RAIZ` e `--desde REF`, sem rodar nada;
2. `Repo: /home/<você>/dotfiles`, `Mudou (N): …` com os arquivos desta
   branch, os portões rodando (`== ok: …`) e `Carimbo gravado`;
3. `Nada mudou em relação ao HEAD.` e, embaixo, a dica de passar
   `--desde <ref>`;
4. `Ref desconhecido em --desde: 'nao-existe' …` e saída 2.

O carimbo e os logs ficam dentro de `.git/`; não sujam a árvore.

**[Claude Code]** Numa sessão que editou arquivo numa worktree de outra
pasta, deixe a trava do Stop bloquear: o motivo passa a terminar com
"Quando a raiz não é o diretório da sessão, ela vai como argumento da skill:
`/verificar <raiz>`", e a skill roda `portoes <raiz>` sem `cd`.

## 5. `claude-uso repertorio` (`uso-de-skills-nos-transcritos`)

Subcomando novo: três tabelas (Skills, Subagentes, Travas) com quanto cada
uma foi usada e quando, e a linha `Nunca usadas no período:`. Lê só os
transcritos do Claude Code; não escreve nada.

```bash
U=~/dotfiles/bash/.local/bin/claude-uso
$U repertorio --help
$U repertorio --desde 2026-11-13
cd ~/dotfiles && python3 -I -m unittest discover -s bash/tests 2>&1 | tail -3
```

Esperado:

- o `--help` diz o que cada coluna conta (modelo = chamada da ferramenta
  Skill; dono = `/comando` digitado);
- sem Claude Code na máquina (sem `~/.claude/projects`): as skills instaladas
  aparecem todas com `nunca`, e o rodapé diz `Sem transcripts: … não existe.`
  Saída 0, sem erro;
- **[Claude Code]** com transcritos: números de verdade em cerca de 1 s;
- os testes de `bash/tests` terminam em `OK`.

## 6. Trava `padrao-sem-fable` (`padrao-salvo-sem-fable`)

O `/model` com Enter grava o modelo escolhido como padrão em
`~/.claude/settings.json`; só a tecla `s` troca a sessão sem gravar. A trava
roda a cada prompt (evento `UserPromptSubmit`): se o `model` salvo contém
`fable` e o repo declara outro em `agents/settings/claude.json`, devolve só
essa chave ao valor do repo e avisa numa linha. A sessão que escolheu Fable
segue em Fable (o `model` do settings só vale no reinício). Nunca bloqueia
o prompt.

À mão, sem tocar no settings de verdade (funciona sem Claude Code):

```bash
T=$(mktemp -d)
printf '{"a": 1, "model": "fable", "b": 2}' > $T/s.json
echo '{}' | CLAUDE_SETTINGS=$T/s.json ~/dotfiles/agents/travas/padrao-sem-fable; echo
cat $T/s.json
echo '{}' | CLAUDE_SETTINGS=$T/s.json ~/dotfiles/agents/travas/padrao-sem-fable; echo "saída: $?"
```

Esperado: a primeira chamada imprime
`{"systemMessage": "O padrão salvo estava em Fable e voltou para `opus` …"}`;
o arquivo fica com `"model": "opus"` e `a` e `b` no mesmo lugar; a segunda
não imprime nada e sai 0.

**Não rode a trava sem `CLAUDE_SETTINGS`**: sem a variável ela lê e pode
escrever o `~/.claude/settings.json` de verdade.

**[Claude Code]**, depois do `./setup.sh` desta branch:

1. `grep -c padrao-sem-fable ~/.claude/settings.json` → 1 (a trava foi registrada);
2. numa sessão nova: `/model`, Fable, Enter;
3. no prompt seguinte aparece
   `UserPromptSubmit says: O padrão salvo estava em Fable e voltou para `opus` …`,
   e a sessão continua respondendo em Fable;
4. `grep '"model"' ~/.claude/settings.json` → `opus`;
5. outra sessão nova abre em Opus.

## 7. Textos de contrato (`contradicoes-dos-contratos`)

Só texto; nada para rodar. Leia o diff:

```bash
cd ~/dotfiles
git diff origin/main -- agents/instructions/user.md .claude/rules/agents.md AGENTS.md vault/.local/bin/freitask
```

Esperado:

- `user.md`: "Caminho fora do repo começa em `~/`…";
- `.claude/rules/agents.md`: as ADRs 0004, 0006, 0010, 0011, 0017, 0026, 0028
  e 0041 citadas como estando em `supersedidas/`;
- `AGENTS.md`: o wrapper do freitask descrito como shim sobre o binário do
  cargo, com ponteiro para `freitask help`;
- o shim do freitask muda só o comentário do topo.

## 8. Voltar

```bash
cd ~/dotfiles
git switch main
./setup.sh
```

O `setup.sh` da `main` tira do settings a trava `padrao-sem-fable` (as travas
do repo que não estão mais declaradas saem) e restaura o texto antigo das
outras. As pastas criadas na seção 3 ficam: são diretórios vazios ou com os
seus arquivos, e não fazem mal. O `.gitignore` volta ao da `main`; se a dobra
foi desfeita, os arquivos da máquina já não estão dentro do repo.

## O que trazer de volta

Por seção, `passou` ou a saída que divergiu do esperado. Em especial:

- seção 0: a saída do `ls -ld` (se havia dobra, é o achado mais
  importante);
- seção 2: os dois `Ran N tests` e os dois tempos;
- seção 3: o healthcheck antes e depois.
