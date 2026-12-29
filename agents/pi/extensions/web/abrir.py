#!/usr/bin/env python3
"""Abre um endereço e devolve o texto, para a ferramenta `web_fetch` (`index.ts`, ao lado).

O stdin leva `{"url": <endereço>}` e o stdout sai com um destes:

    {"url": <o endereço lido>, "texto": <texto da página>}
    {"url": <o endereço>, "redireciona": <para onde>}
    {"erro": <por que não abriu>}

O download é o do `agy-busca` (`bash/.local/bin/`), carregado por caminho, com as mesmas regras (`agy-busca --help`):
só http e https, sem usuário na URL, só destino IPv4 público, conferido em cada conexão, robots.txt, e os tetos de
tempo e de tamanho. Uma diferença: o redirect para outro host não é seguido. Quem chama abre o endereço novo, e a
regra de permissão sobre o domínio vale para ele também.
"""

import json
import os
import runpy
import sys
import tempfile
import time
from urllib.parse import urldefrag, urljoin

# Do caminho real: a extensão entra na config do pi por symlink.
BUSCA = runpy.run_path(
    os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "..", "bash", ".local", "bin",
                 "agy-busca"),
    run_name="agy_busca",
)
Recusa = BUSCA["Recusa"]


def abre(url, pasta, conecta):
    prazo = time.monotonic() + BUSCA["PRAZO_PAGINA"]
    url = urldefrag(url.strip())[0]
    host = BUSCA["partes_da_url"](url)[0].hostname
    for _ in range(BUSCA["MAX_REDIRECTS"] + 1):
        BUSCA["confere_robots"](url, prazo, conecta)
        status, headers, corpo = BUSCA["pede"](url, prazo, conecta)
        destino = headers.get("Location")
        if status in (301, 302, 303, 307, 308) and destino:
            destino = urldefrag(urljoin(url, destino.strip()))[0]
            if BUSCA["partes_da_url"](destino)[0].hostname != host:
                return {"url": url, "redireciona": destino}
            url = destino
            continue
        if status not in (200, 203):
            raise Recusa(f"HTTP {status}")
        texto = BUSCA["extrai_texto"](headers, corpo, pasta)
        if not texto:
            raise Recusa("sem texto (provavelmente depende de JavaScript)")
        return {"url": url, "texto": texto}
    raise Recusa(f"mais de {BUSCA['MAX_REDIRECTS']} redirects")


def main(entrada, conecta=BUSCA["conecta_publico"]):
    """`conecta` só é trocado pelos testes: não há argumento nem variável para isso."""
    try:
        url = json.loads(entrada)["url"]
        with tempfile.TemporaryDirectory(prefix="pi-web-") as pasta:
            saida = abre(url, pasta, conecta)
    except Recusa as e:
        saida = {"erro": str(e)}
    except Exception as e:  # a mensagem de outro erro poderia citar o que veio de fora
        saida = {"erro": f"erro ({type(e).__name__})"}
    json.dump(saida, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main(sys.stdin.read())
