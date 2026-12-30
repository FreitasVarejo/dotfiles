"""Um `pi` de verdade contra um provedor falso em 127.0.0.1: os testes veem o que ele mandaria a um modelo e
respondem no lugar dele. Nenhum modelo é chamado e nada sai da máquina.

O `pi` roda no ambiente de `test_pi_pasta_comum.isolated_env`: HOME, PI_CODING_AGENT_DIR, TMPDIR e cwd
temporários, sem credencial. Sem um `pi` no PATH os testes que usam esta classe são pulados."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.dont_write_bytecode = True
from test_pi_pasta_comum import isolated_env, skip_reason

PKG = Path(__file__).resolve().parents[1]


def pedaco(delta, fim=None):
    data = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m",
            "choices": [{"index": 0, "delta": delta, "finish_reason": fim}]}
    if fim:
        data["usage"] = {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200}
    return "data: %s\n\n" % json.dumps(data)


def resposta(item):
    """`item`: um texto, ou (ferramenta, argumentos) para o modelo falso chamar, ou uma lista deles na mesma
    resposta."""
    if isinstance(item, str):
        return pedaco({"role": "assistant", "content": item}) + pedaco({}, "stop")
    calls = [{"index": index, "id": "chamada_%d" % abs(hash((name, json.dumps(args)))), "type": "function",
              "function": {"name": name, "arguments": json.dumps(args)}}
             for index, (name, args) in enumerate(item if isinstance(item, list) else [item])]
    return pedaco({"role": "assistant", "tool_calls": calls}) + pedaco({}, "tool_calls")


class Provedor:
    """Responde, na ordem, o que está em `respostas`; acabou, responde "ok". Guarda cada pedido.

    Com mais de um `pi` pedindo ao mesmo tempo (um subagente), `escolhe(pedido)` diz o que cada um recebe."""

    def __init__(self):
        self.pedidos, self.respostas, self.escolhe = [], [], None
        provedor = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                pedido = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                provedor.pedidos.append(pedido)
                if provedor.escolhe:
                    item = provedor.escolhe(pedido)
                else:
                    item = provedor.respostas.pop(0) if provedor.respostas else "ok"
                corpo = resposta(item) + "data: [DONE]\n\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(corpo.encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/v1" % self.server.server_address[1]

    def fecha(self):
        self.server.shutdown()
        self.server.server_close()


def textos(mensagens, *papeis):
    """O texto das mensagens desses papéis, junto."""
    out = []
    for msg in mensagens:
        if msg["role"] not in papeis:
            continue
        content = msg.get("content")
        if isinstance(content, str):
            out.append(content)
        else:
            out += [part.get("text", "") for part in content or []]
    return "\n".join(out)


class PiFalso(unittest.TestCase):
    """HOME com um projeto e o `pi` real com as `extensoes` do repo ligadas por symlink, como o setup liga."""

    extensoes = ()

    def setUp(self):
        path_env = os.environ.get("PATH", "")
        reason = skip_reason(path_env)
        if reason:
            self.skipTest(reason)
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-falso-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = isolated_env(self.tmp, path_env)
        self.home, self.agent = self.tmp / "home", self.tmp / "agent"
        self.provedor = Provedor()
        self.addCleanup(self.provedor.fecha)
        (self.agent / "extensions").mkdir()
        for name in self.extensoes:
            (self.agent / "extensions" / name).symlink_to(PKG / "pi" / "extensions" / name)
        self.grava(self.agent / "models.json", json.dumps({"providers": {"falso": {
            "baseUrl": self.provedor.url, "apiKey": "nada", "api": "openai-completions", "models": [{"id": "m"}]}}}))
        self.proj = self.home / "proj"
        self.grava("proj/.git/HEAD", "ref: refs/heads/main\n")

    def grava(self, rel, text):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
        return path

    def pi(self, *args, cwd=None):
        done = subprocess.run(["pi", "--provider", "falso", "--model", "m", *args], capture_output=True, text=True,
                              env=self.env, cwd=str(cwd or self.proj), stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def rpc(self, cwd=None):
        """O `pi` em modo RPC, para conversar um comando de cada vez: ele atende os pedidos em paralelo."""
        rpc = Rpc(["pi", "--mode", "rpc", "--no-session", "--provider", "falso", "--model", "m"], self.env,
                  str(cwd or self.proj))
        self.addCleanup(rpc.fecha)
        return rpc


class Rpc:
    def __init__(self, argv, env, cwd):
        self.proc = subprocess.Popen(argv, env=env, cwd=cwd, text=True, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.linhas, self.ids = [], 0
        # Um `pi` que parou de responder é morto, e a leitura abaixo termina.
        self.prazo = threading.Timer(90, self.proc.kill)
        self.prazo.start()

    def manda(self, tipo, **campos):
        self.ids += 1
        self.proc.stdin.write(json.dumps({"id": str(self.ids), "type": tipo, **campos}) + "\n")
        self.proc.stdin.flush()

    def pede(self, tipo, **campos):
        """Manda o comando e lê até a resposta dele; devolve a resposta e o que veio antes dela."""
        self.manda(tipo, **campos)
        antes = []
        for line in self.proc.stdout:
            data = json.loads(line)
            if data.get("type") == "response" and data.get("id") == str(self.ids):
                return data, antes
            antes.append(data)
        raise AssertionError("o pi saiu sem responder a %s: %s" % (tipo, antes[-3:]))

    def conversa(self, message, responde):
        """Manda o prompt e lê até o `pi` assentar, respondendo cada diálogo com `responde(pedido)` (a chave
        `confirmed`, `value` ou `cancelled` do protocolo). Devolve os diálogos que apareceram."""
        self.manda("prompt", message=message)
        dialogos = []
        for line in self.proc.stdout:
            data = json.loads(line)
            if data.get("type") == "extension_ui_request" and data.get("method") in ("confirm", "select", "input"):
                dialogos.append(data)
                answer = {"type": "extension_ui_response", "id": data["id"], **responde(data)}
                self.proc.stdin.write(json.dumps(answer) + "\n")
                self.proc.stdin.flush()
            elif data.get("type") == "agent_settled":
                return dialogos
        raise AssertionError("o pi saiu no meio da conversa, depois de %s" % dialogos)

    def fecha(self):
        self.prazo.cancel()
        self.proc.kill()
        self.proc.communicate()
