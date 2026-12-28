"""Os módulos do `pi` instalado, para os testes que rodam no Node sobre o código dele (o editor, os atalhos).

Só lê: nada do pi é executado nem escrito. Sem um `pi` no PATH, ou num layout que não se reconhece, devolve
None e o teste é pulado."""

import os
import shutil
from pathlib import Path


def modulos():
    """{"agente": raiz do pi-coding-agent, "tui": raiz do pi-tui}, ou None."""
    exe = shutil.which("pi")
    if exe is None:
        return None
    real = Path(os.path.realpath(exe))
    atual = real.parent.parent / "install" / "current-version"
    if atual.is_file():
        # A instalação gerenciada: `<config>/bin/pi` é um lançador, e a versão está ao lado.
        bases = [real.parent.parent / "install" / "releases" / atual.read_text().strip() / "node_modules"]
    else:
        # npm: o `pi` é um arquivo dentro do próprio pacote.
        bases = [p.parent.parent for p in real.parents if p.name == "pi-coding-agent"]
    for base in bases:
        agente = base / "@earendil-works" / "pi-coding-agent"
        for tui in (base / "@earendil-works" / "pi-tui", agente / "node_modules" / "@earendil-works" / "pi-tui"):
            if (agente / "dist").is_dir() and (tui / "dist").is_dir():
                return {"agente": agente, "tui": tui}
    return None
