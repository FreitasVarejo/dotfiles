#!/usr/bin/env python3
"""Um `pi` falso em modo RPC, para o teste da central de subagentes: fala o protocolo de docs/rpc.md e faz o que a
mensagem mandar, sem modelo. Anota em `$PI_RPC_FALSO` um arquivo por processo (`<pid>.json`, com os argumentos) e
cada mensagem recebida em `<sessão>.jsonl`.

    pergunta          abre um `confirm` e responde com o que veio
    espera:<arquivo>  só responde quando o arquivo existir (e junta o que chegou no meio)
    filho:<arquivo>   abre um `sleep` em grupo próprio, grava o pid dele e nunca assenta
    solto:<arquivo>   o mesmo, com um `sleep` que se solta do pai
    teimoso           ignora o SIGTERM e o fim do stdin
    morre             sai no meio da rodada
    falha             a resposta do modelo é um erro
    qualquer outra    responde `eco: <mensagens>`
"""

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time

LOG = os.environ["PI_RPC_FALSO"]
SESSAO = sys.argv[sys.argv.index("--session-id") + 1]
trava = threading.Lock()
respostas, mensagens = queue.Queue(), queue.Queue()
ocupado = threading.Event()
teimoso = False


def sai(registro):
    with trava:
        sys.stdout.write(json.dumps(registro) + "\n")
        sys.stdout.flush()


def fala(texto, **extra):
    usage = {"input": 100, "output": 20, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 120, "cost": {"total": 0}}
    sai({"type": "message_end", "message": dict({"role": "assistant", "provider": "falso", "model": "m",
                                                 "usage": usage,
                                                 "content": [{"type": "text", "text": texto}]}, **extra)})


def dorme_para_sempre():
    while True:
        time.sleep(60)


def rodada(primeira):
    global teimoso
    sai({"type": "agent_start"})
    ditas = [primeira]
    comando, _, resto = primeira.partition(":")
    if comando == "pergunta":
        sai({"type": "extension_ui_request", "id": "u1", "method": "confirm", "title": "Aprovar bash?",
             "message": "git push"})
        resposta = respostas.get()
        fala("resposta: " + json.dumps({k: v for k, v in resposta.items() if k not in ("type", "id")}))
    elif comando in ("filho", "solto"):
        if comando == "filho":
            pid = subprocess.Popen(["sleep", "300"], start_new_session=True).pid
        else:
            pid = int(subprocess.run(["sh", "-c", "sleep 300 >/dev/null 2>&1 & echo $!"], capture_output=True,
                                     text=True, start_new_session=True).stdout)
        with open(resto + ".tmp", "w") as fh:
            fh.write(str(pid))
        os.replace(resto + ".tmp", resto)
        dorme_para_sempre()
    elif comando == "teimoso":
        signal.pthread_kill(threading.main_thread().ident, signal.SIGUSR1)
        teimoso = True
        dorme_para_sempre()
    elif comando == "morre":
        print("estourou a memória", file=sys.stderr, flush=True)
        os._exit(3)
    elif comando == "falha":
        fala("", stopReason="error", errorMessage="sem cota")
    else:
        if comando == "espera":
            while not os.path.exists(resto):
                time.sleep(0.02)
        while not mensagens.empty():
            ditas.append(mensagens.get())
        fala("eco: " + " + ".join(ditas))
    ocupado.clear()
    sai({"type": "agent_settled", "aborted": False})


with open(os.path.join(LOG, "%d.json" % os.getpid()), "w") as fh:
    json.dump({"argv": sys.argv[1:], "sessao": SESSAO, "pai": os.environ.get("PI_SUBAGENTE_DE"),
               "id": os.environ.get("PI_SUBAGENTE_ID")}, fh)
signal.signal(signal.SIGUSR1, lambda *_: signal.signal(signal.SIGTERM, signal.SIG_IGN))

for linha in sys.stdin:
    pedido = json.loads(linha)
    if pedido["type"] == "extension_ui_response":
        respostas.put(pedido)
        continue
    anda = not ocupado.is_set()
    sai({"id": pedido["id"], "type": "response", "command": "prompt", "success": True,
         "data": {"disposition": "started" if anda else "queued"}})
    if anda:
        ocupado.set()
        threading.Thread(target=rodada, args=(pedido["message"],), daemon=True).start()
    else:
        mensagens.put(pedido["message"])
    # Por último: quem lê este arquivo sabe que a mensagem já está na rodada.
    with open(os.path.join(LOG, SESSAO + ".jsonl"), "a") as fh:
        fh.write(json.dumps({"pid": os.getpid(), "mensagem": pedido["message"]}) + "\n")
if teimoso:
    dorme_para_sempre()
