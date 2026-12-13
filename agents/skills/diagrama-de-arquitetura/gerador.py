#!/usr/bin/env python3
"""Biblioteca de formas do Excalidraw no estilo dos diagramas de Mark Richards e Neal Ford.

Fonte única: as formas, o exemplo e o catálogo saem das mesmas funções. Só stdlib.
Rode com `python3 -I gerador.py`; os arquivos saem ao lado deste.

  richards-ford.excalidrawlib  a biblioteca (menu da biblioteca > Abrir)
  exemplo.excalidraw           microsserviços, só a topologia
  exemplo-estados.excalidraw   papéis declarados, estado inicial, decisão, parada, host, volume e relação
  exemplo-modulos.excalidraw   os cinco papéis de módulo, na grade, e um papel declarado em `componente`
  catalogo.excalidraw          todas as formas, montado a partir das entradas da biblioteca

Os PNGs não são feitos aqui: use o CLI (`excalidraw render <cena> --out x.png --scale 2`).

COMO UM AGENTE USA (resumo; o LEIAME.md tem o resto). O import funciona de qualquer cwd; rode a cena com
`python3 -I -B cena.py` (o `-B` não deixa `__pycache__` na pasta da skill, que é linkada).

  import sys
  from pathlib import Path
  sys.path.insert(0, str(Path.home() / ".claude/skills/diagrama-de-arquitetura"))
  import gerador as rf

  d = rf.Doc()
  rf.titulo(d, 0, 0, "Meu sistema")
  a = rf.servico(d, 0, 80, rotulo="Pedidos")
  b = rf.banco(d, 300, 80, rotulo="Banco")
  rf.sincrono(d, a, b, rotulo="síncrono\\nREST")
  rf.legenda(d, 0, 260)
  rf.salvar_cena(d, "meu.excalidraw")

Toda forma recebe `d, x, y, ...`, desenha no documento e devolve o elemento em que a seta
se prende; os conectores recebem dois desses elementos. A ordem das chamadas é a ordem de
empilhamento: desenhe primeiro o que fica atrás (host, quantum).

SEM PIXEL: A GRADE (camada por cima das formas; o LEIAME.md tem o resto)

  d = rf.Doc(); g = rf.Grade(d)
  g.titulo("Meu sistema")
  a = g.peca(rf.servico, 1, 1, rotulo="Pedidos")          # raia 1, coluna 1
  b = g.peca(rf.banco, 1, 2, rotulo="Banco")
  g.fronteira(rf.quantum, [a, b], "contexto")             # o gerador calcula a moldura pelos membros
  rf.sincrono(d, a, b, rotulo="síncrono\nREST")           # com peças, a seta se desenha em montar()
  g.legenda()
  g.montar()
  rf.salvar_cena(d, "meu.excalidraw")

LEGENDA: `g.legenda()` (ou `rf.legenda(d, x, y)`, depois dos desenhos) mostra só o que a cena desenhou: cada conector
fixo, cada traço declarado e cada forma que tem amostra, os traços primeiro, com o texto padrão do tipo. Uma lista
`itens` serve para trocar um texto ou a ordem, e tem de trazer todo tipo usado e nenhum que não foi.

PAPÉIS: em diagrama de camadas e módulos, cada módulo usa a forma do seu papel (`modulo_entrada`, `modulo_regra`, `modulo_modelo`,
`modulo_caso_de_uso`, `modulo_adaptador`); `componente` é o neutro. Estado e etapa não têm papéis fixos: o agente declara os que a
pergunta pede, e o gerador dá a cada um um fundo e um contorno (o sinal que não é cor).

  espera = rf.papel(d, "espera uma pessoa", "o fluxo para até alguém agir")
  g.peca(rf.estado, 1, 2, rotulo="Aberta", papel=espera)  # também em rf.componente

TRAÇO NOVO: os quatro traços (síncrono, assíncrono, relação, acesso ao banco) têm sentido fixo; outro só existe
declarado, com nome e sentido, e entra sozinho na legenda quando a cena o usa.

  opcional = rf.traco(d, "opcional", "etapa que pode não rodar", estilo="dotted", cor=rf.CINZA_SETA)
  opcional(d, a, b, rotulo="notifica")                    # conector como os outros
"""

import copy
import inspect
import json
import math
import re
import sys
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path

AQUI = Path(__file__).resolve().parent

# ---------------------------------------------------------------- paleta (a mesma do draw.io)
AZUL = "#B2D4EB"         # serviço
PRETO = "#000000"        # contorno
AZUL_BANCO = "#0071BC"   # corpo do banco, canal
AZUL_TAMPA = "#4D9CD0"   # tampa do banco
VERDE = "#009245"        # evento iniciador / derivado
VERDE_CLARO = "#B2DEC7"  # lib compartilhada
CINZA = "#BFBFBF"        # serviço dentro do container
LARANJA = "#F7931E"      # API gateway, setas de acesso
VERMELHO = "#C1272D"     # alerta
AMARELO = "#FFDE00"      # estrela
CINZA_SETA = "#7F7F7F"   # seta do canal, relação, host, contorno do sistema externo (contínuo)
CINZA_CLARO = "#EDEDED"  # corpo do sistema externo
VERMELHO_ESCURO = "#8B1A1F"  # contorno da parada
BRANCO = "#FFFFFF"
PONTA_CANAL = "#EAF4FB"
TEXTO_NOTA = "#4D4D4D"   # anotação: o Excalidraw não tem itálico, então vai em cinza-escuro
# Fundos dos cinco papéis fixos de módulo (cada um tem também a sua forma: a cor não é o único sinal)
FUNDO_ENTRADA = "#CFE3F7"
FUNDO_REGRA = "#FFD8A8"
FUNDO_MODELO = "#FFF3BF"
FUNDO_CASO_DE_USO = "#CDEBD8"
FUNDO_ADAPTADOR = "#E5DBFF"

FONTE = 6                # Nunito, a fonte "Normal" do seletor do Excalidraw
PROFUNDIDADE = 10        # extrusão da caixa 3D (fixa: não escala com a largura)
TRACO = 2                # contorno das formas
TRACO_LINHA = 3          # conectores
TRACO_GROSSO = 4         # contorno grosso de `modulo_regra` e do contorno "grosso" de um papel
ALTURA_LINHA = 1.25      # lineHeight do Excalidraw
FOLGA = 4                # distância entre a ponta da seta e a forma

# Largura de avanço da Nunito (Medium, 1000 por em) dos caracteres 32..255, extraída da fonte
# que o próprio Excalidraw embute. Serve para dimensionar o texto sem navegador.
_LARG = [
    261, 233, 405, 600, 600, 933, 701, 226, 326, 326, 451, 600, 233, 427, 233, 290,
    600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 233, 233, 600, 600, 600, 447,
    947, 733, 679, 675, 747, 586, 551, 729, 764, 262, 331, 634, 548, 858, 741, 771,
    637, 771, 673, 618, 607, 731, 694, 1104, 655, 601, 593, 324, 290, 324, 600, 500,
    361, 533, 587, 465, 587, 534, 340, 590, 572, 237, 241, 508, 301, 861, 572, 560,
    587, 587, 365, 483, 358, 565, 518, 844, 530, 517, 466, 361, 270, 361, 600, 600,
    600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600,
    600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600, 600,
    261, 233, 600, 600, 600, 600, 270, 551, 478, 815, 330, 453, 600, 427, 815, 507,
    373, 600, 380, 380, 361, 600, 596, 233, 407, 380, 342, 453, 898, 942, 898, 447,
    733, 733, 733, 733, 733, 733, 984, 675, 586, 586, 586, 586, 262, 262, 262, 262,
    747, 741, 771, 771, 771, 771, 771, 600, 771, 731, 731, 731, 731, 601, 639, 624,
    533, 533, 533, 533, 533, 533, 862, 465, 534, 534, 534, 534, 237, 237, 237, 237,
    565, 572, 560, 560, 560, 560, 560, 600, 560, 565, 565, 565, 565, 517, 587, 517,
]


def largura(texto, tam=16):
    """Largura em px de um texto na Nunito, com o tamanho de fonte `tam` (a linha mais larga)."""
    def uma(linha):
        return sum(_LARG[ord(c) - 32] if 32 <= ord(c) < 256 else 700 for c in linha)
    return max(uma(l) for l in texto.split("\n")) * tam / 1000


def altura(texto, tam=16):
    """Altura em px de um texto de `tam`, uma entrada por linha."""
    return len(texto.split("\n")) * tam * ALTURA_LINHA


def quebrar(texto, tam, max_larg):
    """Quebra o texto em linhas (por palavras) que cabem em `max_larg` px; cada parágrafo (separado por
    "\\n") é quebrado à parte."""
    def um(paragrafo):
        linhas, atual = [], ""
        for p in paragrafo.split():
            t = (atual + " " + p).strip()
            if atual and largura(t, tam) > max_larg:
                linhas.append(atual)
                atual = p
            else:
                atual = t
        linhas.append(atual)
        return "\n".join(linhas)
    return "\n".join(um(p) for p in texto.split("\n"))


# ---------------------------------------------------------------- documento

BINDAVEIS = ("rectangle", "diamond", "ellipse", "text")
POS_ROTULO = ("baixo", "cima", "esq", "dir")   # onde o rótulo de uma forma pequena fica em relação a ela


class Doc:
    """Acumula elementos do Excalidraw na ordem de empilhamento (o primeiro fica atrás)."""

    def __init__(self, prefixo="e"):
        self.prefixo = prefixo
        self.n = 0
        self.ng = 0
        self.els = []
        self.grades = []    # Grade(d) se registra aqui; salvar_cena confere que foram montadas
        self.meta = {}      # id -> folga extra por lado (profundidade 3D, cópias empilhadas)
        self.tracos = {}    # nome (minúsculo) -> Traco declarado com `traco(d, ...)`
        self.papeis = {}    # nome (minúsculo) -> Papel declarado com `papel(d, ...)`
        self.raiz = self    # o Doc que o agente criou: o desenho a seco da Grade aponta para ele
        self.usados = set() # tipos de legenda (forma ou conector fixo) desenhados aqui; a legenda sem lista sai deles
        self._pilha = []

    def _id(self):
        self.n += 1
        return f"{self.prefixo}{self.n}"

    @contextmanager
    def grupo(self, ativo=True):
        """Tudo que for desenhado dentro vai para o mesmo grupo (grupos aninham)."""
        if not ativo:
            yield None
            return
        self.ng += 1
        gid = f"{self.prefixo}g{self.ng}"
        self._pilha.append(gid)
        try:
            yield gid
        finally:
            self._pilha.pop()

    def novo(self, tipo, x, y, w, h, **kw):
        n = self.n + 1
        e = dict(
            id=self._id(), type=tipo, x=round(x, 2), y=round(y, 2), width=round(w, 2), height=round(h, 2),
            angle=0, strokeColor=PRETO, backgroundColor="transparent", fillStyle="solid",
            strokeWidth=TRACO, strokeStyle="solid", roughness=0, opacity=100,
            groupIds=list(reversed(self._pilha)), frameId=None, roundness=None,
            seed=1000 + n * 37, version=1, versionNonce=2000 + n * 53, isDeleted=False,
            boundElements=[], updated=1, link=None, locked=False,
        )
        e.update(kw)
        self.els.append(e)
        return e

    # -- primitivas
    def retangulo(self, x, y, w, h, fundo="transparent", cor=PRETO, traco=TRACO, raio=None, estilo="solid"):
        rd = None if raio is None else {"type": 3, "value": raio}
        return self.novo("rectangle", x, y, w, h, backgroundColor=fundo, strokeColor=cor, strokeWidth=traco,
                         roundness=rd, strokeStyle=estilo)

    def elipse(self, x, y, w, h, fundo="transparent", cor=PRETO, traco=TRACO, estilo="solid"):
        return self.novo("ellipse", x, y, w, h, backgroundColor=fundo, strokeColor=cor, strokeWidth=traco,
                         strokeStyle=estilo)

    def losango(self, x, y, w, h, fundo=BRANCO, cor=PRETO, traco=TRACO):
        return self.novo("diamond", x, y, w, h, backgroundColor=fundo, strokeColor=cor, strokeWidth=traco,
                         roundness={"type": 2})

    def linha(self, pts, cor=PRETO, traco=TRACO, estilo="solid", fundo="transparent", fechada=False):
        """Linha de pontos absolutos; `fechada` repete o primeiro ponto e liga polygon (com preenchimento)."""
        pts = [(float(a), float(b)) for a, b in pts]
        if fechada:
            pts = pts + [pts[0]]
        x0, y0 = pts[0]
        rel = [[round(a - x0, 2), round(b - y0, 2)] for a, b in pts]
        xs, ys = [p[0] for p in rel], [p[1] for p in rel]
        return self.novo(
            "line", x0, y0, max(xs) - min(xs), max(ys) - min(ys), points=rel, strokeColor=cor,
            strokeWidth=traco, strokeStyle=estilo, backgroundColor=fundo, polygon=fechada,
            lastCommittedPoint=None, startBinding=None, endBinding=None, startArrowhead=None, endArrowhead=None,
        )

    def poligono(self, pts, fundo, cor=PRETO, traco=TRACO, estilo="solid"):
        return self.linha(pts, cor=cor, traco=traco, fundo=fundo, fechada=True, estilo=estilo)

    def texto(self, x, y, s, tam=16, cor=PRETO, align="left", va="top", cont=None, largura_=None):
        """Texto solto em (x, y) = canto superior esquerdo; `cont` o prende a um contêiner."""
        w = largura_ if largura_ is not None else largura(s, tam)
        return self.novo(
            "text", x, y, w, altura(s, tam), text=s, originalText=s, fontSize=tam, fontFamily=FONTE,
            textAlign=align, verticalAlign=va, containerId=cont, lineHeight=ALTURA_LINHA, autoResize=True,
            strokeColor=cor,
        )

    def rotular(self, cont, s, tam=16, cor=PRETO, va="middle", align="center", margem=12):
        """Texto preso à forma `cont` (containerId + boundElements). Vazio não cria nada."""
        if not s:
            return None
        tw, th = largura(s, tam), altura(s, tam)
        cx, cy, cw, ch = cont["x"], cont["y"], cont["width"], cont["height"]
        if align == "center":
            tx = cx + (cw - tw) / 2
        elif align == "left":
            tx = cx + margem + 4
        else:
            tx = cx + cw - tw - margem - 4
        ty = {"top": cy + margem, "middle": cy + (ch - th) / 2, "bottom": cy + ch - th - margem}[va]
        t = self.texto(tx, ty, s, tam, cor, align, va, cont=cont["id"])
        cont["boundElements"].append({"type": "text", "id": t["id"]})
        return t

    def rotulo_fora(self, ref, s, tam=14, cor=PRETO, folga=6, pos="baixo", caixa=None):
        """Texto fora da forma `ref` (para formas pequenas demais para o rótulo dentro). `pos` escolhe o lado:
        "baixo" (padrão), "cima", "esq" ou "dir"; nos lados, o texto fica centrado na vertical. `caixa`
        = (x, y, w, h) mede por outra caixa que não a de `ref` (a pasta do volume tem aba acima do corpo)."""
        if not s:
            return None
        if pos not in POS_ROTULO:
            raise ValueError(f"pos_rotulo desconhecida: {pos!r} (use um de {POS_ROTULO})")
        bx, by, bw, bh = caixa or (ref["x"], ref["y"], ref["width"], ref["height"])
        tw, th = largura(s, tam), altura(s, tam)
        if pos == "baixo":
            return self.texto(bx + (bw - tw) / 2, by + bh + folga, s, tam, cor, "center")
        if pos == "cima":
            return self.texto(bx + (bw - tw) / 2, by - folga - th, s, tam, cor, "center")
        if pos == "esq":
            return self.texto(bx - folga - tw, by + (bh - th) / 2, s, tam, cor, "right")
        return self.texto(bx + bw + folga, by + (bh - th) / 2, s, tam, cor, "left")

    def ancora(self, x, y, w, h):
        """Retângulo invisível por cima de uma forma que o Excalidraw não deixa a seta prender (linha, polígono)."""
        return self.retangulo(x, y, w, h, fundo="transparent", cor="transparent")


# ---------------------------------------------------------------- formas

P = PROFUNDIDADE
RAIO = 12


def _caixa3d(d, x, y, w, h, fundo, rotulo, prof=P, traco=TRACO, tam=16, raiz_branca=False, cor=PRETO, estilo="solid"):
    """Caixa 3D. (x, y, w, h) inclui a profundidade; a frente fica embaixo e à esquerda. Devolve a frente."""
    fx, fy, fw, fh = x, y + prof, w - prof, h - prof
    d.poligono([(fx, fy), (fx + prof, y), (fx + fw + prof, y), (fx + fw, fy)], BRANCO, cor=cor, traco=traco, estilo=estilo)
    d.poligono([(fx + fw, fy), (fx + fw + prof, y), (fx + fw + prof, y + fh), (fx + fw, fy + fh)], BRANCO,
               cor=cor, traco=traco, estilo=estilo)
    frente = d.retangulo(fx, fy, fw, fh, fundo=fundo, cor=cor, traco=traco, estilo=estilo)
    d.rotular(frente, rotulo, tam=tam, va="top")
    d.meta[frente["id"]] = {"n": prof, "e": prof}
    return frente


def servico(d, x, y, w=120, h=90, rotulo="Serviço", cor=AZUL, prof=P, traco=TRACO):
    """Serviço: caixa 3D azul. (x, y, w, h) inclui a profundidade. Devolve a frente (onde a seta se prende)."""
    _usa(d, "servico")
    with d.grupo():
        return _caixa3d(d, x, y, w, h, cor, rotulo, prof, traco)


def sistema_externo(d, x, y, w=160, h=90, rotulo="Sistema externo"):
    """Sistema externo (fora do que o diagrama descreve): a mesma caixa 3D do serviço, mas cinza-clara
    e de contorno cinza contínuo (o cinza tracejado é da relação que não é chamada, então o contorno não
    é tracejado). (x, y, w, h) inclui a profundidade. Devolve a frente (onde a seta se prende)."""
    _usa(d, "sistema_externo")
    with d.grupo():
        return _caixa3d(d, x, y, w, h, CINZA_CLARO, rotulo, cor=CINZA_SETA)


def servico_empilhado(d, x, y, w=120, h=90, rotulo="Serviço", copias=2, passo=12, cor=AZUL):
    """Serviço com instâncias: cópias brancas atrás, deslocadas para baixo e para a direita. Devolve a frente."""
    _usa(d, "servico")
    with d.grupo():
        for k in range(copias, 0, -1):
            _caixa3d(d, x + k * passo, y + k * passo, w, h, BRANCO, "")
        frente = _caixa3d(d, x, y, w, h, cor, rotulo)
    m = d.meta[frente["id"]]
    m["e"] += copias * passo
    m["s"] = copias * passo
    return frente


def camada_larga(d, x, y, w=480, h=70, rotulo="Interface do usuário", cor=AZUL):
    """Camada larga 3D (interface do usuário; cor=LARANJA para API gateway ou proxy), com caixa branca de rótulo. Devolve a frente."""
    with d.grupo():
        frente = _caixa3d(d, x, y, w, h, cor, "")
        rot = d.retangulo(frente["x"] + 10, frente["y"] + 10, frente["width"] - 20, frente["height"] - 20,
                          fundo=BRANCO, raio=RAIO)
        d.rotular(rot, rotulo, tam=20)
    return frente


def camada_api(d, x, y, w=520, h=120, n=5, rotulo="Camada de API", pw=84, ph=32, alinhar="center", xs=None):
    """Camada de API: caixa 3D branca com `n` paralelogramos azuis. Devolve (frente, [âncoras dos paralelogramos])."""
    with d.grupo():
        frente = _caixa3d(d, x, y, w, h, BRANCO, "")
        d.rotular(frente, rotulo, tam=20, va="top", align=alinhar)
        fw = frente["width"]
        folga = (fw - n * pw) / (n + 1)
        xs = xs or [round(folga + i * (pw + folga), 1) for i in range(n)]
        ancoras = []
        py = frente["y"] + frente["height"] - ph - 14
        for px in xs:
            ax = x + px
            d.poligono([(ax, py + ph), (ax + 14, py), (ax + pw, py), (ax + pw - 14, py + ph)], AZUL)
            ancoras.append(d.ancora(ax, py, pw, ph))
    return frente, ancoras


Completo = namedtuple("Completo", "frente cinza banco seta")


def servico_completo(d, x, y, nome="Serviço", w=170, h=256, instancias=False):
    """Serviço completo: caixa 3D com o serviço cinza (2 módulos) e o banco, ligados por seta bidirecional.
    Devolve Completo(frente, cinza, banco, seta); a frente é o primeiro item."""
    _usa(d, "servico")
    with d.grupo():
        if instancias:
            for k in (2, 1):
                _caixa3d(d, x + k * 12, y + k * 12, w, h, BRANCO, "")
        frente = _caixa3d(d, x, y, w, h, AZUL, "")
        if instancias:
            d.meta[frente["id"]]["e"] += 24
            d.meta[frente["id"]]["s"] = 24
        fx, fy, fw = frente["x"], frente["y"], frente["width"]
        cw = fw - 24
        with d.grupo():
            cinza = d.retangulo(fx + 12, fy + 12, cw, 112, fundo=CINZA, raio=RAIO)
            d.rotular(cinza, nome, va="top", margem=6)
            for k in range(2):
                m = d.retangulo(fx + 22, fy + 12 + 34 + k * 36, cw - 20, 30, fundo=BRANCO, raio=8)
                d.rotular(m, "Módulo", tam=14)
        bw, bh = 96, 66
        bd = banco(d, fx + (fw - bw) / 2, fy + 12 + 112 + 46, bw, bh, "Banco")
        seta = bidirecional(d, cinza, bd)
    return Completo(frente, cinza, bd, seta)


ALTURA_MODULO = 84       # altura mínima das caixas de módulo (os cinco papéis e o `componente`)
LARGURA_MODULO = 150
TAM_MODULO = 18          # tamanho do texto nelas


def componente(d, x, y, w=LARGURA_MODULO, h=ALTURA_MODULO, rotulo="Componente", cor=BRANCO, papel=None):
    """Componente ou módulo: caixa arredondada branca, a neutra, para quando nenhum dos cinco papéis de módulo
    (`modulo_entrada`, `modulo_regra`, ...) cabe. `papel=` (de `papel(d, ...)`) troca o fundo e o contorno."""
    if papel is not None:
        if cor != BRANCO:
            raise ValueError("componente: `cor` e `papel` não se combinam: o fundo vem do papel (ou passe só `cor`)")
        _conferir_papel(d, papel)
        papel.usos += 1
        return _caixa_papel(d, x, y, w, h, rotulo, papel, TAM_MODULO)
    _usa(d, "componente")
    r = d.retangulo(x, y, w, h, fundo=cor, raio=RAIO)
    d.rotular(r, rotulo, tam=TAM_MODULO)
    return r


# Os cinco papéis fixos de módulo (diagrama de camadas e módulos): cada um tem fundo e forma só dele, e a forma
# basta para separá-lo dos outros sem a cor.
def _pontos_modulo(tipo, x, y, w, h, k):
    """Vértices do paralelogramo (o de endpoint da `camada_api`) ou do hexágono, com a ponta de `k` px."""
    if tipo == "paralelogramo":
        return [(x + k, y), (x + w, y), (x + w - k, y + h), (x, y + h)]
    return [(x + k, y), (x + w - k, y), (x + w, y + h / 2), (x + w - k, y + h), (x + k, y + h), (x, y + h / 2)]


def _modulo(d, x, y, w, h, rotulo, fundo, tipo, traco=TRACO):
    """Caixa de módulo: `tipo` é "arredondado", "vivo" (canto reto), "paralelogramo" ou "hexagono". O polígono
    leva uma âncora por cima (a seta se prende a ela), como a `camada_api`."""
    if tipo in ("arredondado", "vivo"):
        r = d.retangulo(x, y, w, h, fundo=fundo, raio=RAIO if tipo == "arredondado" else None, traco=traco)
        d.rotular(r, rotulo, tam=TAM_MODULO)
        return r
    with d.grupo():
        d.poligono(_pontos_modulo(tipo, x, y, w, h, min(22, w / 6)), fundo, traco=traco)
        a = d.ancora(x, y, w, h)
        d.rotular(a, rotulo, tam=TAM_MODULO)
    return a


def modulo_entrada(d, x, y, w=LARGURA_MODULO, h=ALTURA_MODULO, rotulo="Entrada"):
    """Módulo de papel ponto de entrada (controller, endpoint, handler de fila, CLI): paralelogramo azul-claro."""
    _usa(d, "modulo_entrada")
    return _modulo(d, x, y, w, h, rotulo, FUNDO_ENTRADA, "paralelogramo")


def modulo_regra(d, x, y, w=LARGURA_MODULO, h=ALTURA_MODULO, rotulo="Regra"):
    """Módulo de papel regra de negócio (serviço de domínio, política, validação): retângulo arredondado
    laranja-claro, de contorno grosso."""
    _usa(d, "modulo_regra")
    return _modulo(d, x, y, w, h, rotulo, FUNDO_REGRA, "arredondado", traco=TRACO_GROSSO)


def modulo_modelo(d, x, y, w=LARGURA_MODULO, h=ALTURA_MODULO, rotulo="Modelo"):
    """Módulo de papel modelo ou dado (entidade, agregado, DTO, value object): retângulo de canto vivo amarelo-claro."""
    _usa(d, "modulo_modelo")
    return _modulo(d, x, y, w, h, rotulo, FUNDO_MODELO, "vivo")


def modulo_caso_de_uso(d, x, y, w=LARGURA_MODULO, h=ALTURA_MODULO, rotulo="Caso de uso"):
    """Módulo de papel caso de uso ou aplicação (orquestra regra e adaptador): retângulo arredondado verde-claro."""
    _usa(d, "modulo_caso_de_uso")
    return _modulo(d, x, y, w, h, rotulo, FUNDO_CASO_DE_USO, "arredondado")


def modulo_adaptador(d, x, y, w=LARGURA_MODULO, h=ALTURA_MODULO, rotulo="Adaptador"):
    """Módulo de papel adaptador ou porta de saída (repositório, cliente HTTP, gateway): hexágono lavanda."""
    _usa(d, "modulo_adaptador")
    return _modulo(d, x, y, w, h, rotulo, FUNDO_ADAPTADOR, "hexagono")


def biblioteca_compartilhada(d, x, y, w=160, h=36, rotulo="nome_lib"):
    """Biblioteca compartilhada: caixa arredondada verde-clara."""
    _usa(d, "biblioteca")
    r = d.retangulo(x, y, w, h, fundo=VERDE_CLARO, raio=RAIO)
    d.rotular(r, rotulo)
    return r


def servico_interno(d, x, y, w=150, h=120, rotulo="Serviço", modulos=2):
    """Serviço dentro de um contêiner: caixa cinza com `modulos` módulos brancos."""
    with d.grupo():
        c = d.retangulo(x, y, w, h, fundo=CINZA, raio=RAIO)
        d.rotular(c, rotulo, va="top", margem=6)
        mh, passo = 30, 36
        for k in range(modulos):
            m = d.retangulo(x + 10, y + 34 + k * passo, w - 20, mh, fundo=BRANCO, raio=8)
            d.rotular(m, "Módulo", tam=14)
    return c


def servico_plano(d, x, y, w=140, h=70, rotulo="Serviço"):
    """Serviço plano (diagramas de eventos): caixa arredondada azul."""
    _usa(d, "servico_plano")
    r = d.retangulo(x, y, w, h, fundo=AZUL, raio=RAIO)
    d.rotular(r, rotulo)
    return r


def evento(d, x, y, w=130, h=50, rotulo="Evento", traco=TRACO):
    """Evento: caixa arredondada branca."""
    _usa(d, "evento")
    r = d.retangulo(x, y, w, h, fundo=BRANCO, raio=RAIO, traco=traco)
    d.rotular(r, rotulo)
    return r


def evento_iniciador(d, x, y, w=160, h=50, rotulo="Evento iniciador"):
    """Evento iniciador ou derivado: caixa arredondada verde com texto branco."""
    _usa(d, "evento_iniciador")
    r = d.retangulo(x, y, w, h, fundo=VERDE, raio=RAIO)
    d.rotular(r, rotulo, cor=BRANCO)
    return r


def _cilindro(d, x, y, w, h, rotulo, corpo, tampa, cor_texto, traco, estilo="solid", tam=16):
    eh = round(h * 0.28, 2)
    with d.grupo():
        d.elipse(x, y + h - eh, w, eh, fundo=corpo, traco=traco, estilo=estilo)
        d.retangulo(x, y + eh / 2, w, h - eh, fundo=corpo, cor="transparent")
        d.linha([(x, y + eh / 2), (x, y + h - eh / 2)], traco=traco, estilo=estilo)
        d.linha([(x + w, y + eh / 2), (x + w, y + h - eh / 2)], traco=traco, estilo=estilo)
        d.elipse(x, y, w, eh, fundo=tampa, traco=traco, estilo=estilo)
        anc = d.ancora(x, y, w, h)
        d.rotular(anc, rotulo, tam=tam, cor=cor_texto)
    return anc


def banco(d, x, y, w=140, h=90, rotulo="Banco de dados", traco=TRACO, tam=16):
    """Banco de dados: cilindro azul de duas cores. Devolve o retângulo invisível que cobre a forma."""
    _usa(d, "banco")
    return _cilindro(d, x, y, w, h, rotulo, AZUL_BANCO, AZUL_TAMPA, BRANCO, traco, tam=tam)


def schema(d, x, y, w=110, h=80, rotulo="Schema"):
    """Schema: cilindro tracejado branco com texto vermelho."""
    return _cilindro(d, x, y, w, h, rotulo, BRANCO, BRANCO, VERMELHO, TRACO, estilo="dashed")


def canal(d, x, y, w=110, h=44, rotulo="", traco=TRACO, pos_rotulo="baixo"):
    """Canal de eventos: tubo azul com a ponta direita clara e a seta cinza fina acima. Devolve o tubo.
    `pos_rotulo`: "baixo" (padrão), "cima", "esq" ou "dir"; escolha o lado por onde nenhuma seta passa."""
    _usa(d, "canal")
    th = round(h * 0.5)
    ty = y + h - th
    with d.grupo():
        tubo = d.retangulo(x, ty, w, th, fundo=AZUL_BANCO, raio=th, traco=traco)
        d.elipse(x + w - th * 0.65, ty, th * 0.65, th, fundo=PONTA_CANAL, traco=traco)
        d.novo(
            "arrow", x + 4, y + (h - th) * 0.35, w - 8, 0, points=[[0, 0], [w - 8, 0]], strokeColor=CINZA_SETA,
            strokeWidth=2, startArrowhead=None, endArrowhead="triangle", startBinding=None, endBinding=None,
            lastCommittedPoint=None, elbowed=False,
        )
        d.rotulo_fora(tubo, rotulo, pos=pos_rotulo, caixa=(x, y, w, h))
    return tubo


def canal_em_caixa(d, x, y, w=170, h=76):
    """Canal de eventos dentro de uma caixa branca. Devolve (caixa, tubo); a seta se prende à caixa."""
    with d.grupo():
        c = d.retangulo(x, y, w, h, fundo=BRANCO, raio=6)
        ci = canal(d, x + 20, y + 10, w - 40, 56)
    return c, ci


def triangulo(d, x, y, w=30, h=27):
    """Triângulo vermelho (mudança ou risco). Devolve a âncora invisível, onde a seta se prende."""
    _usa(d, "triangulo")
    with d.grupo():
        d.poligono([(x, y + h), (x + w / 2, y), (x + w, y + h)], VERMELHO)
        return d.ancora(x, y, w, h)


def anotacao(d, x, y, texto="Anotação", w=None):
    """Anotação: texto em cinza-escuro (o Excalidraw não tem itálico), quebrado em `w` px se vier. Devolve o texto."""
    if w:
        texto = quebrar(texto, 16, w)
    return d.texto(x, y, texto, 16, TEXTO_NOTA, "center")


def titulo(d, x, y, texto, subtitulo=""):
    """Título do diagrama (texto grande) e, se vier, um subtítulo em cinza. Devolve o título."""
    t = d.texto(x, y, texto, 28)
    if subtitulo:
        d.texto(x, y + altura(texto, 28) + 4, subtitulo, 16, CINZA_SETA)
    return t


def documento(d, x, y, w=44, h=54, rotulo=""):
    """Documento ou payload: página com canto dobrado e linhas de texto."""
    _usa(d, "documento")
    c = min(w, h) * 0.32
    with d.grupo():
        d.poligono([(x, y), (x + w - c, y), (x + w, y + c), (x + w, y + h), (x, y + h)], BRANCO)
        d.linha([(x + w - c, y), (x + w - c, y + c), (x + w, y + c)])
        for k in range(4):
            yy = y + h * (0.46 + k * 0.14)
            d.linha([(x + w * 0.2, yy), (x + w * 0.8, yy)], traco=1.5)
        anc = d.ancora(x, y, w, h)
        d.rotulo_fora(anc, rotulo)
    return anc


def tabela(d, x, y, w=90, h=66, rotulo="", pos_rotulo="baixo"):
    """Tabela (Hard Parts): grade branca com cabeçalho azul. `pos_rotulo`: "baixo" (padrão), "cima", "esq" ou "dir"."""
    _usa(d, "tabela")
    hh = h * 0.22
    with d.grupo():
        d.retangulo(x, y, w, h, fundo=BRANCO, cor=AZUL_BANCO, traco=1.5)
        d.retangulo(x, y, w, hh, fundo=AZUL_BANCO, cor=AZUL_BANCO, traco=1.5)
        for k in (1, 2):
            d.linha([(x + w * k / 3, y + hh), (x + w * k / 3, y + h)], cor=AZUL_BANCO, traco=1.5)
        for k in (1, 2):
            yy = y + hh + (h - hh) * k / 3
            d.linha([(x, yy), (x + w, yy)], cor=AZUL_BANCO, traco=1.5)
        anc = d.ancora(x, y, w, h)
        d.rotulo_fora(anc, rotulo, pos=pos_rotulo)
    return anc


def pessoa(d, x, y, w=72, h=72, rotulo=""):
    """Pessoa ou ator, com laptop, dentro de um quadrado branco arredondado. Devolve o quadrado."""
    _usa(d, "pessoa")
    s = w / 70
    X = lambda v: x + v * s  # noqa: E731
    Y = lambda v: y + v * s  # noqa: E731
    with d.grupo():
        q = d.retangulo(x, y, w, h, fundo=BRANCO, raio=10)
        d.elipse(X(9), Y(12), 26 * s, 28 * s, fundo="#4A2E22", traco=1.5)
        d.elipse(X(13), Y(18), 18 * s, 20 * s, fundo="#A56A47", traco=1.5)
        ombros = [(X(5), Y(68)), (X(5), Y(56))]
        for k in range(1, 13):  # arco dos ombros
            a = math.pi + k * math.pi / 12
            ombros.append((X(22) + 17 * s * math.cos(a), Y(56) + 14 * s * math.sin(a)))
        ombros += [(X(39), Y(68))]
        d.poligono(ombros, "#3A3A46", traco=1.5)
        lap = d.retangulo(X(26), Y(36), 38 * s, 22 * s, fundo=AZUL_BANCO, raio=3, traco=1.5)
        d.retangulo(X(30), Y(40), 30 * s, 14 * s, fundo=AZUL, cor=AZUL, traco=1)
        d.poligono([(X(22), Y(60)), (X(68), Y(60)), (X(66), Y(64)), (X(24), Y(64))], AZUL_BANCO, traco=1.5)
        d.linha([(X(39), Y(43)), (X(35), Y(47)), (X(39), Y(51))], traco=1.5)
        d.linha([(X(51), Y(43)), (X(55), Y(47)), (X(51), Y(51))], traco=1.5)
        d.linha([(X(47), Y(42)), (X(43), Y(52))], traco=1.5)
        del lap
        d.rotulo_fora(q, rotulo)
    return q


def _estrela(cx, cy, r, ri):
    return [
        (cx + (r if i % 2 == 0 else ri) * math.cos(-math.pi / 2 + i * math.pi / 5),
         cy + (r if i % 2 == 0 else ri) * math.sin(-math.pi / 2 + i * math.pi / 5))
        for i in range(10)
    ]


def estrela(d, x, y, tam=36):
    """Estrela amarela (nota, de 1 a 5 estrelas). Não aceita seta."""
    return d.poligono(_estrela(x + tam / 2, y + tam * 0.55, tam / 2, tam * 0.21), AMARELO)


def marcador_falha(d, x, y, tam=30):
    """Marcador ✗ vermelho (falha). Não aceita seta."""
    p = [(0, 18), (18, 0), (50, 32), (82, 0), (100, 18), (68, 50), (100, 82), (82, 100), (50, 68), (18, 100), (0, 82), (32, 50)]
    return d.poligono([(x + a * tam / 100, y + b * tam / 100) for a, b in p], VERMELHO, cor="transparent", traco=0)


def marcador_ok(d, x, y, tam=36):
    """Marcador ✓ verde (ok). Não aceita seta."""
    p = [(2, 58), (20, 41), (38, 60), (78, 6), (97, 22), (38, 96)]
    return d.poligono([(x + a * tam / 100, y + b * tam / 100) for a, b in p], VERDE, cor="transparent", traco=0)


def marcador_exclamacao(d, x, y, tam=44):
    """Marcador ! vermelho (texto)."""
    return d.texto(x, y, "!", tam, VERMELHO, "center")


def marcador_interrogacao(d, x, y, tam=44):
    """Marcador ? vermelho (texto)."""
    return d.texto(x, y, "?", tam, VERMELHO, "center")


def quantum(d, x, y, w=280, h=150, rotulo="Quantum", va="top"):
    """Fronteira de quantum ou contexto: moldura TRACEJADA fina, sem preenchimento, rótulo no topo (`va="bottom"`
    o põe embaixo, para as setas que sobem não passarem por ele). Não confundir com host (moldura cinza contínua)."""
    _usa(d, "quantum")
    r = d.retangulo(x, y, w, h, raio=RAIO + 2, traco=2, estilo="dashed")
    d.rotular(r, rotulo, va=va)
    return r


def host(d, x, y, w=300, h=180, rotulo="Host", va="top"):
    """Host (máquina, VM, nó): moldura CINZA de traço contínuo e grosso, rótulo no topo (ou embaixo, `va="bottom"`).
    Desenhe antes do conteúdo. Não confundir com quantum (tracejado preto)."""
    _usa(d, "host")
    r = d.retangulo(x, y, w, h, cor=CINZA_SETA, traco=4, raio=RAIO)
    d.rotular(r, rotulo, cor=TEXTO_NOTA, va=va)
    return r


def volume(d, x, y, w=64, h=50, rotulo="", pos_rotulo="baixo"):
    """Volume ou pasta: ícone de pasta (aba no canto superior esquerdo). Devolve o corpo da pasta.
    `pos_rotulo`: "baixo" (padrão), "cima", "esq" ou "dir"; escolha o lado por onde nenhuma seta passa."""
    _usa(d, "volume")
    th = h * 0.22
    with d.grupo():
        d.poligono([(x, y + th), (x, y), (x + w * 0.38, y), (x + w * 0.48, y + th)], BRANCO)
        corpo = d.retangulo(x, y + th, w, h - th, fundo=BRANCO, raio=4)
        d.rotulo_fora(corpo, rotulo, pos=pos_rotulo, caixa=(x, y, w, h))
    return corpo


def estado(d, x, y, w=130, h=46, rotulo="Estado", papel=None):
    """Estado: caixa arredondada branca; `papel=` (de `papel(d, ...)`) troca o fundo e o contorno."""
    if papel is not None:
        _conferir_papel(d, papel)
        papel.usos += 1
        return _caixa_papel(d, x, y, w, h, rotulo, papel)
    _usa(d, "estado")
    r = d.retangulo(x, y, w, h, fundo=BRANCO, raio=RAIO)
    d.rotular(r, rotulo)
    return r


def parada(d, x, y, w=150, h=50, rotulo="Parada"):
    """Parada: estado terminal de falha, onde o fluxo morre sem completar. Um retângulo só, de cantos retos
    (todo o resto é arredondado), vermelho, contorno grosso e texto branco; a seta se prende a ele."""
    _usa(d, "parada")
    r = d.retangulo(x, y, w, h, fundo=VERMELHO, cor=VERMELHO_ESCURO, traco=4)
    d.rotular(r, rotulo, cor=BRANCO)
    return r


def estado_inicial(d, x, y, tam=26):
    """Estado inicial: círculo preto cheio."""
    _usa(d, "estado_inicial")
    return d.elipse(x, y, tam, tam, fundo=PRETO)


def estado_final(d, x, y, tam=34):
    """Estado final em 'alvo': círculo com anel. Devolve o círculo externo."""
    _usa(d, "estado_final")
    with d.grupo():
        e = d.elipse(x, y, tam, tam, fundo=BRANCO)
        k = tam * 0.26
        d.elipse(x + k, y + k, tam - 2 * k, tam - 2 * k, fundo=PRETO)
    return e


def decisao(d, x, y, w=150, h=90, rotulo="Decisão?"):
    """Decisão ou portão: losango branco."""
    _usa(d, "decisao")
    r = d.losango(x, y, w, h)
    d.rotular(r, rotulo)
    return r


# ---------------------------------------------------------------- traços fixos

# Os quatro traços fixos: uma tabela só para o visual. Os conectores, a amostra da legenda, a entrada da biblioteca
# e a colisão do traço declarado leem daqui. `sentido` é o que o traço quer dizer; o resto é o que `_seta` recebe.
TRACOS_FIXOS = {
    "sincrono": dict(sentido="chamada síncrona", estilo="solid", cor=PRETO, largura=TRACO_LINHA, ini=None, fim="triangle"),
    "assincrono": dict(sentido="chamada assíncrona", estilo="dotted", cor=PRETO, largura=TRACO_LINHA, ini=None, fim="triangle"),
    "relacao": dict(sentido="relação que não é chamada", estilo="dashed", cor=CINZA_SETA, largura=1, ini=None, fim=None),
    "acesso_banco": dict(sentido="acesso ao banco", estilo="solid", cor=LARANJA, largura=8, ini=None, fim="triangle"),
}
LARGURA_ANOTACAO = 1.5   # a seta de anotação não é um dos quatro traços: é só o ponteiro de uma nota


def _visual(nome):
    """O que `_seta` recebe (cor, largura, estilo, ini, fim) para um conector fixo. O bidirecional é o síncrono
    com ponta nas duas extremidades."""
    t = TRACOS_FIXOS["sincrono" if nome == "bidirecional" else nome]
    v = {k: t[k] for k in ("cor", "largura", "estilo", "ini", "fim")}
    if nome == "bidirecional":
        v["ini"] = "triangle"
    return v


def _usa(d, tipo):
    """Registra no Doc que a forma ou o conector fixo `tipo` foi desenhado: é o que a legenda sem lista mostra."""
    d.usados.add(tipo)


# ---------------------------------------------------------------- legenda

# O texto de cada tipo de legenda, na ordem em que a legenda os mostra: os traços primeiro, depois as formas.
# Sem `itens`, a legenda mostra os tipos usados na cena, com estes textos. Título, anotação, marcadores, schema,
# camadas e `anotacao_seta` não têm amostra: ficam de fora.
TEXTO_LEGENDA = {
    "sincrono": "Chamada síncrona",
    "assincrono": "Chamada assíncrona",
    "bidirecional": "Chamada síncrona nos dois sentidos",
    "acesso_banco": "Acesso ao banco",
    "relacao": "Relação (não é chamada)",
    "servico": "Serviço",
    "servico_plano": "Serviço plano",
    "sistema_externo": "Sistema externo",
    "componente": "Componente",
    "modulo_entrada": "Ponto de entrada",
    "modulo_regra": "Regra de negócio",
    "modulo_modelo": "Modelo (dado)",
    "modulo_caso_de_uso": "Caso de uso",
    "modulo_adaptador": "Adaptador (porta de saída)",
    "biblioteca": "Biblioteca compartilhada",
    "banco": "Banco de dados",
    "tabela": "Tabela",
    "evento": "Evento",
    "evento_iniciador": "Evento iniciador",
    "canal": "Canal de eventos",
    "estado": "Estado",
    "estado_inicial": "Estado inicial",
    "estado_final": "Estado final",
    "parada": "Parada (falha)",
    "decisao": "Decisão",
    "quantum": "Fronteira de quantum",
    "host": "Host",
    "volume": "Volume",
    "documento": "Documento",
    "pessoa": "Pessoa ou ator",
    "triangulo": "Mudança ou risco",
}
TIPOS_LEGENDA = tuple(TEXTO_LEGENDA)
TIPOS_TRACO = ("sincrono", "assincrono", "bidirecional", "acesso_banco", "relacao")


LARGURA_MAX_AMOSTRA = 6   # a miniatura de um traço grosso (o laranja tem 8) não passa disto: cabe na caixa 56x30


def _amostra(d, tipo, x, y):
    """Desenha a miniatura de `tipo` na caixa 56x30 que começa em (x, y). As formas que a miniatura chama não
    contam como usadas na cena."""
    antes = set(d.usados)
    try:
        _miniatura(d, tipo, x, y)
    finally:
        d.usados = antes


def _miniatura(d, tipo, x, y):
    cy = y + 15
    if isinstance(tipo, Traco) or tipo in TIPOS_TRACO:
        v = dict(tipo.estilo if isinstance(tipo, Traco) else _visual(tipo))
        v["largura"] = min(v["largura"], LARGURA_MAX_AMOSTRA)
        _seta(d, [(x, cy), (x + 54, cy)], **v)
    elif isinstance(tipo, Papel):
        _caixa_papel(d, x, y + 3, 54, 24, "", tipo, traco_max=3)
    elif tipo == "servico":
        servico(d, x + 2, y + 1, 48, 34, "", prof=7, traco=1.5)
    elif tipo == "sistema_externo":
        _caixa3d(d, x + 2, y + 1, 48, 34, CINZA_CLARO, "", prof=7, traco=1.5, cor=CINZA_SETA)
    elif tipo == "parada":
        d.retangulo(x, y + 3, 54, 24, fundo=VERMELHO, cor=VERMELHO_ESCURO, traco=3)
    elif tipo == "banco":
        banco(d, x + 12, y - 1, 30, 34, "", traco=1.5)
    elif tipo == "tabela":
        tabela(d, x + 12, y + 2, 30, 26)
    elif tipo == "evento":
        evento(d, x, y + 3, 54, 24, "", traco=1.5)
    elif tipo == "evento_iniciador":
        r = d.retangulo(x, y + 3, 54, 24, fundo=VERDE, raio=RAIO, traco=1.5)
        del r
    elif tipo == "canal":
        canal(d, x, y - 4, 54, 36, "", traco=1.5)
    elif tipo == "componente":
        d.retangulo(x, y + 3, 54, 24, fundo=BRANCO, raio=RAIO, traco=1.5)
    elif tipo == "modulo_entrada":
        d.poligono(_pontos_modulo("paralelogramo", x, y + 3, 54, 24, 9), FUNDO_ENTRADA, traco=1.5)
    elif tipo == "modulo_regra":
        d.retangulo(x, y + 3, 54, 24, fundo=FUNDO_REGRA, raio=RAIO, traco=3)
    elif tipo == "modulo_modelo":
        d.retangulo(x, y + 3, 54, 24, fundo=FUNDO_MODELO, traco=1.5)
    elif tipo == "modulo_caso_de_uso":
        d.retangulo(x, y + 3, 54, 24, fundo=FUNDO_CASO_DE_USO, raio=RAIO, traco=1.5)
    elif tipo == "modulo_adaptador":
        d.poligono(_pontos_modulo("hexagono", x, y + 3, 54, 24, 9), FUNDO_ADAPTADOR, traco=1.5)
    elif tipo == "biblioteca":
        d.retangulo(x, y + 3, 54, 24, fundo=VERDE_CLARO, raio=RAIO, traco=1.5)
    elif tipo == "servico_plano":
        d.retangulo(x, y + 3, 54, 24, fundo=AZUL, raio=RAIO, traco=1.5)
    elif tipo == "estado":
        d.retangulo(x, y + 3, 54, 24, fundo=BRANCO, raio=RAIO, traco=1.5)
    elif tipo == "estado_inicial":
        estado_inicial(d, x + 16, y + 2, 26)
    elif tipo == "estado_final":
        estado_final(d, x + 12, y - 1, 32)
    elif tipo == "decisao":
        d.losango(x + 6, y, 44, 30, traco=1.5)
    elif tipo == "host":
        d.retangulo(x, y + 1, 54, 28, cor=CINZA_SETA, traco=3, raio=6)
    elif tipo == "quantum":
        d.retangulo(x, y + 1, 54, 28, raio=6, traco=1.5, estilo="dashed")
    elif tipo == "volume":
        volume(d, x + 12, y + 1, 36, 28)
    elif tipo == "documento":
        documento(d, x + 14, y, 26, 32)
    elif tipo == "pessoa":
        pessoa(d, x + 10, y - 2, 34, 34)
    elif tipo == "triangulo":
        triangulo(d, x + 14, y + 3, 26, 24)
    else:
        raise ValueError(f"tipo de legenda desconhecido: {tipo!r} (use um de {TIPOS_LEGENDA})")


def _itens_da_legenda(d, itens):
    """Resolve os itens da legenda em [(tipo ou Traco, texto)]. Sem `itens`, sai do que foi desenhado no Doc:
    os traços (fixos, depois os declarados), depois as formas, na ordem de TEXTO_LEGENDA. Com uma lista, ela
    tem de trazer exatamente o que foi usado: tipo usado que falte nela é erro, e tipo listado que a cena não
    usa também. Cada item é (tipo, texto), o tipo sozinho (com o texto padrão) ou o `Traco` (com o próprio nome)."""
    usados = (
        [t for t in TIPOS_TRACO if t in d.usados] + [t for t in d.tracos.values() if t.usos]
        + [p for p in d.papeis.values() if p.usos] + [t for t in TEXTO_LEGENDA if t not in TIPOS_TRACO and t in d.usados]
    )
    if not itens:
        lista = [(t, t.nome if isinstance(t, (Traco, Papel)) else TEXTO_LEGENDA[t]) for t in usados]
    else:
        lista = []
        for i in itens:
            tipo, texto = (i, None) if isinstance(i, (str, Traco, Papel)) else i
            if isinstance(tipo, (Traco, Papel)):
                if tipo.doc is not d.raiz:
                    raise ValueError(f"{'o traço' if isinstance(tipo, Traco) else 'o papel'} {tipo.nome!r} foi declarado em outro Doc")
                texto = texto or tipo.nome
            elif tipo not in TEXTO_LEGENDA:
                raise ValueError(f"tipo de legenda desconhecido: {tipo!r} (use um de {', '.join(TIPOS_LEGENDA)})")
            else:
                texto = texto or TEXTO_LEGENDA[tipo]
            lista.append((tipo, texto))
        tipos = [t for t, _ in lista]
        repetidos = [t for k, t in enumerate(tipos) if t in tipos[:k]]
        if repetidos:
            raise ValueError(f"a legenda lista {_nomes(repetidos)} mais de uma vez")
        faltam = [t for t in usados if t not in tipos]
        if faltam:
            raise ValueError(
                f"a legenda não traz o que a cena usa: {_nomes(faltam)}; acrescente-o aos itens "
                "(ou tire a lista: sem ela, a legenda sai do que foi usado)"
            )
        sobram = [t for t in tipos if t not in usados]
        if sobram:
            raise ValueError(
                f"a legenda lista o que a cena não usa: {_nomes(sobram)}; tire-o dos itens "
                "(a legenda leva só o que foi usado; chame-a depois de desenhar)"
            )
    if not lista:
        raise ValueError("a legenda não tem o que mostrar: nada que ela cubra foi desenhado antes dela")
    return lista


def _nomes(tipos):
    return ", ".join(repr(t.nome if isinstance(t, (Traco, Papel)) else t) for t in tipos)


def _tam_legenda(itens, titulo="Legenda"):
    wt = max(largura(t, 16) for _, t in itens)
    return max(round(16 + 56 + 14 + wt + 18), largura(titulo, 20) + 40), 52 + 38 * len(itens) - 4


def legenda(d, x, y, itens=None, titulo="Legenda"):
    """Legenda (o livro manda pôr em todo diagrama ambíguo), só com o que a cena usou: cada conector fixo, cada
    traço declarado e cada forma de TEXTO_LEGENDA desenhados no `Doc` até aqui, os traços primeiro, com o texto
    padrão do tipo. Chame depois dos desenhos: só conta o que já foi desenhado (na `Grade`, `g.legenda()` já vê
    tudo, porque monta no `montar()`).

    `itens` só serve para trocar o texto de um tipo ou a ordem: uma lista de (tipo, texto), em que o tipo é um de
    TIPOS_LEGENDA ou um traço declarado (`traco(d, ...)`); o tipo ou o traço sozinho vale com o texto padrão.
    Com lista, ela tem de trazer exatamente o que foi usado: tipo usado que falte nela dá erro dizendo qual, e
    tipo listado que a cena não usa também."""
    itens = _itens_da_legenda(d, itens)
    passo = 38
    w, h = _tam_legenda(itens, titulo)
    with d.grupo():
        caixa = d.retangulo(x, y, w, h, fundo=BRANCO, raio=10)
        d.rotular(caixa, titulo, tam=20, va="top")
        for k, (tipo, txt) in enumerate(itens):
            yy = y + 52 + k * passo
            _amostra(d, tipo, x + 16, yy - 3)
            d.texto(x + 16 + 56 + 14, yy + 12 - altura(txt, 16) / 2, txt, 16)
    return caixa


# ---------------------------------------------------------------- conectores

OPOSTO = {"n": "s", "s": "n", "e": "w", "w": "e"}


def _lado_e_fracao(v):
    if v is None:
        return None, None
    if isinstance(v, (tuple, list)):
        return v[0], v[1]
    return v, None


def _ponto(el, lado, frac, folga):
    x, y, w, h = el["x"], el["y"], el["width"], el["height"]
    f = 0.5 if frac is None else frac
    return {
        "n": (x + w * f, y - folga), "s": (x + w * f, y + h + folga),
        "e": (x + w + folga, y + h * f), "w": (x - folga, y + h * f),
    }[lado]


def _fp(lado, f):
    return {"n": [f, 0], "s": [f, 1], "e": [1, f], "w": [0, f]}[lado]


def _seta(d, pts, cor=PRETO, largura=TRACO_LINHA, estilo="solid", ini=None, fim="triangle", rotulo="",
          a=None, b=None, lado_a=None, lado_b=None, fa=None, fb=None, tam_rotulo=14, curva=False):
    """Cria a seta pelos pontos absolutos `pts`, presa a `a` e `b` se vierem, com rótulo preso a ela.
    Os cotovelos saem retos; `curva=True` os arredonda (o Excalidraw então desenha a curva pelos pontos)."""
    x0, y0 = pts[0]
    rel = [[round(px - x0, 2), round(py - y0, 2)] for px, py in pts]
    xs, ys = [p[0] for p in rel], [p[1] for p in rel]

    def bind(el, lado, f):
        if el is None:
            return None
        gap = FOLGA + d.meta.get(el["id"], {}).get(lado, 0)
        return {"elementId": el["id"], "focus": 0, "gap": gap, "fixedPoint": _fp(lado, 0.5 if f is None else f),
                "mode": "orbit"}

    s = d.novo(
        "arrow", x0, y0, max(xs) - min(xs), max(ys) - min(ys), points=rel, strokeColor=cor, strokeWidth=largura,
        strokeStyle=estilo, roundness={"type": 2} if curva and len(pts) > 2 else None, startArrowhead=ini, endArrowhead=fim,
        startBinding=bind(a, lado_a, fa), endBinding=bind(b, lado_b, fb), lastCommittedPoint=None, elbowed=False,
    )
    for el in (a, b):
        if el is not None:
            el["boundElements"].append({"type": "arrow", "id": s["id"]})
    if rotulo:
        n = len(pts)
        if n % 2:
            mx, my = pts[n // 2]
        else:
            (p, q) = pts[n // 2 - 1], pts[n // 2]
            mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
        tw, th = largura_(rotulo, tam_rotulo), altura(rotulo, tam_rotulo)
        t = d.texto(mx - tw / 2, my - th / 2, rotulo, tam_rotulo, cor=PRETO if cor != LARANJA else PRETO,
                    align="center", va="middle", cont=s["id"])
        s["boundElements"].append({"type": "text", "id": t["id"]})
    return s


largura_ = largura  # a seta tem um parâmetro chamado `largura`


def _lado_do_vao(el, eixo, coord):
    """Lado de `el` que fica de frente para o vão: ("v", x) é um vão entre colunas (o lado é "e" ou "w"),
    ("h", y) um vão entre raias (o lado é "n" ou "s")."""
    if eixo == "v":
        return "e" if coord > el["x"] + el["width"] / 2 else "w"
    return "s" if coord > el["y"] + el["height"] / 2 else "n"


def _ortogonal(p0, p1, la, lb, rota):
    """Pontos do caminho ortogonal, de cotovelos retos, de `p0` a `p1` passando pelos vãos de `rota`.
    `rota` = [("v", x) ou ("h", y), ...]: ("v", x) é um trecho vertical em x (vão entre colunas), ("h", y)
    um trecho horizontal em y (vão entre raias). Os trechos se alternam: o primeiro sai de `p0` pelo lado
    `la` (horizontal se "e"/"w") e o último chega a `p1` pelo lado `lb`; os trechos entre dois vãos de
    mesma direção pedem um vão de outra direção no meio."""
    tipos = ["h" if la in "ew" else "v"] + [t for t, _ in rota] + ["h" if lb in "ew" else "v"]
    def nome(i):
        return "o lado de saída" if i == 0 else "o lado de chegada" if i == len(tipos) - 1 else f"o vão {i}"

    for i in range(len(tipos) - 1):
        if tipos[i] == tipos[i + 1]:
            raise ValueError(
                f"a rota não alterna direções: {nome(i)} e {nome(i + 1)} seguem no mesmo sentido; "
                "intercale um vão entre colunas com um entre raias (ou ajuste de=/para=)"
            )
    coord = [p0[1] if tipos[0] == "h" else p0[0]] + [c for _, c in rota] + [p1[1] if tipos[-1] == "h" else p1[0]]
    cantos = []
    for i in range(len(tipos) - 1):
        cantos.append((coord[i + 1], coord[i]) if tipos[i] == "h" else (coord[i], coord[i + 1]))
    return [p0, *cantos, p1]


def _conector(d, a, b, rotulo="", de=None, para=None, via=(), reta=False, pelo=(), rota=None, **estilo):
    if isinstance(a, Peca) or isinstance(b, Peca):  # peça da grade: a seta se desenha em Grade.montar()
        if not (isinstance(a, Peca) and isinstance(b, Peca) and a.grade is b.grade):
            raise ValueError("a seta liga duas peças da mesma grade, ou duas formas desenhadas; não uma de cada")
        if pelo and via:
            raise ValueError("`pelo` (vãos) e `via` (pontos) não se combinam: use um dos dois")
        a.grade._setas.append((a, b, rotulo, de, para, via, reta, tuple(pelo), estilo))
        return None
    if pelo:
        raise ValueError("`pelo` (vãos) só vale entre peças de uma Grade")
    for el in (a, b):
        if el["type"] not in BINDAVEIS:
            raise ValueError(
                f"a seta não se prende a um elemento do tipo {el['type']!r}: passe o que a forma devolve "
                "(frente, corpo, âncora)"
            )
    la, fa = _lado_e_fracao(de)
    lb, fb = _lado_e_fracao(para)
    if rota:
        la = la or _lado_do_vao(a, *rota[0])
        lb = lb or _lado_do_vao(b, *rota[-1])
    ca = (a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    cb = (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    if la is None and lb is None:
        dx, dy = cb[0] - ca[0], cb[1] - ca[1]
        sobrepoe_x = min(a["x"] + a["width"], b["x"] + b["width"]) > max(a["x"], b["x"])
        sobrepoe_y = min(a["y"] + a["height"], b["y"] + b["height"]) > max(a["y"], b["y"])
        if sobrepoe_x and not sobrepoe_y:
            vertical = True
        elif sobrepoe_y and not sobrepoe_x:
            vertical = False
        else:
            vertical = abs(dx) < abs(dy)
        if vertical:
            la, lb = ("s", "n") if dy >= 0 else ("n", "s")
        else:
            la, lb = ("e", "w") if dx >= 0 else ("w", "e")
    elif la is None:
        la = OPOSTO[lb]
    elif lb is None:
        lb = OPOSTO[la]
    # lados que se enfrentam e se sobrepõem: a seta sai reta pelo meio da sobreposição
    # (losango e elipse só têm vértice no meio do lado, então ficam de fora)
    alinhavel = a["type"] not in ("diamond", "ellipse") and b["type"] not in ("diamond", "ellipse")
    if OPOSTO[la] == lb and alinhavel and not rota:
        horiz = la in "ns"
        i0 = "x" if horiz else "y"
        t0 = "width" if horiz else "height"
        lo = max(a[i0], b[i0])
        hi = min(a[i0] + a[t0], b[i0] + b[t0])
        if fa is None and fb is None:
            if hi > lo:
                m = (lo + hi) / 2
                fa = (m - a[i0]) / a[t0]
                fb = (m - b[i0]) / b[t0]
        elif fa is None or fb is None:  # uma fração só: a outra seguirá a mesma linha, se ela cair dentro da forma
            dono, outro = (a, b) if fb is None else (b, a)
            m = dono[i0] + dono[t0] * (fa if fb is None else fb)
            if outro[i0] <= m <= outro[i0] + outro[t0]:
                f = (m - outro[i0]) / outro[t0]
                fa, fb = (fa, f) if fb is None else (f, fb)
    ga = FOLGA + d.meta.get(a["id"], {}).get(la, 0)
    gb = FOLGA + d.meta.get(b["id"], {}).get(lb, 0)
    p0 = _ponto(a, la, fa, ga)
    p1 = _ponto(b, lb, fb, gb)
    if rota:
        pts = _ortogonal(p0, p1, la, lb, rota)
    elif via:
        pts = [p0, *via, p1]
    elif reta:
        pts = [p0, p1]
    else:
        pts = [p0, p1]
        vertical_a, vertical_b = la in "ns", lb in "ns"
        if vertical_a != vertical_b:  # lados perpendiculares: um cotovelo
            cot = (p0[0], p1[1]) if vertical_a else (p1[0], p0[1])
            # o Excalidraw põe o rótulo no meio do segmento central; com 3 pontos cairia no cotovelo
            longo_primeiro = math.dist(p0, cot) >= math.dist(cot, p1)
            if longo_primeiro:
                pts = [p0, ((p0[0] + cot[0]) / 2, (p0[1] + cot[1]) / 2), cot, p1]
            else:
                pts = [p0, cot, ((cot[0] + p1[0]) / 2, (cot[1] + p1[1]) / 2), p1]
        elif abs(p0[0] - p1[0]) > 0.5 and abs(p0[1] - p1[1]) > 0.5 and OPOSTO[la] == lb:  # degrau em Z
            if vertical_a:
                m = (p0[1] + p1[1]) / 2
                pts = [p0, (p0[0], m), (p1[0], m), p1]
            else:
                m = (p0[0] + p1[0]) / 2
                pts = [p0, (m, p0[1]), (m, p1[1]), p1]
    return _seta(d, pts, rotulo=rotulo, a=a, b=b, lado_a=la, lado_b=lb, fa=fa, fb=fb, **estilo)


def sincrono(d, a, b, rotulo="", de=None, para=None, via=(), curva=False, pelo=()):
    """Chamada síncrona: linha cheia preta com ponta. `de`/`para` = lado "n","s","e","w" (ou (lado, fração));
    `via` = pontos intermediários (cotovelos retos; `curva=True` os arredonda). Prende a seta a `a` e `b`;
    `rotulo` fica preso à seta. Entre peças de uma Grade, `a` e `b` são as peças (a seta se desenha em
    `Grade.montar()`) e `pelo=[vao_cols(1, 2), vao_raias(2, 3)]` desvia a seta pelos vãos, em vez de `via`."""
    _usa(d, "sincrono")
    return _conector(d, a, b, rotulo, de, para, via, curva=curva, pelo=pelo, **_visual("sincrono"))


def assincrono(d, a, b, rotulo="", de=None, para=None, via=(), curva=False, pelo=()):
    """Chamada assíncrona: linha pontilhada preta com ponta. Mesmos parâmetros de `sincrono`."""
    _usa(d, "assincrono")
    return _conector(d, a, b, rotulo, de, para, via, curva=curva, pelo=pelo, **_visual("assincrono"))


def bidirecional(d, a, b, rotulo="", de=None, para=None, via=(), curva=False, pelo=()):
    """Chamada síncrona nos dois sentidos: linha cheia com ponta nas duas extremidades."""
    _usa(d, "bidirecional")
    return _conector(d, a, b, rotulo, de, para, via, curva=curva, pelo=pelo, **_visual("bidirecional"))


def anotacao_seta(d, a, b, rotulo="", de=None, para=None, via=(), curva=False, pelo=()):
    """Seta fina de anotação (da anotação para o que ela comenta). Sem `de`/`para` é reta, na diagonal se preciso;
    com `de` ou `para` (o lado, ou (lado, fração)) segue a rota dos outros conectores, reta, em cotovelo ou em Z,
    saindo e chegando pelo lado pedido. Não entra na legenda: é só o ponteiro de uma nota."""
    return _conector(d, a, b, rotulo, de, para, via, curva=curva, pelo=pelo, reta=de is None and para is None,
                     largura=LARGURA_ANOTACAO)


def acesso_banco(d, a, b, rotulo="", de=None, para=None, via=(), curva=False, pelo=()):
    """Acesso ao banco: seta laranja grossa."""
    _usa(d, "acesso_banco")
    return _conector(d, a, b, rotulo, de, para, via, curva=curva, pelo=pelo, **_visual("acesso_banco"))


def relacao(d, a, b, rotulo="", de=None, para=None, via=(), curva=False, pelo=()):
    """Relação que não é chamada (montagem, dependência opcional): linha cinza fina tracejada, sem ponta.
    O pontilhado preto continua sendo assíncrono."""
    _usa(d, "relacao")
    return _conector(d, a, b, rotulo, de, para, via, curva=curva, pelo=pelo, **_visual("relacao"))


# ---------------------------------------------------------------- traço declarado
#
# Os quatro traços da biblioteca (TRACOS_FIXOS) têm sentido fixo. Um traço novo só existe declarado, com nome e
# sentido; ele não pode repetir o visual (estilo de linha e cor) de um fixo nem de outro declarado, e entra
# sozinho na legenda quando a cena o usa.

ESTILOS_LINHA = ("solid", "dashed", "dotted")
PONTAS = {"fim": (None, "triangle"), "ambas": ("triangle", "triangle"), "nenhuma": (None, None)}


class Traco:
    """Um traço declarado por `traco(d, ...)`. Chamá-lo desenha um conector, como `sincrono`:
    `t(d, a, b, rotulo="", de=None, para=None, via=(), curva=False, pelo=())`, com peças da grade ou formas soltas."""

    def __init__(self, d, nome, sentido, estilo, cor, ponta, largura):
        self.doc, self.nome, self.sentido, self.cor, self.linha, self.ponta = d, nome, sentido, cor, estilo, ponta
        ini, fim = PONTAS[ponta]
        self.estilo = dict(cor=cor, largura=largura, estilo=estilo, ini=ini, fim=fim)   # o que `_seta` recebe
        self.usos = 0

    def __call__(self, d, a, b, rotulo="", de=None, para=None, via=(), curva=False, pelo=()):
        if d is not self.doc:
            raise ValueError(f"o traço {self.nome!r} foi declarado em outro Doc")
        self.usos += 1
        return _conector(d, a, b, rotulo, de, para, via, curva=curva, pelo=pelo, **self.estilo)

    def __repr__(self):
        return f"Traco({self.nome!r}: {self.sentido})"


def traco(d, nome, sentido, *, estilo, cor, ponta="fim", largura=TRACO_LINHA):
    """Declara um traço novo no Doc `d` e devolve o `Traco`, que se chama como os conectores:
    `opcional = traco(d, "opcional", "etapa que pode não rodar", estilo="dotted", cor=CINZA_SETA)`, e depois
    `opcional(d, a, b, rotulo="notifica")`.

    `nome` aparece na legenda; `sentido` diz o que o traço significa e fica no script. `estilo` é "solid",
    "dashed" ou "dotted"; `cor` é "#RRGGBB"; `ponta` é "fim" (padrão), "ambas" ou "nenhuma". Um traço, um
    sentido: o par (estilo, cor) não pode ser o de um traço fixo (cheio preto, pontilhado preto, tracejado cinza,
    cheio laranja) nem o de outro declarado, e o nome não se repete. O declarado e usado entra na legenda (ver
    `legenda`)."""
    for k, v in (("nome", nome), ("sentido", sentido)):
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"o traço precisa de {k}: texto não vazio (veio {v!r})")
    if estilo not in ESTILOS_LINHA:
        raise ValueError(f"estilo do traço {nome!r}: use um de {ESTILOS_LINHA} (veio {estilo!r})")
    if ponta not in PONTAS:
        raise ValueError(f"ponta do traço {nome!r}: use uma de {tuple(PONTAS)} (veio {ponta!r})")
    if not (isinstance(cor, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", cor)):
        raise ValueError(f"cor do traço {nome!r}: use '#RRGGBB' (veio {cor!r})")
    chave = nome.strip().casefold()
    if chave in d.tracos:
        raise ValueError(f"o traço {nome!r} já foi declarado neste Doc: um nome, um sentido")
    for fixo, t in TRACOS_FIXOS.items():
        if (estilo, cor.lower()) == (t["estilo"], t["cor"].lower()):
            raise ValueError(
                f"o traço {nome!r} repete o visual do traço fixo `{fixo}` ({t['sentido']}: {t['estilo']}, {t['cor']}): "
                "mude o estilo ou a cor, porque cada traço tem um sentido só"
            )
    for outro in d.tracos.values():
        if (estilo, cor.lower()) == (outro.linha, outro.cor.lower()):
            raise ValueError(
                f"o traço {nome!r} repete o visual do traço declarado {outro.nome!r} ({estilo}, {cor}): "
                "mude o estilo ou a cor, porque cada traço tem um sentido só"
            )
    t = Traco(d, nome.strip(), sentido.strip(), estilo, cor, ponta, largura)
    d.tracos[chave] = t
    return t


# ---------------------------------------------------------------- papel declarado
#
# Estado e etapa não têm papéis fixos: o agente declara os que a pergunta pede (quem age, opcional, reaproveitado,
# terminal...), com nome e sentido, e aplica com `papel=` em `estado` e `componente`. Cada papel leva um fundo e um
# contorno; o contorno é o sinal que não é cor (regra 4 do SKILL.md), então dois papéis nunca o repetem.

# Contorno -> como desenhar. "duplo" é um segundo retângulo por dentro, sem preenchimento: a seta se prende ao de fora.
CONTORNOS = {
    "normal": dict(traco=TRACO, estilo="solid", duplo=False),
    "grosso": dict(traco=TRACO_GROSSO, estilo="solid", duplo=False),
    "tracejado": dict(traco=TRACO, estilo="dashed", duplo=False),
    "pontilhado": dict(traco=TRACO, estilo="dotted", duplo=False),
    "duplo": dict(traco=TRACO, estilo="solid", duplo=True),
}
# A ordem em que o gerador dá o contorno a quem não pede um. O "tracejado" fica para quem o pede (o do "opcional"):
# é o da fronteira de quantum, e uma amostra tracejada na legenda se leria como ela. O "normal" vai por último: é o
# de um estado sem papel.
ORDEM_CONTORNOS = ("duplo", "grosso", "pontilhado", "tracejado", "normal")
# Contorno -> as formas fixas que são retângulo arredondado com esse contorno (os tipos de `d.usados`; `estado` e
# `componente` ali são os sem papel). Um papel usado em `estado` ou `componente` (retângulo arredondado) com esse
# contorno só se separaria delas pelo fundo: `salvar_cena` recusa a cena.
ARREDONDADAS_COM_CONTORNO = {
    "grosso": ("modulo_regra",),
    "normal": ("modulo_caso_de_uso", "biblioteca", "servico_plano", "evento", "evento_iniciador", "componente", "estado"),
}
MAX_PAPEIS = len(CONTORNOS)
# Os fundos que o gerador distribui, na ordem: pastéis, no tom dos módulos, a delta E (CIE76) de 16 ou mais de todo
# fundo fixo abaixo e de 33 ou mais entre si. O salmão vai por último: é o que se confundiria com uma falha.
PALETA_PAPEIS = ("#FFEC99", "#B2F2BB", "#D0BFFF", "#99E9F2", "#FFC9C9")
# Fundos que uma forma fixa já usa: um papel não os repete (a cor do papel não pode ser lida como a de uma forma).
FUNDOS_FIXOS = {
    "o do serviço (AZUL)": AZUL, "o da biblioteca compartilhada (VERDE_CLARO)": VERDE_CLARO,
    "o do sistema externo (CINZA_CLARO)": CINZA_CLARO, "o da parada (VERMELHO)": VERMELHO,
    "o do evento iniciador (VERDE)": VERDE, "o do serviço interno (CINZA)": CINZA, "o do gateway (LARANJA)": LARANJA,
    "o do banco (AZUL_BANCO)": AZUL_BANCO, "o da tampa do banco (AZUL_TAMPA)": AZUL_TAMPA,
    "o do módulo de entrada (FUNDO_ENTRADA)": FUNDO_ENTRADA, "o do módulo de regra (FUNDO_REGRA)": FUNDO_REGRA,
    "o do módulo de modelo (FUNDO_MODELO)": FUNDO_MODELO, "o do módulo de caso de uso (FUNDO_CASO_DE_USO)": FUNDO_CASO_DE_USO,
    "o do módulo adaptador (FUNDO_ADAPTADOR)": FUNDO_ADAPTADOR, "o branco, o da forma sem papel (BRANCO)": BRANCO,
}


class Papel:
    """Um papel declarado por `papel(d, ...)`: nome, sentido, fundo e contorno. Aplica-se com `papel=` em `estado` e
    `componente`. Entra na legenda quando usado."""

    def __init__(self, d, nome, sentido, fundo, contorno, fundo_padrao, contorno_padrao):
        self.doc, self.nome, self.sentido, self.fundo, self.contorno = d, nome, sentido, fundo, contorno
        self.fundo_padrao, self.contorno_padrao = fundo_padrao, contorno_padrao
        self.usos = 0

    def __repr__(self):
        return f"Papel({self.nome!r}: {self.sentido}; {self.fundo}, {self.contorno})"


def papel(d, nome, sentido, *, cor=None, contorno=None):
    """Declara um papel no Doc `d` e devolve o `Papel`; aplique-o com `papel=` em `estado` e `componente`
    (`estado(d, x, y, papel=p)`, `g.peca(rf.estado, 1, 2, papel=p)`):
    `acao = papel(d, "espera uma pessoa", "o fluxo para até alguém agir")`.

    `nome` aparece na legenda; `sentido` diz o que o papel quer dizer e fica no script. Sem `cor` e sem `contorno`,
    o gerador distribui, na ordem da declaração, um fundo de `PALETA_PAPEIS` e um contorno de `CONTORNOS`; troque-os
    quando o sentido pedir (`cor="#FFC9C9"` para uma falha, `contorno="duplo"` para um terminal). `cor` é o fundo,
    "#RRGGBB"; `contorno` é "normal", "grosso", "tracejado", "pontilhado" ou "duplo". Dois papéis nunca repetem o
    contorno (a cor não pode ser o único sinal: regra 4) nem o fundo, o fundo não é o de uma forma fixa nem o branco,
    e um Doc leva no máximo cinco papéis, um por contorno. O declarado e usado entra na legenda (ver `legenda`)."""
    for k, v in (("nome", nome), ("sentido", sentido)):
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"o papel precisa de {k}: texto não vazio (veio {v!r})")
    chave = nome.strip().casefold()
    if chave in d.papeis:
        raise ValueError(f"o papel {nome!r} já foi declarado neste Doc: um nome, um sentido")
    if len(d.papeis) >= MAX_PAPEIS:
        raise ValueError(
            f"o papel {nome!r} é o {len(d.papeis) + 1}º: um Doc leva no máximo {MAX_PAPEIS} papéis, um por contorno "
            f"({', '.join(CONTORNOS)}), porque a cor não pode ser o único sinal (regra 4 do SKILL.md); "
            "junte papéis que a pergunta não separa"
        )
    if contorno is not None and contorno not in CONTORNOS:
        raise ValueError(f"contorno do papel {nome!r}: use um de {tuple(CONTORNOS)} (veio {contorno!r})")
    if cor is not None and not (isinstance(cor, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", cor)):
        raise ValueError(f"cor do papel {nome!r}: use '#RRGGBB' (veio {cor!r})")
    outros = list(d.papeis.values())
    contorno_padrao, fundo_padrao = contorno is None, cor is None
    if contorno is not None:
        for o in outros:
            if o.contorno == contorno:
                dele = " (o gerador o deu a ele por padrão; passe `contorno=` nele para trocar)" if o.contorno_padrao else ""
                raise ValueError(
                    f"o papel {nome!r} repete o contorno {contorno!r} do papel {o.nome!r}{dele}: a cor não pode ser "
                    "o único sinal (regra 4 do SKILL.md); escolha outro contorno"
                )
    else:
        contorno = next(c for c in ORDEM_CONTORNOS if all(o.contorno != c for o in outros))
    if cor is not None:
        for onde, fixo in FUNDOS_FIXOS.items():
            if cor.lower() == fixo.lower():
                raise ValueError(
                    f"o fundo {cor} do papel {nome!r} é {onde}: escolha outro, para o papel não se confundir "
                    "com a forma fixa (ou deixe o gerador escolher)"
                )
        for o in outros:
            if cor.lower() == o.fundo.lower():
                dele = " (o gerador o deu a ele por padrão; passe `cor=` nele para trocar)" if o.fundo_padrao else ""
                raise ValueError(f"o papel {nome!r} repete o fundo {cor} do papel {o.nome!r}{dele}: um fundo, um papel")
    else:
        cor = next(c for c in PALETA_PAPEIS if all(o.fundo.lower() != c.lower() for o in outros))
    p = Papel(d, nome.strip(), sentido.strip(), cor, contorno, fundo_padrao, contorno_padrao)
    d.papeis[chave] = p
    return p


def _conferir_cena(d):
    """A cena inteira: um papel usado não se distingue de uma forma fixa só pelo fundo (regra 4 do SKILL.md)."""
    for p in d.papeis.values():
        if not p.usos:
            continue
        for forma in ARREDONDADAS_COM_CONTORNO.get(p.contorno, ()):
            if forma not in d.usados:
                continue
            dele = " (o gerador o deu a ele por padrão)" if p.contorno_padrao else ""
            neutra = forma in ("estado", "componente")
            alvo = f"`{forma}` sem papel" if neutra else f"`{forma}`"
            saida = f"declare papel também para {alvo}, ou " if neutra else ""
            raise ValueError(
                f"o papel {p.nome!r} tem o contorno {p.contorno!r}{dele}, o mesmo de {alvo}, e as duas caixas são "
                f"retângulos arredondados: só o fundo as separa, e a cor não pode ser o único sinal (regra 4 do "
                f"SKILL.md); {saida}passe `contorno=` diferente em {p.nome!r} (um de "
                f"{tuple(c for c in CONTORNOS if c != p.contorno)})"
            )


def _conferir_papel(d, p):
    if not isinstance(p, Papel):
        raise ValueError(f"`papel=` recebe o que `papel(d, ...)` devolve (veio {p!r})")
    if p.doc is not d.raiz:
        raise ValueError(f"o papel {p.nome!r} foi declarado em outro Doc")


def _caixa_papel(d, x, y, w, h, rotulo, p, tam=16, traco_max=None):
    """Retângulo arredondado com o fundo e o contorno do papel `p`. Devolve o retângulo de fora, em que a seta se
    prende; o "duplo" é um segundo retângulo por dentro, sem preenchimento, no mesmo grupo."""
    c = CONTORNOS[p.contorno]
    traco = c["traco"] if traco_max is None else min(c["traco"], traco_max)
    with d.grupo(c["duplo"]):
        r = d.retangulo(x, y, w, h, fundo=p.fundo, raio=RAIO, traco=traco, estilo=c["estilo"])
        if c["duplo"]:
            k = 5 if h >= 40 else 3.5
            d.retangulo(x + k, y + k, w - 2 * k, h - 2 * k, raio=RAIO - 4 if h >= 40 else 4, traco=min(traco, 1.5 if h < 40 else TRACO))
        d.rotular(r, rotulo, tam=tam)
    return r


# ---------------------------------------------------------------- grade
#
# Camada por cima das formas: o agente declara a raia (linha) e a coluna de cada peça, e a Grade calcula as
# coordenadas. São duas fases: declarar (`peca`, `fronteira`, os conectores entre peças) e `montar()`, que mede
# colunas e raias, confere as fronteiras e só então desenha. Raias e colunas contam a partir de 1.

VAO_COL = 150            # largura MÍNIMA de um vão entre colunas (o vão cresce sozinho até caber o que passa por ele)
VAO_RAIA = 90            # altura MÍNIMA de um vão entre raias
FOLGA_ROTULO = 24        # por lado do rótulo de uma seta: o traço e a ponta que ainda aparecem dos dois lados dele
RESPIRO_BORDAS = 24      # livre mínimo entre duas bordas de fronteira que dividem o mesmo vão
MAX_RODADAS = 12         # o vão se acerta em rodadas (medir, desenhar a seco, crescer); para aqui se não assentar
MARGEM_FRONTEIRA = 20    # folga entre as células dos membros e a moldura da fronteira
VAO_TITULO = 50          # distância MÍNIMA entre o fim do título (e do subtítulo) e o topo da grade
FOLGA_TITULO = 30        # distância mínima entre o fim do título e o que se projeta acima da grade (moldura, texto solto)
FOLGA_BORDA_ROTULO = 2   # px de cada lado do rótulo de seta que a borda de uma fronteira pode roçar sem erro
PASSO_ANINHADO = 16      # margem a mais da fronteira que contém outra, onde as duas se encostariam
LARG_NOTA = 280          # largura em que uma anotação sem span quebra
DESLOC_VAO = 14          # distância entre duas setas que passam pelo mesmo vão
POS_LEGENDA = ("baixo-esq", "baixo-dir", "dir")
FORA = (volume, tabela, documento, pessoa, canal)   # formas cujo rótulo é texto solto fora delas
# Formas com rótulo dentro: (fator e folga da largura, fator e folga da altura, tamanho da fonte). A peça
# cresce além do tamanho padrão só até o rótulo caber, e só se o agente não deu `w`/`h`.
AJUSTE = {
    servico: (1, 34, 1, 34, 16), sistema_externo: (1, 34, 1, 34, 16), servico_empilhado: (1, 34, 1, 34, 16),
    camada_larga: (1, 60, 1, 60, 20), componente: (1, 28, 1, 20, TAM_MODULO),
    modulo_entrada: (1, 56, 1, 20, TAM_MODULO), modulo_adaptador: (1, 56, 1, 20, TAM_MODULO),
    modulo_regra: (1, 28, 1, 20, TAM_MODULO), modulo_modelo: (1, 28, 1, 20, TAM_MODULO),
    modulo_caso_de_uso: (1, 28, 1, 20, TAM_MODULO), biblioteca_compartilhada: (1, 28, 1, 20, 16),
    servico_plano: (1, 28, 1, 20, 16), evento: (1, 28, 1, 20, 16), evento_iniciador: (1, 28, 1, 20, 16),
    estado: (1, 28, 1, 20, 16), parada: (1, 28, 1, 20, 16), banco: (1, 24, 1, 30, 16), schema: (1, 24, 1, 30, 16),
    decisao: (1.9, 20, 1.9, 10, 16),
}


def vao_cols(a, b):
    """O vão entre as colunas vizinhas `a` e `b`, para `pelo=` de um conector: a seta desce ou sobe por ele."""
    return ("cols", a, b)


def vao_raias(a, b):
    """O vão entre as raias vizinhas `a` e `b`, para `pelo=` de um conector: a seta corre na horizontal por ele."""
    return ("raias", a, b)


def _padroes(forma):
    return {n: p.default for n, p in inspect.signature(forma).parameters.items() if p.default is not p.empty}


def _tamanho(forma, kw, larg_nota=None):
    """(w, h) da forma sem span: o padrão dela, crescido até o rótulo caber, ou o que `kw` pedir."""
    par = {**_padroes(forma), **kw}
    if forma is anotacao:
        t = quebrar(par["texto"], 16, larg_nota or par["w"] or LARG_NOTA)
        return largura(t, 16), altura(t, 16)
    if "w" not in par:
        if "tam" not in par:
            raise ValueError(f"{forma.__name__} não tem tamanho: não serve como peça da grade")
        return par["tam"], par["tam"]
    w, h = par["w"], par["h"]
    rot = par.get("rotulo") or ""
    if forma in AJUSTE and rot:
        fx, dx, fy, dy, tam = AJUSTE[forma]
        if "w" not in kw:
            w = max(w, largura(rot, tam) * fx + dx)
        if "h" not in kw:
            h = max(h, altura(rot, tam) * fy + dy)
    return w, h


def _rotulo_fora(forma, kw, caixa):
    """(x, y, w, h) do texto solto que a forma põe ao lado de `caixa`, ou None."""
    rot = kw.get("rotulo") if forma in FORA else None
    if not rot:
        return None
    x, y, w, h = caixa
    tw, th, pos = largura(rot, 14), altura(rot, 14), kw.get("pos_rotulo", "baixo")
    return {
        "baixo": (x + (w - tw) / 2, y + h + 6, tw, th), "cima": (x + (w - tw) / 2, y - 6 - th, tw, th),
        "esq": (x - 6 - tw, y + (h - th) / 2, tw, th), "dir": (x + w + 6, y + (h - th) / 2, tw, th),
    }[pos]


def _uniao(caixas):
    x0 = min(c[0] for c in caixas)
    y0 = min(c[1] for c in caixas)
    return (x0, y0, max(c[0] + c[2] for c in caixas) - x0, max(c[1] + c[3] for c in caixas) - y0)


def _cruzam(a, b):
    """As duas caixas (x, y, w, h) se sobrepõem em área?"""
    return min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]) > 0.5 and min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]) > 0.5


class Peca:
    """Peça declarada numa Grade. Depois de `Grade.montar()`: `.el` é o elemento em que a seta se prende (o que
    a forma devolve, ou o primeiro item se devolve uma tupla), `.res` o retorno inteiro da forma e `.caixa` o
    (x, y, w, h) dela."""

    def __init__(self, grade, forma, raia, col, span, span_raia, kw, nome):
        self.grade, self.forma, self.raia, self.col, self.span, self.span_raia = grade, forma, raia, col, span, span_raia
        self.kw, self.nome = kw, nome
        self.nat = _tamanho(forma, kw)
        self.res = self.el = self.caixa = self.area = self.total = None

    def _ocupacao(self):
        """(w, h) que a peça pede à coluna e à raia: a forma, ou o texto solto ao lado dela se for maior
        no sentido em que ele não cabe no vão."""
        w, h = self.nat
        fora = _rotulo_fora(self.forma, self.kw, (0, 0, w, h))
        if fora:
            if self.kw.get("pos_rotulo", "baixo") in ("baixo", "cima"):
                w = max(w, fora[2])
            else:
                h = max(h, fora[3])
        return w, h


class Fronteira:
    """Moldura (rede, host, quantum, faixa) declarada por membros. Depois de `montar()`: `.rect` e `.el`."""

    def __init__(self, forma, membros, rotulo, rotulo_em, nome):
        self.forma, self.membros, self.rotulo, self.rotulo_em, self.nome = forma, membros, rotulo, rotulo_em, nome
        self.rect = self.el = self.rect0 = self.margens = self.lado = self.zona = None


class Grade:
    """Posiciona as peças por raia e coluna. A largura de cada coluna é a da maior peça dela e a altura de cada
    raia a da maior peça dela. Cada vão (entre duas colunas, entre duas raias) é medido à parte e cresce sozinho
    até caber o que passa por ele: o maior rótulo das setas que o atravessam (com uma folga de cada lado), o
    rótulo solto de `volume`, `tabela` e das outras formas e as margens das fronteiras cuja borda cai nele.
    `vao_col` e `vao_raia` (px) são o MÍNIMO desses vãos, para setas sem rótulo e para respiro; passar um número
    maior força todos os vãos para cima. Depois de `montar()`, `vaos_col` e `vaos_raia` trazem o tamanho final
    de cada vão. O título fica `VAO_TITULO` px acima da grade, e a grade desce o que faltar para as molduras (as
    aninhadas também) e o texto solto que sobem acima da primeira raia ficarem `FOLGA_TITULO` px abaixo dele.
    `x` e `y` são o canto da cena. Fluxo: declare com `peca`, `fronteira`, `titulo`, `legenda` e os
    conectores (`sincrono(d, a, b, ...)` com as peças), chame `montar()` e salve a cena."""

    def __init__(self, d, x=40, y=20, vao_col=VAO_COL, vao_raia=VAO_RAIA, margem=MARGEM_FRONTEIRA):
        self.d, self.x, self.y, self.vao_col, self.vao_raia, self.margem = d, x, y, vao_col, vao_raia, margem
        self.pecas, self.fronteiras, self._setas = [], [], []
        self._rotulos = []
        self._titulo = self._legenda = None
        self.vaos_col, self.vaos_raia = [], []
        self._est = {}
        self._extra_topo = 0.0
        self.montada = False
        d.grades.append(self)

    def peca(self, forma, raia, col, span=1, span_raia=1, nome=None, **kw):
        """Declara `forma` (uma função do gerador: `servico`, `banco`, `anotacao`, ...) na `raia` e `col`. `kw` vai
        para a forma (`rotulo`, `cor`, `w`, `h`...; nunca `x`, `y`). `span` e `span_raia` esticam a peça por
        mais colunas e raias: ela cobre as células e não conta para o tamanho delas. A anotação se declara
        com `texto=`. Devolve a Peca, que os conectores e `fronteira` recebem."""
        for k, v in (("raia", raia), ("col", col), ("span", span), ("span_raia", span_raia)):
            if not isinstance(v, int) or v < 1:
                raise ValueError(f"{k} é um inteiro a partir de 1 (veio {v!r})")
        if "x" in kw or "y" in kw:
            raise ValueError("a peça da grade não leva x nem y: o que decide a posição é a raia e a coluna")
        if (span > 1 or span_raia > 1) and "w" not in _padroes(forma) and forma is not anotacao:
            raise ValueError(f"{forma.__name__} não estica: não aceita span")
        if "papel" in kw:
            if "papel" not in _padroes(forma):
                raise ValueError(f"{forma.__name__} não aceita `papel=`: só `estado` e `componente`")
            _conferir_papel(self.d, kw["papel"])
        nome = nome or str(kw.get("rotulo") or kw.get("nome") or kw.get("texto") or forma.__name__).split("\n")[0]
        p = Peca(self, forma, raia, col, span, span_raia, kw, nome)
        self.pecas.append(p)
        return p

    def fronteira(self, forma, membros, rotulo="", rotulo_em="cima", nome=None):
        """Declara uma fronteira (`quantum`, `host` ou outra moldura com `(d, x, y, w, h, rotulo)`) em volta
        das células de `membros`, uma lista de peças. Uma peça pode estar em mais de uma fronteira (fica na
        interseção); uma peça fora da lista que caia dentro da moldura dá erro em `montar()`. A que contém
        outra ganha margem a mais. `rotulo_em="baixo"` põe o rótulo embaixo (só `quantum` e `host`)."""
        membros = list(membros)
        if not membros:
            raise ValueError(f"a fronteira {rotulo!r} não tem membros: liste as peças que ficam dentro dela")
        for m in membros:
            if not isinstance(m, Peca) or m.grade is not self:
                raise ValueError(f"membro de fronteira tem de ser uma peça desta grade (veio {m!r})")
        if rotulo_em not in ("cima", "baixo"):
            raise ValueError(f"rotulo_em é 'cima' ou 'baixo' (veio {rotulo_em!r})")
        if rotulo_em == "baixo" and "va" not in _padroes(forma):
            raise ValueError(f"{forma.__name__} não aceita o rótulo embaixo")
        f = Fronteira(forma, membros, rotulo, rotulo_em, nome or rotulo.split("\n")[0] or forma.__name__)
        self.fronteiras.append(f)
        return f

    def titulo(self, texto, subtitulo=""):
        """Título (e subtítulo) em cima da grade, fora dela."""
        self._titulo = (texto, subtitulo)

    def legenda(self, itens=None, pos="baixo-esq", titulo="Legenda"):
        """Legenda fora da grade. `pos`: "baixo-esq", "baixo-dir" (embaixo, alinhada à esquerda ou à direita)
        ou "dir" (ao lado, no topo). `itens` como em `legenda()`."""
        if pos not in POS_LEGENDA:
            raise ValueError(f"pos da legenda desconhecida: {pos!r} (use uma de {POS_LEGENDA})")
        self._legenda = (itens, pos, titulo)

    # -- fase 2
    def montar(self):
        """Mede, acerta os vãos, posiciona, confere as fronteiras e desenha: título, fronteiras (atrás), peças,
        setas, legenda. Os vãos se acertam em rodadas: mede com os vãos de agora, desenha a seco, vê o que passa
        por cada vão (rótulos de seta, texto solto, bordas de fronteira) e cresce os que não cabem. No fim confere
        que nenhum rótulo de seta cai em cima da borda de uma fronteira."""
        if self.montada:
            raise ValueError("a grade já foi montada")
        if not self.pecas:
            raise ValueError("a grade não tem peças")
        self._conferir_celulas()
        self.vaos_col = [float(self.vao_col)] * (self.nc - 1)
        self.vaos_raia = [float(self.vao_raia)] * (self.nr - 1)
        for _ in range(MAX_RODADAS):
            self._layout()
            seco = Doc(self.d.prefixo)
            seco.raiz = self.d
            self._desenhar(seco, completo=False)
            col, raia = self._vaos_necessarios(seco)
            if max((abs(a - b) for a, b in zip(col + raia, self.vaos_col + self.vaos_raia)), default=0) < 0.5:
                break
            self.vaos_col, self.vaos_raia = col, raia
        self._layout()
        self._conferir_intrusos()
        self._desenhar(self.d)
        self._conferir_rotulos()
        self.montada = True
        return self

    def _layout(self):
        self._extra_topo = 0.0
        self._medir()
        self._posicionar()
        self._calcular_fronteiras()
        extra = self._extra_do_titulo()
        if extra > 0.5:   # moldura (ou texto solto) que sobe além do vão do título: desce a grade o quanto falta
            self._extra_topo = extra
            self._posicionar()
            self._calcular_fronteiras()
        self._est = self._itens_estaticos()

    def _extra_do_titulo(self):
        """Quanto a grade desce, além do `VAO_TITULO`, para o que sobe acima da primeira raia (a margem das
        fronteiras, inclusive a das aninhadas e a do rótulo no topo, e o texto solto de `pos_rotulo="cima"`)
        não encostar no título: sobram `FOLGA_TITULO` px entre o fim do título e o ponto mais alto."""
        if not self._titulo:
            return 0.0
        alto = min([f.rect[1] for f in self.fronteiras] + [p.total[1] for p in self.pecas])
        return max(0.0, FOLGA_TITULO + (self.ys[0] - alto) - VAO_TITULO)

    def _conferir_celulas(self):
        ocupadas = {}
        for p in self.pecas:
            for r in range(p.raia, p.raia + p.span_raia):
                for c in range(p.col, p.col + p.span):
                    if (r, c) in ocupadas:
                        raise ValueError(
                            f"as peças {ocupadas[(r, c)].nome!r} e {p.nome!r} ocupam a mesma célula (raia {r}, coluna {c})")
                    ocupadas[(r, c)] = p
        self.nc = max(p.col + p.span - 1 for p in self.pecas)
        self.nr = max(p.raia + p.span_raia - 1 for p in self.pecas)

    def _medir(self):
        self.larg, self.alt = [0.0] * self.nc, [0.0] * self.nr
        for p in self.pecas:
            if p.span == 1:
                self.larg[p.col - 1] = max(self.larg[p.col - 1], p._ocupacao()[0])
        for p in self.pecas:
            if p.span > 1:
                i = p.col - 1
                a = sum(self.larg[i:i + p.span]) + sum(self.vaos_col[i:i + p.span - 1])
                if p.forma is anotacao:  # a anotação quebra na largura que cobre
                    p.nat = _tamanho(anotacao, p.kw, a)
                elif p.nat[0] > a:       # não coube: a última coluna que ela cobre cresce
                    self.larg[i + p.span - 1] += p.nat[0] - a
        for p in self.pecas:
            if p.span_raia == 1:
                self.alt[p.raia - 1] = max(self.alt[p.raia - 1], p._ocupacao()[1])
        for p in self.pecas:
            if p.span_raia > 1 and p.forma is not anotacao:
                i = p.raia - 1
                a = sum(self.alt[i:i + p.span_raia]) + sum(self.vaos_raia[i:i + p.span_raia - 1])
                if p.nat[1] > a:
                    self.alt[i + p.span_raia - 1] += p.nat[1] - a

    def _posicionar(self):
        topo = self.y
        if self._titulo:
            t, sub = self._titulo
            topo += altura(t, 28) + (4 + altura(sub, 16) if sub else 0) + VAO_TITULO + self._extra_topo
        self.xs, self.ys = [], []
        x, y = self.x, topo
        for i, w in enumerate(self.larg):
            self.xs.append(x)
            x += w + (self.vaos_col[i] if i < len(self.vaos_col) else 0)
        for i, h in enumerate(self.alt):
            self.ys.append(y)
            y += h + (self.vaos_raia[i] if i < len(self.vaos_raia) else 0)
        for p in self.pecas:
            c1, r1 = p.col - 1 + p.span - 1, p.raia - 1 + p.span_raia - 1
            ax, ay = self.xs[p.col - 1], self.ys[p.raia - 1]
            aw, ah = self.xs[c1] + self.larg[c1] - ax, self.ys[r1] + self.alt[r1] - ay
            p.area = (ax, ay, aw, ah)
            w, h = p.nat
            if p.forma is not anotacao:
                w, h = (aw if p.span > 1 else w), (ah if p.span_raia > 1 else h)
            p.caixa = (ax + (aw - w) / 2, ay + (ah - h) / 2, w, h)
            fora = _rotulo_fora(p.forma, p.kw, p.caixa)
            p.total = _uniao([p.caixa, fora]) if fora else p.caixa

    def _calcular_fronteiras(self):
        m = self.margem
        for f in self.fronteiras:
            f.rect0 = _uniao([c for p in f.membros for c in (p.area, p.total)])
            f.lado = {"cima": 1, "baixo": 3}[f.rotulo_em]   # índice do lado do rótulo em (esq, cima, dir, baixo)
            f.margens = [m, m, m, m]
            f.margens[f.lado] = max(m, altura(f.rotulo, 16) + 24 if f.rotulo else m)
            f.zona = f.margens[f.lado]
        for i, f in enumerate(self.fronteiras):  # duas que se cruzam sem uma conter a outra: se dividem um lado, a
            for g in self.fronteiras[i + 1:]:    # declarada depois sai um passo para fora, para as molduras não se fundirem
                a, b = set(map(id, f.membros)), set(map(id, g.membros))
                if a <= b or b <= a or not _cruzam(f.rect0, g.rect0):
                    continue
                fx, fy, fw, fh = f.rect0
                gx, gy, gw, gh = g.rect0
                for k, (u, v) in enumerate(zip((fx, fy, fx + fw, fy + fh), (gx, gy, gx + gw, gy + gh))):
                    if abs(u - v) < 0.5:
                        g.margens[k] += PASSO_ANINHADO
        for f in sorted(self.fronteiras, key=lambda f: len(f.membros)):
            x, y, w, h = f.rect0
            lados = (x, y, x + w, y + h)
            for g in self.fronteiras:
                if g is f or not (set(map(id, g.membros)) < set(map(id, f.membros))):
                    continue
                gx, gy, gw, gh = g.rect0
                for i, v in enumerate((gx, gy, gx + gw, gy + gh)):  # lado que as duas dividem
                    if abs(v - lados[i]) < 0.5:
                        f.margens[i] = max(f.margens[i], g.margens[i] + (f.zona if i == f.lado else PASSO_ANINHADO))
        for f in self.fronteiras:
            x, y, w, h = f.rect0
            e, c, d_, b = f.margens
            f.rect = (x - e, y - c, w + e + d_, h + c + b)

    def _conferir_intrusos(self):
        for f in self.fronteiras:
            for p in self.pecas:
                if p not in f.membros and _cruzam(p.total, f.rect):
                    raise ValueError(
                        f"a peça {p.nome!r} cai dentro da fronteira {f.nome!r} sem ser membro dela: ponha-a em "
                        f"`membros` ou mude a raia ou a coluna dela (ou de quem está em volta)")

    def _conferir_rotulos(self):
        """Com o layout assentado, o rótulo de cada seta (a caixa já posicionada) não pode ficar em cima da borda
        de uma fronteira: uma parte dentro do retângulo e outra fora, ou a linha da borda passando por ele. A seta
        cruzar a borda é legítimo; só o rótulo é conferido, e `FOLGA_BORDA_ROTULO` perdoa o que só roça."""
        s = FOLGA_BORDA_ROTULO
        for a, b, rotulo, t in self._rotulos:
            em_linha = " ".join(rotulo.split("\n"))
            bx0, by0, bx1, by1 = t["x"] + s, t["y"] + s, t["x"] + t["width"] - s, t["y"] + t["height"] - s
            for f in self.fronteiras:
                x, y, w, h = f.rect
                if min(bx1, x + w) - max(bx0, x) <= 0 or min(by1, y + h) - max(by0, y) <= 0:
                    continue   # a caixa nem toca o retângulo
                if x <= bx0 and bx1 <= x + w and y <= by0 and by1 <= y + h:
                    continue   # a caixa está inteira dentro dele
                raise ValueError(
                    f"o rótulo {em_linha!r} da seta {a.nome!r} -> {b.nome!r} cai em cima da borda "
                    f"da fronteira {f.nome!r}: parte dele dentro e parte fora. Mova o rótulo (escolha o lado e a fração "
                    f"de saída e de chegada com `de=` e `para=`) ou a rota da seta (`via` ou `pelo`), ou mude uma "
                    f"peça de célula")

    # -- os vãos
    def _borda_vao(self, tipo, k):
        """(início, fim) do vão `k` (de 1 a n-1) entre colunas ("cols") ou raias ("raias"): da borda da
        coluna (raia) `k` até o começo da `k+1`."""
        xs, larg = (self.xs, self.larg) if tipo == "cols" else (self.ys, self.alt)
        return xs[k - 1] + larg[k - 1], xs[k]

    def _itens_estaticos(self):
        """O que ocupa cada vão por conta do layout, sem as setas: {("cols" ou "raias", k): [(lado, extensão,
        (de, até))]}. O `lado` é "A" (a ocupação vem da coluna ou raia anterior) ou "B" (da seguinte); a
        `extensão` é quanto invade o vão, a partir da borda da coluna ou raia; (de, até) é o trecho do outro
        eixo em que isso acontece. Entram a borda das fronteiras (a margem e o passo das aninhadas) e o texto
        solto de `volume`, `tabela` e afins."""
        it = {}

        def add(tipo, k, lado, extensao, faixa):
            if extensao > 0.5 and 1 <= k < (self.nc if tipo == "cols" else self.nr):
                it.setdefault((tipo, k), []).append((lado, extensao, faixa))

        for f in self.fronteiras:
            x, y, w, h = f.rect
            c0, c1 = min(p.col for p in f.membros), max(p.col + p.span - 1 for p in f.membros)
            r0, r1 = min(p.raia for p in f.membros), max(p.raia + p.span_raia - 1 for p in f.membros)
            if c1 < self.nc:
                add("cols", c1, "A", x + w - self._borda_vao("cols", c1)[0], (y, y + h))
            if c0 > 1:
                add("cols", c0 - 1, "B", self._borda_vao("cols", c0 - 1)[1] - x, (y, y + h))
            if r1 < self.nr:
                add("raias", r1, "A", y + h - self._borda_vao("raias", r1)[0], (x, x + w))
            if r0 > 1:
                add("raias", r0 - 1, "B", self._borda_vao("raias", r0 - 1)[1] - y, (x, x + w))
        for p in self.pecas:
            fora = _rotulo_fora(p.forma, p.kw, p.caixa)
            if not fora:
                continue
            fx, fy, fw, fh = fora
            c0, c1 = p.col, p.col + p.span - 1
            r0, r1 = p.raia, p.raia + p.span_raia - 1
            pos = p.kw.get("pos_rotulo", "baixo")
            if pos == "dir" and c1 < self.nc:
                add("cols", c1, "A", fx + fw - self._borda_vao("cols", c1)[0], (fy, fy + fh))
            elif pos == "esq" and c0 > 1:
                add("cols", c0 - 1, "B", self._borda_vao("cols", c0 - 1)[1] - fx, (fy, fy + fh))
            elif pos == "baixo" and r1 < self.nr:
                add("raias", r1, "A", fy + fh - self._borda_vao("raias", r1)[0], (fx, fx + fw))
            elif pos == "cima" and r0 > 1:
                add("raias", r0 - 1, "B", self._borda_vao("raias", r0 - 1)[1] - fy, (fx, fx + fw))
        return it

    def _livre(self, tipo, k, faixa=None):
        """(ocupação de A, ocupação de B) do vão: o maior que as bordas e o texto solto invadem dele, só
        no trecho `faixa` do outro eixo (ou no vão inteiro, sem ela)."""
        a = b = 0.0
        for lado, ext, (de, ate) in self._est.get((tipo, k), []):
            if faixa is None or (de < faixa[1] - 1e-6 and ate > faixa[0] + 1e-6):
                if lado == "A":
                    a = max(a, ext)
                else:
                    b = max(b, ext)
        return a, b

    def _centro_do_vao(self, tipo, k, faixa=None):
        """Meio da parte livre do vão `k`: o meio do vão, descontado o que as bordas e o texto solto tomam
        de cada lado dele. É por onde a seta passa e onde fica o rótulo dela."""
        ini, fim = self._borda_vao(tipo, k)
        a, b = self._livre(tipo, k, faixa)
        return (ini + a + fim - b) / 2

    def _vao_em(self, tipo, c):
        """O vão entre colunas ("cols") ou raias ("raias") que contém a coordenada `c`, ou None."""
        n = (self.nc if tipo == "cols" else self.nr)
        for k in range(1, n):
            ini, fim = self._borda_vao(tipo, k)
            if ini - 0.5 <= c <= fim + 0.5:
                return k
        return None

    def _vaos_necessarios(self, seco):
        """Tamanho de cada vão depois de olhar o desenho a seco: o maior entre o que ele já tem, o mínimo e
        o que cabe o que passa por ele. Em cada ponto do outro eixo, o vão tem de comportar a borda de um
        lado, a de outro e o rótulo da seta que cai ali (com FOLGA_ROTULO de cada lado), e o vão leva o pior
        ponto. Rótulos e bordas em alturas (ou larguras) diferentes não se somam."""
        setas = {e["id"] for e in seco.els if e["type"] == "arrow"}
        rot = {"cols": {}, "raias": {}}
        for t in seco.els:
            if t["type"] != "text" or t.get("containerId") not in setas:
                continue
            cx, cy = t["x"] + t["width"] / 2, t["y"] + t["height"] / 2
            k = self._vao_em("cols", cx)
            if k:
                rot["cols"].setdefault(k, []).append((t["width"], (t["y"], t["y"] + t["height"])))
            k = self._vao_em("raias", cy)
            if k:
                rot["raias"].setdefault(k, []).append((t["height"], (t["x"], t["x"] + t["width"])))
        novos = {}
        for tipo, atuais, minimo in (("cols", self.vaos_col, self.vao_col), ("raias", self.vaos_raia, self.vao_raia)):
            novos[tipo] = []
            for k, atual in enumerate(atuais, start=1):
                estaticos = self._est.get((tipo, k), [])
                rotulos = rot[tipo].get(k, [])
                pontos = {f[0] for _, _, f in estaticos} | {f[0] for _, f in rotulos}
                pior = 0.0
                for pt in pontos:
                    cobre = lambda f: f[0] - 1e-6 <= pt < f[1] - 1e-6  # noqa: E731
                    a = max((e for lado, e, f in estaticos if lado == "A" and cobre(f)), default=0.0)
                    b = max((e for lado, e, f in estaticos if lado == "B" and cobre(f)), default=0.0)
                    r = max((dim for dim, f in rotulos if cobre(f)), default=0.0)
                    livre = r + 2 * FOLGA_ROTULO if r else (RESPIRO_BORDAS if a and b else 0.0)
                    pior = max(pior, a + b + livre)
                novos[tipo].append(max(atual, float(minimo), pior))
        return novos["cols"], novos["raias"]

    def _vao(self, v, desloc):
        tipo, a, b = v
        if tipo not in ("cols", "raias") or b != a + 1:
            raise ValueError(f"vão inválido {v!r}: use vao_cols(a, a+1) ou vao_raias(a, a+1)")
        n = self.nc if tipo == "cols" else self.nr
        if a < 1 or b > n:
            raise ValueError(f"o vão {v!r} não existe: a grade tem {n} {tipo}")
        return ("v" if tipo == "cols" else "h", self._centro_do_vao(tipo, a) + desloc)

    def _centrar_rotulo(self, seta, texto):
        """Seta reta (dois pontos, na horizontal ou na vertical) entre peças vizinhas: o rótulo vai para o meio
        da parte livre do vão que ela atravessa, e não para o meio da seta (que cai fora do meio do vão se
        uma forma é mais estreita que a coluna, ou se as bordas das fronteiras tomam mais de um lado). Põe um
        ponto a mais, alinhado, onde o rótulo deve ficar: o Excalidraw o põe no ponto do meio."""
        if len(seta["points"]) != 2:
            return
        (px, py), (qx, qy) = [(seta["x"] + a, seta["y"] + b) for a, b in seta["points"]]
        if abs(py - qy) < 0.5:
            tipo, ini, fim = "cols", min(px, qx), max(px, qx)
        elif abs(px - qx) < 0.5:
            tipo, ini, fim = "raias", min(py, qy), max(py, qy)
        else:
            return
        cx, cy = texto["x"] + texto["width"] / 2, texto["y"] + texto["height"] / 2
        centro = cx if tipo == "cols" else cy
        n = self.nc if tipo == "cols" else self.nr
        dentro = []
        for k in range(1, n):
            a, b = self._borda_vao(tipo, k)
            if min(fim, b) - max(ini, a) >= 0.5 * (b - a):   # a seta cobre ao menos metade do vão
                dentro.append(k)
        if len(dentro) > 1:
            dentro = [k for k in dentro if self._borda_vao(tipo, k)[0] - 0.5 <= centro <= self._borda_vao(tipo, k)[1] + 0.5]
        if len(dentro) != 1:
            return
        if tipo == "cols":
            novo = self._centro_do_vao(tipo, dentro[0], (texto["y"], texto["y"] + texto["height"]))
            texto["x"] = round(novo - texto["width"] / 2, 2)
            seta["points"].insert(1, [round(novo - seta["x"], 2), round(py - seta["y"], 2)])
        else:
            novo = self._centro_do_vao(tipo, dentro[0], (texto["x"], texto["x"] + texto["width"]))
            texto["y"] = round(novo - texto["height"] / 2, 2)
            seta["points"].insert(1, [round(px - seta["x"], 2), round(novo - seta["y"], 2)])

    def _desenhar(self, d, completo=True):
        """Desenha tudo em `d`. `completo=False` é o desenho a seco (um Doc descartável) que mede o que
        passa pelos vãos: sem título nem legenda."""
        if completo and self._titulo:
            titulo(d, self.x, self.y, *self._titulo)
        for f in sorted(self.fronteiras, key=lambda f: -len(f.membros)):
            x, y, w, h = f.rect
            kw = {"rotulo": f.rotulo}
            if "va" in _padroes(f.forma):
                kw["va"] = "bottom" if f.rotulo_em == "baixo" else "top"
            f.el = f.forma(d, x, y, w, h, **kw)
        for p in self.pecas:
            x, y, w, h = p.caixa
            kw = dict(p.kw)
            pad = _padroes(p.forma)
            if p.forma is anotacao:
                kw["w"] = p.nat[0] + 0.5   # quebra nas mesmas linhas que a medida
            elif "w" in pad:
                kw["w"], kw["h"] = w, h
            p.res = p.forma(d, x, y, **kw)
            p.el = p.res if isinstance(p.res, dict) else p.res[0]
        rotulos = []
        usos = {}
        for s in self._setas:
            for v in s[7]:
                usos[v] = usos.get(v, 0) + 1
        vistos = {}
        for a, b, rotulo, de, para, via, reta, pelo, estilo in self._setas:
            rota = []
            for v in pelo:
                k = vistos.get(v, 0)
                vistos[v] = k + 1
                rota.append(self._vao(v, (k - (usos[v] - 1) / 2) * DESLOC_VAO))
            seta = _conector(d, a.el, b.el, rotulo, de, para, via, reta, rota=rota or None, **estilo)
            if rotulo:
                rotulos.append((a, b, rotulo, d.els[-1]))
                if not rota:
                    self._centrar_rotulo(seta, d.els[-1])
        if completo:
            self._rotulos = rotulos
        if completo and self._legenda:
            itens, pos, tit = self._legenda
            bx, by, bw, bh = _uniao([p.total for p in self.pecas] + [f.rect for f in self.fronteiras])
            itens = _itens_da_legenda(d, itens)
            lw, lh = _tam_legenda(itens, tit)
            x, y = {"baixo-esq": (self.x, by + bh + 60), "baixo-dir": (bx + bw - lw, by + bh + 60),
                    "dir": (bx + bw + 60, by)}[pos]
            legenda(d, x, y, itens, tit)


# ---------------------------------------------------------------- biblioteca


def _legenda_modelo(d):
    """A entrada da biblioteca: uma legenda de modelo (síncrono, assíncrono, serviço, banco, evento, canal). Como a
    legenda leva só o que a cena usou e este Doc está vazio, marca esses tipos como usados antes de desenhá-la."""
    for tipo in ("sincrono", "assincrono", "servico", "banco", "evento", "canal"):
        _usa(d, tipo)
    return legenda(d, 0, 0)


def _entradas():
    """Lista de (nome, função que desenha em um Doc novo) de todas as formas da biblioteca."""
    def seta_livre(**kw):
        return lambda d: _seta(d, [(0, 0), (110, 0)], **kw)

    E = [
        ("Serviço (caixa 3D)", lambda d: servico(d, 0, 0)),
        ("Serviço com instâncias empilhadas", lambda d: servico_empilhado(d, 0, 0)),
        ("Sistema externo (caixa 3D cinza)", lambda d: sistema_externo(d, 0, 0)),
        ("Camada larga 3D (interface do usuário)", lambda d: camada_larga(d, 0, 0)),
        ("Camada larga 3D laranja (API gateway ou proxy)",
         lambda d: camada_larga(d, 0, 0, 480, 70, "Camada de API (proxy ou gateway)", LARANJA)),
        ("Camada de API (paralelogramos)", lambda d: camada_api(d, 0, 0)),
        ("Serviço completo (3D, módulos e banco)", lambda d: servico_completo(d, 0, 0)),
        ("Serviço completo com instâncias empilhadas", lambda d: servico_completo(d, 0, 0, instancias=True)),
        ("Componente / módulo (neutro)", lambda d: componente(d, 0, 0)),
        ("Módulo: ponto de entrada (paralelogramo)", lambda d: modulo_entrada(d, 0, 0)),
        ("Módulo: regra de negócio (contorno grosso)", lambda d: modulo_regra(d, 0, 0)),
        ("Módulo: modelo ou dado (canto vivo)", lambda d: modulo_modelo(d, 0, 0)),
        ("Módulo: caso de uso", lambda d: modulo_caso_de_uso(d, 0, 0)),
        ("Módulo: adaptador (hexágono)", lambda d: modulo_adaptador(d, 0, 0)),
        ("Biblioteca compartilhada (lib)", lambda d: biblioteca_compartilhada(d, 0, 0)),
        ("Serviço em contêiner (cinza com 2 módulos)", lambda d: servico_interno(d, 0, 0)),
        ("Serviço plano (eventos)", lambda d: servico_plano(d, 0, 0)),
        ("Evento", lambda d: evento(d, 0, 0)),
        ("Evento iniciador / derivado", lambda d: evento_iniciador(d, 0, 0)),
        ("Banco de dados", lambda d: banco(d, 0, 0)),
        ("Schema (tracejado)", lambda d: schema(d, 0, 0)),
        ("Canal de eventos (fila)", lambda d: canal(d, 0, 0)),
        ("Canal de eventos em caixa", lambda d: canal_em_caixa(d, 0, 0)),
        ("Documento / payload", lambda d: documento(d, 0, 0)),
        ("Tabela", lambda d: tabela(d, 0, 0)),
        ("Fronteira de quantum / contexto (tracejada)", lambda d: quantum(d, 0, 0)),
        ("Pessoa / ator", lambda d: pessoa(d, 0, 0)),
        ("Triângulo vermelho (mudança ou risco)", lambda d: triangulo(d, 0, 0)),
        ("Marcador ✗ (falha)", lambda d: marcador_falha(d, 0, 0)),
        ("Marcador ✓ (ok)", lambda d: marcador_ok(d, 0, 0)),
        ("Marcador !", lambda d: marcador_exclamacao(d, 0, 0)),
        ("Marcador ?", lambda d: marcador_interrogacao(d, 0, 0)),
        ("Estrela", lambda d: estrela(d, 0, 0)),
        ("Estado", lambda d: estado(d, 0, 0)),
        ("Parada (falha, termina o fluxo)", lambda d: parada(d, 0, 0)),
        ("Estado inicial", lambda d: estado_inicial(d, 0, 0)),
        ("Estado final (alvo)", lambda d: estado_final(d, 0, 0)),
        ("Decisão / portão (losango)", lambda d: decisao(d, 0, 0)),
        ("Host (moldura cinza contínua)", lambda d: host(d, 0, 0)),
        ("Volume / pasta", lambda d: volume(d, 0, 0)),
        ("Conector síncrono", seta_livre(**_visual("sincrono"))),
        ("Conector assíncrono", seta_livre(**_visual("assincrono"))),
        ("Conector bidirecional", seta_livre(**_visual("bidirecional"))),
        ("Conector de anotação", lambda d: _seta(d, [(0, 0), (80, 0)], largura=LARGURA_ANOTACAO)),
        ("Acesso ao banco (seta laranja)", seta_livre(**_visual("acesso_banco"))),
        ("Relação (tracejada cinza, sem ponta)", seta_livre(**_visual("relacao"))),
        ("Anotação (texto cinza-escuro)", lambda d: anotacao(d, 0, 0, "Anotação")),
        ("Título", lambda d: titulo(d, 0, 0, "Título do diagrama")),
        ("Legenda (key)", _legenda_modelo),
    ]
    return E


def entradas():
    """Itens da biblioteca: [{"id","status","created","name","elements"}]."""
    itens = []
    for k, (nome, fn) in enumerate(_entradas()):
        d = Doc(f"i{k}_")
        fn(d)
        itens.append({
            "id": f"richards-ford-{k:02d}", "status": "unpublished", "created": 1765440000000 + k,
            "name": nome, "elements": d.els,
        })
    return itens


def escrever_biblioteca(itens, caminho=None):
    caminho = caminho or AQUI / "richards-ford.excalidrawlib"
    doc = {"type": "excalidrawlib", "version": 2, "source": "https://excalidraw.com", "libraryItems": itens}
    Path(caminho).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def salvar_cena(d, caminho):
    """Grava um Doc como cena .excalidraw (aceita também uma lista de elementos)."""
    for g in getattr(d, "grades", []):
        if not g.montada:
            raise ValueError("há uma Grade que não foi montada: chame grade.montar() antes de salvar a cena")
    if isinstance(d, Doc):
        _conferir_cena(d)
    els = d.els if isinstance(d, Doc) else d
    cena = {
        "type": "excalidraw", "version": 2, "source": "https://excalidraw.com", "elements": els,
        "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None}, "files": {},
    }
    Path(caminho).write_text(json.dumps(cena, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- catálogo (a partir da biblioteca)


def _caixa_de(e):
    if e.get("points"):
        xs = [e["x"] + p[0] for p in e["points"]]
        ys = [e["y"] + p[1] for p in e["points"]]
        return min(xs), min(ys), max(xs), max(ys)
    x, y, w, h = e["x"], e["y"], e.get("width", 0), e.get("height", 0)
    return min(x, x + w), min(y, y + h), max(x, x + w), max(y, y + h)


def instanciar(item, dx, dy, sufixo):
    """Cópia dos elementos de um item da biblioteca, transladada para (dx, dy), com ids e groupIds trocados."""
    els = copy.deepcopy(item["elements"])
    ids = {e["id"]: f"{sufixo}{e['id']}" for e in els}
    for e in els:
        e["id"] = ids[e["id"]]
        e["x"] = round(e["x"] + dx, 2)
        e["y"] = round(e["y"] + dy, 2)
        e["groupIds"] = [f"{sufixo}{g}" for g in e.get("groupIds", [])]
        if e.get("containerId"):
            e["containerId"] = ids.get(e["containerId"])
        if e.get("boundElements"):
            e["boundElements"] = [{**b, "id": ids[b["id"]]} for b in e["boundElements"] if b["id"] in ids]
        for k in ("startBinding", "endBinding"):
            if e.get(k):
                e[k] = {**e[k], "elementId": ids[e[k]["elementId"]]} if e[k]["elementId"] in ids else None
    return els


def catalogo(itens, larg_max=1700, vao=56):
    """Cena com cada item da biblioteca instanciado e o nome sob ele."""
    d = Doc("n")
    x = y = alt_linha = 0
    for k, item in enumerate(itens):
        cx0, cy0, cx1, cy1 = (lambda bs: (min(b[0] for b in bs), min(b[1] for b in bs),
                                           max(b[2] for b in bs), max(b[3] for b in bs)))(
            [_caixa_de(e) for e in item["elements"]])
        w, h = cx1 - cx0, cy1 - cy0
        cw = max(w, 170)
        if x and x + cw > larg_max:
            x, y, alt_linha = 0, y + alt_linha + vao, 0
        d.els += instanciar(item, x + (cw - w) / 2 - cx0, y - cy0, f"c{k}_")
        nome = quebrar(item["name"], 14, cw)
        d.texto(x + (cw - largura(nome, 14)) / 2, y + h + 14, nome, 14, CINZA_SETA, "center")
        alt_linha = max(alt_linha, h + 14 + altura(nome, 14))
        x += cw + vao
    return d


# ---------------------------------------------------------------- exemplos


def exemplo():
    """Microsserviços, só a topologia: UI, camada de API, 3 serviços com banco (o primeiro com instâncias),
    canal assíncrono, sistema externo, triângulo com anotação, título e legenda."""
    d = Doc("x")
    titulo(d, 40, 20, "Sistema de pedidos", "Microsserviços: topologia")
    ui = camada_larga(d, 40, 100, 940, 70, "Interface do usuário")
    xs = [120, 430, 740]
    api, par = camada_api(d, 40, 250, 940, 120, n=3, pw=170, ph=36, alinhar="left", xs=xs)
    centros = [40 + x + 85 for x in xs]
    servs = []
    for k, nome in enumerate(["Pedidos", "Estoque", "Pagamento"]):
        servs.append(servico_completo(d, centros[k] - 80, 470, nome, instancias=(k == 0)))
    for k in range(3):
        sincrono(d, ui, par[k])
        bidirecional(d, par[k], servs[k].frente, rotulo="síncrono")
    # canal assíncrono: Pedidos -> canal -> Estoque
    caixa, _ = canal_em_caixa(d, 320, 830, 190, 76)
    assincrono(d, servs[0].frente, caixa, rotulo="assíncrono", de="s", para="w")
    assincrono(d, caixa, servs[1].frente, rotulo="assíncrono", de="e", para="s")
    # alerta e anotação
    fr = servs[2].frente
    tri = triangulo(d, fr["x"] + fr["width"] - 22, fr["y"] - 10, 30, 27)
    nota = anotacao(d, 1030, 500, "Mudar o contrato do Pagamento obriga a mudar quem o consome", 200)
    anotacao_seta(d, nota, tri)
    # sistema externo: o Pagamento chama um gateway que não é nosso
    gw = sistema_externo(d, 1130, 640, 160, 90, "Gateway\nde cartão")
    sincrono(d, fr, gw, rotulo="síncrono", de="e", para="w")
    legenda(d, 760, 760)                                # sem lista: sai do que a cena usou
    return d


def exemplo_estados():
    """Estados de um pedido e o host que o processa: papéis declarados (quem faz o pedido andar, e o terminal) em
    `estado`, estado inicial, decisão, parada, host, volume e relação."""
    d = Doc("s")
    titulo(d, 40, 20, "Ciclo de vida do pedido", "Estados, decisão, host e volume")
    cliente = papel(d, "aguarda o cliente", "o pedido só anda quando o cliente age", contorno="pontilhado")
    sistema = papel(d, "avança sozinho", "o sistema leva o pedido ao próximo estado", contorno="grosso")
    terminal = papel(d, "terminal", "o pedido não sai mais daqui", contorno="duplo")
    ini = estado_inicial(d, 40, 140)
    criado = estado(d, 120, 130, 130, 46, "Criado", papel=cliente)
    dec = decisao(d, 320, 108, 170, 90, "Pagamento\naprovado?")
    pago = estado(d, 590, 130, 130, 46, "Pago", papel=sistema)
    enviado = estado(d, 790, 130, 130, 46, "Enviado", papel=sistema)
    fim = estado_final(d, 990, 136, 34)
    cancel = estado(d, 340, 290, 130, 46, "Cancelado", papel=terminal)
    sem_estoque = parada(d, 100, 290, 170, 50, "Sem estoque")
    fim2 = estado_final(d, 388, 400, 34)
    sincrono(d, ini, criado)
    sincrono(d, criado, dec)
    sincrono(d, dec, pago, rotulo="sim")
    sincrono(d, pago, enviado)
    sincrono(d, enviado, fim)
    sincrono(d, dec, cancel, rotulo="não")
    sincrono(d, cancel, fim2)
    sincrono(d, criado, sem_estoque, rotulo="reserva falhou")
    # host com o serviço e o volume montado
    h = host(d, 540, 290, 500, 190, "Host app-01")
    proc = servico_plano(d, 570, 350, 170, 76, "Processador\nde pedidos")
    vol = volume(d, 930, 355, 70, 56, "/dados/pedidos")
    relacao(d, proc, vol, rotulo="monta")
    assincrono(d, pago, proc, de="s", para="n", rotulo="evento")
    del h
    legenda(d, 40, 480, [
        ("sincrono", "Transição"), ("assincrono", "Evento"), ("relacao", "Montagem (não é chamada)"),
        cliente, sistema, terminal, ("estado_inicial", "Estado inicial"), ("estado_final", "Estado final"),
        ("parada", "Parada (falha)"), ("servico_plano", "Serviço"),
        ("decisao", "Decisão"), ("host", "Host"), ("volume", "Volume"),
    ])
    return d


def exemplo_modulos():
    """Camadas e módulos do serviço de pedidos, na grade: os cinco papéis de módulo (`modulo_*`) e um papel
    declarado aplicado ao `componente`."""
    d = Doc("m")
    g = Grade(d)
    g.titulo("Serviço de pedidos: camadas e módulos",
             "Que módulo faz o quê, e quem depende de quem, do request ao banco?")
    compartilhado = papel(d, "compartilhado", "usado por mais de um caso de uso", cor="#FFC9C9")
    rota = g.peca(modulo_entrada, 1, 1, rotulo="POST /pedidos\nMinimal API")
    fila = g.peca(modulo_entrada, 1, 3, rotulo="Consumidor\npedidos.pagos")
    criar = g.peca(modulo_caso_de_uso, 2, 1, rotulo="Criar pedido")
    audit = g.peca(componente, 2, 2, rotulo="Auditoria", papel=compartilhado)
    confirmar = g.peca(modulo_caso_de_uso, 2, 3, rotulo="Confirmar\npagamento")
    cobranca = g.peca(modulo_adaptador, 3, 1, rotulo="Cliente do\ngateway")
    desconto = g.peca(modulo_regra, 3, 2, rotulo="Política\nde desconto")
    repo = g.peca(modulo_adaptador, 3, 3, rotulo="Repositório\nde pedidos")
    gateway = g.peca(sistema_externo, 4, 1, rotulo="Gateway\nde pagamento")
    pedido = g.peca(modulo_modelo, 4, 2, rotulo="Pedido\nagregado")
    banco_ = g.peca(banco, 4, 3, rotulo="PostgreSQL")
    sincrono(d, rota, criar, rotulo="chama")
    sincrono(d, fila, confirmar, rotulo="chama")
    sincrono(d, criar, desconto, rotulo="aplica", pelo=[vao_cols(1, 2)], de=("e", 0.8))
    sincrono(d, criar, cobranca, rotulo="cobra")
    sincrono(d, confirmar, repo, rotulo="grava")
    sincrono(d, cobranca, gateway, rotulo="cobra\nHTTPS")
    sincrono(d, desconto, pedido, rotulo="opera sobre")
    relacao(d, criar, audit, rotulo="registra", de=("e", 0.3), para=("w", 0.3))
    relacao(d, confirmar, audit, rotulo="registra")
    relacao(d, repo, pedido, rotulo="mapeia")
    acesso_banco(d, repo, banco_, rotulo="lê e grava")
    g.legenda(pos="dir")
    g.montar()
    return d


def main():
    itens = entradas()
    escrever_biblioteca(itens)
    salvar_cena(exemplo(), AQUI / "exemplo.excalidraw")
    salvar_cena(exemplo_estados(), AQUI / "exemplo-estados.excalidraw")
    salvar_cena(exemplo_modulos(), AQUI / "exemplo-modulos.excalidraw")
    salvar_cena(catalogo(itens), AQUI / "catalogo.excalidraw")
    print(f"{len(itens)} formas em richards-ford.excalidrawlib; exemplo, exemplo-estados, exemplo-modulos e catalogo escritos em {AQUI}")


if __name__ == "__main__":
    sys.exit(main())
