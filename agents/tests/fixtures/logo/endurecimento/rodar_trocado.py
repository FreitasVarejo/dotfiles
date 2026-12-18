"""Roda o comando `logo` com nomes do módulo trocados, para os testes do endurecimento
(agents/tests/test_logo_endurecimento.py).

A spec fixa três nomes do módulo que o teste troca: `destino_interno(host) -> bool`, `PRAZO_SITE` e `PRAZO_FONTE`
(lidos na hora da chamada). Este programa carrega o comando como módulo (com outro `__name__`, para o bloco
principal não rodar no carregamento), troca o que a configuração pede e então roda o corpo do bloco
`if __name__ == "__main__":` do próprio comando, achado pela árvore sintática: não precisa saber o nome da função
principal.

Uso: python3 -I rodar_trocado.py <comando> <configuração em JSON> [argumentos do comando...]

Configuração:
  "internos": [hosts]   destino_interno responde True para eles
  "publicos": [hosts]   destino_interno responde False para eles (os outros vão à função original)
  "PRAZO_SITE", "PRAZO_FONTE": número de segundos
  "avaliar": [hosts]    não roda o comando: imprime {host: destino_interno(host)} da função original
  "valores": [nomes]    não roda o comando: imprime {nome: valor} das constantes do módulo

Falta de um nome que a spec fixa sai 97, com "rodar_trocado:" na saída de erro; falta do bloco principal sai 98."""

import ast
import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path

FALTA_NOME = 97
FALTA_BLOCO = 98


def sair(codigo, texto):
    print(f"rodar_trocado: {texto}", file=sys.stderr)
    sys.exit(codigo)


def host_puro(host):
    h = str(host).strip().lower().rstrip(".")
    if h.startswith("[") and "]" in h:
        return h[1:h.index("]")]
    if h.count(":") == 1:
        nome, porta = h.split(":")
        if porta.isdigit():
            return nome
    return h


def e_bloco_principal(no):
    if not isinstance(no, ast.If) or not isinstance(no.test, ast.Compare):
        return False
    t = no.test
    if len(t.ops) != 1 or not isinstance(t.ops[0], ast.Eq):
        return False
    lados = [t.left, t.comparators[0]]
    nomes = [x for x in lados if isinstance(x, ast.Name) and x.id == "__name__"]
    textos = [x for x in lados if isinstance(x, ast.Constant) and x.value == "__main__"]
    return len(nomes) == 1 and len(textos) == 1


def main():
    comando, cfg_json, *args = sys.argv[1:]
    cfg = json.loads(cfg_json)
    sys.argv = [comando, *args]

    loader = importlib.machinery.SourceFileLoader("logo_comando_trocado", comando)
    spec = importlib.util.spec_from_loader("logo_comando_trocado", loader)
    m = importlib.util.module_from_spec(spec)
    sys.modules["logo_comando_trocado"] = m
    loader.exec_module(m)

    if "valores" in cfg:
        faltam = [n for n in cfg["valores"] if not hasattr(m, n)]
        if faltam:
            sair(FALTA_NOME, f"o comando não tem {', '.join(faltam)}")
        print(json.dumps({n: getattr(m, n) for n in cfg["valores"]}))
        return

    original = getattr(m, "destino_interno", None)
    if "avaliar" in cfg:
        if not callable(original):
            sair(FALTA_NOME, "o comando não tem a função destino_interno")
        print(json.dumps({h: bool(original(h)) for h in cfg["avaliar"]}))
        return

    if "internos" in cfg or "publicos" in cfg:
        if not callable(original):
            sair(FALTA_NOME, "o comando não tem a função destino_interno")
        internos = {host_puro(h) for h in cfg.get("internos", [])}
        publicos = {host_puro(h) for h in cfg.get("publicos", [])}

        def destino_interno(host):
            h = host_puro(host)
            if h in internos:
                return True
            if h in publicos:
                return False
            return original(host)

        m.destino_interno = destino_interno

    for nome in ("PRAZO_SITE", "PRAZO_FONTE"):
        if nome in cfg:
            if not hasattr(m, nome):
                sair(FALTA_NOME, f"o comando não tem a constante {nome}")
            setattr(m, nome, cfg[nome])

    arvore = ast.parse(Path(comando).read_text(encoding="utf-8"), comando)
    blocos = [no for no in arvore.body if e_bloco_principal(no)]
    if not blocos:
        sair(FALTA_BLOCO, 'o comando não tem bloco if __name__ == "__main__"')
    corpo = ast.Module(body=blocos[-1].body, type_ignores=[])
    exec(compile(corpo, comando, "exec"), m.__dict__)


if __name__ == "__main__":
    main()
