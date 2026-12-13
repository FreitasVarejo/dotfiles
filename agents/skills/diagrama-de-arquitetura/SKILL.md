---
name: diagrama-de-arquitetura
description: Desenha diagrama de arquitetura de software em Excalidraw (topologia, containers e redes, camadas e módulos, fluxo de uma requisição ou de um job, estados de uma entidade), com as formas e os traços fixos da biblioteca Richards e Ford. Use quando o dono ou outro agente pedir esse diagrama. Quem pede manda junto a pergunta que o diagrama responde; sem ela, a skill pergunta antes de desenhar. Gráfico de dados e design de interface ficam de fora.
metadata:
  surfaces: "code"
---

# Diagrama de arquitetura

Um diagrama de arquitetura responde **uma pergunta**. O pedido sem pergunta vira
inventário de pastas: foi o que o pedido solto "camadas do backend, módulos e
relações" produziu nas medições. Você não desenha pixel: declara peças, raias,
colunas, fronteiras e setas num script Python, e o `gerador.py` calcula as
coordenadas e prende as setas.

Tudo mora em `~/.claude/skills/diagrama-de-arquitetura/`: o `gerador.py` (a API
inteira está no `LEIAME.md` dali), o `catalogo.png` (todas as formas, com o nome
sob cada uma), o `exemplo.png`, o `exemplo-estados.png` e o `exemplo-modulos.png`, e o script-modelo
`references/modelo.py`.

**Quem chama** (o dono ou outro agente): mande a pergunta que o diagrama
responde junto com o pedido, por exemplo "quando o pedido é aceito, o que roda
dentro do request e o que fica para depois?". Ela decide o que entra.

## 1. Fixe a pergunta

- Pedido com pergunta: ela vira o subtítulo do diagrama.
- Pedido solto: devolva duas ou três perguntas candidatas, uma linha cada, e
  espere a escolha. Elas têm a forma "quem chama quem, e em que ordem, quando
  X?", "o que roda onde, e o que separa cada parte do resto?", "por quais estados
  passa X, e o que leva de um ao outro?".

Pronto quando a pergunta cabe numa frase e é a do dono.

## 2. Procure o diagrama que o repo já mantém

Procure em `README*`, `docs/`, `*.mmd`, `*.excalidraw` e `*.drawio`. O que achar
é fonte, conferida contra o código. Se ele já responde à pergunta, aponte para
ele e pergunte se o desenho novo ainda é querido; sem o OK, pare aqui.

## 3. Junte os fatos, confira a pergunta e corte

Leia o código, a config e as docs: nome, tecnologia e direção de cada chamada
vêm da fonte, e o que a fonte não sustenta não entra.

**Antes de cortar, confira a pergunta parte por parte.** Quebre-a nas partes que
ela nomeia: cada "quem", "onde", "em que ordem", "quais", "o que lê e escreve",
"onde pode parar" e cada lado de um "X e Y" ou de um "dentro e fora". Liste as
partes e, ao lado de cada uma, o elemento do desenho que a responde: uma peça,
uma seta, uma fronteira, um rótulo ou uma nota. Parte sem elemento é buraco do
desenho: ponha o elemento antes de cortar qualquer coisa. Alguns casos em que a
parte costuma ficar sem elemento:

- **Cada passo e cada ator do caminho.** A pergunta "o que acontece até X" pede
  os passos intermediários (a checagem, a regra que decide, quem monta o dado
  que o passo seguinte usa), não só a entrada e a chegada. Um passo que a fonte
  descreve e o caminho atravessa é parte; juntá-lo à caixa vizinha o apaga.
- **Cada variante de entrada e cada abertura em paralelo.** Se o caminho começa
  de formas diferentes, ou um passo se abre em vários lados, cada ramo é parte.
- **O que a fonte afirma que não existe ou não acontece.** Numeração com buraco
  e passo que o leitor supõe presente se desfazem só com a ausência dita no
  desenho (rótulo, nota ou marca no ponto).
- **Cada lado da pergunta.** Pergunta de dois lados (offline e online, dentro e
  depois do request) pede os dois lados separados por fronteira ou raia, e não
  só descritos no texto.

Depois corte: a peça ou a seta que nenhuma parte da pergunta pede sai do
desenho, mesmo existindo no código.

Pronto quando cada parte da pergunta tem o seu elemento, e você lista as peças
e as ligações, cada uma servindo a uma parte.

## 4. Monte o plano na grade

Cada peça tem forma, raia e coluna (contam a partir de 1). Ponha no eixo das
raias o que a pergunta ordena (tempo, ou camadas de cima para baixo) e em
colunas quem faz. Peça com `span` cobre várias colunas, e as setas dos que
estão abaixo descem retas.

- **Ator por coluna:** quando a pergunta é "quem faz cada passo", uma coluna por ator
  e `g.cabecalho(coluna, "O dono")` escreve o nome no topo dela; uma linha cinza fina
  corre no meio de cada vão entre colunas. Uma fronteira que cruza colunas é cortada
  pela linha: só use os dois juntos se o corte não atrapalhar.
- **Forma por tipo:** serviço ou container `servico`; banco `banco` (cilindro);
  sistema externo `sistema_externo` (caixa cinza); fila ou canal `canal`; módulo
  pelo papel (abaixo); camada `camada_larga`; pessoa `pessoa`; volume `volume`; estado
  `estado`, `estado_inicial`, `estado_final`, `decisao`, `fim`, `parada`. As demais
  estão no `catalogo.png`. O vocabulário é só o da biblioteca: para o que ela
  não tem, escolha a forma mais próxima.
- **Fim e parada** (fluxo e estados): `fim` é a pílula branca com o desfecho
  escrito dentro ("na master"), para onde o fluxo termina sem falha, e aceita seta;
  `parada` (vermelha) é só falha. Terminal é só o estado que não tem saída: um
  estado que sai por uma transição só (Fechada → Anular) é um `estado` comum com
  essa transição desenhada, sem nota.
- **Papel do módulo** (camadas e módulos): todo módulo usa a forma do seu papel,
  `modulo_entrada` (controller, endpoint, handler de fila, CLI), `modulo_regra`
  (serviço de domínio, política, validação), `modulo_modelo` (entidade, agregado,
  DTO, value object), `modulo_caso_de_uso` (orquestra regra e adaptador) e
  `modulo_adaptador` (repositório, cliente HTTP, gateway). `componente` só quando
  nenhum dos cinco cabe.
- **Os cinco traços, com sentido fixo:** cheio preto `sincrono`; pontilhado preto
  `assincrono`; cheio azul escuro `passo_seguinte` (o que vem depois num fluxo, ou a
  transição de um diagrama de estados; não é chamada: para chamada entre duas
  peças, `sincrono`; a largura (5, contra 3) e a cor o separam do síncrono, e é
  isso que cumpre a regra 4 de notação); cinza tracejado `relacao` (o que não é chamada: montagem,
  dependência opcional); laranja `acesso_dado`. A seta fina `anotacao_seta` liga a
  nota ao que ela comenta.
- **Acesso a dado** (o laranja): vale para banco, pasta, arquivo e volume, e a forma
  na outra ponta diz o que é (`banco` ou `tabela`, `volume` para pasta ou volume,
  `documento` para arquivo). A ponta segue o dado, e `acesso_dado(d, a, b)` põe a
  ponta em `b`: leitura aponta para o processo (`acesso_dado(d, armazenamento,
  processo)`), gravação para o armazenamento (`acesso_dado(d, processo,
  armazenamento)`), e quem lê e grava leva ponta dupla (`le_e_grava=True`). O nome
  `acesso_banco` ainda funciona.
- **Traço novo:** declare-o com nome e sentido, e use-o como um conector:
  `opcional = rf.traco(d, "opcional", "etapa que pode não rodar", estilo="dotted", cor=rf.CINZA_SETA)`
  e `opcional(d, a, b, rotulo="notifica")`. Ele entra sozinho na legenda, com o
  nome. Estilo ou cor o separam dos cinco; se repetir um, o gerador diz com qual
  colidiu.
- **Legenda:** `g.legenda()`, sem lista. Ela sai do que o diagrama desenhou, traços
  primeiro e depois as formas, com o texto padrão de cada tipo. Passe lista só
  para trocar um texto ou a ordem, `g.legenda([("servico", "Container"), "banco"])`,
  e então ela traz todo tipo usado e nenhum que não foi usado; o gerador diz qual
  falta ou sobra.
- **Fronteira** (rede, host, processo, síncrono contra assíncrono) é contêiner,
  declarada por membros: `g.fronteira(rf.quantum, [membros], "rótulo")`, ou
  `rf.host`.
- **Logo:** `logo="Docker"` em `g.peca(...)` ou `g.fronteira(...)` põe o selo de uma
  tecnologia ou marca no canto da forma. O gerador só lê o cache: peça o arquivo antes
  com a skill `logos` (`logo "Docker"`); `LEIAME.md` tem a referência.
- **Texto curto na caixa:** nome e tecnologia. A explicação vai em `rf.anotacao`
  numa célula, ou fica fora do diagrama.

## 5. Regras de notação

1. O título diz o quê e o escopo; o subtítulo é a pergunta.
2. Todo elemento tem nome, e o de software diz o tipo ou a tecnologia.
3. Toda seta de chamada e de acesso a dado tem rótulo, com a intenção ("grava o
   pedido"); o protocolo vai na segunda linha (`"POST /pedidos\nHTTPS"`). A ponta
   mostra a direção, e o rótulo concorda com ela.
4. A cor nunca é o único sinal: a forma ou o traço diz o mesmo.
5. Legenda quando há mais de uma forma, cor ou traço, só com os itens usados.

## 6. Escreva o script e itere

Copie `~/.claude/skills/diagrama-de-arquitetura/references/modelo.py` para o
destino (passo 7) com o nome da cena: ele importa o gerador, declara peças,
fronteiras, setas e legenda, e termina em `g.montar()` e `rf.salvar_cena`. O CLI
`excalidraw` entra só com `render` e `check`; o `excalidraw diagram` troca as
formas da biblioteca por caixas genéricas. Se o `excalidraw` não estiver no
PATH, o `~/dotfiles/healthcheck.sh` avisa; relate ao dono e pare.

1. `python3 -I -B cena.py` monta e salva `cena.excalidraw`.
2. `excalidraw check cena.excalidraw --strict`.
3. `excalidraw render cena.excalidraw --out cena.png --scale 2`, e leia o PNG
   com o Read.
4. Corrija e repita.

Do `check`:

- `arrow_through_shape` ou `label_overlap`: desvie a seta pelo vão entre células,
  `rf.sincrono(d, a, c, pelo=[rf.vao_raias(1, 2)])`; uma sequência alterna
  colunas e raias, `pelo=[rf.vao_cols(2, 3), rf.vao_raias(3, 4)]`.
- `arrow_overlap`, `line_through_text`, `arrow_crossing` ou `arrow_inside_bound_shape`:
  escolha o lado e a fração em que cada seta sai e chega,
  `rf.sincrono(d, a, b, de="n", para=("w", 0.3))`, de modo que duas setas não
  dividam o mesmo ponto; ou mude uma peça de célula.
- Erro de peça intrusa numa fronteira: mude a peça de célula; a lista de membros
  fica como está.
- Erro de rótulo em cima da borda de uma fronteira (o `montar()` diz o rótulo da seta e a
  fronteira; o `check` não acusa): mude o lado ou a fração de saída e de chegada
  (`de=`, `para=`), desvie a seta com `pelo` ou `via`, ou mude uma peça de célula.
- `tight_text` (rótulo preso a uma caixa) e `shape_overlap` entre fronteiras que
  se cruzam de propósito são esperados; qualquer outro aviso se corrige.

Ao olhar o PNG, confira texto cortado, setas que se cruzam sem motivo e as cinco
regras de notação.

Pronto quando o `check` só traz os avisos esperados e quem leu só o PNG responde
a pergunta em uma frase.

## 7. Entregue

Salve onde o pedido disser; sem lugar dito, pergunte. Entregue lado a lado o
`.excalidraw`, o PNG e o script que gerou a cena, e diga a pergunta que o
desenho responde.
