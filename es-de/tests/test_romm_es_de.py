#!/usr/bin/python3 -I
"""Testes do romm-es-de com RomM falso e zenity falso. Todo jogo, código e save é inventado.

    python3 -I -m unittest discover -s es-de/tests

PROGRAMA troca o romm-es-de testado. ROMM_TESTE_GCI_REAL, o caminho de um .gci de verdade
(com o nome que o Dolphin deu), liga o teste que confere a volta dele.
"""
import glob
import hashlib
import io
import itertools
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

AQUI = os.path.dirname(os.path.abspath(__file__))
DO_PACOTE = os.path.join(os.path.dirname(AQUI), ".local", "bin")
PROGRAMA = os.environ.get("PROGRAMA", os.path.join(DO_PACOTE, "romm-es-de"))
TELA_CHEIA = os.path.join(DO_PACOTE, "jogo-tela-cheia")
TOKEN = "rmm_SEGREDO_SEGREDO"  # falso
# inventados, no formato que o programa lê: 6 caracteres no disco, 16 hex no Switch
CODIGO = "TSTE00"
TITULO_ID = "01FFFFFFFFFFE000"
OUTRO_ID = "01FFFFFF00010000"
NOME = 'Jogo "Legal" & Cia\'s (USA) \\n.iso'

# zenity falso: registra argumentos, pid e o que chegou no stdin
ZENITY_FALSO = r'''#!/usr/bin/python3
import json, os, sys, time
log = open(os.environ["ZLOG"], "a", buffering=1)
log.write(json.dumps({"pid": os.getpid(), "args": sys.argv[1:], "gdk": os.environ.get("GDK_BACKEND")}) + "\n")
modo = os.environ.get("ZMODO", "normal")
if "--question" in sys.argv:
    botoes = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--extra-button=")]
    resposta = os.environ.get("ZRESPOSTA", "esc")
    if resposta in ("0", "1"):
        print(botoes[int(resposta)]); sys.exit(1)
    if resposta == "surdo":
        time.sleep(30)
    sys.exit({"esc": 1, "tempo": 5, "quebrado": 127, "ok": 0, "surdo": 0}[resposta])
if "--progress" not in sys.argv:
    sys.exit(0)
if modo == "cancela":
    time.sleep(1.0); sys.exit(1)
if modo == "quebra":
    sys.exit(127)
if modo == "sem-tela":  # como o zenity de verdade sem servidor gráfico
    print("Gtk-WARNING **: Failed to open display", file=sys.stderr); sys.exit(1)
if modo == "surdo":
    time.sleep(30); sys.exit(0)
for linha in sys.stdin:
    log.write(json.dumps({"linha": linha.rstrip("\n")}) + "\n")
    if linha.strip() == "100":
        sys.exit(0)
time.sleep(30)
'''

NOTIFY_FALSO = r'''#!/usr/bin/python3
import json, os, sys
with open(os.environ["NLOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
'''

GRAVA = 'import json,sys; open(sys.argv[1],"a").write(json.dumps(sys.argv[2:])+"\\n")'


def md5(dados):
    return hashlib.md5(dados).hexdigest()


def hash_do_romm(dados):
    """Como o content_hash do RomM."""
    if not dados.startswith(b"PK"):
        return md5(dados)
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        return md5("\n".join(f"{n}:{md5(z.read(n))}" for n in sorted(z.namelist())
                             if not n.endswith("/")).encode())


PLATAFORMAS = {"switch": 20, "wii": 21}  # além do GameCube (19)


class Romm(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def responde(self, status, corpo=b"", cabecalhos=None):
        self.send_response(status)
        for k, v in (cabecalhos or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        e = self.server.estado
        u = urlsplit(self.path)
        e["pedidos"].append({"path": self.path, "range": self.headers.get("Range"),
                             "auth": self.headers.get("Authorization")})
        if e.get("redireciona"):
            return self.responde(302, cabecalhos={"Location": e["redireciona"] + self.path})
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self.responde(403)
        m = re.fullmatch(r"/api/saves/(\d+)/content", u.path)
        if m:
            save = next(s for s in e["saves"] if s["id"] == int(m[1]))
            aparelho = parse_qs(u.query)["device_id"][0]
            e["sincronizados"][aparelho, save["rom_id"]] = save["id"]
            if "ao_baixar" in e:  # algo acontece neste notebook no meio da sincronização
                e["ao_baixar"]()
            return self.responde(e.get("baixa_status", 200), e.get("baixa_corpo", save["dados"]))
        if u.path == "/api/platforms":
            plataformas = [{"id": 19, "slug": "ngc"}]
            plataformas += [{"id": PLATAFORMAS[s], "slug": s} for s in e.get("outros", {})]
            return self.responde(200, json.dumps(plataformas).encode())
        if u.path == "/api/roms":
            q = parse_qs(u.query)
            listas = {"19": e["roms"]}
            listas.update({str(PLATAFORMAS[s]): r for s, r in e.get("outros", {}).items()})
            assert q["with_files"] == ["true"]
            [pid] = q["platform_ids"]
            roms = listas[pid]
            lim, off = int(q["limit"][0]), int(q["offset"][0])
            itens = roms[off:off + lim]
            if off and e.get("falha_pagina2"):
                return self.responde(500)
            total = e.get("total", len(roms))
            return self.responde(200, json.dumps({"items": itens, "total": total}).encode())
        m = re.fullmatch(r"/api/roms/(\d+)/content/([^/]+)", u.path)
        if not m:
            return self.responde(404)
        ident = int(parse_qs(u.query)["file_ids"][0])
        dados = e["conteudo"].get(ident)
        if dados is None:
            return self.responde(404)
        assert unquote(m[2]) == e["nomes"][ident], (unquote(m[2]), e["nomes"][ident])
        faixa = self.headers.get("Range")
        inicio, status, cab = 0, 200, {}
        if faixa and e.get("sempre416"):
            return self.responde(416)
        if faixa and not e.get("sem_range"):
            inicio = int(re.fullmatch(r"bytes=(\d+)-", faixa)[1])
            status = 206
            cab["Content-Range"] = f"bytes {inicio}-{len(dados) - 1}/{len(dados)}"
        corpo = dados[inicio:]
        self.send_response(status)
        for k, v in cab.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        if e.get("corta"):
            corpo = corpo[:e["corta"]]
        passo = 64 * 1024
        try:
            for i in range(0, len(corpo), passo):
                self.wfile.write(corpo[i:i + passo])
                self.wfile.flush()
                if e.get("lento"):
                    time.sleep(e["lento"])
        except OSError:
            pass


    # as rotas de save, no que o programa usa; as regras são as de endpoints/{sync,saves}
    def do_POST(self):
        e = self.server.estado
        u = urlsplit(self.path)
        corpo = self.rfile.read(int(self.headers["Content-Length"]))
        e["pedidos"].append({"path": self.path, "metodo": "POST",
                             "auth": self.headers.get("Authorization")})
        if self.headers.get("Authorization") != f"Bearer {TOKEN}" or e.get("sem_permissao"):
            return self.responde(403)
        if u.path == "/api/devices":
            pedido = json.loads(corpo)
            assert pedido["client"] == "romm-es-de" and pedido["allow_existing"] is True
            assert pedido["name"] == "notebook" and pedido["hostname"]
            aparelho = f"aparelho-{len(e['aparelhos']) + 1}"
            e["aparelhos"].add(aparelho)
            return self.responde(201, json.dumps({"device_id": aparelho}).encode())
        if u.path == "/api/sync/negotiate":
            return self.negocia(e, json.loads(corpo))
        assert u.path == "/api/saves", u.path
        return self.recebe_save(e, parse_qs(u.query), corpo)

    def atual(self, e, rom_id):
        saves = [s for s in e["saves"] if s["rom_id"] == rom_id]
        return saves[-1] if saves else None

    def negocia(self, e, pedido):
        e.setdefault("negociacoes", []).append(pedido)
        if e.get("negocia_status"):
            return self.responde(e["negocia_status"], b"nada feito")
        if pedido["device_id"] not in e["aparelhos"]:
            return self.responde(404)
        if "negocia_corpo" in e:
            return self.responde(200, e["negocia_corpo"])
        assert pedido["restore_unlisted"] is True
        [rom_id] = pedido["rom_ids"]
        save = self.atual(e, rom_id)
        ops = []
        if save:
            soma = hash_do_romm(save["dados"])
            meu = pedido["saves"][0]["content_hash"] if pedido["saves"] else None
            if meu == soma:
                e["sincronizados"][pedido["device_id"], rom_id] = save["id"]
            # "action" contrário de propósito: o programa não pode segui-lo
            ops = [{"action": "upload", "rom_id": rom_id, "save_id": save["id"],
                    "slot": "autosave", "file_name": "x.gci", "reason": "teste",
                    "server_content_hash": soma,
                    "server_updated_at": "2020-03-04T12:00:00+00:00"}]
        elif pedido["saves"]:
            ops = [{"action": "upload", "rom_id": rom_id, "save_id": None, "slot": "autosave",
                    "file_name": "x.gci", "reason": "teste", "server_content_hash": None}]
        self.responde(200, json.dumps({"session_id": 1, "operations": ops}).encode())

    def recebe_save(self, e, q, corpo):
        q = {k: v[0] for k, v in q.items()}
        assert q["slot"] == "autosave" and "emulator" not in q and "autocleanup" not in q
        divisa = self.headers["Content-Type"].split("boundary=")[1].encode()
        cabecalho, resto = corpo.split(b"\r\n\r\n", 1)
        assert cabecalho.startswith(b"--" + divisa) and b'name="saveFile"' in cabecalho
        dados = resto.rsplit(b"\r\n--" + divisa + b"--", 1)[0]
        nome = re.search(rb'filename="([^"]*)"', cabecalho)[1].decode()
        rom_id, aparelho = int(q["rom_id"]), q["device_id"]
        e["envios"].append({**q, "nome": nome, "dados": dados})
        if e.get("envia_status"):
            return self.responde(e["envia_status"])
        atual = self.atual(e, rom_id)
        if (q["overwrite"] == "false" and atual
                and e["sincronizados"].get((aparelho, rom_id)) != atual["id"]):
            return self.responde(409)
        if "hash_do_envio" in e:  # o que chegou lá não é o que saiu daqui
            return self.responde(200, json.dumps({"content_hash": e["hash_do_envio"]}).encode())
        save = guarda_no_servidor(e, rom_id, dados)
        e["sincronizados"][aparelho, rom_id] = save["id"]
        soma = hash_do_romm(dados)
        self.responde(200, json.dumps({"id": save["id"], "content_hash": soma}).encode())


def guarda_no_servidor(e, rom_id, dados):
    save = {"id": len(e["saves"]) + 1, "rom_id": rom_id, "dados": dados}
    e["saves"].append(save)
    return save


def sobe(estado):
    s = ThreadingHTTPServer(("127.0.0.1", 0), Romm)
    s.daemon_threads = True
    s.handle_error = lambda *a: None
    s.estado = estado
    threading.Thread(target=s.serve_forever, args=(0.05,), daemon=True).start()
    return s


def rom(rom_id, nome, dados=b"x", **extra):
    arq = {"id": rom_id + 1000, "file_name": nome, "file_size_bytes": len(dados),
           "sha1_hash": hashlib.sha1(dados).hexdigest(), "missing_from_fs": False}
    return {"id": rom_id, "fs_name": nome, "missing_from_fs": False, "files": [arq], **extra}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="romm-es-de-")
        self.gc = os.path.join(self.tmp, "ROMs", "gc")
        os.makedirs(self.gc)
        os.makedirs(os.path.join(self.tmp, "bin"))
        falso = os.path.join(self.tmp, "bin", "zenity")
        with open(falso, "w") as f:
            f.write(ZENITY_FALSO)
        os.chmod(falso, 0o755)
        # notify-send falso, e um HOME que não é o do dono
        aviso = os.path.join(self.tmp, "bin", "notify-send")
        with open(aviso, "w") as f:
            f.write(NOTIFY_FALSO)
        os.chmod(aviso, 0o755)
        casa = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(casa, ".local", "bin"))
        os.symlink(TELA_CHEIA, os.path.join(casa, ".local", "bin", "jogo-tela-cheia"))
        self.nlog = os.path.join(self.tmp, "notify.log")
        self.dados_do_programa = os.path.join(self.tmp, "estado")
        self.cartoes = os.path.join(self.tmp, "GC")
        self.switch = os.path.join(self.tmp, "Jogos", "switch1")
        self.wii = os.path.join(self.tmp, "Jogos", "wii")
        self.ryujinx = os.path.join(self.tmp, "ryujinx-save")
        os.makedirs(self.switch)
        os.makedirs(self.wii)
        self.zlog = os.path.join(self.tmp, "zenity.log")
        self.saida = os.path.join(self.tmp, "argv.log")
        self.token = os.path.join(self.tmp, "token")
        self.grava_token(TOKEN + "\n")
        self.estado = {"roms": [], "conteudo": {}, "nomes": {}, "pedidos": [],
                       "saves": [], "sincronizados": {}, "aparelhos": set(), "envios": []}
        self.srv = sobe(self.estado)
        self.env = {
            "PATH": os.path.join(self.tmp, "bin") + ":/usr/bin",
            "HOME": casa,
            "ROMM_ESTADO_DIR": self.dados_do_programa,
            "ROMM_DOLPHIN_GC": self.cartoes,
            "ROMM_SWITCH_DIR": self.switch,
            "ROMM_WII_DIR": self.wii,
            "ROMM_RYUJINX_SAVES": self.ryujinx,
            "NLOG": self.nlog,
            "LANG": "pt_BR.UTF-8",
            "DISPLAY": ":987",  # não existe: nada aparece na tela
            "ZLOG": self.zlog,
            "ROMM_URL": f"http://127.0.0.1:{self.srv.server_port}",
            "ROMM_TOKEN_FILE": self.token,
            "ROMM_ROMS_DIR": os.path.join(self.tmp, "ROMs"),
            "ROMM_CONFIG_FILE": os.path.join(self.tmp, "romm-es-de.json"),
        }
        self.grava_config(self.config())

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        time.sleep(0.05)
        vivos = [p for p in self.pids_zenity() if self.vivo(p)]
        shutil.rmtree(self.tmp)
        self.assertEqual(vivos, [], "zenity órfão")

    # apoio
    def config(self, **troca):
        """A config que vale nos testes; chave com None sai do arquivo."""
        chaves = {"url": self.env["ROMM_URL"], "roms": self.env["ROMM_ROMS_DIR"],
                  "switch": self.switch, "wii": self.wii, "saves_gamecube": [CODIGO],
                  "saves_switch": [TITULO_ID], **troca}
        return {k: v for k, v in chaves.items() if v is not None}

    def grava_config(self, conteudo, caminho=None):
        """Objeto vira JSON; texto e bytes vão como estão."""
        if not isinstance(conteudo, (str, bytes)):
            conteudo = json.dumps(conteudo)
        caminho = caminho or self.env["ROMM_CONFIG_FILE"]
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        with open(caminho, "wb") as f:
            f.write(conteudo.encode() if isinstance(conteudo, str) else conteudo)

    def grava_token(self, texto, modo=0o600):
        with open(self.token, "w") as f:
            f.write(texto)
        os.chmod(self.token, modo)

    def caminho(self, nome):
        return os.path.join(self.gc, nome)

    def le(self, nome):
        with open(self.caminho(nome), "rb") as f:
            return f.read()

    def escreve(self, nome, dados):
        with open(self.caminho(nome), "wb") as f:
            f.write(dados)

    def jogo(self, rom_id, nome, dados):
        r = rom(rom_id, nome, dados)
        self.estado["roms"].append(r)
        self.estado["conteudo"][rom_id + 1000] = dados
        self.estado["nomes"][rom_id + 1000] = nome
        return r

    def roda(self, *args, **env):
        return subprocess.run([PROGRAMA, *args], env={**self.env, **env}, capture_output=True,
                              text=True, timeout=30)

    def atualiza(self, ok=True, **env):
        p = self.roda("atualiza", **env)
        (self.assertEqual if ok else self.assertNotEqual)(p.returncode, 0, p.stdout + p.stderr)
        self.sem_token(p)
        return p

    def cmd(self, nome):
        return ["abre", sys.executable, "-I", "-c", GRAVA, self.saida,
                "um argumento com espaço", 'aspas " e \'', self.caminho(nome)]

    def abre(self, nome, **env):
        p = self.roda(*self.cmd(nome), **env)
        self.sem_token(p)
        return p

    def sem_token(self, p):
        log = json.dumps([self.zenity(), self.notificacoes()])
        for texto in (p.stdout, p.stderr, log):
            self.assertNotIn("SEGREDO", texto)
        for raiz, _, nomes in os.walk(self.dados_do_programa):
            for nome in nomes:
                with open(os.path.join(raiz, nome), "rb") as f:
                    self.assertNotIn(b"SEGREDO", f.read(), nome)

    def rodou(self):
        if not os.path.exists(self.saida):
            return []
        with open(self.saida) as f:
            return [json.loads(linha) for linha in f]

    def zenity(self):
        if not os.path.exists(self.zlog):
            return []
        with open(self.zlog) as f:
            return [json.loads(linha) for linha in f]

    def notificacoes(self):
        if not os.path.exists(self.nlog):
            return []
        with open(self.nlog) as f:
            return [json.loads(linha) for linha in f]

    def pids_zenity(self):
        return [z["pid"] for z in self.zenity() if "pid" in z]

    def vivo(self, pid):
        try:
            with open(f"/proc/{pid}/stat") as f:
                return f.read().rsplit(")", 1)[1].split()[0] != "Z"
        except FileNotFoundError:
            return False

    def erros_na_janela(self):
        return [next(a for a in z["args"] if a.startswith("--text=")) for z in self.zenity()
                if "args" in z and "--error" in z["args"]]

    def pedidos_de_conteudo(self):
        return [p for p in self.estado["pedidos"] if "/content/" in p["path"]]

    def foto(self):
        return {n: self.le(n) for n in os.listdir(self.gc)}


DADOS = os.urandom(2 * 1024 * 1024 + 7)


class Atualiza(Base):
    def test_cria_marcador_e_repete_sem_mudar(self):
        self.jogo(1, NOME, DADOS)
        p = self.atualiza()
        self.assertIn("criado", p.stdout)
        bruto = self.le(NOME)
        self.assertTrue(bruto.startswith(b'{"romm-es-de":'))
        self.assertLess(len(bruto), 8192)
        m = json.loads(bruto)
        self.assertEqual((m["rom_id"], m["arquivo_id"], m["nome"], m["tamanho"], m["sha1"]),
                         (1, 1001, NOME, len(DADOS), hashlib.sha1(DADOS).hexdigest()))
        self.assertEqual(self.atualiza().stdout, "")
        self.assertEqual(os.listdir(self.gc), [NOME])

    def test_paginacao(self):
        self.estado["roms"] = [rom(i, f"jogo {i:03}.ISO") for i in range(1, 236)]
        self.atualiza()
        self.assertEqual(len(os.listdir(self.gc)), 235)
        self.assertEqual(len([p for p in self.estado["pedidos"] if "/api/roms?" in p["path"]]), 3)

    def test_nao_sobrescreve_arquivo_real(self):
        for nome, dados in (("real.iso", b"disco de verdade"), ("vazio.iso", b""),
                            ("grande.iso", b'{"romm-es-de": 1' + b" " * 9000),
                            ("torto.iso", b'{"romm-es-de": nada')):
            self.escreve(nome, dados)
            self.estado["roms"].append(rom(len(self.estado["roms"]) + 1, nome))
        antes = self.foto()
        self.atualiza()
        self.assertEqual(self.foto(), antes)
        self.estado["roms"] = []
        self.atualiza()
        self.assertEqual(self.foto(), antes)

    def test_pula_multiarquivo_ausente_e_extensao(self):
        dois = rom(1, "dois.iso")
        dois["files"] *= 2
        sumido = rom(2, "sumido.iso")
        sumido["files"][0]["missing_from_fs"] = True
        self.estado["roms"] = [dois, sumido, rom(3, "leia.txt"), rom(4, "bom.rvz")]
        p = self.atualiza()
        self.assertEqual(os.listdir(self.gc), ["bom.rvz"])
        self.assertEqual(p.stdout.count("pulado:"), 3, p.stdout)

    def test_nome_malicioso(self):
        nomes = ["../fora.iso", "sub/dentro.iso", ".oculto.iso", "", "nulo\0.iso",
                 "/etc/abs.iso", "a" * 300 + ".iso", "link.iso", "\udcff.iso", "\ud800.iso"]
        os.symlink(os.path.join(self.tmp, "alvo.iso"), self.caminho("link.iso"))
        self.estado["roms"] = [rom(i, n) for i, n in enumerate(nomes, 1)]
        p = self.atualiza()
        self.assertEqual(os.listdir(self.gc), ["link.iso"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "alvo.iso")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "ROMs", "fora.iso")))
        self.assertEqual(p.stdout.count("pulado:"), len(nomes), p.stdout)

    def test_orfao_so_com_lista_completa(self):
        self.estado["roms"] = [rom(1, "a.iso"), rom(2, "b.iso")]
        self.atualiza()
        self.estado["roms"] = [rom(1, "a.iso")]
        self.estado["total"] = 2  # o servidor diz que são dois e só manda um
        self.atualiza(ok=False)
        self.assertEqual(sorted(os.listdir(self.gc)), ["a.iso", "b.iso"])
        self.estado["roms"] = [rom(i, f"{i}.iso") for i in range(10, 160)]
        del self.estado["total"]
        self.estado["falha_pagina2"] = True
        antes = self.foto()
        self.atualiza(ok=False)
        self.assertEqual(self.foto(), antes)
        del self.estado["falha_pagina2"]
        self.estado["roms"] = [rom(1, "a.iso")]
        self.assertIn("removido: b.iso", self.atualiza().stdout)
        self.assertEqual(os.listdir(self.gc), ["a.iso"])

    def test_atualiza_marcador_velho_renomeado_e_parte(self):
        self.estado["roms"] = [rom(1, "a.iso", b"v1"), rom(2, "b.iso")]
        self.atualiza()
        self.escreve(".a.iso.part", b"resto da v1")
        self.estado["roms"] = [rom(1, "a.iso", b"versao 2"), rom(2, "b (Rev 1).iso")]
        self.atualiza()
        self.assertEqual(sorted(os.listdir(self.gc)), ["a.iso", "b (Rev 1).iso"])
        self.assertEqual(json.loads(self.le("a.iso"))["tamanho"], 8)

    def test_token_errado_servidor_fora_mudo_e_pasta_ausente(self):
        self.estado["roms"] = [rom(1, "a.iso")]
        self.atualiza()
        self.estado["roms"] = [rom(2, "b.iso")]
        antes = self.foto()
        self.grava_token("rmm_SEGREDO_errado")
        self.assertIn("recusou o token", self.atualiza(ok=False).stderr)
        self.grava_token("rmm_SEGREDO\noutra linha")
        self.assertIn("mais que o token", self.atualiza(ok=False).stderr)
        os.unlink(self.token)
        self.assertIn("Falta o token", self.atualiza(ok=False).stderr)
        self.grava_token(TOKEN, 0o644)
        self.assertIn("chmod 600", self.roda("atualiza", ROMM_URL="http://127.0.0.1:1").stderr)
        self.grava_token(TOKEN)
        p = self.atualiza(ok=False, ROMM_URL="http://127.0.0.1:1")
        self.assertIn("Tailscale", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(self.foto(), antes)
        with socket.create_server(("127.0.0.1", 0)) as mudo:  # aceita e não responde
            inicio = time.monotonic()
            self.atualiza(ok=False, ROMM_URL=f"http://127.0.0.1:{mudo.getsockname()[1]}")
            self.assertLess(time.monotonic() - inicio, 7)
        self.assertEqual(self.foto(), antes)
        indice = os.path.join(self.dados_do_programa, "indice.json")
        with open(indice, "rb") as f:
            entradas = f.read()
        p = self.atualiza(ok=False, ROMM_ROMS_DIR=os.path.join(self.tmp, "nao-montado"))
        self.assertIn("não existe", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(p.returncode, 1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "nao-montado")))
        with open(indice, "rb") as f:  # as entradas da pasta que sumiu ficam
            self.assertEqual(f.read(), entradas)

    def test_redirecionamento_nao_leva_o_token(self):
        outro = {"pedidos": [], "roms": []}
        s = sobe(outro)
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.estado["redireciona"] = f"http://127.0.0.1:{s.server_port}"
        self.assertIn("redirecionamento", self.atualiza(ok=False).stderr)
        self.assertEqual(outro["pedidos"], [])


class Abre(Base):
    def prepara(self, nome=NOME, dados=DADOS):
        self.jogo(1, nome, dados)
        self.atualiza()
        self.estado["pedidos"].clear()
        return self.le(nome)

    def conferido(self, p, nome=NOME, dados=DADOS):
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.le(nome), dados)
        self.assertEqual(os.listdir(self.gc), [nome])
        self.assertEqual(self.rodou()[-1],
                         ["um argumento com espaço", 'aspas " e \'', self.caminho(nome)])

    def test_baixa_e_abre(self):
        self.prepara()
        self.conferido(self.abre(NOME))
        chamada = self.zenity()[0]
        for arg in ("--progress", "--auto-close"):
            self.assertIn(arg, chamada["args"])
        self.assertEqual(chamada["gdk"], "x11")
        texto = next(a for a in chamada["args"] if a.startswith("--text="))
        self.assertEqual(texto, '--text=Jogo "Legal" &amp; Cia\'s (USA) \\\\n.iso')
        linhas = [z["linha"] for z in self.zenity() if "linha" in z]
        self.assertEqual(linhas[-1], "100")
        self.assertTrue(all(l.startswith("#") or l.isdigit() for l in linhas), linhas)
        self.assertEqual(self.erros_na_janela(), [])

    def test_texto_do_progresso(self):
        self.prepara("a.iso")
        self.estado["lento"] = 0.05
        self.conferido(self.abre("a.iso"), "a.iso")
        linhas = [z["linha"] for z in self.zenity() if "linha" in z]
        self.assertTrue(any(re.search(r"\d de 2 MB  -  [\d.]+ MB/s  -  faltam \d+ min \d\d s", l)
                            for l in linhas), linhas)

    def test_jogo_real_abre_sem_rede_e_sem_token(self):
        os.unlink(self.token)
        fora = {"ROMM_URL": "http://192.0.2.1:1"}
        for nome, dados in (("real.iso", b"disco"), ("Abrir Dolphin.sh", b"#!/bin/sh\n"),
                            ("grande.iso", DADOS)):
            self.escreve(nome, dados)
            inicio = time.monotonic()
            self.assertEqual(self.abre(nome, **fora).returncode, 0)
            self.assertLess(time.monotonic() - inicio, 1)
            self.assertEqual(self.le(nome), dados)
        os.mkfifo(self.caminho("fifo.iso"))
        self.assertEqual(self.abre("fifo.iso", **fora).returncode, 0)
        self.assertEqual(self.abre("não existe.iso", **fora).returncode, 0)
        self.assertEqual(len(self.rodou()), 5)
        self.assertEqual(self.zenity(), [])
        os.unlink(self.caminho("fifo.iso"))

    def test_exec_devolve_codigo_e_sinais(self):
        self.escreve("a.iso", b"x")
        p = self.roda("abre", "sh", "-c", "grep SigIgn /proc/self/status; exit 7", self.caminho("a.iso"))
        self.assertEqual(p.returncode, 7)
        self.assertEqual(int(p.stdout.split()[1], 16) & (1 << (signal.SIGPIPE - 1)), 0)
        self.assertEqual(self.roda("abre", "/nao/existe", self.caminho("a.iso")).returncode, 127)

    def test_retomada(self):
        self.prepara()
        self.escreve(f".{NOME}.part", DADOS[:700_000])
        self.conferido(self.abre(NOME))
        self.assertEqual([p["range"] for p in self.pedidos_de_conteudo()], ["bytes=700000-"])

    def test_queda_no_meio_e_retomada(self):
        marcador = self.prepara()
        self.estado["corta"] = 500_000
        p = self.abre(NOME)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("parou no meio", self.erros_na_janela()[0])
        self.assertEqual(self.le(NOME), marcador)
        self.assertEqual(self.le(f".{NOME}.part"), DADOS[:500_000])
        del self.estado["corta"]
        self.conferido(self.abre(NOME))

    def test_200_no_lugar_de_206_e_416_e_parte_maior(self):
        for extra, parte in (({"sem_range": True}, b"\0" * 1000),
                             ({"sempre416": True}, b"\0" * 1000),
                             ({}, b"\0" * (len(DADOS) + 5))):
            with self.subTest(extra=extra, tam=len(parte)):
                self.estado.update(roms=[], sem_range=False, sempre416=False)
                if os.path.exists(self.caminho("a.iso")):
                    os.unlink(self.caminho("a.iso"))
                self.prepara("a.iso")
                self.estado.update(extra)
                self.escreve(".a.iso.part", parte)
                self.conferido(self.abre("a.iso"), "a.iso")

    def test_parte_completa_so_confere(self):
        self.prepara()
        self.escreve(f".{NOME}.part", DADOS)
        self.conferido(self.abre(NOME))
        self.assertEqual(self.pedidos_de_conteudo(), [])

    def test_sha1_errado(self):
        marcador = self.prepara()
        self.estado["conteudo"][1001] = b"\1" * len(DADOS)
        p = self.abre(NOME)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("corrompido", self.erros_na_janela()[0])
        self.assertEqual(os.listdir(self.gc), [NOME])
        self.assertEqual(self.le(NOME), marcador)
        self.assertEqual(self.rodou(), [])

    def test_sem_sha1_ou_comprimido_so_confere_tamanho(self):
        for nome, sha1 in (("a.rvz", "0" * 40), ("b.iso", None), ("c.iso", "")):
            r = self.jogo(ord(nome[0]), nome, DADOS)
            r["files"][0]["sha1_hash"] = sha1
        self.atualiza()
        for nome in ("a.rvz", "b.iso", "c.iso"):
            p = self.abre(nome)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("sem sha1", p.stderr)
            self.assertEqual(self.le(nome), DADOS)

    def test_tamanho_mudou_no_servidor(self):
        marcador = self.prepara()
        self.estado["conteudo"][1001] = DADOS + b"mais"
        self.assertNotEqual(self.abre(NOME).returncode, 0)
        self.assertIn("mudou no RomM", self.erros_na_janela()[0])
        self.assertEqual(self.foto(), {NOME: marcador})

    def test_cancelar(self):
        marcador = self.prepara()
        self.estado["lento"] = 0.2
        inicio = time.monotonic()
        p = self.abre(NOME, ZMODO="cancela")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertLess(time.monotonic() - inicio, 4)
        self.assertEqual(self.rodou(), [])
        self.assertEqual(self.le(NOME), marcador)
        parte = self.le(f".{NOME}.part")
        self.assertTrue(0 < len(parte) < len(DADOS))
        self.assertEqual(parte, DADOS[:len(parte)])
        self.assertEqual(self.erros_na_janela(), [])
        del self.estado["lento"]
        self.conferido(self.abre(NOME))

    def test_sigterm_nao_deixa_zenity_nem_perde_parte(self):
        self.prepara()
        self.estado["lento"] = 0.2
        p = subprocess.Popen([PROGRAMA, *self.cmd(NOME)], env={**self.env, "ZMODO": "surdo"},
                             stderr=subprocess.DEVNULL)
        time.sleep(1)
        p.terminate()
        self.assertEqual(p.wait(10), 128 + signal.SIGTERM)
        self.assertTrue(self.pids_zenity())
        time.sleep(0.2)
        self.assertFalse(any(self.vivo(z) for z in self.pids_zenity()))
        self.assertGreater(len(self.le(f".{NOME}.part")), 0)

    def test_zenity_quebrado_ou_surdo_nao_trava(self):
        self.prepara("a.iso")
        self.conferido(self.abre("a.iso", ZMODO="quebra"), "a.iso")
        os.unlink(self.caminho("a.iso"))
        self.atualiza()
        inicio = time.monotonic()
        self.conferido(self.abre("a.iso", ZMODO="surdo"), "a.iso")
        self.assertLess(time.monotonic() - inicio, 10)

    def test_zenity_sem_tela_sai_com_1_e_nao_e_cancelar(self):
        self.prepara("a.iso")
        self.estado["lento"] = 0.05
        p = self.abre("a.iso", ZMODO="sem-tela")
        self.conferido(p, "a.iso")
        self.assertIn("sigo sem janela", p.stderr)
        self.assertIn("Failed to open display", p.stderr)

    def test_sem_tela_baixa_mesmo_assim(self):
        self.prepara("a.iso")
        self.conferido(self.abre("a.iso", DISPLAY=""), "a.iso")
        self.assertEqual(self.zenity(), [])

    def test_sem_espaco(self):
        r = self.jogo(1, "enorme.iso", b"x")
        r["files"][0]["file_size_bytes"] = 10**15
        self.atualiza()
        self.estado["pedidos"].clear()
        marcador = self.le("enorme.iso")
        self.assertNotEqual(self.abre("enorme.iso").returncode, 0)
        self.assertIn("Falta espaço", self.erros_na_janela()[0])
        self.assertEqual(self.foto(), {"enorme.iso": marcador})
        self.assertEqual(self.pedidos_de_conteudo(), [])

    def test_erros_de_rede_e_token_na_janela(self):
        marcador = self.prepara()
        self.assertNotEqual(self.abre(NOME, ROMM_URL="http://127.0.0.1:1").returncode, 0)
        self.assertIn("Tailscale", self.erros_na_janela()[-1])
        self.grava_token("rmm_SEGREDO_errado")
        self.assertNotEqual(self.abre(NOME).returncode, 0)
        self.assertIn("recusou o token", self.erros_na_janela()[-1])
        os.unlink(self.token)
        self.assertNotEqual(self.abre(NOME).returncode, 0)
        self.assertIn("Falta o token", self.erros_na_janela()[-1])
        self.assertEqual(self.foto(), {NOME: marcador})
        self.assertEqual(self.rodou(), [])

    def test_redirecionamento_no_download(self):
        self.prepara()
        outro = {"pedidos": [], "roms": []}
        s = sobe(outro)
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.estado["redireciona"] = f"http://127.0.0.1:{s.server_port}"
        self.assertNotEqual(self.abre(NOME).returncode, 0)
        self.assertEqual(outro["pedidos"], [])

    def test_dois_ao_mesmo_tempo(self):
        self.prepara()
        self.estado["lento"] = 0.05
        ps = [subprocess.Popen([PROGRAMA, *self.cmd(NOME)], env=self.env, stderr=subprocess.DEVNULL)
              for _ in range(2)]
        self.assertEqual([p.wait(30) for p in ps], [0, 0])
        self.assertEqual(self.le(NOME), DADOS)
        self.assertEqual(os.listdir(self.gc), [NOME])
        self.assertEqual(len(self.pedidos_de_conteudo()), 1)
        self.assertEqual(len(self.rodou()), 2)

    def test_atualiza_nao_mexe_durante_download(self):
        marcador = self.prepara()
        self.estado["lento"] = 0.1
        p = subprocess.Popen([PROGRAMA, *self.cmd(NOME)], env=self.env, stderr=subprocess.DEVNULL)
        time.sleep(1)
        self.estado["roms"] = []  # o jogo saiu do RomM no meio do download
        self.atualiza()
        self.assertEqual(self.le(NOME), marcador)
        self.assertEqual(p.wait(30), 0)
        self.assertEqual(self.le(NOME), DADOS)
        self.atualiza()
        self.assertEqual(self.le(NOME), DADOS)


# --- save ---

JOGO_GC = "Jogo de Disco Inventado (USA).iso"
ROM_ID = 7
NOME_GCI = "00-TSTE-SaveFicticio000000000001.gci"
DISCO = CODIGO.encode() + bytes(1000)
GCI_REAL = os.environ.get("ROMM_TESTE_GCI_REAL", "")

# emulador falso: conta o que viu no cartão, grava o que mandarem e sai
EMULADOR = r'''
import json, os, signal, sys, time
plano, cartao, registro = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3]
def diz(o):
    with open(registro, "a") as f:
        f.write(json.dumps(o) + "\n")
viu = {}
if os.path.isdir(cartao):
    for n in os.listdir(cartao):
        with open(os.path.join(cartao, n), "rb") as f:
            viu[n] = f.read().hex()
diz({"viu": viu})
for nome, conteudo in plano.get("grava", {}).items():
    os.makedirs(cartao, exist_ok=True)
    with open(os.path.join(cartao, nome), "wb") as f:
        f.write(bytes.fromhex(conteudo))
if plano.get("dorme"):
    def pego(n, _):
        diz({"sinal": n}); sys.exit(plano.get("sai", 0))
    if not plano.get("sem_tratar"):
        signal.signal(signal.SIGTERM, pego)
        signal.signal(signal.SIGHUP, pego)
        signal.signal(signal.SIGINT, pego)
    diz({"pronto": True})
    time.sleep(plano["dorme"])
sys.exit(plano.get("sai", 0))
'''

# roda o programa com os.replace falhando no arquivo pedido: uma vez, ou sempre
SABOTADO = r'''
import errno, os, runpy, sys
alvo, sempre, programa = sys.argv[1], sys.argv[2] == "sempre", sys.argv[3]
troca, feito = os.replace, []
def falha(a, b, **k):
    if os.path.basename(b) == alvo and (sempre or not feito):
        feito.append(1)
        raise OSError(errno.ENOSPC, "disco cheio")
    troca(a, b, **k)
os.replace = falha
sys.argv = [programa, *sys.argv[4:]]
runpy.run_path(programa, run_name="__main__")
'''


def gci(marca=b"a", interno="SaveFicticio000000000001", codigo=CODIGO.encode(), blocos=1):
    cabecalho = (codigo + b"\xff\x02" + interno.encode().ljust(32, b"\0")).ljust(0x40, b"\0")
    return cabecalho + (marca * 0x2000)[:0x2000] * blocos


def zipa(arquivos):
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, dados in arquivos:
            z.writestr(nome, dados)
    return saida.getvalue()


A, B, C = gci(b"a"), gci(b"b"), gci(b"c")
SNAP = "00-TSTE-Instantaneo.gci"


class Save(Base):
    def setUp(self):
        super().setUp()
        self.cartao = os.path.join(self.cartoes, "USA", "Card A")
        self.escreve(JOGO_GC, DISCO)
        self.estado["roms"] = [rom(ROM_ID, JOGO_GC, DISCO)]
        self.atualiza()
        self.estado["pedidos"].clear()
        self.emulador = os.path.join(self.tmp, "emulador.py")
        with open(self.emulador, "w") as f:
            f.write(EMULADOR)

    # apoio
    def linha(self, jogo=JOGO_GC, **plano):
        plano["grava"] = {n: d.hex() for n, d in plano.get("grava", {}).items()}
        return ["abre", sys.executable, "-I", self.emulador, json.dumps(plano), self.cartao,
                self.saida, self.caminho(jogo)]

    def joga(self, jogo=JOGO_GC, resposta="esc", sai=0, **plano):
        p = self.roda(*self.linha(jogo, sai=sai, **plano), ZRESPOSTA=resposta)
        self.assertEqual(p.returncode, sai, p.stderr)
        self.sem_token(p)
        self.assertNotIn("Traceback", p.stderr)
        return p

    def no_cartao(self):
        if not os.path.isdir(self.cartao):
            return {}
        achado = {}
        for n in os.listdir(self.cartao):
            with open(os.path.join(self.cartao, n), "rb") as f:
                achado[n] = f.read()
        return achado

    def local(self, **arquivos):
        os.makedirs(self.cartao, exist_ok=True)
        for nome, dados in (arquivos or {}).items():
            with open(os.path.join(self.cartao, nome), "wb") as f:
                f.write(dados)

    def poe(self, dados, nome=NOME_GCI):
        self.local(**{nome: dados})

    def no_servidor(self, dados):
        guarda_no_servidor(self.estado, ROM_ID, dados)

    def atual(self):
        return self.estado["saves"][-1]["dados"] if self.estado["saves"] else None

    def estado_gravado(self):
        with open(os.path.join(self.dados_do_programa, "estado.json")) as f:
            return json.load(f)

    def base(self):
        try:
            return self.estado_gravado().get("base", {}).get(str(ROM_ID))
        except FileNotFoundError:
            return None

    def combina(self, dados):
        """Os dois lados já iguais e a base gravada."""
        self.poe(dados)
        self.no_servidor(dados)
        self.joga()
        self.assertEqual(self.base(), hash_do_romm(dados))
        self.limpa()

    def limpa(self):
        for chave in ("pedidos", "envios"):
            self.estado[chave].clear()
        for log in (self.saida, self.nlog, self.zlog):
            if os.path.exists(log):
                os.unlink(log)

    def copias(self):
        achado = []
        for pasta in sorted(glob.glob(os.path.join(self.dados_do_programa, "saves-antigos",
                                                   CODIGO, "*"))):
            self.assertRegex(os.path.basename(pasta), r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(-\d+)?$")
            arquivos = {}
            for n in os.listdir(pasta):
                with open(os.path.join(pasta, n), "rb") as f:
                    arquivos[n] = f.read()
            achado.append(arquivos)
        return achado

    def baixados(self):
        return [p for p in self.estado["pedidos"] if "/content?" in p["path"]]

    def perguntas(self):
        return [z["args"] for z in self.zenity() if "--question" in z.get("args", [])]

    def pronto(self):
        """O emulador falso já está rodando e à espera."""
        return any(r.get("pronto") for r in self.rodou() if isinstance(r, dict))

    def viu(self):
        visto = next(r["viu"] for r in self.rodou() if "viu" in r)
        return {n: bytes.fromhex(d) for n, d in visto.items()}

    def espera_notificacao(self):
        fim = time.monotonic() + 3
        while not self.notificacoes() and time.monotonic() < fim:
            time.sleep(0.02)
        self.assertTrue(self.notificacoes())
        return " ".join(self.notificacoes()[-1])


class Decisao(Save):
    def test_1_nenhum_dos_dois(self):
        self.joga()
        self.assertEqual((self.no_cartao(), self.estado["envios"], self.baixados()), ({}, [], []))
        self.assertIsNone(self.base())
        self.assertEqual(self.perguntas(), [])

    def test_2_iguais_so_grava_a_base(self):
        self.poe(A)
        self.no_servidor(A)
        self.joga()
        self.assertEqual((self.estado["envios"], self.baixados(), self.copias()), ([], [], []))
        self.assertEqual(self.base(), md5(A))
        pedido = self.estado["negociacoes"][0]
        [save] = pedido["saves"]
        self.assertEqual((save["rom_id"], save["slot"], save["content_hash"],
                          save["file_size_bytes"], save["file_name"]),
                         (ROM_ID, "autosave", md5(A), len(A), JOGO_GC[:-4] + ".gci"))
        self.assertRegex(save["updated_at"], r"^\d{4}-\d\d-\d\dT.*\+00:00$")

    def test_3_sem_servidor_envia(self):
        self.poe(A)
        self.joga()
        [envio] = self.estado["envios"]
        self.assertEqual((envio["dados"], envio["overwrite"], envio["content_hash"],
                          envio["nome"], envio["rom_id"]),
                         (A, "false", md5(A), JOGO_GC[:-4] + ".gci", str(ROM_ID)))
        self.assertEqual(self.base(), md5(A))
        self.assertEqual(self.no_cartao(), {NOME_GCI: A})

    def test_4_sem_local_baixa_com_o_nome_do_dolphin(self):
        self.no_servidor(A)
        self.joga()
        self.assertEqual(self.viu(), {NOME_GCI: A})  # antes de o emulador abrir
        self.assertEqual(self.no_cartao(), {NOME_GCI: A})
        self.assertEqual((self.base(), self.copias(), self.estado["envios"]), (md5(A), [], []))
        self.assertIn("device_id=aparelho-1", self.baixados()[0]["path"])

    def test_5_servidor_igual_a_base_envia(self):
        self.combina(A)
        self.poe(B)
        self.joga()
        self.assertEqual([e["dados"] for e in self.estado["envios"]], [B])
        self.assertEqual((self.base(), self.baixados(), self.perguntas()), (md5(B), [], []))

    def test_6_local_igual_a_base_baixa_e_guarda_copia(self):
        self.combina(A)
        self.no_servidor(B)
        self.joga()
        self.assertEqual(self.viu(), {NOME_GCI: B})
        self.assertEqual((self.no_cartao(), self.base()), ({NOME_GCI: B}, md5(B)))
        self.assertEqual(self.copias(), [{NOME_GCI: A}])
        self.assertEqual((self.estado["envios"], self.perguntas()), ([], []))

    def test_7_sem_base_e_diferentes_pergunta(self):
        self.poe(A)
        self.no_servidor(B)
        self.joga(resposta="esc")
        [args] = self.perguntas()
        for arg in ("--question", "--switch", "--no-markup", "--timeout=120",
                    "--extra-button=Usar o deste notebook", "--extra-button=Usar o do servidor"):
            self.assertIn(arg, args)
        texto = next(a for a in args if a.startswith("--text="))
        self.assertIn("Do servidor: 04/03/2020", texto)
        self.assertRegex(texto, r"Deste notebook: \d\d/\d\d/\d{4} \d\d:\d\d")
        self.assertEqual([z["gdk"] for z in self.zenity() if "args" in z], ["x11"])


class Conflitos(Save):
    def setUp(self):
        super().setUp()
        self.poe(A)
        self.no_servidor(B)

    def nada_mudou(self, p):
        self.assertEqual((self.no_cartao(), self.atual()), ({NOME_GCI: C}, B), p.stderr)
        self.assertEqual((self.estado["envios"], self.baixados(), self.copias()), ([], [], []))
        self.assertIsNone(self.base())

    def test_escolhe_notebook(self):
        self.joga(resposta="0")
        [envio] = self.estado["envios"]
        self.assertEqual((envio["overwrite"], envio["dados"]), ("true", A))
        self.assertEqual((self.atual(), self.base(), self.no_cartao()), (A, md5(A), {NOME_GCI: A}))

    def test_escolhe_servidor(self):
        self.joga(resposta="1")
        self.assertEqual(self.viu(), {NOME_GCI: B})
        self.assertEqual((self.no_cartao(), self.base()), ({NOME_GCI: B}, md5(B)))
        self.assertEqual(self.copias(), [{NOME_GCI: A}])
        self.assertEqual(self.estado["envios"], [])

    def test_sem_escolha_nao_envia_nem_no_fim(self):
        for resposta in ("esc", "tempo", "quebrado", "ok"):
            with self.subTest(resposta=resposta):
                self.poe(A)
                self.limpa()
                p = self.joga(resposta=resposta, grava={NOME_GCI: C})
                self.nada_mudou(p)
                self.assertEqual(len(self.perguntas()), 1)
                self.assertEqual(len(self.estado["negociacoes"]), 1)
                del self.estado["negociacoes"]

    def test_sem_tela_nao_escolhe(self):
        p = self.roda(*self.linha(grava={NOME_GCI: C}), DISPLAY="")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.nada_mudou(p)

    def test_pergunta_de_novo_na_proxima(self):
        self.joga()
        self.joga()
        self.assertEqual(len(self.perguntas()), 2)

    def test_copia_que_falha_nao_troca(self):
        os.makedirs(self.dados_do_programa, exist_ok=True)
        with open(os.path.join(self.dados_do_programa, "saves-antigos"), "w") as f:
            f.write("no lugar da pasta")
        p = self.joga(resposta="1")
        self.assertEqual(self.no_cartao(), {NOME_GCI: A})
        self.assertIsNone(self.base())
        self.assertIn("não sincronizei", p.stderr)

    def test_copia_nunca_sobrescreve_pasta(self):
        raiz = os.path.join(self.dados_do_programa, "saves-antigos", CODIGO)
        agora = time.time()
        for s in range(-1, 8):
            os.makedirs(os.path.join(raiz, time.strftime("%Y-%m-%d_%H-%M-%S",
                                                         time.localtime(agora + s))))
        self.joga(resposta="1")
        cheias = [c for c in self.copias() if c]
        self.assertEqual(cheias, [{NOME_GCI: A}])
        [nova] = glob.glob(os.path.join(raiz, "*-2"))
        self.assertEqual(os.listdir(nova), [NOME_GCI])


class Baixado(Save):
    def intacto(self, p):
        self.assertEqual(self.no_cartao(), {NOME_GCI: A, "outro.gci": self.outro}, p.stderr)
        self.assertEqual((self.base(), self.copias()), (md5(A), []))
        self.assertIn("não sincronizei", p.stderr)

    def setUp(self):
        super().setUp()
        self.outro = gci(b"z", "outrosave", b"OUTE00")
        self.combina(A)
        self.poe(self.outro, "outro.gci")

    def test_download_ruim_nao_toca_o_local(self):
        ruins = {
            "corrompido": (B, C),
            "outro jogo": (gci(b"b", codigo=b"OUTE00"), None),
            "outro fabricante": (gci(b"b", codigo=b"TSTE99"), None),
            "tamanho errado": (B + b"x", None),
            "sem bloco": (B[:0x40], None),
            "vazio": (b"", None),
            "lixo com cara de zip": (b"PK\x03\x04lixo", None),
            "zip vazio": (b"PK\x05\x06" + bytes(18), None),
            "caminho": (zipa([("../fora.gci", B)]), None),
            "subpasta": (zipa([("sub/b.gci", B)]), None),
            "absoluto": (zipa([(os.path.join(self.tmp, "abs.gci"), B)]), None),
            "oculto": (zipa([(".b.gci", B)]), None),
            "extensão": (zipa([("b.sh", B)]), None),
            "um bom e um de outro jogo": (zipa([("b.gci", B), ("z.gci", self.outro)]), None),
            "mesmo nome de outro jogo": (zipa([("outro.gci", gci(b"b", "novo"))]), None),
            "entradas demais": (zipa([(f"{i}.gci", gci(b"b", str(i), blocos=1))
                                      for i in range(128)]), None),
            "grande demais": (zipa([("b.gci", gci(b"\0", blocos=8200))]), None),
        }
        repetido = io.BytesIO()
        with zipfile.ZipFile(repetido, "w") as z, warnings.catch_warnings():
            warnings.simplefilter("ignore")
            z.writestr("b.gci", B)
            z.writestr("b.gci", C)
        ruins["nome repetido"] = (repetido.getvalue(), None)
        for caso, (servidor, mandado) in ruins.items():
            with self.subTest(caso=caso):
                self.estado["saves"][1:] = []
                guarda_no_servidor(self.estado, ROM_ID, servidor)
                self.estado.pop("baixa_corpo", None)
                if mandado is not None:
                    self.estado["baixa_corpo"] = mandado
                if caso == "lixo com cara de zip" or caso == "zip vazio":
                    # o falso não sabe o hash disto: o RomM de verdade daria o md5
                    self.estado["negocia_corpo"] = json.dumps({"operations": [{
                        "rom_id": ROM_ID, "slot": "autosave", "save_id": 2,
                        "server_content_hash": md5(servidor)}]}).encode()
                else:
                    self.estado.pop("negocia_corpo", None)
                self.intacto(self.joga())
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "abs.gci")))
        self.assertFalse(os.path.exists(os.path.join(self.cartoes, "USA", "fora.gci")))

    def sabota(self, alvo, vezes="uma"):
        """Abre escolhendo o save do servidor, com a gravação de um arquivo falhando."""
        sabotado = os.path.join(self.tmp, "sabotado.py")
        with open(sabotado, "w") as f:
            f.write(SABOTADO)
        p = subprocess.run(
            [sys.executable, "-I", sabotado, alvo, vezes, PROGRAMA, *self.linha()],
            env={**self.env, "ZRESPOSTA": "1"}, capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.sem_token(p)
        self.assertIn("não sincronizei", p.stderr)
        return p

    def prepara_troca(self):
        """Dois arquivos aqui; o do servidor sobrescreve um, cria outro e tira o terceiro."""
        self.poe(C, SNAP)
        self.poe(gci(b"f", "foto"), "foto.gci")
        os.unlink(os.path.join(self.cartao, SNAP))
        self.estado["saves"].clear()
        self.no_servidor(zipa([("x.gci", B), ("novo.gci", gci(b"m", "novo"))]))
        return self.no_cartao()

    def test_falha_de_gravacao_no_meio_restaura(self):
        antes = self.prepara_troca()
        for alvo in ("novo.gci", NOME_GCI):  # depois e antes de sobrescrever o que existia
            with self.subTest(alvo=alvo):
                self.sabota(alvo)
                self.assertEqual(self.no_cartao(), antes)
                self.assertEqual(self.base(), md5(A))
        self.assertEqual(self.copias()[0], {n: antes[n] for n in (NOME_GCI, "foto.gci")})
        self.joga(resposta="1")  # sem a sabotagem, a mesma troca passa
        self.assertEqual(self.no_cartao(), {NOME_GCI: B, "novo.gci": gci(b"m", "novo"),
                                            "outro.gci": self.outro})

    def test_restauracao_que_falha_diz_onde_esta_a_copia(self):
        self.prepara_troca()
        self.sabota(NOME_GCI, "sempre")
        # depois do jogo vem outra notificação, e o notify-send não garante a ordem
        fim = time.monotonic() + 3
        while "desfazer" not in str(self.notificacoes()) and time.monotonic() < fim:
            time.sleep(0.02)
        [aviso, *_] = [" ".join(n) for n in self.notificacoes() if "desfazer" in " ".join(n)]
        self.assertIn(os.path.join(self.dados_do_programa, "saves-antigos", CODIGO), aviso)
        self.assertEqual(self.copias()[0][NOME_GCI], A)

    def test_hash_errado_no_envio_nao_grava_base(self):
        self.poe(B)
        self.estado["hash_do_envio"] = "0" * 32
        p = self.joga()
        self.assertEqual(self.base(), md5(A))
        self.assertIn("diferente do que enviei", p.stderr)
        self.espera_notificacao()

    def test_save_local_com_tamanho_estranho_fica(self):
        self.poe(B + b"x")
        self.no_servidor(C)
        p = self.joga()
        self.assertEqual(self.no_cartao()[NOME_GCI], B + b"x")
        self.assertEqual((self.estado["envios"], self.baixados()), ([], []))
        self.assertIn("tamanho estranho", p.stderr)


class Partida(Save):
    def test_salva_durante_o_jogo_e_envia_depois(self):
        self.joga(grava={NOME_GCI: A})
        self.assertEqual((self.viu(), self.atual(), self.base()), ({}, A, md5(A)))
        self.limpa()
        self.joga(grava={NOME_GCI: B})
        self.assertEqual((self.atual(), self.base()), (B, md5(B)))
        self.assertEqual([e["overwrite"] for e in self.estado["envios"]], ["false"])
        self.assertEqual(self.notificacoes(), [])

    def test_jogou_sem_servidor_e_envia_na_abertura_seguinte(self):
        self.combina(A)
        inicio = self.env["ROMM_URL"]
        self.env["ROMM_URL"] = "http://127.0.0.1:1"
        p = self.joga(grava={NOME_GCI: B})
        self.assertIn("Tailscale", p.stderr)
        self.assertIn("vai na próxima abertura", self.espera_notificacao())
        self.assertEqual((self.atual(), self.base()), (A, md5(A)))
        self.env["ROMM_URL"] = inicio
        self.joga()
        self.assertEqual((self.atual(), self.base()), (B, md5(B)))

    def test_conflito_no_fim_so_avisa(self):
        self.combina(A)
        # o celular envia enquanto se joga aqui
        segue = threading.Event()

        def celular():
            while not segue.wait(0.02):
                if self.pronto():
                    self.no_servidor(C)
                    return
        t = threading.Thread(target=celular)
        t.start()
        self.addCleanup(segue.set)
        p = self.joga(grava={NOME_GCI: B}, dorme=0.5)
        t.join()
        self.assertIn("abra o jogo de novo para escolher", self.espera_notificacao())
        self.assertEqual(self.perguntas(), [])
        self.assertEqual((self.no_cartao(), self.atual(), self.base()), ({NOME_GCI: B}, C, md5(A)))
        self.assertEqual(self.estado["envios"], [])
        self.assertIn("abra o jogo de novo", p.stderr)

    def test_409_vira_pergunta(self):
        self.combina(A)
        self.poe(B)
        self.estado["sincronizados"].clear()  # para o servidor, o notebook está atrasado
        self.joga(resposta="0")
        self.assertEqual(len(self.perguntas()), 1)
        self.assertEqual([e["overwrite"] for e in self.estado["envios"]], ["false", "true"])
        self.assertEqual((self.atual(), self.base()), (B, md5(B)))

    def test_409_no_fim_so_avisa(self):
        self.estado["envia_status"] = 409
        self.joga(grava={NOME_GCI: A})
        self.assertIn("escolher", self.espera_notificacao())
        self.assertEqual(self.perguntas(), [])
        self.assertIsNone(self.base())


class Servidor(Save):
    def abre_com_o_local(self, trecho):
        p = self.joga(sai=3, grava={NOME_GCI: B})
        self.assertIn(trecho, p.stderr)
        self.assertEqual(self.no_cartao(), {NOME_GCI: B})
        self.assertIsNone(self.base())
        self.assertEqual((self.perguntas(), self.copias()), ([], []))
        self.assertIn("próxima abertura", self.espera_notificacao())
        return p

    def setUp(self):
        super().setUp()
        self.poe(A)

    def test_mudo_uma_tentativa_so_antes_do_jogo(self):
        os.makedirs(self.dados_do_programa, exist_ok=True)
        with socket.create_server(("127.0.0.1", 0)) as mudo:
            self.env["ROMM_URL"] = f"http://127.0.0.1:{mudo.getsockname()[1]}"
            inicio = time.monotonic()
            p = subprocess.Popen([PROGRAMA, *self.linha(dorme=30)], env=self.env,
                                 stderr=subprocess.PIPE, text=True)
            while not self.pronto():
                self.assertLess(time.monotonic() - inicio, 8)
                time.sleep(0.05)
            self.assertGreater(time.monotonic() - inicio, 4)
            self.assertLess(time.monotonic() - inicio, 7)
            p.send_signal(signal.SIGTERM)
            p.communicate(timeout=20)

    def test_sem_rede(self):
        self.env["ROMM_URL"] = "http://127.0.0.1:1"
        self.abre_com_o_local("Tailscale")

    def test_403_sem_permissao(self):
        self.estado["sem_permissao"] = True
        self.abre_com_o_local("falta permissão")

    def test_sem_token(self):
        os.unlink(self.token)
        self.abre_com_o_local("Falta o token")

    def test_resposta_estranha(self):
        for corpo in (b"<html>", b"{}", b"[1]", b'{"operations": 3}',
                      json.dumps({"operations": [{"rom_id": ROM_ID, "slot": "autosave",
                                                  "save_id": 1}]}).encode()):
            with self.subTest(corpo=corpo):
                self.estado["negocia_corpo"] = corpo
                self.limpa()
                self.poe(A)
                self.abre_com_o_local("não sincronizei")
                self.assertEqual(self.estado["envios"], [])

    def test_erro_500(self):
        self.estado["negocia_status"] = 500
        self.abre_com_o_local("respondeu 500")

    def test_bug_qualquer_nao_vaza_o_token_nem_impede_o_jogo(self):
        self.estado["negocia_corpo"] = json.dumps(
            {"operations": [TOKEN]}).encode()  # TypeError lá dentro
        p = self.abre_com_o_local("erro inesperado (TypeError)")
        self.assertNotIn("SEGREDO", p.stderr)

    def test_404_do_aparelho_registra_de_novo_uma_vez(self):
        self.joga()
        self.estado["aparelhos"] = {"sumido"}  # apagaram o aparelho no RomM
        self.limpa()
        self.joga()
        self.assertEqual(self.estado_gravado()["device_id"], "aparelho-2")
        self.assertEqual(self.base(), md5(A))
        self.limpa()
        self.estado["negocia_status"] = 404
        p = self.joga()
        self.assertIn("404", p.stderr)
        registros = [x for x in self.estado["pedidos"] if x["path"] == "/api/devices"]
        self.assertEqual(len(registros), 2)  # um antes do jogo, um depois

    def test_aparelho_e_registrado_uma_vez(self):
        self.joga()
        self.joga()
        self.assertEqual(len([x for x in self.estado["pedidos"]
                              if x["path"] == "/api/devices"]), 1)

    def test_estado_corrompido_vira_conflito(self):
        self.joga()
        self.assertEqual(self.atual(), A)
        self.poe(B)
        for lixo in (b"{", b"[]", b'{"base": 3, "device_id": 4}', b"\xff"):
            with self.subTest(lixo=lixo):
                with open(os.path.join(self.dados_do_programa, "estado.json"), "wb") as f:
                    f.write(lixo)
                self.limpa()
                self.joga()
                self.assertEqual(len(self.perguntas()), 1)
                self.assertEqual((self.estado["envios"], self.no_cartao()), ([], {NOME_GCI: B}))


class Varios(Save):
    def test_zip_ida_e_volta(self):
        self.poe(A)
        self.poe(C, SNAP)
        self.poe(gci(b"z", "outrosave", b"OUTE00"), "outrosave.gci")
        self.poe(B, "velho.gci.deleted")
        self.joga()
        [envio] = self.estado["envios"]
        self.assertEqual(envio["nome"], JOGO_GC[:-4] + ".zip")
        with zipfile.ZipFile(io.BytesIO(envio["dados"])) as z:
            self.assertEqual({n: z.read(n) for n in z.namelist()}, {NOME_GCI: A, SNAP: C})
        soma = md5(f"{SNAP}:{md5(C)}\n{NOME_GCI}:{md5(A)}".encode())  # em ordem de nome
        self.assertEqual((envio["content_hash"], self.base()), (soma, soma))
        # outro notebook: cartão vazio e sem base
        shutil.rmtree(self.cartoes)
        shutil.rmtree(os.path.join(self.dados_do_programa, "saves-antigos"), ignore_errors=True)
        os.unlink(os.path.join(self.dados_do_programa, "estado.json"))
        self.limpa()
        self.joga()
        self.assertEqual(self.no_cartao(), {NOME_GCI: A, SNAP: C})
        self.assertEqual((self.base(), self.estado["envios"]), (soma, []))

    def test_um_no_lugar_de_varios_remove_o_resto_e_mantem_o_nome_daqui(self):
        foto = gci(b"c", "foto")
        self.poe(A, "meu nome.gci")
        self.poe(foto, SNAP)
        self.no_servidor(B)
        self.joga(resposta="1")
        self.assertEqual(self.no_cartao(), {"meu nome.gci": B})
        self.assertEqual(self.copias(), [{"meu nome.gci": A, SNAP: foto}])

    def test_mesmo_nome_interno_nao_junta_dois_arquivos(self):
        self.poe(A)
        self.no_servidor(zipa([("um.gci", B), ("dois.gci", C)]))
        self.joga(resposta="1")
        self.assertEqual(self.no_cartao(), {NOME_GCI: B, "dois.gci": C})

    @unittest.skipUnless(os.path.isfile(GCI_REAL), "sem ROMM_TESTE_GCI_REAL")
    def test_save_de_verdade_volta_com_o_mesmo_nome(self):
        with open(GCI_REAL, "rb") as f:
            real = f.read()
        codigo = real[:6].decode("ascii")
        self.grava_config(self.config(saves_gamecube=[codigo]))
        self.escreve(JOGO_GC, codigo.encode() + bytes(1000))  # o mesmo tamanho do índice
        regiao = {"P": "EUR", "J": "JAP", "K": "JAP"}.get(codigo[3], "USA")
        self.cartao = os.path.join(self.cartoes, regiao, "Card A")
        self.no_servidor(real)
        self.joga()
        self.assertEqual(self.no_cartao(), {os.path.basename(GCI_REAL): real})


class Ligado(Save):
    def sem_rede(self, p):
        self.assertEqual((self.estado["pedidos"], self.zenity(), self.notificacoes()),
                         ([], [], []), p.stderr)

    def test_jogo_fora_da_lista_nao_chama_a_rede(self):
        for nome, dados in (("outro.iso", b"OUTE00" + bytes(100)), ("ligado.ciso", DISCO),
                            ("ligado.gcz", DISCO), ("curto.iso", b"TS")):
            with self.subTest(nome=nome):
                self.escreve(nome, dados)
                self.sem_rede(self.joga(nome))

    def test_rvz_le_o_codigo_em_0x58(self):
        for nome, dados, liga in (("a.rvz", bytes(0x58) + CODIGO.encode() + bytes(100), True),
                                  ("b.rvz", DISCO, False)):
            r = rom(ROM_ID, nome, dados)
            self.estado["roms"] = [r]
            self.escreve(nome, dados)
            self.atualiza()
            self.limpa()
            self.joga(nome)
            self.assertEqual(bool(self.estado["pedidos"]), liga, nome)

    def test_sem_indice_ou_tamanho_diferente_nao_sincroniza(self):
        self.poe(A)
        self.escreve(JOGO_GC, DISCO + b"outro")
        p = self.joga()
        self.sem_rede(p)
        self.assertIn("romm-es-de atualiza", p.stderr)
        self.escreve(JOGO_GC, DISCO)
        os.unlink(os.path.join(self.dados_do_programa, "indice.json"))
        self.sem_rede(self.joga())

    def indice(self):
        with open(os.path.join(self.dados_do_programa, "indice.json")) as f:
            return json.load(f)

    def test_indice_so_com_lista_completa(self):
        entrada = {f"gc/{JOGO_GC}": {"rom_id": ROM_ID, "tamanho": len(DISCO)}}
        self.assertEqual(self.indice(), entrada)  # o jogo já estava baixado
        self.estado["roms"] = [rom(8, "outro.iso")]
        self.estado["total"] = 2
        self.atualiza(ok=False)
        self.assertEqual(self.indice(), entrada)
        del self.estado["total"]
        self.atualiza()
        self.assertEqual(self.indice(), {"gc/outro.iso": {"rom_id": 8, "tamanho": 1}})

    def test_indice_que_nao_grava_nao_derruba_o_atualiza(self):
        p = self.atualiza(ROMM_ESTADO_DIR=self.token)  # um arquivo no lugar da pasta
        self.assertIn("não gravei o índice", p.stderr)

    def test_codigo_de_saida_e_127(self):
        self.joga(sai=42)
        self.assertTrue(self.estado["pedidos"])
        self.assertEqual(self.roda("abre", "/nao/existe", self.caminho(JOGO_GC)).returncode, 127)

    def test_filho_com_sigpipe_no_padrao(self):
        p = self.roda("abre", "sh", "-c", "grep SigIgn /proc/self/status; exit 7",
                      self.caminho(JOGO_GC))
        self.assertEqual(p.returncode, 7, p.stderr)
        self.assertTrue(self.estado["pedidos"])  # passou pelo caminho com sync
        ignorados = int(p.stdout.split()[1], 16)
        for sinal in (signal.SIGPIPE, signal.SIGXFSZ):
            self.assertEqual(ignorados & (1 << (sinal - 1)), 0, sinal)

    def com_emulador_rodando(self, **plano):
        p = subprocess.Popen([PROGRAMA, *self.linha(dorme=20, **plano)], env=self.env,
                             stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.stderr.close)
        fim = time.monotonic() + 10
        while not self.pronto():
            self.assertLess(time.monotonic(), fim)
            time.sleep(0.02)
        return p

    def test_sinais_vao_para_o_emulador_e_o_save_vai(self):
        for sinal in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(sinal=sinal):
                self.limpa()
                marca = gci(str(int(sinal)).encode())
                p = self.com_emulador_rodando(grava={NOME_GCI: marca}, sai=5)
                p.send_signal(sinal)
                self.assertEqual(p.wait(10), 5, p.stderr.read())
                self.assertIn({"sinal": sinal}, self.rodou())
                self.assertEqual(self.atual(), marca)

    def test_filho_morto_por_sinal_nao_sincroniza_depois(self):
        """O jogo-tela-cheia morre sem repassar o sinal: o emulador pode seguir aberto."""
        for sinal in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sinal=sinal):
                self.limpa()
                self.estado.pop("negociacoes", None)
                shutil.rmtree(self.cartoes, ignore_errors=True)
                p = self.com_emulador_rodando(grava={NOME_GCI: A}, sem_tratar=True)
                p.send_signal(sinal)
                self.assertEqual(p.wait(10), 128 + sinal)
                self.assertEqual(len(self.estado["negociacoes"]), 1)  # só a de antes
                self.assertEqual(self.estado["envios"], [])
                self.assertIn("vai na próxima abertura", self.espera_notificacao())
        self.limpa()
        self.joga()  # nada se perde: vai na abertura seguinte
        self.assertEqual(self.atual(), A)

    def test_queda_do_emulador_ainda_sincroniza(self):
        """O jogo-tela-cheia sai com código quando é o emulador que cai."""
        p = self.roda("abre", "sh", "-c", 'exit 245', self.caminho(JOGO_GC))
        self.assertEqual(p.returncode, 245, p.stderr)
        self.assertEqual(len(self.estado["negociacoes"]), 2)

    def test_sinal_na_pergunta_encerra_sem_abrir_nem_deixar_zenity(self):
        self.poe(A)
        self.no_servidor(B)
        p = subprocess.Popen([PROGRAMA, *self.linha()], env={**self.env, "ZRESPOSTA": "surdo"},
                             stderr=subprocess.DEVNULL)
        fim = time.monotonic() + 10
        while not self.perguntas():
            self.assertLess(time.monotonic(), fim)
            time.sleep(0.02)
        p.terminate()
        self.assertEqual(p.wait(10), 128 + signal.SIGTERM)
        self.assertEqual((self.rodou(), self.no_cartao(), self.atual()), ([], {NOME_GCI: A}, B))
        time.sleep(0.2)

    def test_dois_ao_mesmo_tempo(self):
        self.poe(A)
        primeiro = self.com_emulador_rodando()
        self.no_servidor(C)
        antes = len(self.estado["pedidos"])
        inicio = time.monotonic()
        p = self.roda("abre", "true", self.caminho(JOGO_GC))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertLess(time.monotonic() - inicio, 2)
        self.assertIn("sem sincronizar", p.stderr)
        self.assertEqual(len(self.estado["pedidos"]), antes)
        primeiro.send_signal(signal.SIGTERM)
        primeiro.wait(10)

    def test_dolphin_ja_aberto_nao_mexe_no_save(self):
        self.poe(A)
        self.no_servidor(C)
        antes = len(self.estado["pedidos"])
        with tempfile.TemporaryDirectory() as d:
            # o kernel tira o comm do nome do script executado
            falso = os.path.join(d, "dolphin-emu")
            with open(falso, "w") as f:
                f.write("#!/bin/bash\nread\n")
            os.chmod(falso, 0o755)
            p = subprocess.Popen([falso], stdin=subprocess.PIPE)
            try:
                time.sleep(0.2)
                r = self.roda("abre", "true", self.caminho(JOGO_GC))
            finally:
                p.communicate()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("havia um Dolphin aberto", r.stderr)
        self.assertEqual(len(self.estado["pedidos"]), antes)
        self.roda("abre", "true", self.caminho(JOGO_GC))
        self.assertGreater(len(self.estado["pedidos"]), antes)


# --- Switch e Wii ---

JOGO_SWITCH = f"Jogo de Switch Inventado[{TITULO_ID}][US][v0].nsp"
SWITCH_ROM = 9
NSP = b"PFS0" + bytes(2000)


def rom_com_extras(rom_id, nome, dados):
    """Um arquivo de jogo, um de update e dezenas de DLC."""
    r = rom(rom_id, nome, dados)
    r["files"][0]["category"] = "game"
    extras = [("update", f"Jogo[{TITULO_ID[:-3]}800][v1].nsp")]
    extras += [("dlc", f"Jogo DLC {i}[{TITULO_ID[:-4]}F{i:03}].nsp") for i in range(40)]
    for i, (categoria, arquivo) in enumerate(extras):
        r["files"].insert(0, {"id": 5000 + i, "file_name": arquivo, "file_size_bytes": 3,
                              "sha1_hash": "", "missing_from_fs": False, "category": categoria})
    return r


class Consoles(Base):
    def marcador(self, pasta, nome):
        with open(os.path.join(pasta, nome), "rb") as f:
            return json.loads(f.read())

    def indice(self):
        with open(os.path.join(self.dados_do_programa, "indice.json")) as f:
            return json.load(f)

    def test_marcador_do_jogo_sem_update_nem_dlc(self):
        self.estado["outros"] = {"switch": [rom_com_extras(SWITCH_ROM, JOGO_SWITCH, NSP)]}
        p = self.atualiza()
        [linha] = [l for l in p.stdout.splitlines() if "update e DLC" in l]
        self.assertEqual(linha, f"criado: {JOGO_SWITCH} (update e DLC não são baixados)")
        self.assertEqual(os.listdir(self.switch), [JOGO_SWITCH])
        m = self.marcador(self.switch, JOGO_SWITCH)
        self.assertEqual((m["arquivo_id"], m["nome"], m["tamanho"]),
                         (SWITCH_ROM + 1000, JOGO_SWITCH, len(NSP)))
        self.assertEqual(self.indice(), {f"switch1/{JOGO_SWITCH}": {"rom_id": SWITCH_ROM,
                                                              "tamanho": len(NSP)}})
        self.assertEqual(self.atualiza().stdout, "")

    def test_baixa_so_o_arquivo_do_jogo(self):
        self.estado["outros"] = {"switch": [rom_com_extras(SWITCH_ROM, JOGO_SWITCH, NSP)]}
        self.estado["conteudo"][SWITCH_ROM + 1000] = NSP
        self.estado["nomes"][SWITCH_ROM + 1000] = JOGO_SWITCH
        self.atualiza()
        p = self.roda("abre", "true", os.path.join(self.switch, JOGO_SWITCH))
        self.assertEqual(p.returncode, 0, p.stderr)
        [pedido] = self.pedidos_de_conteudo()
        self.assertIn(f"file_ids={SWITCH_ROM + 1000}", pedido["path"])
        with open(os.path.join(self.switch, JOGO_SWITCH), "rb") as f:
            self.assertEqual(f.read(), NSP)

    def test_dois_jogos_ou_so_extras_seguem_pulados(self):
        discos = rom_com_extras(1, "disco 1.nsp", NSP)
        discos["files"].append({**discos["files"][-1], "id": 77, "file_name": "disco 2.nsp"})
        so_extras = rom_com_extras(2, "nada.nsp", NSP)
        so_extras["files"].pop()
        self.estado["outros"] = {"switch": [discos, so_extras]}
        p = self.atualiza()
        self.assertEqual(os.listdir(self.switch), [])
        self.assertEqual(p.stdout.count("pulado:"), 2, p.stdout)

    def test_cada_console_na_sua_pasta_e_extensoes(self):
        self.estado["roms"] = [rom(1, "g.iso"), rom(2, "g.wad")]
        self.estado["outros"] = {
            "switch": [rom(10 + i, f"s{e}") for i, e in
                       enumerate((".nca", ".nro", ".nso", ".nsp", ".xci", ".iso"))],
            "wii": [rom(30, "w.wad"), rom(31, "w.rvz"), rom(32, "w.nsp")]}
        p = self.atualiza()
        self.assertEqual(os.listdir(self.gc), ["g.iso"])
        self.assertEqual(sorted(os.listdir(self.switch)),
                         ["s.nca", "s.nro", "s.nso", "s.nsp", "s.xci"])
        self.assertEqual(sorted(os.listdir(self.wii)), ["w.rvz", "w.wad"])
        self.assertEqual(p.stdout.count("pulado:"), 3, p.stdout)
        self.assertNotIn("update e DLC", p.stdout)
        self.assertEqual(sorted({c.split("/")[0] for c in self.indice()}),
                         ["gc", "switch1", "wii"])

    def test_pasta_com_til(self):
        casa = self.env["HOME"]
        os.makedirs(os.path.join(casa, "j", "wii"))
        self.estado["outros"] = {"wii": [rom(30, "w.wad")]}
        self.atualiza(ROMM_WII_DIR="~/j/wii")
        self.assertEqual(os.listdir(os.path.join(casa, "j", "wii")), ["w.wad"])

    def test_pasta_ausente_nao_trava_os_outros(self):
        self.estado["roms"] = [rom(1, "g.iso")]
        self.estado["outros"] = {"switch": [rom(10, "s.nsp")], "wii": [rom(30, "w.wad")]}
        self.atualiza()
        antes = self.indice()
        fora = os.path.join(self.tmp, "desmontado", "switch1")
        self.estado["roms"] = [rom(1, "g.iso"), rom(2, "g2.iso")]
        self.estado["outros"]["wii"] = [rom(31, "w2.wad")]
        p = self.atualiza(ok=False, ROMM_SWITCH_DIR=fora)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn(f"A pasta {fora} não existe", p.stderr)
        self.assertFalse(os.path.exists(fora))
        self.assertEqual(sorted(os.listdir(self.gc)), ["g.iso", "g2.iso"])
        self.assertEqual(os.listdir(self.wii), ["w2.wad"])
        self.assertEqual(self.indice()["switch1/s.nsp"], antes["switch1/s.nsp"])
        self.assertIn("gc/g2.iso", self.indice())


# --- save do Switch ---

def extradata(titulo, tipo, usuario=1):
    return (int(titulo, 16).to_bytes(8, "little") + usuario.to_bytes(16, "little")
            + bytes(8) + bytes([tipo])).ljust(512, b"\0")


def arvore(raiz):
    """{caminho: bytes; pasta vazia termina em / e vale None}"""
    achado = {}
    for pasta, subpastas, nomes in os.walk(raiz):
        rel = os.path.relpath(pasta, raiz)
        rel = "" if rel == "." else rel + "/"
        if rel and not subpastas and not nomes:
            achado[rel] = None
        for n in nomes:
            with open(os.path.join(pasta, n), "rb") as f:
                achado[rel + n] = f.read()
    return achado


def planta(raiz, arquivos):
    os.makedirs(raiz, exist_ok=True)
    for nome, dados in arquivos.items():
        destino = os.path.join(raiz, nome)
        os.makedirs(destino if dados is None else os.path.dirname(destino), exist_ok=True)
        if dados is not None:
            with open(destino, "wb") as f:
                f.write(dados)


def zip_switch(arquivos, prefixo=TITULO_ID + "/"):
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, dados in arquivos.items():
            if dados is None:
                z.mkdir(prefixo + nome.rstrip("/"))
            else:
                z.writestr(prefixo + nome, dados)
    return saida.getvalue()


VELHO = {"dados/principal.bin": b"velho" * 100, "dados/so_no_velho.bin": b"v",
         "gravacoes/": None}
NOVO = {"dados/principal.bin": b"novo" * 100, "outra/pasta/so_no_novo.bin": b"n",
        "vazia/": None}
OUTRO = {"dados/principal.bin": b"jogado" * 100}
# o 1/ de um jogo que travou no meio de uma escrita: não pode virar o save
SUJO = {"dados/principal.bin": b"pela met"}

# emulador falso do Switch: conta o que viu em 0/, grava o que mandarem e sai
RYUJINX_FALSO = r"""
import json, os, sys
plano, pasta, registro = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3]
viu = {}
for p, _, nomes in os.walk(os.path.join(pasta, "0")):
    for n in nomes:
        if not os.path.isfile(os.path.join(p, n)):  # abrir um fifo travaria o falso
            continue
        with open(os.path.join(p, n), "rb") as f:
            viu[os.path.relpath(os.path.join(p, n), os.path.join(pasta, "0"))] = f.read().hex()
with open(registro, "a") as f:
    f.write(json.dumps({"viu": viu}) + "\n")
for trabalho in ("1", "0"):
    for nome, conteudo in plano.items():
        destino = os.path.join(pasta, trabalho, nome)
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "wb") as f:
            f.write(bytes.fromhex(conteudo))
"""

# roda o programa falhando (erro) ou morrendo (queda) na n-ésima chamada de os.<funcao>
QUEBRA = r"""
import errno, os, runpy, sys
funcao, n, modo, marca, programa = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
original, contadas = getattr(os, funcao), []
def falha(*a, **k):
    contadas.append(1)
    if len(contadas) == n or (modo == "sempre" and len(contadas) > n):
        open(marca, "w").close()
        if modo == "queda":
            os._exit(99)
        raise OSError(errno.ENOSPC, "disco cheio")
    return original(*a, **k)
setattr(os, funcao, falha)
sys.argv = [programa, *sys.argv[6:]]
runpy.run_path(programa, run_name="__main__")
"""


class Switch(Base):
    def setUp(self):
        super().setUp()
        self.jogo_switch = os.path.join(self.switch, JOGO_SWITCH)
        with open(self.jogo_switch, "wb") as f:
            f.write(NSP)
        self.estado["outros"] = {"switch": [rom_com_extras(SWITCH_ROM, JOGO_SWITCH, NSP)]}
        self.atualiza()
        self.estado["pedidos"].clear()
        self.emulador = os.path.join(self.tmp, "ryujinx-falso.py")
        with open(self.emulador, "w") as f:
            f.write(RYUJINX_FALSO)
        # a numeração das pastas não diz o jogo; a BCAT e a de outro jogo não se tocam
        self.bcat = self.cria_pasta(1, TITULO_ID, 2, {"bcat.bin": b"bcat"})
        self.alheio = self.cria_pasta(2, OUTRO_ID, 1, {"alheio.bin": b"m"})
        self.pasta = os.path.join(self.ryujinx, f"{3:016x}")

    def tearDown(self):
        intocadas = (arvore(self.bcat), arvore(self.alheio))
        super().tearDown()
        self.assertEqual(intocadas, (self.foto_pasta({"bcat.bin": b"bcat"}, 2, TITULO_ID),
                                     self.foto_pasta({"alheio.bin": b"m"}, 1, OUTRO_ID)))

    # apoio
    def foto_pasta(self, arquivos, tipo, titulo):
        foto = {"ExtraData0": extradata(titulo, tipo), "ExtraData1": extradata(titulo, tipo),
                ".lock": b""}
        foto.update({f"{d}/{n}": v for d in "01" for n, v in arquivos.items()})
        return foto

    def cria_pasta(self, numero, titulo, tipo, arquivos):
        pasta = os.path.join(self.ryujinx, f"{numero:016x}")
        planta(pasta, self.foto_pasta(arquivos, tipo, titulo))
        for trabalho in "01":  # existem mesmo sem save
            os.makedirs(os.path.join(pasta, trabalho), exist_ok=True)
        return pasta

    def poe(self, arquivos):
        if os.path.exists(self.pasta):
            shutil.rmtree(self.pasta)
        self.cria_pasta(3, TITULO_ID, 1, arquivos)

    def salvo(self):
        return arvore(os.path.join(self.pasta, "0"))

    def como_o_ryujinx_le(self):
        """0 é o que vale; sem ele o commit parou no meio e vale o 1."""
        zero = os.path.join(self.pasta, "0")
        return arvore(zero if os.path.isdir(zero) else os.path.join(self.pasta, "1"))

    def raiz(self):
        return sorted(os.listdir(self.pasta))

    def no_servidor(self, dados):
        guarda_no_servidor(self.estado, SWITCH_ROM, dados)

    def atual(self):
        return self.estado["saves"][-1]["dados"] if self.estado["saves"] else None

    def base(self):
        try:
            with open(os.path.join(self.dados_do_programa, "estado.json")) as f:
                return json.load(f).get("base", {}).get(str(SWITCH_ROM))
        except FileNotFoundError:
            return None

    def linha(self, **grava):
        plano = {n: d.hex() for n, d in grava.items()}
        return ["abre", sys.executable, "-I", self.emulador, json.dumps(plano), self.pasta,
                self.saida, self.jogo_switch]

    def joga(self, resposta="esc", grava={}, **env):
        p = self.roda(*self.linha(**grava), ZRESPOSTA=resposta, **env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.sem_token(p)
        self.assertNotIn("Traceback", p.stderr)
        self.assertTrue(self.rodou(), "o jogo não abriu")
        return p

    def viu(self):
        return {n: bytes.fromhex(d) for n, d in self.rodou()[0]["viu"].items()}

    def combina(self, arquivos):
        self.poe(arquivos)
        self.no_servidor(zip_switch(arquivos))
        self.joga()
        self.assertEqual(self.base(), hash_do_romm(zip_switch(arquivos)))
        self.estado["pedidos"].clear()
        self.estado["envios"].clear()
        os.unlink(self.saida)

    def copias(self):
        return [arvore(p) for p in sorted(glob.glob(os.path.join(
            self.dados_do_programa, "saves-antigos", TITULO_ID, "*")))]

    def nada_trocado(self, p, trecho, arquivos=VELHO):
        self.assertEqual(self.salvo(), arquivos, p.stderr)
        self.assertEqual(arvore(os.path.join(self.pasta, "1")), arquivos)
        self.assertEqual(self.raiz(), [".lock", "0", "1", "ExtraData0", "ExtraData1"])
        self.assertIn(trecho, p.stderr)


def so_arquivos(arquivos):
    return {n: d for n, d in arquivos.items() if d is not None}


class SwitchSync(Switch):
    def test_ida(self):
        self.poe(VELHO)
        p = self.joga()
        [envio] = self.estado["envios"]
        self.assertEqual((envio["nome"], envio["rom_id"], envio["overwrite"]),
                         (JOGO_SWITCH[:-4] + ".zip", str(SWITCH_ROM), "false"))
        with zipfile.ZipFile(io.BytesIO(envio["dados"])) as z:
            self.assertEqual(sorted(z.namelist()), sorted(f"{TITULO_ID}/{n}" for n in VELHO))
            for n, d in so_arquivos(VELHO).items():
                self.assertEqual(z.read(f"{TITULO_ID}/{n}"), d)
        soma = md5("\n".join(f"{TITULO_ID}/{n}:{md5(d)}"
                             for n, d in sorted(so_arquivos(VELHO).items())).encode())
        self.assertEqual((envio["content_hash"], self.base()), (soma, soma))
        self.assertEqual(self.salvo(), VELHO, p.stderr)

    def test_volta_e_volta_de_novo(self):
        self.poe({})  # o jogo foi aberto, mas nunca salvou
        self.no_servidor(zip_switch(NOVO))
        self.joga()
        self.assertEqual(self.viu(), so_arquivos(NOVO))
        self.assertEqual(self.salvo(), NOVO)
        self.assertEqual(arvore(os.path.join(self.pasta, "1")), NOVO)
        self.assertEqual(self.raiz(), [".lock", "0", "1", "ExtraData0", "ExtraData1"])
        with open(os.path.join(self.pasta, "ExtraData0"), "rb") as f:
            self.assertEqual(f.read(), extradata(TITULO_ID, 1))
        self.assertEqual((self.base(), self.copias(), self.estado["envios"]),
                         (hash_do_romm(zip_switch(NOVO)), [], []))
        # o celular salvou de novo: aqui está igual à base, baixa e guarda a cópia com a árvore
        self.no_servidor(zip_switch(VELHO))
        self.joga()
        self.assertEqual(self.salvo(), VELHO)
        self.assertEqual(self.copias(), [NOVO])

    def test_joga_salva_e_envia(self):
        self.combina(VELHO)
        self.joga(grava={"dados/principal.bin": b"depois do jogo"})
        [envio] = self.estado["envios"]
        self.assertEqual(envio["content_hash"], hash_do_romm(envio["dados"]))
        self.assertEqual(self.base(), envio["content_hash"])

    def test_um_arquivo_so_vai_em_zip(self):
        self.poe({"a.bin": b"a"})
        self.joga()
        [envio] = self.estado["envios"]
        self.assertTrue(envio["dados"].startswith(b"PK"))
        self.assertEqual(envio["content_hash"], md5(f"{TITULO_ID}/a.bin:{md5(b'a')}".encode()))

    def test_iguais_so_grava_a_base(self):
        self.poe(VELHO)
        self.no_servidor(zip_switch(VELHO))
        self.joga()
        self.assertEqual((self.estado["envios"], self.copias()), ([], []))
        self.assertEqual([p for p in self.estado["pedidos"] if "/content?" in p["path"]], [])
        self.assertEqual(self.base(), hash_do_romm(zip_switch(VELHO)))

    def test_conflito_escolhe_notebook(self):
        self.poe(VELHO)
        self.no_servidor(zip_switch(NOVO))
        self.joga(resposta="0")
        self.assertEqual(self.salvo(), VELHO)
        self.assertEqual(self.estado["envios"][-1]["overwrite"], "true")
        self.assertEqual(hash_do_romm(self.atual()), self.base())
        self.assertEqual(self.base(), hash_do_romm(zip_switch(VELHO)))

    def test_conflito_escolhe_servidor(self):
        self.poe(VELHO)
        self.no_servidor(zip_switch(NOVO))
        self.joga(resposta="1")
        self.assertEqual(self.viu(), so_arquivos(NOVO))
        self.assertEqual((self.salvo(), self.copias()), (NOVO, [VELHO]))
        self.assertEqual(self.estado["envios"], [])

    def test_conflito_sem_escolha(self):
        self.poe(VELHO)
        self.no_servidor(zip_switch(NOVO))
        self.joga(grava={"dados/principal.bin": b"jogado"})
        self.assertEqual((self.estado["envios"], self.copias(), self.base()), ([], [], None))

    def recusa(self, caso, servidor):
        with self.subTest(caso=caso):
            self.estado["saves"].clear()
            self.no_servidor(servidor)
            self.estado["negocia_corpo"] = json.dumps({"operations": [{
                "rom_id": SWITCH_ROM, "slot": "autosave", "save_id": 1,
                "server_content_hash": caso_hash(servidor)}]}).encode()
            p = self.joga(resposta="1")
            self.nada_trocado(p, "não é um save válido")
            self.assertEqual(self.copias(), [])
            os.unlink(self.saida)

    def test_prefixo_errado(self):
        self.poe(VELHO)
        arquivos = {"dados/principal.bin": b"x"}
        self.no_servidor(zip_switch(arquivos))  # para o aparelho ser registrado
        for caso, prefixo in (("sem prefixo", ""), ("outro jogo", f"{OUTRO_ID}/"),
                              ("minúsculo", TITULO_ID.lower() + "/"),
                              ("colado", TITULO_ID), ("um nível acima", f"x/{TITULO_ID}/")):
            self.recusa(caso, zip_switch(arquivos, prefixo))
        misto = io.BytesIO()
        with zipfile.ZipFile(misto, "w") as z:
            z.writestr(f"{TITULO_ID}/bom.bin", b"x")
            z.writestr("solto.bin", b"x")
        self.recusa("um fora do prefixo", misto.getvalue())

    def test_zip_malicioso(self):
        self.poe(VELHO)
        self.no_servidor(zip_switch(VELHO))
        p_ = TITULO_ID + "/"

        def monta(*entradas, compressao=zipfile.ZIP_STORED):
            saida = io.BytesIO()
            with zipfile.ZipFile(saida, "w", compressao) as z, warnings.catch_warnings():
                warnings.simplefilter("ignore")
                for nome, dados in entradas:
                    z.writestr(nome, dados)
            return saida.getvalue()

        def especial(tipo):
            info = zipfile.ZipInfo(p_ + "atalho")
            info.external_attr = (tipo | 0o777) << 16
            return monta((info, "/etc/passwd"))

        casos = {
            "..": monta((p_ + "../fora.bin", b"x")),
            ".. no meio": monta((p_ + "a/../../fora.bin", b"x")),
            "ponto": monta((p_ + "./a", b"x")),
            "barra dupla": monta((p_ + "/abs.bin", b"x")),
            "absoluto": monta((os.path.join(self.tmp, "abs.bin"), b"x")),
            "barra invertida": monta((p_ + "a\\b", b"x")),
            "controle": monta((p_ + "a\nb", b"x")),
            "nulo": monta((p_ + "aXb", b"x")).replace(b"aXb", b"a\0b"),
            "symlink": especial(0o120000),
            "fifo": especial(0o010000),
            "repetido": monta((p_ + "a", b"1"), (p_ + "a", b"2")),
            "arquivo e pasta": monta((p_ + "a", b"1"), (p_ + "a/b", b"2")),
            "pasta e arquivo": monta((p_ + "a/", b""), (p_ + "a", b"2")),
            "nome comprido": monta((p_ + "a" * 250, b"x")),
            "pasta com conteúdo": monta((p_ + "a/", b"x"), (p_ + "b", b"x")),
            "bzip2": monta((p_ + "a", b"x"), compressao=zipfile.ZIP_BZIP2),
            "só pastas": monta((p_ + "a/", b"")),
            "vazio": b"PK\x05\x06" + bytes(18),
            "lixo": b"PK\x03\x04lixo",
            "cru": b"isto nao e zip",
            "entradas demais": monta(*((p_ + str(i), b"") for i in range(10_001))),
            "crc errado": monta((p_ + "a", b"AAAAAAAA")).replace(b"AAAAAAAA", b"AAAAAAAB"),
        }
        for caso, servidor in casos.items():
            self.recusa(caso, servidor)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "abs.bin")))
        self.assertFalse(os.path.exists(os.path.join(self.pasta, "fora.bin")))

    def test_limites_de_tamanho(self):
        self.poe(VELHO)
        self.no_servidor(zip_switch(VELHO))
        grande = io.BytesIO()
        with zipfile.ZipFile(grande, "w", zipfile.ZIP_DEFLATED) as z:
            with z.open(f"{TITULO_ID}/zeros", "w") as f:
                for _ in range(257):
                    f.write(bytes(1 << 20))
        self.recusa("aberto demais", grande.getvalue())
        del self.estado["negocia_corpo"]
        # e o daqui: grande aberto ou que não encolhe no pacote
        for tamanho, dados in ((257 << 20, None), (65 << 20, os.urandom(65 << 20))):
            with self.subTest(tamanho=tamanho):
                self.poe(VELHO)
                with open(os.path.join(self.pasta, "0", "grande"), "wb") as f:
                    if dados:
                        f.write(dados)
                    else:
                        f.truncate(tamanho)
                self.estado["pedidos"].clear()
                p = self.joga()
                self.assertIn("tamanho máximo", p.stderr)
                self.assertEqual((self.estado["envios"], self.estado["pedidos"]), ([], []))

    def test_aceita_entradas_de_pasta(self):
        self.poe(VELHO)
        saida = io.BytesIO()
        with zipfile.ZipFile(saida, "w") as z:
            for pasta in ("", "dados", "vazia"):
                z.mkdir(f"{TITULO_ID}/{pasta}".rstrip("/"))
            z.writestr(f"{TITULO_ID}/dados/s.bin", b"s")
        self.no_servidor(saida.getvalue())
        self.joga(resposta="1")
        self.assertEqual(self.salvo(), {"dados/s.bin": b"s", "vazia/": None})

    def test_dois_perfis(self):
        self.poe(VELHO)
        outra = self.cria_pasta(4, TITULO_ID, 1, NOVO)
        antes = arvore(outra)
        self.no_servidor(zip_switch(OUTRO))
        p = self.joga(resposta="1")
        self.assertIn("mais de um perfil", p.stderr)
        self.assertEqual((self.salvo(), arvore(outra)), (VELHO, antes))
        self.assertEqual((self.estado["pedidos"], self.estado["envios"]), ([], []))

    def test_sem_pasta_nao_cria(self):
        self.no_servidor(zip_switch(NOVO))
        for raiz in (self.ryujinx, os.path.join(self.tmp, "nunca-aberto")):
            with self.subTest(raiz=raiz):
                antes = sorted(os.listdir(self.ryujinx))
                p = self.joga(ROMM_RYUJINX_SAVES=raiz)
                self.assertIn("Abra o jogo uma vez no Ryujinx", p.stderr)
                self.assertEqual(sorted(os.listdir(self.ryujinx)), antes)
                self.assertFalse(os.path.exists(os.path.join(self.tmp, "nunca-aberto")))
                self.assertEqual(self.estado["pedidos"], [])

    def test_commit_interrompido(self):
        self.no_servidor(zip_switch(NOVO))
        for caso in ("sem 0", "com _", "0 é atalho", "1 é atalho"):
            with self.subTest(caso=caso):
                self.poe(VELHO)
                if caso == "sem 0":
                    shutil.rmtree(os.path.join(self.pasta, "0"))
                elif caso == "com _":
                    os.mkdir(os.path.join(self.pasta, "_"))
                else:
                    trabalho = os.path.join(self.pasta, caso[0])
                    os.rename(trabalho, trabalho + "-real")
                    os.symlink(trabalho + "-real", trabalho)
                antes = arvore(self.pasta)
                p = self.joga(resposta="1")
                self.assertIn("não sincronizei", p.stderr)
                self.assertIn("gravação" if caso in ("sem 0", "com _") else "como esperado",
                              p.stderr)
                self.assertEqual(arvore(self.pasta), antes)
                self.assertEqual((self.estado["pedidos"], self.estado["envios"]), ([], []))

    def test_symlink_e_especial_no_save(self):
        self.no_servidor(zip_switch(NOVO))
        for caso in ("symlink", "symlink de pasta", "fifo", "barra invertida"):
            with self.subTest(caso=caso):
                self.poe(VELHO)
                alvo = os.path.join(self.pasta, "0", "dados", "a\\b")
                if caso == "symlink":
                    os.symlink(self.token, alvo)
                elif caso == "symlink de pasta":
                    os.symlink(self.tmp, alvo)
                elif caso == "fifo":
                    os.mkfifo(alvo)
                else:
                    open(alvo, "w").close()
                p = self.joga(resposta="1")
                self.assertIn("não sei copiar", p.stderr)
                self.assertTrue(os.path.lexists(alvo))
                self.assertEqual((self.estado["pedidos"], self.estado["envios"]), ([], []))

    def test_so_o_titulo_ligado(self):
        self.poe(VELHO)
        self.no_servidor(zip_switch(NOVO))
        for nome in (f"Jogo[{TITULO_ID[:-3]}800][US][v1].nsp",
                     f"DLC[{TITULO_ID[:-4]}F001].nsp", "Jogo sem id.nsp",
                     f"Outro Jogo[{OUTRO_ID}].nsp", f"Jogo[{TITULO_ID}].zip"):
            with self.subTest(nome=nome):
                self.jogo_switch = os.path.join(self.switch, nome)
                with open(self.jogo_switch, "wb") as f:
                    f.write(NSP)
                self.joga()
                self.assertEqual((self.estado["pedidos"], self.salvo()), ([], VELHO))

    def test_sem_indice_nao_sincroniza(self):
        self.poe(VELHO)
        with open(self.jogo_switch, "ab") as f:
            f.write(b"outro dump")
        p = self.joga()
        self.assertIn("romm-es-de atualiza", p.stderr)
        self.assertEqual(self.estado["pedidos"], [])


def caso_hash(dados):
    """O hash que o falso anuncia; para o zip que nem abre, o md5 cru."""
    try:
        return hash_do_romm(dados)
    except Exception:
        return md5(dados)


class SwitchTroca(Switch):
    TEMPORARIO = re.compile(r"\.romm-")

    def setUp(self):
        super().setUp()
        self.quebrador = os.path.join(self.tmp, "quebra.py")
        with open(self.quebrador, "w") as f:
            f.write(QUEBRA)
        self.marca = os.path.join(self.tmp, "quebrou")

    def recomeca(self):
        self.poe(VELHO)
        shutil.rmtree(os.path.join(self.pasta, "1"))
        planta(os.path.join(self.pasta, "1"), SUJO)
        self.estado["saves"].clear()
        self.no_servidor(zip_switch(NOVO))
        shutil.rmtree(self.dados_do_programa, ignore_errors=True)
        os.makedirs(self.dados_do_programa)
        with open(os.path.join(self.dados_do_programa, "indice.json"), "w") as f:
            json.dump({f"switch1/{JOGO_SWITCH}": {"rom_id": SWITCH_ROM, "tamanho": len(NSP)}}, f)
        for arquivo in (self.saida, self.marca, self.nlog):
            if os.path.exists(arquivo):
                os.unlink(arquivo)

    def quebra(self, funcao, n, modo):
        """Escolhe o save do servidor com a n-ésima chamada falhando. False: não houve n-ésima."""
        self.recomeca()
        p = subprocess.run(
            [sys.executable, "-I", self.quebrador, funcao, str(n), modo, self.marca, PROGRAMA,
             *self.linha()],
            env={**self.env, "ZRESPOSTA": "1"}, capture_output=True, text=True, timeout=30)
        self.sem_token(p)
        self.assertEqual(p.returncode, 99 if modo == "queda" and os.path.exists(self.marca) else 0,
                         p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return os.path.exists(self.marca)

    def inteiro(self, onde):
        lido = self.como_o_ryujinx_le()
        # pasta vazia não é save: basta a árvore ser exatamente uma das duas
        self.assertIn(lido, (VELHO, NOVO), onde)
        return "velho" if lido == VELHO else "novo"

    def sem_sobra(self, onde):
        self.assertEqual([n for n in self.raiz() if self.TEMPORARIO.match(n)], [], onde)

    def test_falha_em_cada_renomeacao(self):
        for n in itertools.count(1):
            if not self.quebra("rename", n, "erro"):
                break
            self.assertEqual(self.inteiro(n), "velho", n)
            self.assertEqual(self.salvo(), VELHO)
            self.assertEqual(arvore(os.path.join(self.pasta, "1")), SUJO)
            self.sem_sobra(n)
            self.assertEqual(self.copias(), [VELHO])
        self.assertEqual(n, 5)  # sai o 1, entra o 1, sai o 0, entra o 0
        self.assertEqual(self.salvo(), NOVO)

    def test_falha_em_cada_fsync(self):
        for n in itertools.count(1):
            if not self.quebra("fsync", n, "erro"):
                break
            # erro (sem queda) se desfaz ou vem depois da troca: o 0 nunca fica faltando
            self.assertIn((self.salvo(), arvore(os.path.join(self.pasta, "1"))),
                          ((VELHO, SUJO), (NOVO, NOVO)), n)
            self.sem_sobra(n)
        self.assertGreater(n, 10)

    def test_queda_em_cada_etapa_e_a_rodada_seguinte(self):
        estados = []
        for funcao in ("rename", "fsync", "mkdir"):
            for n in itertools.count(1):
                if not self.quebra(funcao, n, "queda"):
                    break
                onde = f"{funcao} {n}"
                estados.append((funcao, self.inteiro(onde)))
                # o Ryujinx, ao abrir, termina o commit; a rodada seguinte convive com a sobra
                zero = os.path.join(self.pasta, "0")
                if not os.path.isdir(zero):
                    p = self.joga()
                    self.assertIn("gravação", p.stderr, onde)
                    shutil.copytree(os.path.join(self.pasta, "1"), zero)
                p = self.joga(resposta="1")
                self.assertEqual(self.salvo(), NOVO, f"{onde}: {p.stderr}")
                self.assertEqual(arvore(os.path.join(self.pasta, "1")), NOVO, onde)
                self.sem_sobra(onde)
        self.assertEqual({v for f, v in estados if f == "rename"}, {"velho", "novo"})

    def test_desfazer_que_falha_deixa_um_save_inteiro(self):
        for n in range(1, 5):
            self.assertTrue(self.quebra("rename", n, "sempre"))
            self.inteiro(n)
            if n > 1:
                self.espera_notificacao(
                    os.path.join(self.dados_do_programa, "saves-antigos", TITULO_ID))

    def espera_notificacao(self, trecho):
        """Há outra notificação depois do jogo, e o notify-send não garante a ordem."""
        fim = time.monotonic() + 3
        while trecho not in str(self.notificacoes()) and time.monotonic() < fim:
            time.sleep(0.02)
        self.assertIn(trecho, str(self.notificacoes()))

    def test_save_que_muda_durante_a_troca(self):
        for caso, mexe in (
                ("arquivo mudou", {"dados/principal.bin": b"mudou"}),
                ("arquivo novo", {**VELHO, "novo.bin": b"n"}),
                ("pasta vazia nova", {**VELHO, "mais/": None})):
            with self.subTest(caso=caso):
                self.recomeca()
                zero = os.path.join(self.pasta, "0")
                self.estado["ao_baixar"] = lambda: planta(zero, mexe)
                p = self.joga(resposta="1")
                self.assertIn("mudou neste notebook", p.stderr)
                self.assertEqual(self.salvo(), {**VELHO, **mexe})
                self.assertEqual(arvore(os.path.join(self.pasta, "1")), SUJO)
                self.assertEqual(self.copias(), [])


class EmuladorAberto(Switch):
    """Cria processo com nome de emulador: não rodar em paralelo com as outras classes."""

    def falso(self):
        pasta = tempfile.mkdtemp(dir=self.tmp)
        falso = os.path.join(pasta, "Ryujinx")  # o kernel tira o comm do nome do script
        with open(falso, "w") as f:
            f.write("#!/bin/bash\nread\n")
        os.chmod(falso, 0o755)
        return falso

    def test_ryujinx_ja_aberto_nao_mexe_no_save(self):
        self.poe(VELHO)
        self.no_servidor(zip_switch(NOVO))
        p = subprocess.Popen([self.falso()], stdin=subprocess.PIPE)
        try:
            time.sleep(0.2)
            r = self.joga(resposta="1")
        finally:
            p.communicate()
        self.assertIn("havia um Ryujinx aberto", r.stderr)
        self.assertEqual((self.salvo(), self.estado["pedidos"]), (VELHO, []))
        self.joga(resposta="1")
        self.assertEqual(self.salvo(), NOVO)

    def test_ryujinx_aberto_no_meio_nao_troca(self):
        self.poe(VELHO)
        self.no_servidor(zip_switch(NOVO))
        falso, abertos = self.falso(), []

        def abre_outro():
            abertos.append(subprocess.Popen([falso], stdin=subprocess.PIPE))
            time.sleep(0.2)
        self.estado["ao_baixar"] = abre_outro
        try:
            p = self.joga(resposta="1")
        finally:
            for x in abertos:
                x.communicate()
        self.assertIn("Há um Ryujinx aberto", p.stderr)
        self.assertEqual((self.salvo(), self.copias()), (VELHO, []))


# --- config ---

# o que passaria por cima do arquivo
DO_AMBIENTE = ("ROMM_URL", "ROMM_ROMS_DIR", "ROMM_SWITCH_DIR", "ROMM_WII_DIR")


class Configuracao(Base):
    """Os valores vêm do arquivo: aqui as variáveis de ambiente que o cobrem saem."""

    def setUp(self):
        super().setUp()
        self.boa = self.config()
        for nome in DO_AMBIENTE:
            del self.env[nome]
        self.arquivo = self.env["ROMM_CONFIG_FILE"]
        self.casa = self.env["HOME"]

    def tres_consoles(self):
        self.estado["roms"] = [rom(1, "g.iso")]
        self.estado["outros"] = {"switch": [rom(10, "s.nsp")], "wii": [rom(30, "w.wad")]}

    def pastas(self, roms, switch, wii):
        for pasta in (os.path.join(roms, "gc"), switch, wii):
            os.makedirs(pasta, exist_ok=True)
        return roms, switch, wii

    def criados(self, roms, switch, wii):
        self.assertEqual([os.listdir(p) for p in (os.path.join(roms, "gc"), switch, wii)],
                         [["g.iso"], ["s.nsp"], ["w.wad"]])

    def test_valores_vem_do_arquivo(self):
        self.tres_consoles()
        self.atualiza()
        self.criados(self.boa["roms"], self.switch, self.wii)

    def test_til_nas_pastas(self):
        roms, switch, wii = (os.path.join(self.casa, n) for n in "rsw")
        self.pastas(roms, switch, wii)
        self.grava_config({**self.boa, "roms": "~/r", "switch": "~/s", "wii": "~/w"})
        self.tres_consoles()
        self.atualiza()
        self.criados(roms, switch, wii)

    def test_padroes_sem_a_chave(self):
        padrao = self.pastas(*(os.path.join(self.casa, *p.split("/"))
                               for p in ("ROMs", "Jogos/switch1", "Jogos/wii")))
        self.grava_config({"url": self.boa["url"]})
        self.tres_consoles()
        self.atualiza()
        self.criados(*padrao)

    def test_arquivo_no_lugar_padrao(self):
        os.unlink(self.arquivo)
        del self.env["ROMM_CONFIG_FILE"]  # o HOME é o falso
        self.grava_config(self.boa, os.path.join(self.casa, ".config", "romm", "romm-es-de.json"))
        self.tres_consoles()
        self.atualiza()
        self.criados(self.boa["roms"], self.switch, self.wii)

    def test_ambiente_acima_do_arquivo(self):
        fora = {c: os.path.join(self.tmp, f"do-arquivo-{c}") for c in ("roms", "switch", "wii")}
        self.grava_config({**self.boa, **fora, "url": "http://127.0.0.1:1"})
        self.tres_consoles()
        self.atualiza(ROMM_URL=self.boa["url"], ROMM_ROMS_DIR=self.boa["roms"],
                      ROMM_SWITCH_DIR=self.switch, ROMM_WII_DIR=self.wii)
        self.criados(self.boa["roms"], self.switch, self.wii)
        self.assertFalse(any(os.path.exists(p) for p in fora.values()))

    def test_url_so_no_ambiente(self):
        self.grava_config({k: v for k, v in self.boa.items() if k != "url"})
        self.tres_consoles()
        self.atualiza(ROMM_URL=self.boa["url"])
        self.criados(self.boa["roms"], self.switch, self.wii)

    def prepara_jogos(self):
        """Um marcador e um jogo já no disco cujo save está ligado, com a config boa."""
        self.jogo(1, "marcador.iso", b"conteudo" * 100)
        self.estado["roms"].append(rom(ROM_ID, JOGO_GC, DISCO))
        self.escreve(JOGO_GC, DISCO)
        self.atualiza()
        cartao = os.path.join(self.cartoes, "USA", "Card A")
        os.makedirs(cartao)
        with open(os.path.join(cartao, NOME_GCI), "wb") as f:
            f.write(gci())
        self.assertEqual(self.abre(JOGO_GC).returncode, 0)
        self.assertTrue(self.estado["envios"], "com a config boa este jogo sincroniza")
        return cartao

    def estraga(self, conteudo):
        """None apaga; uma função faz o que quiser no lugar do arquivo."""
        if os.path.isdir(self.arquivo):
            os.rmdir(self.arquivo)
        elif os.path.lexists(self.arquivo):
            os.unlink(self.arquivo)
        if callable(conteudo):
            conteudo(self.arquivo)
        elif conteudo is not None:
            self.grava_config(conteudo)

    def conferir_ruins(self, casos):
        cartao = self.prepara_jogos()
        for caso, (conteudo, trecho) in casos.items():
            with self.subTest(caso=caso):
                self.estraga(conteudo)
                for log in (self.saida, self.zlog):
                    if os.path.exists(log):
                        os.unlink(log)
                self.estado["pedidos"].clear()
                antes = self.foto()

                p = self.atualiza(ok=False)
                self.assertEqual(p.returncode, 1, p.stderr)
                for texto in (trecho, self.arquivo, "~/dotfiles/es-de/hooks/"):
                    self.assertIn(texto, p.stderr)
                self.assertNotIn("Traceback", p.stderr)

                p = self.abre("marcador.iso")
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertNotIn("Traceback", p.stderr)
                [janela] = self.erros_na_janela()
                for texto in (trecho, self.arquivo, "~/dotfiles/es-de/hooks/"):
                    self.assertIn(texto, janela)
                self.assertEqual(self.rodou(), [])

                p = self.abre(JOGO_GC)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertNotIn("Traceback", p.stderr)
                for texto in (trecho, self.arquivo, "sem sincronizar"):
                    self.assertIn(texto, p.stderr)
                self.assertEqual(len(self.rodou()), 1, "o jogo não abriu")

                self.assertEqual(self.estado["pedidos"], [])
                self.assertEqual(self.foto(), antes)
                self.assertEqual(os.listdir(cartao), [NOME_GCI])

    def test_config_ausente_ou_ilegivel(self):
        casos = {
            "ausente": (None, "não existe"),
            "pasta no lugar": (os.mkdir, "não é um arquivo"),
            "fifo": (os.mkfifo, "não é um arquivo"),
        }
        if os.geteuid():  # o root lê mesmo sem permissão
            def fechado(caminho):
                self.grava_config(self.boa)
                os.chmod(caminho, 0)
            casos["sem permissão"] = (fechado, "não pôde ser lido")
        self.conferir_ruins(casos)

    def test_config_json_invalido(self):
        self.conferir_ruins({
            "cortado": ("{", "não é um JSON válido"),
            "vazio": ("", "não é um JSON válido"),
            "não é utf-8": (b'{"url": "\xff"}', "não é um JSON válido"),
            "aninhado demais": ("[" * 100_000, "não é um JSON válido"),
        })

    def test_config_nao_e_objeto(self):
        self.conferir_ruins({c: (c, "não é um objeto JSON")
                             for c in ("[1]", "[]", '"texto"', "3", "null")})

    def test_config_com_tipo_errado(self):
        errados = [("url", 3), ("url", ""), ("url", "romm.example.com"), ("roms", ["~/ROMs"]),
                   ("switch", None), ("wii", ""), ("saves_gamecube", CODIGO),
                   ("saves_gamecube", [CODIGO[:5]]), ("saves_gamecube", [CODIGO.lower()]),
                   ("saves_gamecube", [123456]), ("saves_gamecube", None),
                   ("saves_switch", TITULO_ID), ("saves_switch", [TITULO_ID[:15]]),
                   ("saves_switch", ["G" * 16]), ("saves_switch", {TITULO_ID: 1})]
        self.conferir_ruins({f"{chave} = {valor!r}": ({**self.boa, chave: valor},
                                                      f'a chave "{chave}"')
                             for chave, valor in errados})

    def test_config_sem_url(self):
        sem = {k: v for k, v in self.boa.items() if k != "url"}
        self.conferir_ruins({"sem url": (sem, 'não tem a chave "url"'),
                             "objeto vazio": ({}, 'não tem a chave "url"')})

    def test_config_ruim_nao_vale_nem_com_o_ambiente(self):
        self.grava_config({**self.boa, "roms": 3})
        self.tres_consoles()
        p = self.atualiza(ok=False, ROMM_URL=self.boa["url"], ROMM_ROMS_DIR=self.boa["roms"])
        self.assertIn('a chave "roms"', p.stderr)
        self.assertEqual(self.estado["pedidos"], [])


class ConfigDoSwitch(Switch):
    def test_title_id_em_minuscula(self):
        self.grava_config(self.config(saves_switch=[TITULO_ID.lower()]))
        self.poe(VELHO)
        p = self.joga()
        self.assertEqual(len(self.estado["envios"]), 1, p.stderr)

    def test_sem_as_listas_nenhum_save_sincroniza(self):
        self.grava_config(self.config(saves_gamecube=None, saves_switch=None))
        self.poe(VELHO)
        p = self.joga()
        self.assertEqual((self.estado["pedidos"], self.salvo()), ([], VELHO), p.stderr)
        self.assertNotIn("romm-es-de.json", p.stderr)


if __name__ == "__main__":
    unittest.main()
