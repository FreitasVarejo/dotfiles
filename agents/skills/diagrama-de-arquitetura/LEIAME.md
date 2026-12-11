# Stencils Richards & Ford para o Excalidraw

Biblioteca de formas que imita a linguagem visual dos diagramas de Mark Richards e Neal
Ford (*Fundamentals of Software Architecture*, 2ª ed., e *Software Architecture: The Hard
Parts*). Os autores desenharam no OmniGraffle com stencils que não foram publicados; esta é
uma réplica feita à mão, medida nas figuras dos livros. A versão anterior, para o draw.io,
ficou fora desta cópia (em `~/Documents/diagramas/stencils-richards-ford/drawio/`, congelada); esta é a mantida.

Traço limpo (`roughness` 0) e fonte Nunito (a "Normal" do seletor de fonte) em todos os
textos. A paleta é a mesma do draw.io.

## Arquivos

Tudo mora em `agents/skills/diagrama-de-arquitetura/` do repo de dotfiles.

- `gerador.py`: fonte única. Só stdlib; `python3 -I gerador.py` regenera tudo.
- `richards-ford.excalidrawlib`: a biblioteca (todas as formas, nomes em português).
- `exemplo.excalidraw`, `exemplo.png`: microsserviços, só a topologia, com título e legenda.
- `exemplo-estados.excalidraw`, `exemplo-estados.png`: estado, estado inicial, decisão, parada,
  host, volume e relação.
- `catalogo.excalidraw`, `catalogo.png`: todas as formas, montado a partir das entradas da
  biblioteca, com o nome sob cada uma.

Os PNGs saem do CLI do Excalidraw, não do gerador:
`excalidraw render catalogo.excalidraw --out catalogo.png --scale 2`. O CLI (`@excalidraw/cli`,
medido na 1.3.0) é dependência de máquina: o `agents/hooks/check.sh` avisa se faltar. Depois de
mexer no gerador, `excalidraw check --strict` em cada cena: o único aviso esperado é `tight_text`
de rótulo de topo.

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
laranja (API gateway ou proxy); camada de API (paralelogramos); sistema externo (caixa 3D cinza
tracejada); serviço completo (3D, módulos e
banco) e com instâncias; componente; biblioteca compartilhada (verde-clara); serviço em contêiner
(cinza com 2 módulos); serviço plano; evento; evento iniciador ou derivado (verde-escuro); banco
de dados (duas cores); schema (tracejado, texto vermelho); canal de eventos e canal em caixa;
documento ou payload; tabela; fronteira de quantum (tracejada); pessoa ou ator; triângulo
vermelho; marcadores ✗, ✓, ! e ?; estrela; conectores síncrono, assíncrono, bidirecional, de
anotação, de acesso ao banco (laranja) e relação; anotação; título; legenda.

Acrescentadas ao vocabulário do draw.io, para diagramas de estado e de implantação:

- **estado**: caixa arredondada branca;
- **parada**: estado terminal de falha, onde o fluxo morre. Um retângulo só (a seta se prende a
  ele), de cantos retos, vermelho, contorno grosso e texto branco. Não confundir com o estado
  final (círculo com anel), que é o término normal;
- **estado inicial**: círculo preto cheio; **estado final**: círculo com anel ("alvo");
- **decisão ou portão**: losango;
- **host**: moldura cinza de traço contínuo e grosso, rótulo no topo. Não se confunde com a
  fronteira de quantum, que é tracejada e preta;
- **volume ou pasta**: ícone de pasta;
- **relação que não é chamada** (montagem, dependência opcional): linha cinza fina tracejada,
  sem ponta. O pontilhado preto continua sendo assíncrono.

## Convenções do livro (cap. 23)

- Linha cheia é chamada síncrona; linha pontilhada é assíncrona. Linha cinza tracejada não é
  chamada (relação).
- Ponha uma legenda em todo diagrama ambíguo (há uma pronta, e `legenda()` aceita a lista de
  itens que o diagrama usa).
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

```python
import importlib.util, sys
spec = importlib.util.spec_from_file_location("rf", "gerador.py")
rf = importlib.util.module_from_spec(spec); sys.modules["rf"] = rf; spec.loader.exec_module(rf)

d = rf.Doc()
rf.titulo(d, 0, 0, "Meu sistema", "topologia")
a = rf.servico(d, 0, 100, rotulo="Pedidos")
b = rf.banco(d, 320, 100, rotulo="Banco")
rf.sincrono(d, a, b, rotulo="síncrono\nREST")       # presa nas duas pontas, rótulo preso à seta
rf.legenda(d, 0, 280)                               # ou legenda(d, x, y, [("sincrono", "Chamada"), ...])
rf.salvar_cena(d, "meu.excalidraw")
```

- Formas: `servico`, `servico_empilhado`, `camada_larga`, `camada_api`, `servico_completo`
  (devolve `Completo(frente, cinza, banco, seta)`), `componente`, `biblioteca_compartilhada`,
  `servico_interno`, `servico_plano`, `sistema_externo`, `evento`, `evento_iniciador`, `banco`, `schema`, `canal`,
  `canal_em_caixa`, `documento`, `tabela`, `pessoa`, `triangulo`, `estrela`, `marcador_falha`,
  `marcador_ok`, `marcador_exclamacao`, `marcador_interrogacao`, `quantum`, `estado`,
  `parada`, `estado_inicial`, `estado_final`, `decisao`, `host`, `volume`, `anotacao`, `titulo`, `legenda`.
- Conectores: `sincrono`, `assincrono`, `bidirecional`, `anotacao_seta`, `acesso_banco`,
  `relacao`, todos `(d, a, b, rotulo="", de=None, para=None, via=(), curva=False)`. O lado de saída e de
  chegada se escolhe sozinho; force com `de="s"`, `para="w"` (ou `("s", 0.3)`, o lado e a fração
  dele). `via=[(x, y), ...]` dá pontos intermediários, e os cotovelos saem retos (`curva=True` os
  arredonda; o Excalidraw então desenha uma curva pelos pontos). Lados que se enfrentam e se sobrepõem
  saem retos pelo meio da sobreposição. Passar um elemento que o Excalidraw não deixa a seta
  prender (linha, polígono) dá erro.
- `volume` e `tabela` aceitam `pos_rotulo="baixo"` (padrão), `"cima"`, `"esq"` ou `"dir"`:
  escolha o lado por onde nenhuma seta passa. O rótulo é texto solto ao lado da forma.
- `largura(texto, tam)` e `altura(texto, tam)` medem o texto na Nunito; as larguras padrão das
  formas cabem os rótulos curtos, e rótulo longo pede `w` maior.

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
