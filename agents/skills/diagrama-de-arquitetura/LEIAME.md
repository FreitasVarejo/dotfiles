# Stencils Richards & Ford para o Excalidraw

Biblioteca de formas que imita a linguagem visual dos diagramas de Mark Richards e Neal
Ford (*Fundamentals of Software Architecture*, 2ª ed., e *Software Architecture: The Hard
Parts*). Os autores desenharam no OmniGraffle com stencils que não foram publicados; esta é
uma réplica feita à mão, medida nas figuras dos livros. A versão anterior, para o draw.io,
ficou fora desta cópia (em `~/projetos/workflow-ia/diagramas/stencils-richards-ford/drawio/`, congelada); esta é a mantida.

Traço limpo (`roughness` 0) e fonte Nunito (a "Normal" do seletor de fonte) em todos os
textos. A paleta é a mesma do draw.io.

## Arquivos

Tudo mora em `agents/skills/diagrama-de-arquitetura/` do repo de dotfiles.

- `SKILL.md`: as instruções do agente (pergunta, notação, fluxo com a grade); `references/modelo.py` é o
  script-modelo que ele copia.
- `gerador.py`: fonte única. Só stdlib; `python3 -I gerador.py` regenera tudo.
- `richards-ford.excalidrawlib`: a biblioteca (todas as formas, nomes em português).
- `exemplo.excalidraw`, `exemplo.png`: microsserviços, só a topologia, com título e legenda.
- `exemplo-estados.excalidraw`, `exemplo-estados.png`: estado, estado inicial,
  decisão, parada, host, volume e relação.
- `exemplo-modulos.excalidraw`, `exemplo-modulos.png`: os cinco papéis de módulo, montados na
  grade.
- `catalogo.excalidraw`, `catalogo.png`: todas as formas, montado a partir das entradas da
  biblioteca, com o nome sob cada uma.

Os PNGs saem do CLI do Excalidraw, não do gerador:
`excalidraw render catalogo.excalidraw --out catalogo.png --scale 2`. O CLI (`@excalidraw/cli`,
medido na 1.3.0) é dependência de máquina: o `agents/hooks/check.sh` avisa se faltar. Depois de
mexer no gerador, `excalidraw check --strict` em cada cena: o aviso esperado é `tight_text`
de rótulo de topo (e `shape_overlap` entre duas fronteiras que se sobrepõem de propósito, como duas redes
com uma peça nas duas).

## Como importar

- **excalidraw.com:** abra o painel da biblioteca (ícone de livro, ou o botão "Library"), o menu
  `⋮` do painel e **Open**, e escolha `richards-ford.excalidrawlib`. Também funciona arrastar o
  arquivo para o canvas. As formas ficam na "Personal Library" do navegador; clique numa para
  inseri-la. Testado no excalidraw.com por arrasto do arquivo.
- **Excalidraw+:** o editor tem o mesmo painel de biblioteca, então o mesmo caminho (Open) deve
  valer. Não foi testado aqui.
- **Plugin Excalidraw do Obsidian:** o editor embutido é o do Excalidraw, com o mesmo painel de
  biblioteca (Open). Não foi testado aqui. Se não aceitar o arquivo, abra `catalogo.excalidraw`
  e copie e cole as formas. Confira também se a versão do plugin traz a fonte Nunito
  (`fontFamily` 6); sem ela o texto cai em outra fonte.

## Formas

Serviço (caixa 3D), com instâncias empilhadas; camada larga 3D (interface do usuário) e a
laranja (API gateway ou proxy); camada de API (paralelogramos); sistema externo (caixa 3D cinza, contorno
contínuo); serviço completo (3D, módulos e
banco) e com instâncias; componente (o módulo neutro) e os cinco módulos de papel fixo (abaixo); biblioteca compartilhada (verde-clara); serviço em contêiner
(cinza com 2 módulos); serviço plano; evento; evento iniciador ou derivado (verde-escuro); banco
de dados (duas cores); schema (tracejado, texto vermelho); canal de eventos e canal em caixa;
documento ou payload; tabela; fronteira de quantum (tracejada); pessoa ou ator; triângulo
vermelho; marcadores ✗, ✓, ! e ?; estrela; conectores síncrono, assíncrono, bidirecional, passo
seguinte (azul escuro), de anotação, de acesso a dado (laranja) e relação; anotação; título; legenda.

Acrescentadas ao vocabulário do draw.io, para diagramas de estado e de implantação:

- **estado**: caixa arredondada branca;
- **fim**: onde um fluxo termina sem falha, com o desfecho escrito dentro. Pílula branca de contorno
  preto (um polígono, porque o Excalidraw limita o raio do retângulo) com um retângulo invisível por
  cima, onde a seta se prende; entra na legenda como "Fim". Terminal é só o estado que não tem saída:
  quem sai por uma transição é um `estado` comum;
- **parada**: estado terminal de FALHA, onde o fluxo morre. Um retângulo só (a seta se prende a
  ele), de cantos retos, vermelho, contorno grosso e texto branco. Não confundir com o `fim` nem
  com o estado final (círculo com anel), que são o término sem falha;
- **estado inicial**: círculo preto cheio; **estado final**: círculo com anel ("alvo");
- **decisão ou portão**: losango;
- **host**: moldura cinza de traço contínuo e grosso, rótulo no topo. Não se confunde com a
  fronteira de quantum, que é tracejada e preta;
- **volume ou pasta**: ícone de pasta;
- **relação que não é chamada** (montagem, dependência opcional): linha cinza fina tracejada,
  sem ponta. O pontilhado preto continua sendo assíncrono.

Módulos de camadas e módulos, uma forma por papel. A forma (ou o contorno) separa um papel do outro sem
a cor, e todos têm altura 84 e texto 18, crescendo até o rótulo caber:

- **`modulo_entrada`**: ponto de entrada (controller, endpoint, handler de fila, CLI). Paralelogramo azul-claro,
  o mesmo desenho do endpoint da camada de API;
- **`modulo_regra`**: regra de negócio (serviço de domínio, política, validação). Retângulo arredondado
  laranja-claro, de contorno grosso;
- **`modulo_modelo`**: modelo ou dado (entidade, agregado, DTO, value object). Retângulo de canto vivo
  amarelo-claro;
- **`modulo_caso_de_uso`**: caso de uso (orquestra regra e adaptador). Retângulo arredondado verde-claro;
- **`modulo_adaptador`**: adaptador ou porta de saída (repositório, cliente HTTP, gateway). Hexágono lavanda.

`componente` fica como o módulo neutro, para quando nenhum dos cinco cabe.

## Convenções do livro (cap. 23)

- Linha cheia é chamada síncrona; linha pontilhada é assíncrona. Linha cinza tracejada não é
  chamada (relação). O sistema externo
  não usa esse traço: o contorno dele é cinza contínuo, com o corpo cinza-claro.
- Ponha uma legenda em todo diagrama ambíguo: `legenda()` sai do que o diagrama desenhou (ver
  "Legenda" abaixo).
- Cor com moderação, e sempre com mais um sinal além da cor (forma, traço, rótulo). Por isso o
  host é grosso e contínuo e o quantum é fino e tracejado; e a anotação, como o Excalidraw não
  tem itálico, vai em cinza-escuro e ligada por uma seta fina.
- Sem camadas: o Excalidraw não as tem, e o exemplo mostra só a topologia. O detalhe de
  implementação (REST, Kafka, PostgreSQL), quando precisar, vai como **segunda linha do rótulo
  da seta**: `rotulo="síncrono\nREST"`.
- Rótulo de seta é sempre texto preso à seta, nunca texto solto: ele acompanha a seta quando
  você mexe nas formas.

## Como um agente usa o gerador

Toda forma tem a assinatura `forma(d, x, y, ...)`: desenha no documento `d` e devolve o elemento
em que a seta se prende (a frente da caixa 3D, o corpo do banco, o retângulo invisível sobre um
polígono). Cada função pública tem uma docstring curta em `gerador.py`. A ordem das chamadas é a ordem de empilhamento: desenhe antes o que
fica atrás (host, quantum).

O import funciona de qualquer cwd, e a cena roda com `python3 -I -B cena.py` (o `-B` não deixa
`__pycache__` na pasta da skill, que é linkada):

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path.home() / ".claude/skills/diagrama-de-arquitetura"))
import gerador as rf

d = rf.Doc()
rf.titulo(d, 0, 0, "Meu sistema", "topologia")
a = rf.servico(d, 0, 100, rotulo="Pedidos")
b = rf.banco(d, 320, 100, rotulo="Banco")
rf.sincrono(d, a, b, rotulo="síncrono\nREST")       # presa nas duas pontas, rótulo preso à seta
rf.legenda(d, 0, 280)                               # depois dos desenhos; sai do que foi usado
rf.salvar_cena(d, "meu.excalidraw")
```

- Formas: `servico`, `servico_empilhado`, `camada_larga`, `camada_api`, `servico_completo`
  (devolve `Completo(frente, cinza, banco, seta)`), `componente`, `biblioteca_compartilhada`,
  `modulo_entrada`, `modulo_regra`, `modulo_modelo`, `modulo_caso_de_uso`, `modulo_adaptador`,
  `servico_interno`, `servico_plano`, `sistema_externo`, `evento`, `evento_iniciador`, `banco`, `schema`, `canal`,
  `canal_em_caixa`, `documento`, `tabela`, `pessoa`, `triangulo`, `estrela`, `marcador_falha`,
  `marcador_ok`, `marcador_exclamacao`, `marcador_interrogacao`, `quantum`, `estado`,
  `fim`, `parada`, `estado_inicial`, `estado_final`, `decisao`, `host`, `volume`, `anotacao`, `titulo`, `legenda`.
- Conectores: `sincrono`, `assincrono`, `bidirecional`, `passo_seguinte`, `anotacao_seta`, `acesso_dado`,
  `relacao`, todos `(d, a, b, rotulo="", de=None, para=None, via=(), curva=False)`. O lado de saída e de
  chegada se escolhe sozinho; force com `de="s"`, `para="w"` (ou `("s", 0.3)`, o lado e a fração
  dele). `via=[(x, y), ...]` dá pontos intermediários, e os cotovelos saem retos (`curva=True` os
  arredonda; o Excalidraw então desenha uma curva pelos pontos). Lados que se enfrentam e se sobrepõem
  saem retos pelo meio da sobreposição. A `anotacao_seta` sem `de=`/`para=` é o ponteiro reto, na diagonal se
  preciso; com um deles segue a rota dos outros conectores (reta, cotovelo ou Z) e sai e chega pelo lado pedido.
  Passar um elemento que o Excalidraw não deixa a seta
  prender (linha, polígono) dá erro.
- **Passo seguinte:** `passo_seguinte` é o quinto traço fixo: linha cheia azul escura (`#1F5FAF`, `AZUL_PASSO`),
  largura 5 (o síncrono tem 3: a largura e a cor os separam) e ponta. Serve ao passo de um fluxo (o que vem depois) e à transição de um diagrama de
  estados; não é chamada. O azul é escuro de propósito, para ler-se como linha e não se confundir com o `AZUL` claro
  de preenchimento do serviço.
- **Acesso a dado:** `acesso_dado` é o laranja grosso, para banco, pasta, arquivo e volume; a forma na outra ponta
  diz o que é (`banco` ou `tabela`, `volume`, `documento` para arquivo). A ponta segue o dado: em `acesso_dado(d, a, b)`
  o dado vai de `a` para `b` e a ponta fica em `b`. Leitura aponta para o processo (`acesso_dado(d, armazenamento,
  processo)`), gravação para o armazenamento (`acesso_dado(d, processo, armazenamento)`), e `le_e_grava=True` põe
  ponta nas duas extremidades. A legenda diz "Acesso a dado (a ponta segue o dado)". O nome antigo, `acesso_banco`
  (função, e chave em `itens` da legenda), continua valendo e desenha o mesmo.
- **Traço novo:** os cinco traços (cheio preto síncrono, pontilhado preto assíncrono, cheio azul passo seguinte,
  cinza tracejado relação, laranja acesso a dado) têm sentido fixo. Outro traço se declara uma vez, com nome e sentido, e se
  usa como um conector:

  ```python
  opcional = rf.traco(d, "opcional", "etapa que pode não rodar", estilo="dotted", cor=rf.CINZA_SETA)
  opcional(d, a, b, rotulo="notifica")         # (d, a, b, rotulo, de, para, via, curva, pelo), como sincrono
  ```

  `estilo` é `"solid"`, `"dashed"` ou `"dotted"`; `cor` é `"#RRGGBB"`; `ponta` (opcional) é `"fim"`,
  `"ambas"` ou `"nenhuma"`; `largura` (opcional) vale 3 por padrão. Funciona com peças da grade e com formas
  soltas. O gerador falha se o par (estilo, cor) repetir o de um fixo ou o de outro traço declarado (a mensagem diz
  qual), e se o nome se repetir no mesmo `Doc`. O traço declarado e usado entra sozinho na legenda, com o próprio
  nome; o declarado e não usado fica de fora. Com a lista explícita de `legenda`, o traço entra como item (`t`, ou
  `(t, "texto")`).
- **Legenda:** o gerador registra cada forma e cada conector fixo que desenha no `Doc`, e a legenda sem lista mostra
  exatamente esses tipos: os traços primeiro (síncrono, assíncrono, bidirecional, passo seguinte, acesso a dado, relação, depois
  os declarados), depois as formas, na ordem de `TEXTO_LEGENDA` (o texto padrão de cada tipo, em `gerador.py`).
  Fronteiras (`quantum`, `host`) entram quando usadas; título, anotação, `anotacao_seta`, marcadores, estrela,
  schema e camadas não têm amostra e ficam de fora. A `tabela` entra como "Tabela", logo depois do banco. Na `Grade`, `g.legenda()` é montada no `montar()` e já
  vê tudo; a legenda livre (`rf.legenda(d, x, y)`) só conta o que foi desenhado até a chamada, então chame-a depois.
  `itens` serve para trocar o texto de um tipo ou a ordem: `[("servico", "Container"), "banco", t]`, em que o tipo
  sozinho (ou o traço `t`) vale com o texto padrão. Com lista, ela traz todo tipo usado e nenhum que a cena não usa;
  senão o gerador dá erro dizendo qual falta ou sobra. Legenda sem nada a mostrar também é erro.
- **Os cinco traços fixos** têm o visual (estilo, cor, largura, ponta) numa tabela só, `TRACOS_FIXOS`; os conectores,
  a amostra da legenda (a miniatura limita a largura a 6) e a colisão do traço declarado leem dela.
- `volume`, `tabela` e `canal` aceitam `pos_rotulo="baixo"` (padrão), `"cima"`, `"esq"` ou `"dir"`:
  escolha o lado por onde nenhuma seta passa. O rótulo é texto solto ao lado da forma.
- `largura(texto, tam)` e `altura(texto, tam)` medem o texto na Nunito; as larguras padrão das
  formas cabem os rótulos curtos, e rótulo longo pede `w` maior.

## Grade: raia e coluna em vez de pixel

Por cima das formas há uma `Grade`: o agente declara a raia e a coluna de cada peça e o gerador calcula
as coordenadas. As formas com `x, y` continuam como antes (a grade só as chama), e as duas formas de usar
se misturam na mesma cena. Raias e colunas contam **a partir de 1**. É em duas fases: declarar, e
`montar()`, que mede, confere as fronteiras e só então desenha; `salvar_cena` recusa uma grade que não foi
montada.

```python
d = rf.Doc()
g = rf.Grade(d)                                # sem número de vão: ele cresce sozinho até caber o que passa por ele
g.titulo("Pedidos", "topologia")               # título em cima, fora da grade
g.cabecalho(1, "Cliente")                      # nome do ator no topo da coluna 1; opcional, e a linha entre colunas vem junto
ui = g.peca(rf.camada_larga, 1, 1, span=2, rotulo="Interface")   # span estica por 2 colunas
a = g.peca(rf.servico, 2, 1, rotulo="Pedidos")
b = g.peca(rf.banco, 2, 2, rotulo="Banco")
nota = g.peca(rf.anotacao, 3, 1, texto="Texto da nota")           # a anotação também ocupa célula
g.fronteira(rf.quantum, [a, b], "contexto")
rf.sincrono(d, ui, a); rf.acesso_dado(d, a, b); rf.anotacao_seta(d, nota, a)
g.legenda(pos="baixo-esq")                     # "baixo-esq", "baixo-dir" ou "dir"; legenda fora da grade
g.montar()
rf.salvar_cena(d, "meu.excalidraw")
```

- **Peças:** `g.peca(forma, raia, col, span=1, span_raia=1, nome=None, **kw)`, em que `forma` é uma das
  funções acima e `kw` vai para ela (`rotulo`, `cor`, `pos_rotulo`, `w`, `h`...; nunca `x`, `y`). Devolve a
  `Peca`; depois de `montar()`, `.el` é o elemento em que a seta se prende, `.res` o que a forma devolveu
  (uma tupla, em `camada_api` e `servico_completo`) e `.caixa` o `(x, y, w, h)`. Duas peças na mesma
  célula dão erro. A anotação declara o texto em `texto=` e quebra em `LARG_NOTA` (ou na largura do `span`).
- **Tamanho:** a largura de cada coluna é a da maior peça dela, a altura de cada raia a da maior peça dela.
  A peça sem `span` fica centrada na célula, com o tamanho padrão da forma, que cresce só até o rótulo caber
  (`w`/`h` dados valem sempre; o paralelogramo e o hexágono de módulo pedem folga horizontal maior que o
  retângulo, por causa das pontas). Peça com `span` não entra nessa conta: ela estica até cobrir as colunas
  (ou raias) e os vãos entre elas. Se não couber, a última coluna que ela cobre cresce, para não invadir a
  vizinha. O rótulo solto de `volume`, `tabela`, `documento`, `pessoa` e `canal` fica no vão, junto da forma;
  só conta para a coluna se for mais largo que ela. Coluna ou raia vazia vale só os vãos.
- **Vãos:** o espaço entre duas colunas e entre duas raias não tem número no script do agente: cada vão é
  medido à parte e cresce até caber o que passa por ele. Conta o rótulo das setas cujo rótulo cai nele (a
  largura, num vão entre colunas; a altura, num vão entre raias) mais `FOLGA_ROTULO` de cada lado, para a
  ponta e o traço da seta continuarem visíveis; o rótulo solto de `volume`, `tabela` e afins; e a margem das
  fronteiras cuja borda passa pelo vão (com o passo das aninhadas), para o rótulo não encostar na borda
  tracejada. O que está em alturas (ou larguras) diferentes não se soma: o vão leva o pior ponto, não a
  soma de tudo. Uma seta reta entre peças vizinhas tem o rótulo posto no meio da parte livre do vão (e as
  setas `pelo=` passam por esse meio); uma seta que atravessa mais de um vão, com o rótulo no meio de uma
  célula, não pede nada a nenhum. `Grade(d, vao_col=..., vao_raia=...)` é o **mínimo** (padrão `VAO_COL` e
  `VAO_RAIA`, para seta sem rótulo e respiro): passar um número maior força todos os vãos para cima, e um
  menor cede ao que for preciso. Depois de `montar()`, `g.vaos_col` e `g.vaos_raia` trazem o tamanho final de
  cada vão. O vão se acerta em rodadas (mede, desenha a seco, cresce o que não coube); `montar()` chama o
  desenho várias vezes, então o custo cresce com o tamanho da grade.
- **Cabeçalho de coluna:** `g.cabecalho(coluna, "O dono")` (coluna a partir de 1, um por coluna) escreve o nome do ator no
  topo da coluna, centrado nela, em 20 px (o Excalidraw não tem negrito: é o tamanho do título da legenda), a
  `FOLGA_CABECALHO` (24 px) acima do ponto mais alto da grade; a grade desce o que faltar, como no título. Com ao menos
  um cabeçalho, uma linha cinza fina (`#BFBFBF`, traço 1) corre no meio de cada vão entre colunas, do cabeçalho ao fim da
  grade, atrás das peças, e se interrompe (4 px de folga) onde um texto cruza o caminho dela, como o rótulo de uma seta
  que passa pelo vão, e onde um trecho vertical de seta (de qualquer traço) corre a menos de `PERTO_DA_LINHA` (8 px) dela
  (a linha some nesse trecho, com `FOLGA_CORTE_SETA`, 6 px, a mais em cada ponta). Cabeçalho mais largo que a coluna passa para os vãos vizinhos, e o vão cresce até a linha ficar
  `FOLGA_LINHA_CABECALHO` (10 px) longe dele. O preço: uma fronteira que cruza colunas é cortada pela linha. Coluna sem peça dá erro em `montar()`.
- **Título:** `g.titulo` fica `VAO_TITULO` (50 px) acima da grade. O que sobe acima da primeira raia (a margem das
  fronteiras, com o passo das aninhadas e o rótulo no topo, e o texto solto de `pos_rotulo="cima"`) também conta:
  a grade desce o que faltar para esse ponto ficar `FOLGA_TITULO` (30 px) abaixo do fim do título, e sem nada
  acima o vão é o de 50 px.
- **Setas:** os conectores (`sincrono`, `assincrono`, `bidirecional`, `passo_seguinte`, `acesso_dado`, `relacao`,
  `anotacao_seta`) aceitam peças no lugar das formas; a rota padrão é a de sempre (reta, um cotovelo ou um
  degrau em Z, sempre com cotovelo reto), e `de=`/`para=` com a fração do lado também. Com uma fração só
  (`para=("s", 0.25)`), a outra ponta acompanha a mesma linha se ela cair dentro da forma. Com peças, o
  conector devolve `None` (a seta nasce em `montar()`).
- **Desvio pelo vão:** o fluxo é montar, rodar `excalidraw check` e, quando ele acusar `arrow_through_shape`
  (a seta atravessa uma forma; vem junto um `label_overlap` se o rótulo cai em cima), declarar o vão por
  onde a seta passa: `rf.sincrono(d, a, c, pelo=[rf.vao_raias(1, 2)])` ("pelo vão entre as raias 1 e 2") ou
  `pelo=[rf.vao_cols(2, 3), rf.vao_raias(3, 4)]` (uma sequência). O gerador converte em cotovelos retos, presa
  às duas peças, com o lado de saída e o de chegada escolhidos de frente para o primeiro e o último vão (`de=`
  e `para=` ainda mandam). Os vãos da sequência têm de alternar colunas e raias. Duas setas pelo mesmo vão
  saem `DESLOC_VAO` px afastadas, pela ordem de declaração. Não há roteamento automático: quem acha o vão é
  o agente. `pelo` e `via` (pontos em pixel) não se combinam.
- **Fronteiras:** `g.fronteira(forma, membros, rotulo="", rotulo_em="cima")`, com `quantum`, `host` ou outra
  moldura `(d, x, y, w, h, rotulo)`. O gerador calcula o retângulo das células dos membros mais a margem
  e o desenha antes das peças. Peça fora de `membros` que caia dentro do retângulo dá erro, com o nome dela e
  o da fronteira; fronteira sem membros também. Uma peça pode estar em duas fronteiras (fica na interseção:
  `api` nas redes `proxy_net` e `interna`). Fronteira que contém outra (membros dela dentro dos membros
  desta) ganha margem a mais nos lados que as duas dividem, e a de cima leva o rótulo; duas que se cruzam
  sem uma conter a outra e dividem um lado afastam a declarada depois. `rotulo_em="baixo"` põe o rótulo
  embaixo (as setas que sobem não passam por ele).
  No fim do `montar()`, com o layout assentado, o gerador também confere o rótulo de cada seta contra a borda de
  cada fronteira: se a borda atravessa a caixa do rótulo (uma parte dentro do retângulo e outra fora, ou a linha
  da borda passando por ela), dá erro com o rótulo da seta e o nome da fronteira. Vale para toda seta, com ou sem
  `via` e `pelo`; a seta cruzar a borda continua legítimo, só o rótulo é conferido, e `FOLGA_BORDA_ROTULO` (2 px
  por lado) perdoa o que só roça. O `excalidraw check` não acusa esse caso. Conserto: mude o lado ou a fração de
  saída e de chegada (`de=`, `para=`), desvie a seta (`via`, `pelo`) ou mude uma peça de célula.

## Logo no selo: `logo=`

`g.peca(...)` e `g.fronteira(...)` aceitam `logo="..."`, o mesmo texto que se passa ao comando `logo` (nome, host ou
URL; a skill `logos` diz como pedir). O arquivo vem do cache do comando; o gerador **só lê o cache e nunca abre conexão**.

```python
d = rf.Doc()
d.logos = "cor"                      # ou "mono"; "cor" é o padrão
g = rf.Grade(d)
api = g.peca(rf.servico, 1, 1, rotulo="API", logo="Docker")
g.fronteira(rf.host, [api], "pi01", logo="Raspberry Pi")
```

- **O selo:** uma placa branca de 31,995 px de lado (`LADO_PLACA`; abaixo dos 32 o `excalidraw check` a trata como
  enfeite e não acusa `shape_overlap`), contorno `#1e1e1e` de traço 1, cantos arredondados, com a imagem dentro (4 px de
  folga, proporção mantida e centrada). O centro da placa fica 8 px para dentro do canto de cima à direita da caixa da
  peça ou da fronteira; a forma e o rótulo não mudam de lugar nem de tamanho.
- **Grupo e ordem:** na peça, a placa e a imagem entram no grupo dela (movem junto no editor) e ficam acima da forma;
  na fronteira vêm depois do elemento dela, sem grupo.
- **Cena:** a imagem é um elemento `image` cujo `fileId` é o SHA-1 do arquivo, e `salvar_cena` grava `files`; o mesmo logo
  em várias peças usa uma entrada só. A legenda não ganha item por logo, e o selo não conta como tipo usado.
- **Variante:** `d.logos` é `"cor"` ou `"mono"` (a pasta do cache que se lê); outro valor dá `ValueError` na peça ou
  fronteira que tem `logo=`. `d.logos_dir` troca a pasta do cache (o padrão é `${XDG_DATA_HOME:-~/.local/share}/logos`).
- **Sem o arquivo no cache:** a peça sai sem selo, igual à que não passou `logo=`, o gerador escreve na saída de erro
  `logo: "<pedido>" não está no cache (<variante>); rode: logo "<pedido>" --variante <variante>` e acrescenta o pedido a
  `d.logos_faltando` (cada um uma vez, na ordem). Nunca usa outro arquivo.

## Limites

- A profundidade da caixa 3D é fixa (10 px) ao gerar, mas **escala ao redimensionar o grupo**:
  se alargar a forma pelo Excalidraw, o topo e o lado engrossam junto. Para mudar a largura sem
  engrossar, gere de novo com o `w` desejado.
- A seta se prende à **frente** da caixa, não ao grupo. Ao gerar, a ponta já fica além da
  profundidade e das cópias empilhadas; se você mover a forma no Excalidraw, a seta se refaz
  na borda da frente e pode passar por cima do topo ou do lado.
- Sem fonte condensada: a Nunito é mais larga que a Fira Sans Condensed do draw.io, então as
  larguras padrão são maiores.
- Sem itálico (anotação vai em cinza-escuro) e sem negrito.
- Rótulo preso no topo de uma forma (serviço cinza, host, quantum, camada de API, legenda) fica a
  uns 12 px da borda ao gerar, mas o Excalidraw o puxa para 5 px na primeira edição do texto: é o
  padding fixo do texto preso. `excalidraw check --strict` avisa isso como `tight_text`.
- Estado e evento têm o mesmo desenho (caixa arredondada branca); o que os distingue é o
  rótulo e o contexto.
