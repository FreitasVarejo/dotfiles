"""Modelo de script da skill diagrama-de-arquitetura: copie, troque as peças e as setas, rode.

Pergunta do exemplo: "o que o usuário espera e o que fica para depois, quando faz um pedido?"
Raia = o passo do fluxo (de cima para baixo); coluna = quem faz. Nenhum pixel.
`python3 -I -B modelo.py` grava modelo.excalidraw ao lado; o `--help` do `excalidraw` e o LEIAME.md da skill
dizem o resto.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path.home() / ".claude/skills/diagrama-de-arquitetura"))
import gerador as rf  # noqa: E402

d = rf.Doc()
g = rf.Grade(d)  # sem número de vão: ele cresce até caber o rótulo das setas
g.titulo("Pedido na loja: o que roda no request e o que fica para depois",  # o quê e o escopo
         "Quando o pedido é aceito, o que o cliente já sabe e o que ainda vai acontecer?")  # a pergunta

# Peças: forma, raia, coluna. Nome e tecnologia na caixa; o resto vai em anotação.
cliente = g.peca(rf.pessoa, 1, 1, rotulo="Cliente")
web = g.peca(rf.servico, 1, 2, rotulo="Loja web\nReact")
api = g.peca(rf.servico, 2, 2, span=2, rotulo="API de pedidos\nASP.NET")  # span: cobre as colunas 2 e 3
banco = g.peca(rf.banco, 3, 2, rotulo="PostgreSQL")
fila = g.peca(rf.canal, 4, 3, rotulo="pedidos.criados")
worker = g.peca(rf.servico, 4, 4, rotulo="Worker de cobrança\nPython")
gateway = g.peca(rf.sistema_externo, 4, 5, rotulo="Gateway de pagamento")
nota = g.peca(rf.anotacao, 3, 1, texto="Responde 202 assim que grava o pedido.")

# Fronteiras por membros: o gerador calcula o retângulo. Peça que cai dentro sem ser membro dá erro:
# mude a peça de célula, não a tire da lista.
g.fronteira(rf.quantum, [cliente, web, api, banco, nota], "Síncrono: dentro do request")
g.fronteira(rf.quantum, [fila, worker], "Assíncrono: depois da resposta")

# Setas entre peças (o gerador as desenha em montar()). O rótulo diz a intenção; o protocolo, na 2ª linha.
rf.sincrono(d, cliente, web, rotulo="faz o pedido")
rf.sincrono(d, web, api, rotulo="POST /pedidos\nHTTPS")
rf.acesso_banco(d, api, banco, rotulo="grava o pedido")
rf.assincrono(d, api, fila, rotulo="publica\npedido criado")
rf.assincrono(d, fila, worker, rotulo="entrega")
rf.sincrono(d, worker, gateway, rotulo="cobra\nHTTPS")
rf.anotacao_seta(d, nota, api)
# Se o `excalidraw check` acusar arrow_through_shape, declare o vão por onde a seta passa, em vez de pixel:
#   rf.sincrono(d, a, c, pelo=[rf.vao_raias(1, 2)])

g.legenda([  # só o que o diagrama usa; tipos aceitos: TIPOS_LEGENDA, em gerador.py
    ("sincrono", "Chamada síncrona"),
    ("assincrono", "Chamada assíncrona"),
    ("acesso_banco", "Acesso ao banco"),
    ("servico", "Serviço nosso"),
    ("sistema_externo", "Sistema de terceiros"),
    ("quantum", "Dentro ou fora do request"),
])
g.montar()
rf.salvar_cena(d, Path(__file__).with_suffix(".excalidraw"))
