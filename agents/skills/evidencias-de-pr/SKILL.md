---
name: evidencias-de-pr
description: Captura as evidências de teste de uma PR no ambiente de UAT (tela do front, chamada de API no terminal, query com log ou gráfico do Grafana) e monta a seção `## Evidências` do corpo dela. Use quando o dono pedir as evidências de uma PR, de uma branch ou de uma mudança que vai virar PR.
metadata:
  surfaces: "code"
---

# Evidências de teste na PR

A seção `## Evidências` fecha o corpo da PR com **provas** tiradas do
ambiente de UAT: cada uma mostra uma mudança da PR funcionando, para quem
revisa e para quem só quer entender o que o código faz.

Quem captura é o script; você decide **o que** capturar. Essa decisão é o
**roteiro**: a lista das provas desta PR.

O script é `~/.claude/skills/evidencias-de-pr/scripts/evidencias.mjs` (rode com
`node`; `--help` diz os comandos). O formato do alvo e do roteiro, campo por
campo, está em `~/.claude/skills/evidencias-de-pr/reference.md`.

## 1. Ache o alvo

O **alvo** é o arquivo desta máquina que diz onde fica o UAT de um repo. Rode
`alvos --repo <owner/name>` com o repo da PR e leia de cada um a `descricao`,
as `notas` e o que ele tem (front, API, Grafana, listas de permitidos).

- Mais de um alvo para o repo: escolha pelo que cada um tem e pela
  `descricao`. Se a PR pede provas de dois, é uma captura por alvo.
- Alvo que a `descricao` diz não ser o UAT (produção, por exemplo) só entra
  quando o dono pediu.
- Arquivo em `invalidos`: diga ao dono qual é e o erro; ele não conta como
  alvo.
- Nenhum alvo: pare e diga ao dono que falta criar um, apontando o
  `reference.md`.

Pronto quando você sabe em que alvo cada tipo de prova pode ser tirada.

## 2. Leia a PR e escreva o roteiro

Leia o título, o corpo e a lista de arquivos da PR; abra o diff só dos arquivos
que decidem prova (rota ou tela, endpoint, log ou métrica).

Cada mudança da PR ganha um destino:

- **Tela:** a rota onde a mudança aparece. Se ela só aparece depois de uma
  interação, de uma falha de API ou de uma sessão expirada, o item leva os
  **passos** até lá, e o último é um `esperar` do texto que a mudança põe na
  tela. Os textos dos passos saem do diff. O que os passos não alcançam vai
  para o dono fotografar (passo 4). Em alvo cujas `notas` dizem que a tela é
  de um comando (`frontend.comando`), o item leva `seletor` (o elemento do
  diff) e, para interação, `args` do comando, no lugar de `passos`.
- **Endpoint:** a chamada que exercita o que mudou, com o status que ela deve
  devolver e a resposta filtrada para o trecho que prova a mudança quando ela
  é longa. Chamada que escreve só entra se o alvo permite e o dono pediu. Cada
  afirmação sobre a API é um grupo de `afirmacoesApi` (`legenda`, `onde`,
  `chamadas`), com a própria captura de terminal: chamadas de afirmações
  diferentes não dividem print.
- **Log:** uma query do Loki amarrada à chamada do terminal por `{trace_id}`
  ou, se o alvo tem `api.correlacao`, por `{correlation_id}`. Para provar que
  um erro **não** ocorreu, `ausencia: true` com `volume`, a query de volume do
  serviço na mesma janela.
- **Métrica:** o gráfico da query que a PR muda, por `promql`, ou pelo `id` do
  painel do dashboard.
- **Sem prova de UAT:** mudança que o ambiente não mostra (documentação, CI,
  contrato de agente, teste, refatoração sem efeito visível). Leva uma frase
  dizendo por quê. Log e métrica só em alvo com Grafana.

Cada item do roteiro prova uma mudança, e **você** escreve o texto dele; o
script só confere que os campos existem e têm uma linha, não o conteúdo. Os
campos, nesta ordem de leitura:

- `legenda`, a **Afirmação**: algo que o revisor verifica ("A grade mostra o
  horário em 24h"), não o que foi chamado. Obrigatória.
- `onde`, o **Onde conferir**: o campo ou a saída do print, o valor esperado e
  o valor que provaria o contrário ("o campo Início: espero 20:00; 8:00 PM
  provaria o contrário"). Obrigatório. É o único checkbox da seção e abre a
  legenda porque o revisor lê o topo: o que ele procura no print tem de estar
  ali, sem ele abrir o diff.
- `naoProva`, o **Não prova**: o que o print não cobre ("o horário de quem está
  em outro fuso"). Opcional; só entra quando o print dá a impressão de provar
  mais do que prova.

O script escreve o resto: o ambiente, o commit, a hora com fuso, o executor e o
`sha256` do print, numa linha de contexto por evidência. Item de `rotas` em
texto puro (`"/tela"`) não vale: não há onde pôr a Afirmação. Item sem mudança
correspondente sai; mudanças que o mesmo print prova dividem um item.

A afirmação vale o que o script confere: o texto do `esperar`, o status da
chamada, a linha de log, o volume da ausência. O que só a imagem mostra (um
alinhamento) vai na lista do passo 4 para o dono olhar.

O que as `notas` ou as listas de permitidos do alvo barram fica de fora, com o
motivo.

Pronto quando toda mudança da PR tem um destino: um item do roteiro, "sem prova
de UAT" ou "ficou de fora", os dois últimos com a razão.

Se nenhuma mudança virou item do roteiro, pule para o passo 4. A seção, então,
é o título `## Evidências`, a linha `Sem evidência de UAT: <a razão>`
e a lista do que ficou de fora; você a escreve, e não há pasta nem captura.

## 3. Capture

Rode `node -v >/dev/null` antes: o `node` do shell do dono pode ser função do
nvm que imprime "Now using node" no stdout e quebra o JSON do script. O
manifest está sempre em `<pasta>/manifest.json`; leia dele.

Grave o roteiro num arquivo temporário e rode
`capturar --alvo <alvo> --roteiro <arquivo> --out <pasta> --commit <sha ou imagem testada> --referencia <com o que compara>`.
Sem `--commit` ou `--referencia`, o cabeçalho da seção omite o campo.

Captura fora do roteiro (`--rota`, `--chamada`, os padrões do alvo) serve para
olhar: ela não leva Afirmação nem Onde conferir, e o bloco dela sai sem a linha
de Onde conferir. A seção de uma PR sai sempre de um roteiro.

A conferência é o `<pasta>/manifest.json`: `checks.all_ok` e, em cada
evidência, `ok` e `motivo`. As imagens são para o dono e para a PR; leia o
manifest e o `evidencias.md`, que traz a transcrição de cada print.

- Saída 1: erro de uso ou do script. A mensagem de uso lista o que corrigir
  no roteiro.
- Saída 2: alguma evidência falhou. Rode de novo uma vez; se repetir, a
  evidência fica de fora com o `motivo`.
- `motivo` de um passo: ele diz qual passo falhou, e `visiveis` lista o que a
  tela tinha. Corrija o roteiro por essa lista e capture de novo, uma vez.
- `motivo` falando em sessão ou login do Grafana: o dono roda
  `login --alvo <alvo>` e você captura de novo.
- `motivo` falando em `{correlation_id}` ou em volume: a resposta não trouxe o
  cabeçalho, ou o serviço estava parado na janela. Corrija a query ou deixe a
  evidência de fora.
- Dependência faltando: `doctor` diz qual e o que fazer.

Pronto quando cada item do roteiro tem `ok: true` no manifest ou está na lista
do que ficou de fora.

## 4. Mostre ao dono

Diga, nesta ordem:

1. cada evidência capturada e a mudança que ela prova;
2. o que ficou de fora ou sem prova de UAT, com a razão, e o que só a imagem
   mostra, com o arquivo para ele abrir;
3. a pasta, com o `evidencias.md` e as imagens, para ele abrir;
4. para cada tela que os passos não alcançaram, o comando `fotografar` pronto,
   com a rota, `--legenda`, `--onde`, `--nao-prova` se houver, e a mesma pasta: o dono roda no terminal dele, leva a
   tela ao estado e tecla Enter, e a evidência entra na seção.

Com captura, a seção é o `evidencias.md` como o script escreveu: cada item é
`### N. <afirmação>`, o checkbox `- [ ] **Onde conferir:** <onde>`, o
`**Não prova:**` quando há, a linha de contexto, o print e a transcrição
recolhida. Os checkboxes ficam `[ ]`: só o dono os marca, depois de ver print e
transcrição. O que você acrescenta ao fim dela são as linhas do item 2. Com
mais de uma captura, a seção tem um título só: junte os `evidencias.md` na
ordem em que capturou, cada um a partir do cabeçalho (a linha `Ambiente:` logo
abaixo do título), e renumere os `### N.`.

Pronto quando o dono respondeu se publica.

## 5. Publique, com o OK do dono

A seção entra no fim do corpo da PR, no lugar de uma `## Evidências`
que já exista; o resto do corpo fica igual. As imagens do `evidencias.md` são
nomes de arquivo da pasta (`./terminal-1.png`): cada uma vira uma URL antes de a
seção ir ao corpo. Imagem de evidência fica fora da branch.

O `doctor` diz, em `gh_attach`, se o `gh` desta máquina anexa imagem.

- `gh_attach: true`: edite o corpo com `--attach` anexando as imagens da pasta;
  a sintaxe é a do `--help` do comando de edição da PR.
- `gh_attach: false`, e `subir-print` no `PATH` (`command -v subir-print`):
  suba as imagens da pasta com ele (a sintaxe é a do `--help`) e troque cada
  nome de arquivo do `evidencias.md` pela URL que ele devolve.
- Nenhum dos dois: entregue a pasta e diga que as imagens entram arrastadas no
  editor da PR.

Pronto quando o corpo publicado tem a seção e cada imagem dela é uma URL que
abre, ou quando o dono recebeu a pasta.
