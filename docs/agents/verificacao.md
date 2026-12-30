# Verificação

Adaptador da skill `verificar` neste repo (ADR 0030 em
`~/ObsidianVault/projects/workflow-ia/decisoes/supersedidas/`). O bloco abaixo é lido pelo
script da skill: globs do que mudou, dois espaços, o comando na raiz do repo.

```portoes
*                                                       ./precommit.sh
agents/**                                               python3 -I agents/tests/paralelo
agents/mods/**                                          for m in agents/mods/*/; do claude plugin validate "$m" && { [[ -f "${m}UPSTREAM" ]] || claude plugin test "$m"; } || exit 1; done
bash/.local/bin/logo                                    python3 -I -m unittest discover -s agents/tests -p 'test_*logo*.py'
vault/.local/bin/vault-vinculos                         python3 -I -m unittest discover -s agents/tests -p test_pendencias.py
vault/**|agents/skills/fechar/scripts/pendencias        ./vault/tests/vault-vinculos.sh
vault/**                                                python3 -I -m unittest discover -s vault/tests
bash/**                                                 python3 -I -m unittest discover -s bash/tests
es-de/**                                                python3 -I -m unittest discover -s es-de/tests
setup.sh|git/**|yazi/**|nvim/**|bash/.bashrc.d/**|es-de/**  python3 -I -m unittest discover -s tests
```

## Como testar à mão

- `nvim/**`: abrir o Neovim e exercitar o que mudou.
- `tmux/**`: `tmux source-file ~/.config/tmux/tmux.conf` e o atalho que mudou.
- `bash/**`: um terminal novo, e o comando ou atalho que mudou.
- `agents/**`: rode `./setup.sh` e depois `./healthcheck.sh` (diagnóstico da
  máquina, não portão); abra uma sessão nova do Claude Code e `/memory` ou a
  lista de skills, conforme o que mudou; uma trava se testa passando no stdin
  dela o JSON do evento que ela escuta.
- `agents/mods/**`: uma sessão interativa nova do Claude Code, provocando o que o
  mod mostra; o que ele recusou aparece numa linha esmaecida da conversa.
- `vault/**`: o comando do `~/.local/bin` que mudou, contra o vault real só em
  modo leitura.
- `es-de/**`: `./setup.sh` e `./healthcheck.sh`; depois abrir o ES-DE pelo menu de
  aplicativos e um jogo que passe pelo que mudou.
- `cloudflare/**`: numa sessão nova do Claude Code, dentro de um repo,
  `cf zones list` e `cf tunnels list` rodam sem perguntar e não deixam nada no
  `git status`; um `cf-write` pede aprovação.
