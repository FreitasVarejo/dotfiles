# Teste da branch `teste-wsl`

Branch só para teste: não vai para a `main` como está. Ela junta três coisas, todas a partir da `main` local de 14/12:

1. **Skill `diagrama-de-arquitetura`**: commits da `main` que ainda não estavam no GitHub. Eles trazem o quinto traço
   fixo (passo seguinte), a forma `fim`, o laranja de acesso a dado com a ponta seguindo o dado, e o cabeçalho de
   colunas da `Grade`.
2. **Logos nos documentos** (branch `logos-nos-documentos`): o comando `logo`, a skill `logos` e o selo de logo no
   diagrama.
3. **Skill `evidencias-de-pr`**: a seção montada como Afirmação, Onde conferir e Não prova (commits da `main`), quatro
   correções de texto no `reference.md` e dois exemplos do `reference.md` trocados por exemplos genéricos.

A rotina de CI/CD do diagrama **não** está aqui. A branch dela versiona a cópia de um arquivo de um repositório
privado, e este repositório é público.

## Preparar

```bash
cd ~/dotfiles
git fetch origin
git switch -c teste-wsl origin/teste-wsl
./setup.sh          # linka bash/.local/bin/logo e a skill nova `logos`
./healthcheck.sh    # avisa se faltar o CLI do Excalidraw (só a skill de diagramas usa)
```

Para voltar: `git switch main && ./setup.sh`. Depois, `find ~/.local/bin ~/.claude/skills -maxdepth 1 -xtype l`
lista os links que ficaram pendurados (o `logo` e a skill `logos`, que a `main` não tem); apague-os com `rm`.

## 1. Testes automáticos

```bash
./precommit.sh
python3 -I -m unittest discover -s agents/tests
python3 -I -m unittest discover -s bash/tests
```

**Esperado:**

- `precommit.sh` sai com 0.
- `agents/tests`: `Ran 1003 tests`, `OK`.
- `bash/tests`: `Ran 42 tests`, `OK`.

Foi o que deu na máquina em que a branch foi montada. Sem o CLI do Excalidraw ou sem navegador, os testes que
renderizam aparecem como `skipped`; isso não é falha.

## 2. Comando `logo`

O primeiro uso baixa os índices das fontes do `cdn.jsdelivr.net`. Sem acesso a ele, `LOGO_ESPELHO` troca o prefixo
(`logo --help`). O cache fica em `~/.local/share/logos/`.

| comando | esperado | código |
|---|---|---|
| `logo docker` | `~/.local/share/logos/cor/docker.svg` | 0 |
| `logo docker --variante mono` | `~/.local/share/logos/mono/docker.svg` | 0 |
| `logo python.org` | `~/.local/share/logos/cor/pythondotorg.svg` (o logo do Python, não o favicon) | 0 |
| `logo traefik` | saída padrão vazia; na saída de erro, "não achei" e a lista de parecidos ("Traefik Proxy"…) | 1 |
| `logo OpenAI --variante mono` | "não achei"; avisa que existe na variante cor | 1 |
| `logo docker --formato data-uri` | começa por `data:image/svg+xml;base64,` | 0 |
| `logo docker --formato img` | `<img src="https://cdn.jsdelivr.net/gh/gilbarbara/logos@875d71c…/logos/docker-icon.svg" alt="docker" height="20">` | 0 |
| `logo docker --formato json` | a ficha: fonte, versão, URL, licença, data, `sha256` | 0 |
| `logo --lista` | uma linha por entrada do cache: variante, chave, fonte, pedido | 0 |
| `logo` (sem pedido) | erro de uso | 2 |
| `logo redis --offline` com o Redis fora do cache | "sem rede (--offline)", sem baixar nada | 3 |

**O que observar:**

- Não achar nunca vira outro logo: com "Traefik" o comando lista "Traefik Proxy" como parecido, mas não o devolve.
- Pode testar com um site interno: o favicon de um host interno só é buscado quando o próprio pedido é interno. Um site
  público que aponte o ícone para a rede interna não leva o comando até lá.

## 3. Selo no diagrama

Precisa do CLI `excalidraw` (`@excalidraw/cli`) para renderizar. Primeiro ponha os logos no cache, nas duas
variantes:

```bash
for v in cor mono; do for n in Python PostgreSQL Redis Docker; do logo "$n" --variante "$v" >/dev/null; done; done
```

Salve como `selos.py`, numa pasta de teste:

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path.home() / ".claude/skills/diagrama-de-arquitetura"))
import gerador as rf

variante = sys.argv[1]                       # "cor" ou "mono"
d = rf.Doc()
d.logos = variante
g = rf.Grade(d)
g.titulo("Teste do selo", variante)
proxy = g.peca(rf.servico, 1, 1, rotulo="Roteador\nTraefik", logo="Traefik")
api = g.peca(rf.servico, 1, 2, rotulo="API\nPython", logo="Python")
banco = g.peca(rf.banco, 1, 3, rotulo="PostgreSQL", logo="PostgreSQL")
cache = g.peca(rf.banco, 2, 2, rotulo="Redis", logo="Redis")
g.fronteira(rf.host, [api, proxy, banco, cache], "servidor", logo="Docker")
rf.sincrono(d, proxy, api, rotulo="HTTP")
rf.acesso_dado(d, api, banco)
rf.acesso_dado(d, api, cache)
g.legenda(pos="baixo-esq")
g.montar()
rf.salvar_cena(d, f"selos-{variante}.excalidraw")
print("faltando:", d.logos_faltando)
```

```bash
for v in cor mono; do
  python3 -I -B selos.py "$v"
  excalidraw render "selos-$v.excalidraw" --out "selos-$v.png" --scale 2
  excalidraw check --strict "selos-$v.excalidraw"
done
```

**Esperado:**

- Na saída de erro, `logo: "Traefik" não está no cache (cor); rode: logo "Traefik" --variante cor` (e o mesmo para
  `mono`), e na saída padrão `faltando: ['Traefik']`.
- O PNG tem um selo (placa branca com o logo) no canto de cima à direita da API, do PostgreSQL, do Redis e da fronteira
  "servidor" (Docker). O Roteador sai sem selo. Forma e nome das peças não mudam. A legenda não ganha item por logo.
- Em `mono` os logos saem numa tinta só. O Redis em `mono` é um "R" cursivo: é o desenho que o simple-icons 16.41.0
  publica com esse nome.
- O `check --strict` só acusa `tight_text` (4 avisos, o esperado da skill). Nenhum `shape_overlap` por causa do selo.

Pelo agente: peça um diagrama de arquitetura com logos ("desenhe a topologia X com o logo de cada tecnologia"). O agente
deve achar a skill `logos`, rodar `logo` antes de gerar e dizer o que não achou, sem trocar por um parecido.

## 4. Skill de diagramas, as mudanças da `main`

Peça ao agente um diagrama de fluxo (por exemplo, os passos de um job de CI) e um de estados.

**Esperado:**

- Passo seguinte: seta cheia azul, larga, sem rótulo obrigatório.
- Fim do fluxo: forma `fim` em pílula. A forma de parada fica só para falha.
- Acesso a dado: seta laranja cuja ponta segue o dado (grava: ponta no banco; lê: ponta em quem lê; lê e grava: ponta
  dupla).
- Com `g.cabecalho(col, "Ator")`: o nome do ator no topo da coluna e a linha entre colunas, que some onde uma seta
  corre paralela a ela.

O `catalogo.png` e os `exemplo-*.png` da skill mostram as formas e os traços.

## 5. Skill `evidencias-de-pr`

Use num repositório com alvo de UAT configurado: "capture as evidências da PR N".

**Esperado na seção `## Evidências`:**

- Cada evidência é um item `### N. <afirmação>`: o que o revisor pode verificar, não o que foi chamado.
- Embaixo, `- [ ] **Onde conferir:** …` e, quando houver, `**Não prova:** …`.
- Uma linha de contexto por evidência: `Ambiente: … · Commit: … · Hora: … · Executor: … · sha256: …` (o executor é o
  `user.name` do git do repositório).
- Cada afirmação sobre a API tem a própria captura de terminal; chamadas de afirmações diferentes não dividem print.
- O print aparece na seção, e a transcrição inteira vem recolhida.

O formato campo por campo está em `agents/skills/evidencias-de-pr/reference.md`.

## O que relatar

Para cada seção: o comando, o que saiu e o que era esperado. Com o PNG do selo nas duas variantes, dá para escolher
entre logo colorido e de uma cor só, a decisão que ficou em aberto.
