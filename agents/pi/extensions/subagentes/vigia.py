#!/usr/bin/env python3
"""Vigia de um subagente, ou de um `bash` em segundo plano (`extensions/segundo-plano/`): roda o comando dele e não
deixa processo para trás, nem quando o pi que o lançou morre sem aviso.

    vigia.py <prazo em segundos> <pasta> -- <comando...>

O stdin, o stdout e o stderr são do comando. O descritor 3 é a linha de vida: quem lança segura a outra ponta, e o
kernel a fecha quando ele morre, do jeito que for. O comando se encerra quando:

- a linha de vida fecha: quem lançou morreu, e a `<pasta>` (as sessões dos subagentes, as saídas do `bash`) é
  apagada;
- chega SIGTERM, SIGHUP ou SIGINT: quem lançou quer este comando fora;
- o próprio comando sai.

Encerrar é mandar SIGTERM ao comando, que no pi mata o que o `bash` abriu, esperar o prazo e mandar SIGKILL em tudo o
que descende daqui. O vigia é o `subreaper` dos descendentes (Linux): o neto que se solta do pai volta para cá, e é
por isso que nenhum escapa. Sai com o código do comando, ou com 128 mais o sinal que o matou.
"""

import ctypes
import os
import select
import shutil
import signal
import subprocess
import sys
import time

LINHA_DE_VIDA = 3
PR_SET_CHILD_SUBREAPER = 36
PASSO = 0.1


def descendentes(raiz):
    """Os pids que descendem de `raiz`, lidos do /proc."""
    filhos = {}
    try:
        nomes = os.listdir("/proc")
    except OSError:
        return []
    for nome in nomes:
        if not nome.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % nome, "rb") as fh:
                pai = int(fh.read().rsplit(b")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        filhos.setdefault(pai, []).append(int(nome))
    achados, pilha = [], [raiz]
    while pilha:
        for filho in filhos.get(pilha.pop(), []):
            achados.append(filho)
            pilha.append(filho)
    return achados


def colhe(comando, codigo):
    """Recolhe os filhos que já saíram; devolve o código do `comando`, quando é um deles."""
    while True:
        try:
            pid, status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return codigo
        if pid == 0:
            return codigo
        if pid == comando:
            codigo = os.waitstatus_to_exitcode(status)


def orfao(espera):
    """A linha de vida fechou: espera até `espera` segundos por isso."""
    try:
        prontos, _, _ = select.select([LINHA_DE_VIDA], [], [], espera)
        return bool(prontos) and os.read(LINHA_DE_VIDA, 64) == b""
    except (OSError, ValueError):
        time.sleep(espera)
        return False


def main(argv):
    if len(argv) < 4 or argv[2] != "--":
        print("uso: vigia.py <prazo> <pasta> -- <comando...>", file=sys.stderr)
        return 2
    prazo, pasta, comando = float(argv[0]), argv[1], argv[3:]
    pedido = []
    for sinal in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sinal, lambda numero, _quadro: pedido.append(numero))
    try:
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    except (OSError, AttributeError):
        pass  # sem prctl, o neto solto escapa; o comando em si não
    proc = subprocess.Popen(comando)
    nulo = os.open(os.devnull, os.O_RDWR)
    os.dup2(nulo, 0)
    os.dup2(nulo, 1)

    codigo, sozinho = None, False
    while codigo is None and not pedido and not sozinho:
        sozinho = orfao(PASSO)
        codigo = colhe(proc.pid, codigo)

    if codigo is None:
        try:
            os.kill(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        limite = time.monotonic() + prazo
        while codigo is None and time.monotonic() < limite:
            time.sleep(PASSO / 2)
            codigo = colhe(proc.pid, codigo)

    # O que sobrou morre já; cada volta pega o que nasceu enquanto a anterior matava.
    for _ in range(50):
        vivos = descendentes(os.getpid())
        if not vivos:
            break
        for pid in vivos:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(PASSO / 5)
        codigo = colhe(proc.pid, codigo)

    # Quem morre costuma fechar o stdin antes: a linha de vida se confere de novo na saída.
    if sozinho or (not pedido and orfao(PASSO)):
        shutil.rmtree(pasta, ignore_errors=True)
    if codigo is None:
        return 1
    return codigo if codigo >= 0 else 128 - codigo


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
