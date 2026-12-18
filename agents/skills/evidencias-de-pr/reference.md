# Referência: alvo, roteiro, comandos e saída

Script: `scripts/evidencias.mjs` (Node ESM). Modelo de alvo: `scripts/alvo.exemplo.json`.

## Onde fica cada coisa

| O quê | Onde (respeita `XDG_*`) |
| --- | --- |
| playwright, Chromium, `bin/` (`freeze`, `fx`, `xh`) | `~/.local/share/evidencias/` |
| um alvo por arquivo | `~/.config/evidencias/alvos/<nome>.json` (nunca entra no repo) |
| perfis do navegador | `~/.local/state/evidencias/perfil-*` (guardam sessão: credencial, não se copia) |
| saída padrão | `~/.local/state/evidencias/out/<carimbo>/` |

`freeze`, `fx` e `xh` são procurados no `PATH` e depois em `~/.local/share/evidencias/bin/`.
`tmux` e (só com túnel) `ssh` vêm do sistema.

## Comandos

```bash
node evidencias.mjs doctor                          # JSON, só leitura; exit 0 se dá para capturar, 1 se falta algo
node evidencias.mjs instalar                        # playwright 1.63.0 e Chromium em ~/.local/share/evidencias
node evidencias.mjs alvos [--repo owner/name]       # JSON, só leitura
node evidencias.mjs login --alvo <a>                # janela do Chromium: logar no Grafana, uma vez por perfil
node evidencias.mjs capturar --alvo <a> [--roteiro <arquivo.json>] [--out <pasta>] [--commit <sha ou imagem>] [--referencia <texto>]
node evidencias.mjs capturar --alvo <a> [--rota /x ...] [--chamada "GET /x" ...] [--rotulo txt]
node evidencias.mjs fotografar --alvo <a> --rota </x> --legenda "<a Afirmação>" --onde "<o Onde conferir>" [--nao-prova "<o que não prova>"] --out <pasta> [--rotulo txt]
```

`--alvo` é um nome (resolve `~/.config/evidencias/alvos/<nome>.json`) ou um caminho (`/` ou `.json` no valor).
`--roteiro` não se mistura com `--rota`, `--chamada` e `--rotulo`. `--commit` (o commit ou a imagem testada) e `--referencia` (com o que se compara: a produção, a `main`) são uma linha cada e valem com roteiro; sem eles o cabeçalho da seção omite o campo. `--chamada` aceita `"METODO /caminho [status esperado]"`. `--painel <alvo tmux> [--tmux-socket <s>]`
troca as chamadas pela captura de um painel do tmux que já existe (não se mistura com chamadas).
`instalar` não instala `freeze`, `fx`, `xh` nem `tmux`: diz onde pô-los (o `xh` é o binário de release de https://github.com/ducaale/xh/releases).

`doctor` devolve `node`, `playwright`, `chromium` (presente ou não), `tmux`, `freeze`, `fx`, `xh`, `ssh`, `gh`,
`gh_attach` (o `gh pr edit --help` cita `--attach`; `gh_attach_comando` diz qual comando foi olhado), `alvos`, `faltando` (o que impede capturar, uma linha
de remédio cada) e `avisos`.

`alvos` devolve `{ "alvos": [...], "invalidos": [...] }`. Cada alvo: `nome`, `repos`, `descricao`, `notas`,
`frontend`, `api`, `grafana` (booleanos), `rotasPermitidas`, `metodosPermitidos`, `caminhosPermitidos` (lista ou
`null`). `invalidos` é a lista de `{ "arquivo", "erro" }` dos arquivos com JSON quebrado ou alvo mal formado (com
`--repo`, eles continuam na lista). Leia as `notas` antes de montar o roteiro.

## Alvo

Um JSON por ambiente. `frontend`, `api` e `grafana` são opcionais: ausente ou `null` = o ambiente não tem, e pedir
no roteiro o que ele não tem é erro de uso.

| Campo | Tipo | Significado |
| --- | --- | --- |
| `nome` | texto | vai para o manifest; se faltar, o nome do arquivo |
| `repos` | lista de `owner/name` | repos que este alvo serve (`alvos --repo` filtra) |
| `descricao` | texto, uma linha | é o `Ambiente:` do cabeçalho do `evidencias.md` |
| `notas` | lista de textos | para o agente ler (limites do ambiente) |
| `perfil` | caminho | perfil persistente do navegador; padrão `~/.local/state/evidencias/perfil-<nome>` |

### `frontend`

| Campo | Significado |
| --- | --- |
| `url` | base do front (obrigatório) |
| `rotas` | rotas capturadas quando não há roteiro (padrão `["/"]`) |
| `rotasPermitidas` | guarda: lista exata; rota fora dela é recusada, e o caminho final de uma tela com passos (ou do `fotografar`) também |
| `viewport` | `{ "width", "height" }` da página |
| `login` | `{ "metodo", "caminho", "esperado" }`: chamada que abre a sessão antes das páginas (pelo contexto, que divide os cookies com elas) |
| `entrar` | rota da tela de entrar; cair nela reprova a evidência (salvo com `urlEsperada` igual a ela) e ela passa pela guarda do caminho final mesmo fora de `rotasPermitidas` |
| `comando` | lista de argumentos (o programa e o resto, **sem shell**) que tira a tela no lugar do navegador nativo: ver "Tela delegada a um comando". Com ele, `passos` e `bloquear` não valem |
| `permiteEscrita` | `true` libera requisição que não seja `GET`, `HEAD` ou `OPTIONS` nos passos das telas; padrão `false` (ver "Passos da tela") |

### `api`

| Campo | Significado |
| --- | --- |
| `base` | base da API (obrigatório) |
| `preparo` | linhas de shell rodadas no tmux privado antes do `clear`, fora do print (login que grava a sessão do `xh`, `export` de token lido de um guardador de segredo). Não vão para o log. O `xh` do preparo é o de verdade |
| `tokenOrigem` | texto de uma linha: de onde vem o token (`SSO da empresa`, `login de desenvolvimento`...), **nunca o valor**. Com ele, toda chamada que não é `anonima` usa a sessão `$EVID_SESSAO` (`xh --session-read-only`), e o print leva a linha `Authorization: <omitido> · token: <origem>`. O `preparo` tem de gravar a sessão (`xh --session "$EVID_SESSAO" POST .../login` guarda o cookie; `xh --session "$EVID_SESSAO" --offline GET <url> "Authorization:Bearer $TOKEN"` guarda um cabeçalho sem mandar nada). Sem o arquivo no fim do preparo, a captura falha |
| `correlacao` | nome do cabeçalho da resposta que traz o id de correlação (`"x-correlation-id"`). O script lê esse cabeçalho de cada chamada do arquivo da resposta (não do print), mostra-o no print mesmo que `cabecalhosResposta` não o liste, e o devolve em `chamadas[].correlacao` do manifest. Habilita `{correlation_id}` na query do Loki |
| `cabecalhosResposta` | lista dos cabeçalhos da **resposta** que o print mostra; padrão `["x-correlation-id", "x-request-id", "date"]`. O print nunca mostra os cabeçalhos do request |
| `metodosPermitidos` | guarda: ex. `["GET"]` |
| `caminhosPermitidos` | guarda: lista exata de caminhos |
| `chamadasPadrao` | `[{ "metodo", "caminho", "esperado"? }]` usadas sem roteiro. Sem ele (e sem roteiro nem `--chamada`) não há chamada, nem trace id, nem terminal |

O terminal mostra o nome da variável, nunca o valor: o script não expande segredo no Node. Ele exporta no shell do tmux, antes do
`preparo`, `EVID_TMP` (pasta temporária da execução, apagada no fim) e `EVID_SESSAO` (`$EVID_TMP/sessao.json`, o arquivo de sessão do
`xh`, que o script deixa em modo 600). `api.argsCurl` saiu: um alvo que o tem é inválido.

### `grafana`

| Campo | Significado |
| --- | --- |
| `url` | base do Grafana (obrigatório); com `tunel`, aponta para a porta local |
| `orgId` | padrão 1 |
| `tunel` | `{ host, container, rede, portaContainer, portaLocal }`: o script lê o IP do container por `ssh <host> docker inspect` e abre `ssh -N -L` como filho (`ControlMaster=no`), morto no fim. Só abre se a captura usa Loki ou painel |
| `loki` | `datasourceUid`, `query` (padrão, com `{trace_id}`), `seletorLinhas`, `seletorQuery`, `seletorLogs`, `seletorSemLogs` (o painel "Logs" quando a query volta vazia), `seletorVolume` (o painel "Graph" da query de volume), `tetoMs` (60000), `ingestaoMs` (15000: quanto o log leva a chegar ao Loki depois da chamada), `janelaMin` (15, usado sem chamadas) |
| `prometheus` | `datasourceUid` (o do Prometheus, para o `promql` direto e quando o painel não o diz), `dashboardUid` (padrão do alvo), `janelaMin` (30), `paineis` (mesma forma do item de `paineis` do roteiro; padrão sem roteiro), `seletorQuery`, `seletorGrafico` (o painel "Graph" do Explore), `seletorCarregando` |

Todo seletor tem padrão no código, calibrado para o Grafana 11.4; em outro Grafana, recalibrar no alvo. Não há Tempo.

## Roteiro

O que **esta** captura prova. Com `--roteiro`, captura só o que está listado; chave ausente ou lista vazia = nada
daquele tipo. Sem `--roteiro`, vale o padrão do alvo (`frontend.rotas`, as chamadas padrão, `grafana.loki.query`,
`grafana.prometheus.paineis`).

```json
{
  "rotulo": "PR 123",
  "afirmacoesApi": [
    { "legenda": "A API devolve a lista", "onde": "o corpo de /api/exemplo: espero itens com ao menos um elemento; lista vazia provaria o contrário",
      "naoProva": "o desempenho com listas grandes",
      "chamadas": [ { "metodo": "GET", "caminho": "/api/exemplo", "fx": ".itens[0]", "esperado": 200 },
                    { "metodo": "GET", "caminho": "/metrics", "grep": "^prefixo_" } ] },
    { "legenda": "A rota pública não pede login", "onde": "a linha HTTP: espero 200; 401 provaria o contrário",
      "chamadas": [ { "metodo": "GET", "caminho": "/api/publico", "anonima": true } ] },
    { "legenda": "O POST cria o item", "onde": "a linha HTTP: espero 201; 4xx provaria o contrário",
      "chamadas": [ { "metodo": "POST", "caminho": "/api/x", "corpo": { "a": 1 }, "esperado": 201 } ] }
  ],
  "rotas": [ { "rota": "/outra", "legenda": "A tela mostra o horário em 24h", "onde": "o campo Início: espero 20:00; 8:00 PM provaria o contrário" },
             { "rota": "/tela", "legenda": "O formulário abre com os campos em 24 h", "onde": "o campo Início: espero 20:00; 8:00 PM provaria o contrário",
               "naoProva": "o horário de quem está em outro fuso", "bloquear": ["/api/exemplo"], "urlEsperada": "/tela",
               "passos": [ { "clicar": "+ Novo horário" }, { "preencher": "Início", "valor": "20:00" }, { "esperar": "Dia da semana" } ] } ],
  "loki": [ { "legenda": "Log da requisição", "onde": "a linha com level=info: espero o caminho /api/exemplo",
              "query": "{app=\"x\"} |= \"{trace_id}\"" } ],
  "paineis": [ { "dashboardUid": "abc", "id": 15, "legenda": "Taxa de requisições", "onde": "a série req/s: espero acima de zero; zero provaria o contrário" },
               { "promql": "sum(rate(x_total[5m]))", "legendFormat": "req/s", "legenda": "Taxa direto da query", "onde": "a série req/s: espero acima de zero" } ]
}
```

A forma curta de um grupo só, para o caso de uma afirmação sobre a API: `"chamadas": [...]`, `"legendaChamadas"`,
`"ondeChamadas"` e, se houver, `"naoProvaChamadas"`, no topo do roteiro. As duas formas juntas são erro de uso.

| Chave | Regra |
| --- | --- |
| `rotulo` | texto; vai na faixa do print do front e, na captura fora do roteiro (`--rotulo`), no título descritivo |
| `chamadas` | `metodo` (padrão GET), `caminho` (começa por uma única `/`), `corpo` opcional (só POST, PUT, PATCH, DELETE): vira `xh <M> <url> --raw '<json>' content-type:application/json`. Opcionais, no máximo um dos dois filtros: `fx` (expressão passada ao `fx` no lugar do `.`; resposta JSON) ou `grep` (a resposta sai por `grep -E '<padrão>' <arquivo>`; resposta em texto), digitados entre aspas simples, uma linha, e o comando aparece no print (o filtro roda sobre o corpo da resposta; com filtro, o corpo não aparece duas vezes). `anonima: true` tira a sessão do alvo daquela chamada (o `preparo` roda igual). `esperado`: o status que a chamada deve devolver, um inteiro de 100 a 599 (`401`) ou uma lista (`[200, 404]`); sem ele vale qualquer 2xx. As de um grupo saem num print de terminal só, com um `traceparent` por chamada. Vale dentro de cada grupo de `afirmacoesApi`, ou no topo (forma curta, um grupo só) |
| `afirmacoesApi` | lista de grupos `{ "legenda", "onde", "naoProva"?, "chamadas" }`: uma afirmação sobre a API, com as chamadas que a provam (lista não vazia, cada uma como em `chamadas`). Cada grupo tem a **própria captura de terminal** e a própria evidência `terminal-<n>`, na ordem da lista; o print de um grupo só mostra as chamadas dele. Não se mistura com a forma curta (`chamadas`, `legendaChamadas`, `ondeChamadas`, `naoProvaChamadas`): as duas juntas são erro de uso. O `chamada: <n>` do `loki` conta as chamadas na **ordem global**, grupo a grupo, a partir de 1 |
| `legendaChamadas`, `ondeChamadas`, `naoProvaChamadas` | a forma curta: a Afirmação, o Onde conferir (obrigatórios com `chamadas`) e o Não prova (opcional) do grupo único. Sem `chamadas`, não valem |
| `rotas` | objeto `{ "rota", "legenda", "onde", "naoProva"?, "bloquear", "urlEsperada", "passos" }` (os três últimos: "Passos da tela") ou, com `frontend.comando` no alvo, `{ "rota", "legenda", "onde", "naoProva"?, "urlEsperada", "seletor", "args" }` ("Tela delegada a um comando"); uma evidência `frontend-<n>` por item. Item em texto puro (`"/tela"`) é erro de uso: não tem onde pôr a Afirmação e o Onde conferir |
| `loki` | `query` (obrigatória), `legenda`, `onde`, `naoProva`, `titulo` (sinônimo de `legenda`; valendo os dois, vale `legenda`), `chamada` (inteiro a partir de 1: a chamada, contada na ordem global (grupo a grupo em `afirmacoesApi`; na forma curta, a lista `chamadas`), cujo `date` ancora a janela e cujo id de correlação entra na query), `ausencia` e `volume` ("Prova de ausência"). Uma evidência `loki-<n>` por item. `{trace_id}` na query vira o trace id da execução; `{correlation_id}`, o id que a resposta da chamada devolveu (a query é montada depois da resposta) |
| `paineis` | Ou `promql` (a query; `legendFormat` e `datasourceUid` opcionais), ou `id` (inteiro; `dashboardUid` cai no do alvo; `titulo` opcional): com `id`, a query e o `legendFormat` saem do JSON do dashboard pela API do Grafana, na sessão do navegador, sem abrir a edição. Os dois juntos, ou nenhum, são erro de uso. `legenda`, `onde` e `naoProva`. Uma evidência `prometheus-<id>` por item com `id` e `prometheus-q<n>` por item com `promql`. O gráfico sai do **Explore do Prometheus** com período absoluto (`janelaMin` até a hora do fim da chamada, ou de agora); a evidência leva o link do Explore, o do painel (só com `id`: `viewPanel`), os dois recortes (a query e o gráfico) e a transcrição do `/api/ds/query` que a página faz. Query com variável do dashboard (`$instance`) reprova com o motivo: o Explore não a conhece (`$__rate_interval` e as embutidas passam) |

Rota e caminho precisam começar por uma única `/` (`//outro.host/x` é recusado) e a URL resolvida precisa ter a
origem de `frontend.url` ou de `api.base`; a checagem é antes da rede.

### Passos da tela

Para a mudança que só aparece depois de um clique, de uma falha de API ou de uma sessão expirada. Um item de `rotas`
aceita, além de `rota` e `legenda`:

| Campo | Regra |
| --- | --- |
| `bloquear` | lista não vazia de caminhos (começam por uma única `/`, sem query). Valem **antes** de abrir a rota: a requisição da página cujo caminho é igual a um deles, ou começa por ele seguido de `/` ou `?`, é abortada (`/api/exemplo` bloqueia `/api/exemplo`, `/api/exemplo/1` e `/api/exemplo?x=1`, não `/api/exemplos`). Serve para provar a tela de falha |
| `passos` | lista de passos, rodados em ordem depois de a rota carregar e antes do print. **O último tem de ser `esperar`**: é a asserção de que a tela chegou ao estado que a mudança promete |
| `urlEsperada` | caminho (sem query) em que a página deve estar na hora do print; o caminho final tem de ser igual a ele (a barra final não conta). Sem ele, vale a regra de sempre: a rota pedida, e cair na tela de entrar reprova. Com ele igual a `frontend.entrar`, a regra da tela de entrar não se aplica (prova de sessão expirada). Fora de `rotasPermitidas` (e diferente de `entrar`) é erro de uso |

Cada passo é um objeto com **exatamente um verbo**:

| Verbo | Faz |
| --- | --- |
| `clicar` (texto) | acha por nome acessível exato entre os papéis `button`, `link`, `tab`, `menuitem`, `checkbox`, `radio`, `switch`, `option` e, se não houver, por texto exato. Opcionais: `papel` (restringe a um papel, sem o recurso ao texto) e `n` (1 = o primeiro, quando há mais de um; em ordem de tela) |
| `preencher` (rótulo) + `valor` | campo pelo rótulo (`getByLabel`), depois pelo placeholder |
| `selecionar` (rótulo) + `valor` | opção de um `<select>` pelo texto visível, o `<select>` achado pelo rótulo |
| `tecla` | uma tecla do Playwright (`Escape`, `Enter`, `Tab`...) |
| `apagarCookies: true` | limpa os cookies do contexto que valem para a origem de `frontend.url`; os de outras origens do perfil ficam. O item que o usa roda depois dos outros, sozinho, com login novo antes |
| `esperar` (texto) | espera o texto (trecho, sem diferenciar caixa) ficar visível |

Textos são de uma linha. Cada passo tem teto de 5 s.

**Passo que falha reprova a evidência** (não é erro do script) e não tira print. O `motivo` diz o número, o verbo, o
alvo e o que houve: `passo 1 (clicar "+ Novo horário"): nenhum elemento com esse nome`, ou
`passo 1 (clicar "Duplo"): 2 elementos; use "papel" ou "n"`. A evidência ganha `visiveis`: até 40 itens `papel "nome"`
do que está visível e é interativo naquele momento (botões, links, abas, campos com o rótulo), para corrigir o roteiro
sem abrir imagem.

Guardas:

- **Rota no fim.** Se o alvo tem `frontend.rotasPermitidas`, o caminho final (depois dos passos) tem de estar na lista
  ou ser `frontend.entrar`; fora disso a evidência reprova sem print (`caminho final /x fora das rotas permitidas [...]`).
  Vale para toda tela de alvo com `rotasPermitidas`, com ou sem passos: um redirecionamento também pode parar fora da lista.
- **Passos não escrevem.** Enquanto a página do item com `passos` existe, requisição dela que não seja `GET`, `HEAD` ou
  `OPTIONS` é abortada e a evidência reprova: `a página tentou POST /api/x: passos não escrevem neste alvo`. O alvo
  libera com `frontend.permiteEscrita: true`. O `frontend.login` é do contexto, não da página, e continua valendo. É
  rede de proteção: não clique no que grava.

Checagens do item: `passos_ok`, `escrita_ok` (com passos e sem `permiteEscrita`), `rota_ok` (a guarda do fim) e, com
`urlEsperada`, `url_ok` compara o caminho final com ela.

### Status das chamadas

A checagem `status_ok` do terminal exige, para **cada** chamada, que o status devolvido seja o `esperado` (ou um
2xx, sem `esperado`). Sem resposta (xh que não conectou) nunca passa. O status vem de um wrapper do
`xh` que o script põe no `PATH` do tmux privado: ele guarda a resposta inteira (a linha `HTTP`, todos os cabeçalhos e o corpo) e o exit de cada chamada em
`$EVID_TMP/st` e deixa no print só os cabeçalhos da resposta que o alvo lista; o Node lê esses arquivos, não o texto do painel. O `motivo` diz a chamada, o
que veio e o esperado: `GET /api/x devolveu 500, esperado 2xx`, ou `GET /api/x não respondeu (xh sem status,
saiu com 7)`. A evidência de terminal do manifest traz `chamadas`: `{ chamada, status, esperado, ok }` por chamada.

Checagem do Loki: query com `{trace_id}` exige o trace id numa linha de log, e com `{correlation_id}`, o id de correlação; as
outras exigem pelo menos uma linha. Query com `{trace_id}` ou `{correlation_id}` sem nenhuma chamada no roteiro é erro de uso;
`{correlation_id}` pede ainda `api.correlacao` no alvo e, com mais de uma chamada, o `chamada` do item. Se a resposta não traz
o cabeçalho, a evidência reprova antes de abrir o Grafana: `a resposta de GET /x não trouxe o cabeçalho x-correlation-id: a query
usa {correlation_id}`. O `traceparent` continua indo em toda chamada.

A janela do Loki se ancora na hora da chamada: o `date` da resposta (sem ele, o relógio do terminal), de 2 minutos antes a 1
depois; com `chamada` no item, é a hora dessa chamada, e sem ele, a da menor à maior das chamadas.

### Prova de ausência no Loki

Um item `loki` com `ausencia: true` prova que **nada** casou, e exige `volume`: uma query de volume do serviço (ex.
`sum(count_over_time({app="x"}[1m]))`, sem `{trace_id}` nem `{correlation_id}`) que o script roda na mesma janela. Uma série vazia
sozinha não prova que o serviço estava ativo; o volume com pelo menos um ponto não zero prova. A evidência aprova quando o Grafana
responde "No logs found" (zero linhas na resposta) **e** o volume tem pelo menos um ponto não zero; reprova com o motivo se a
query devolve linha, ou se o volume é só zero. Antes de afirmar a ausência o script espera `grafana.loki.ingestaoMs` depois da
última chamada (o log pode ainda estar a caminho). Os dois prints entram no item (`partes`: `query`, `logs` com "No logs found",
`volume` com o gráfico), mais `volume_pontos` (`{ total, naoZero }`) e os dois links.

Query **sem** `ausencia` que volta vazia reprova assim que o Grafana responde "No logs found", sem esperar o `tetoMs`; só a que
depende de um id da chamada (`{trace_id}`, `{correlation_id}`) espera a ingestão antes de desistir.

### Afirmação, Onde conferir e Não prova

Em cada item de `rotas`, `loki` e `paineis`, em cada grupo de `afirmacoesApi` e, na forma curta, nas chaves `...Chamadas`, a sessão
escreve o texto da legenda; o script não escreve nenhum. Cada campo é **uma linha**, sem quebra (com quebra, erro de uso):

| Campo | O que é | Regra |
| --- | --- | --- |
| `legenda` | a **Afirmação**: o que o revisor pode verificar ("o total do pedido bate com a soma dos itens"), não o que foi chamado. Vira o título `### N. <afirmação>` | obrigatório |
| `onde` | o **Onde conferir**: o campo ou a saída do print, o valor esperado e o valor que provaria o contrário. Vira o único checkbox, `- [ ] **Onde conferir:** <onde>`, logo abaixo do título (o revisor lê o topo) | obrigatório |
| `naoProva` | o **Não prova**: o que o print não cobre. Vira `**Não prova:** <naoProva>`, só quando existe | opcional |

O script confere a presença e a forma (existe, é texto, tem uma linha), não o conteúdo. Ausente ou vazio, `legenda` e `onde` são
erro de uso que nomeia o item (`roteiro.rotas[1]: onde é obrigatório ...`). `mostra` e `mostraChamadas` saíram: presentes no roteiro,
são erro de uso que aponta o `onde` (ou o `ondeChamadas`). O manifest leva `legenda`, `onde` e `naoProva` em cada evidência; não leva
`mostra` nem `mostra_gerada`.

Fora do roteiro (`--rota`, `--chamada`, os padrões do alvo) não há texto de legenda: o título da seção é o título descritivo, que o script monta com o tipo da captura e o que ela pegou (a
chamada, a URL e a hora, ou o Grafana) e o bloco não tem a linha de Onde conferir. A seção de uma PR sai sempre de um roteiro.

### Validação

O alvo e o roteiro são validados inteiros antes de abrir navegador, túnel ou rede, e o erro de uso lista **todos**
os problemas. Entram: alvo ou roteiro com JSON inválido, alvo que não é objeto, `frontend.url`, `api.base` ou
`grafana.url` que não é URL, `esperado` que não é inteiro de 100 a 599 nem lista deles, roteiro que não é objeto (`null`, lista, texto, número), chave desconhecida
(no topo, dentro de um grupo de `afirmacoesApi` ou de um item de `chamadas`, `rotas`, `loki` e `paineis`), `fx` junto com `grep`, filtro com quebra
de linha, rota ou caminho que não começa por uma única `/` ou que sai da origem, `--roteiro` misturado com `--rota`/`--chamada`/`--rotulo`,
`legenda` ou `onde` ausente, vazio ou com quebra de linha, `naoProva` com quebra de linha, `mostra` ou `mostraChamadas` (saíram),
item de `rotas` em texto puro, `afirmacoesApi` misturada com a forma curta (ou grupo sem `chamadas`), pedir `frontend`, `api` ou `grafana` que o alvo não tem, rota fora de `rotasPermitidas`,
método fora de `metodosPermitidos`, caminho fora de `caminhosPermitidos`, `{trace_id}` sem chamada, e roteiro sem
nenhuma evidência. Nos itens de `rotas`: chave desconhecida no item ou no passo, `bloquear` que não é lista de caminhos,
`urlEsperada` que não é caminho ou está fora de `rotasPermitidas`, `passos` que não é lista não vazia, passo sem verbo ou
com dois, verbo desconhecido, `preencher` ou `selecionar` sem `valor`, `valor` com outro verbo, `n` que não é inteiro a
partir de 1, `papel` fora dos clicáveis, texto com quebra de linha, `apagarCookies` diferente de `true`, e `passos` sem
`esperar` no fim. `frontend.permiteEscrita` que não é booleano invalida o alvo.

## Tela delegada a um comando

Quando o repo já tem o seu jeito de tirar print de tela (login, papéis, espera do elemento certo), o alvo o chama em vez do
navegador nativo. `frontend.comando` é uma lista de argumentos, rodada **sem shell** (cada elemento é um argumento), com estes
marcadores trocados em cada elemento:

| Marcador | Vira |
| --- | --- |
| `{url}` | a URL da rota (`frontend.url` mais a rota do item) |
| `{rota}` | a rota do item |
| `{seletor}` | o `seletor` do item (texto vazio se o item não tem) |
| `{saida}` | o caminho do PNG que o comando **deve gravar** (`<out>/frontend-<n>.png`); obrigatório no comando |

O `args` do item (lista de textos de uma linha, ex. `["-p", "passos.js"]`) vai no fim. O `seletor` e o `args` só valem em alvo com
`comando`; `passos` e `bloquear` só valem no caminho nativo, e misturar é erro de uso. Sem `comando`, o caminho nativo
(passos, `bloquear`, faixa de carimbo) fica como está. O alvo com `comando` não abre o navegador para as telas e não faz o
`frontend.login`: o comando cuida do próprio login.

O comando devolve, na **última linha não vazia do stdout**, um JSON `{ "png", "largura", "altura", "url" }` (`largura` e
`altura` positivos, `url` a página em que o print foi tirado). O resto do stdout é livre. O script confere que o `png` existe
(e o copia para `{saida}` se o comando o gravou em outro lugar), que `url` tem a origem de `frontend.url` e passa pela guarda de rota
(`rotasPermitidas`; reprovar apaga a imagem), e que o caminho final é o da rota (ou o de `urlEsperada`). Saída diferente de 0, JSON
ausente ou quebrado, PNG que não existe e URL fora da guarda reprovam a evidência com o `motivo`. A evidência entra no mesmo
manifest e na mesma seção (`comando: true`, `seletor`, `args`, `largura`, `altura`), sem a faixa de carimbo (o PNG é o do comando).

`scripts/print-tela.exemplo.mjs` é um comando de exemplo que cumpre o contrato com o playwright da skill: `--url`, `--saida`,
`--seletor` (recorta o elemento; vazio = a página), `--login <url>` (POST antes), `-p <passos.mjs>` (`export default async (page)`)
e `--viewport`. Um alvo que o usa:

```json
"comando": ["node", "/caminho/da/skill/scripts/print-tela.exemplo.mjs", "--url", "{url}", "--seletor", "{seletor}", "--saida", "{saida}"]
```

## Fotografar: o dono prepara a tela

Para o que os passos não alcançam (um estado que só se monta à mão). O script abre o navegador **com janela**, no
perfil e no viewport do alvo, faz o `frontend.login` (se houver) e abre a rota; escreve no stderr uma linha pedindo que
se leve a tela ao estado certo e se tecle Enter neste terminal, e espera uma linha no stdin. No Enter confere a guarda de
rota do caminho final (a mesma dos passos: `rotasPermitidas` ou `entrar`), tira o print com a faixa de carimbo e fecha.

```bash
node evidencias.mjs fotografar --alvo <a> --rota </x> --legenda "<a Afirmação>" --onde "<o Onde conferir>" [--nao-prova "<o que não prova>"] --out <pasta> [--rotulo txt]
```

Todas as opções são obrigatórias, menos `--rotulo` e `--nao-prova`. `--legenda`, `--onde` e `--nao-prova` são de uma linha, como no roteiro; `--rota` vale uma vez e tem de estar em `rotasPermitidas`. Stdin
fechado sem linha é erro de uso (o comando precisa de um terminal). Não há guarda de escrita: a página é do dono.

**Acrescenta** à `--out`: se a pasta já tem `manifest.json` e `evidencias.md` (de um `capturar` ou de outro `fotografar`),
a evidência entra no fim dos dois (`frontend-<n>` seguinte, `kind: "frontend"`, `manual: true`, `checks`), e
`checks.all_ok` e `falhas` são recalculados (o `executor` do manifest fica, se já havia); se não tem nenhum dos dois, cria ambos com o cabeçalho do `capturar`. Só
um dos dois arquivos é erro de uso. No `evidencias.md` a transcrição recolhida leva a linha `preparada à mão pelo
dono` no lugar dos passos. Os `checks` são `http_ok`, `url_ok`, `rota_ok` e `arquivo_ok`.

Exit 0: gravou. 2: a guarda de rota reprovou (nada é gravado na pasta; a evidência com o `motivo` sai no stdout).
1: erro de uso ou do script.

`EVID_SEM_JANELA=1` abre o navegador sem janela. É coisa de teste: sem janela o dono não tem como preparar a tela, e o
Enter vem por pipe (`(sleep 6; echo) | EVID_SEM_JANELA=1 node evidencias.mjs fotografar ...`).

## Saída

Em `--out` (padrão `~/.local/state/evidencias/out/<carimbo>/`): `manifest.json` (também no stdout), `log.txt`,
`evidencias.md`, os PNG e, por captura de terminal `<n>`, `terminal-<n>.ans` (o que o print mostra: o texto com cores, quebrado em 120 colunas e cortado em 100 linhas), `terminal-<n>.txt` (a transcrição inteira, sem cores) e `terminal-<n>.svg`.

`manifest.json`: `versao_script`, `alvo`, `roteiro` (o conteúdo usado, ou `null`), `rotulo`, `capturado_em`,
`executor` (o `user.name` do git da pasta de onde o `capturar` roda; sem ele, o `$USER`), `commit` e `referencia` (`null` sem as opções), `traceparent` e `trace_id` (`null` sem chamada), `out`, `window`, `evidence` (lista), `checks`
(`all_ok`, `falhas`), `timings_ms`. Cada item de `evidence` tem `id` (`terminal-<n>`, `frontend-<n>`, `loki-<n>`...), `kind` (`terminal`, `frontend`, `loki`,
`prometheus`), `legenda`, `onde` e `naoProva` (os dois só quando há), `ok`, `checks`, `motivo` (se falhou), `path` (o print principal), `sha256` (o
hash do arquivo de `path`, em hex), `capturado_em` (a hora em que a evidência terminou), na do terminal `texto`
(a transcrição do que o print mostra, sem ANSI: comandos, linha `HTTP ...` e corpo) e, nas do Grafana,
`partes` (`query`, `logs` ou `grafico`, cada uma com `path` e `texto`) e `url` (o link). Na do front: `bloquear`, `url_esperada` e `passos` (o que rodou, cada um com o verbo, `texto` e `ok`;
o que veio depois do passo que falhou não consta) quando o item os tem, `visiveis` quando um passo falhou, e `manual:
true` (mais `rotulo`, se veio) na do `fotografar`.

### `evidencias.md`

Segue o `EVIDENCIAS.md` do fluxo do trabalho. Só entram as evidências com `ok: true`, e as imagens são referenciadas pelo nome do
arquivo (`![Terminal](./terminal-1.png)`).

```
## Evidências

Ambiente: <descricao do alvo> · Data: <UTC> · Commit: <--commit> · Referência: <--referencia> · Trace id: <id>

### 1. <afirmação>

- [ ] **Onde conferir:** <onde>

**Não prova:** <naoProva>

Ambiente: <descricao do alvo> · Commit: <7 primeiros> · Hora: <ISO 8601 com fuso> · Executor: <executor> · sha256: <12 primeiros>

![Terminal](./terminal-1.png)

<details><summary>Transcrição: GET /api/x</summary>

(bloco de código com a transcrição)

</details>
```

- O cabeçalho é uma linha; o campo que falta (`Commit`, `Referência`, `Trace id`) é omitido.
- O checkbox é o Onde conferir e nasce `[ ]`: só o dono o marca, depois de ver o print e a transcrição. Sem `onde` (captura fora do roteiro), o
  bloco não tem checkbox. O `**Não prova:**` só existe com `naoProva`.
- A linha de contexto é uma por evidência, escrita pelo script: o ambiente (a `descricao` do alvo), o commit curto (os 7 primeiros se for um sha;
  uma imagem testada vai como veio), a hora da evidência em ISO 8601 com fuso, o executor e os 12 primeiros caracteres do `sha256` do print
  principal. O campo que falta é omitido.
- Terminal: o print mostra as primeiras 100 linhas; se cortou, uma linha em itálico diz `mostra 100 de N linhas` (`N` conta
  as linhas depois da quebra em 120 colunas; no manifest, `linhas` é `{ total, mostradas }`), e o `<details>` leva a transcrição
  inteira (`texto`).
- Tela: o `<details>` leva `bloqueado: ...`, uma linha por passo (`1. clicar "+ Novo horário"`, `preencher "Início" com "20:00"`,
  `selecionar "Quarta" em "Dia da semana"`, `tecla Escape`, `apagarCookies`, `esperar "texto"`), ou `preparada à mão pelo dono`,
  e `link:` e `hora:`.
- Grafana: cada parte (`query`, `logs`, `gráfico`, `volume`) é um print visível com a sua transcrição recolhida; no fim,
  `[abrir no Explore](url)` (e o do volume, e o do painel quando há), `Período: ... (UTC)` e `Query:`.
- O `fotografar` acrescenta ao fim com o próximo `### N.`.

| Exit | Significa |
| --- | --- |
| 0 | tudo ok (`doctor`: dá para capturar) |
| 2 | `capturar` rodou e alguma evidência falhou (`checks.falhas`); `fotografar` reprovou na guarda de rota |
| 1 | erro de uso ou do script (mensagem no stderr; `doctor`: falta algo) |

## Testes

`~/dotfiles/agents/tests/test_evidencias_legenda.py` é o aceite da legenda por campos e da afirmação por captura: a validação de `legenda`,
`onde`, `naoProva` e `afirmacoesApi`, e a seção e o manifest (sha256, executor, linha de contexto) numa captura com playwright falso e,
para a API, com o terminal de verdade (pula sem tmux, `xh`, `fx` e `freeze`).
`~/dotfiles/agents/tests/test_evidencias_de_pr.py` cobre a validação (passos, ausência, gráfico, comando, formato), os erros
de uso do `fotografar`, `alvos`, `doctor`, a regra do status esperado, as regras puras (passos, quebra e corte do print, query
do Loki, query do Explore, contrato do comando, seção do corpo) e o terminal de verdade contra um servidor HTTP local (tmux,
`xh`, `fx`, `freeze`; pula sem eles). Um teste roda o `print-tela.exemplo.mjs` contra uma página local (pula sem o playwright
em `~/.local/share/evidencias`). Nada vai à rede externa. Grafana, túnel e SSO não têm teste: só a captura real.

## Falhas conhecidas

- O servidor tmux de cada execução tem socket próprio (`evidencia-<pid>`), morto e apagado no fim: duas capturas
  não se derrubam. O perfil do navegador, porém, não abre em dois processos: nunca rode duas capturas do mesmo alvo
  ao mesmo tempo.
- Sem sessão no Grafana, a evidência sai `ok: false` com `sem sessão: rode login`. O Chromium não abre o mesmo
  perfil em dois processos: feche a janela do `login` antes de `capturar`.
- Falha do túnel sai como `túnel: ...`.
- O caminho do `fotografar` é sempre o nativo, mesmo em alvo com `frontend.comando`: a página é do dono.
