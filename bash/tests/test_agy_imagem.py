"""Testes do `bash/.local/bin/agy-imagem`.

Um `agy` falso fica na frente do PATH: grava num log o que recebeu, cria as
imagens que o teste mandar no `brain` do HOME falso e responde com o texto
pedido. Sem rede e sem o `agy` de verdade."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".local" / "bin" / "agy-imagem"
JPG = b"\xff\xd8\xff\xe0imagem"
NOME_GERADO = "gato_azul_1798119019468.jpg"
SEM_CAPACIDADE = ("Saved file path: None (generation failed with HTTP 503: "
                  "No capacity available for model x)")

# FAKE_AGY é uma lista com um passo por chamada: {"cria": [caminhos relativos ao
# brain], "resposta": "... {brain} ..."} ou {"dorme": s} ou {"cru", "rc"}.
AGY_FALSO = f"""#!{sys.executable}
import json, os, sys, time
log = os.path.join(os.environ["LOG_DIR"], "agy.json")
chamadas = json.load(open(log)) if os.path.exists(log) else []
cwd = os.getcwd()
chamadas.append({{"args": sys.argv[1:], "cwd": cwd, "arquivos": sorted(os.listdir(cwd)),
                 "stdin_tty": sys.stdin.isatty()}})
json.dump(chamadas, open(log, "w"))
passos = json.loads(os.environ["FAKE_AGY"])
passo = passos[min(len(chamadas), len(passos)) - 1]
time.sleep(passo.get("dorme", 0))
if "cru" in passo:
    sys.stdout.write(passo["cru"])
    sys.exit(passo.get("rc", 0))
brain = os.path.join(os.environ["HOME"], ".gemini", "antigravity-cli", "brain")
for rel in passo.get("cria", []):
    p = os.path.join(brain, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").write({JPG!r})
for rel in passo.get("vazios", []):
    p = os.path.join(brain, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").close()
print(json.dumps({{"status": "SUCCESS", "response": passo["resposta"].replace("{{brain}}", brain),
                  "duration_seconds": 10.0,
                  "usage": {{"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}}}}))
"""


def ok(resposta="Salvo em {brain}/c1/" + NOME_GERADO, cria=("c1/" + NOME_GERADO,)):
    return {"cria": list(cria), "resposta": resposta}


class AgyImagemTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fakebin = self.tmp / "bin"
        self.log = self.tmp / "log"
        self.destino = self.tmp / "destino"
        for d in (self.fakebin, self.log, self.destino):
            d.mkdir()
        agy = self.fakebin / "agy"
        agy.write_text(AGY_FALSO)
        agy.chmod(0o755)
        self.brain = self.tmp / ".gemini" / "antigravity-cli" / "brain"

    def rodar(self, *args, passos=None, script=SCRIPT):
        env = {
            "HOME": str(self.tmp),
            "PATH": f"{self.fakebin}:/usr/bin:/bin",
            "LOG_DIR": str(self.log),
            "FAKE_AGY": json.dumps(passos or [ok()]),
        }
        return subprocess.run([sys.executable, "-I", str(script), *args], env=env,
                              cwd=self.destino, capture_output=True, text=True)

    def chamadas(self):
        log = self.log / "agy.json"
        return json.loads(log.read_text()) if log.exists() else []

    def salvos(self):
        return sorted(p.name for p in self.destino.iterdir())

    def assertFalhou(self, r):
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")

    def test_sucesso_com_caminho_puro(self):
        r = self.rodar("um gato azul")
        self.assertEqual(r.returncode, 0, r.stderr)
        linhas = r.stdout.splitlines()
        self.assertEqual(linhas[0], str(self.destino / "gato_azul.jpg"))
        self.assertIn("total 120", linhas[-1])
        self.assertIn("10.0s", linhas[-1])
        self.assertEqual((self.destino / "gato_azul.jpg").read_bytes(), JPG)

    def test_sucesso_com_caminho_em_link_markdown_ou_crase(self):
        caminho = "{brain}/c1/" + NOME_GERADO
        for resposta in (f"Pronto: [{caminho}](file://{caminho}).",
                         f"[a imagem](file://{caminho})", f"Arquivo: `{caminho}`."):
            with self.subTest(resposta):
                shutil.rmtree(self.brain, ignore_errors=True)
                r = self.rodar("x", passos=[ok(resposta)])
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_trava_e_pedido_ao_agy(self):
        self.rodar("um gato azul")
        c = self.chamadas()[0]
        args = c["args"]
        cfg = json.loads(args[args.index("--settings") + 1])
        self.assertEqual(cfg["permissions"]["deny"],
                         ["write_file(*)", "command(*)", "execute_url(*)", "mcp(*)"])
        self.assertEqual(args[args.index("--output-format") + 1], "json")
        self.assertEqual(args[args.index("--print-timeout") + 1], "3m")
        pedido = args[args.index("-p") + 1]
        self.assertIn("image-generator", pedido)
        self.assertIn("um gato azul", pedido)
        self.assertEqual(c["arquivos"], [])
        self.assertFalse(c["stdin_tty"])
        self.assertFalse(Path(c["cwd"]).exists())

    def test_original_vai_para_a_pasta_e_fica_intacto(self):
        original = self.tmp / "foto.PNG"
        original.write_bytes(b"original")
        r = self.rodar("--original", str(original), "troque a cor")
        self.assertEqual(r.returncode, 0, r.stderr)
        c = self.chamadas()[0]
        self.assertEqual(c["arquivos"], ["original.png"])
        self.assertIn("original.png", c["args"][c["args"].index("-p") + 1])
        self.assertEqual(original.read_bytes(), b"original")

    def test_original_recusado_nao_chama_o_agy(self):
        segredo = self.tmp / "segredo.txt"
        segredo.write_text("x")
        elo = self.tmp / "foto.png"
        elo.symlink_to(segredo)
        for original in (segredo, elo, self.tmp / "nao-existe.png", self.destino):
            with self.subTest(original.name):
                self.assertFalhou(self.rodar("--original", str(original), "x"))
                self.assertEqual(self.chamadas(), [])

    def test_503_seguido_de_sucesso(self):
        r = self.rodar("x", passos=[{"resposta": SEM_CAPACIDADE}, ok()])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.chamadas()), 2)
        self.assertIn("total 240", r.stdout)
        self.assertIn("20.0s", r.stdout)

    def test_503_duas_vezes_falha(self):
        r = self.rodar("x", passos=[{"resposta": SEM_CAPACIDADE}])
        self.assertFalhou(r)
        self.assertEqual(len(self.chamadas()), 2)
        self.assertIn("No capacity", r.stderr)
        self.assertIn("total 240", r.stderr)
        self.assertEqual(self.salvos(), [])

    def test_success_sem_arquivo_falha_e_nao_repete(self):
        for resposta in ("Pronto!", "Salvo em {brain}/c1/nao_existe.jpg", "não consegui"):
            with self.subTest(resposta):
                (self.log / "agy.json").unlink(missing_ok=True)
                r = self.rodar("x", passos=[{"resposta": resposta}])
                self.assertFalhou(r)
                self.assertEqual(len(self.chamadas()), 1)
                self.assertEqual(self.salvos(), [])

    def test_caminho_nao_aceito(self):
        fora = self.tmp / "fora.jpg"
        fora.write_bytes(JPG)
        antigo = self.brain / "c0" / "antigo.jpg"
        antigo.parent.mkdir(parents=True)
        antigo.write_bytes(JPG)
        (self.brain / "c0" / "elo.jpg").symlink_to(fora)
        casos = {
            "fora do brain": ok(str(fora), []),
            "symlink para fora": ok("{brain}/c0/elo.jpg", []),
            "com ..": ok("{brain}/../../../fora.jpg", []),
            "de outra chamada": ok("{brain}/c0/antigo.jpg", []),
            "copia interna": ok("{brain}/c1/.tempmediaStorage/m.jpg",
                                ["c1/.tempmediaStorage/m.jpg"]),
        }
        for nome, passo in casos.items():
            with self.subTest(nome):
                self.assertFalhou(self.rodar("x", passos=[passo]))
                self.assertEqual(self.salvos(), [])

    def test_arquivo_vazio_falha(self):
        passo = {"vazios": ["c1/v.jpg"], "resposta": "Salvo em {brain}/c1/v.jpg"}
        r = self.rodar("x", passos=[passo])
        self.assertFalhou(r)
        self.assertIn("nenhuma imagem nova", r.stderr)
        self.assertTrue((self.brain / "c1" / "v.jpg").exists())
        self.assertEqual(self.salvos(), [])

    def test_saida_pasta_ganha_sufixo_e_nao_sobrescreve(self):
        pasta = self.tmp / "imagens"
        pasta.mkdir()
        (pasta / "gato_azul.jpg").write_text("antes")
        (pasta / "gato_azul-2.jpg").symlink_to(self.tmp / "nao-existe")
        r = self.rodar("--saida", str(pasta), "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], str(pasta / "gato_azul-3.jpg"))
        self.assertEqual((pasta / "gato_azul.jpg").read_text(), "antes")
        self.assertFalse((self.tmp / "nao-existe").exists())

    def test_saida_arquivo_que_existe_falha_antes_do_agy(self):
        for existe, pedido in (("a.jpg", "a.jpg"), ("b.jpg", "b.png"), ("c.jpg", "c")):
            with self.subTest(pedido):
                (self.destino / existe).write_text("antes")
                r = self.rodar("--saida", pedido, "x")
                self.assertFalhou(r)
                self.assertIn("já existe", r.stderr)
                self.assertEqual(self.chamadas(), [])
                self.assertEqual((self.destino / existe).read_text(), "antes")

    def test_saida_arquivo_usa_a_extensao_do_formato_real(self):
        for pedido, final, avisa in (("a.jpg", "a.jpg", False), ("b.jpeg", "b.jpeg", False),
                                     ("c.png", "c.jpg", True), ("d", "d.jpg", False)):
            with self.subTest(pedido):
                shutil.rmtree(self.brain, ignore_errors=True)
                r = self.rodar("--saida", pedido, "x")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.splitlines()[0], str(self.destino / final))
                self.assertEqual("aviso" in r.stderr, avisa, r.stderr)

    def test_saida_invalida_falha_antes_do_agy(self):
        for saida in ("notas.txt", "nao-existe/a.jpg", "nao-existe/", ""):
            with self.subTest(saida):
                self.assertFalhou(self.rodar("--saida", saida, "x"))
                self.assertEqual(self.chamadas(), [])

    def test_timeout_do_agy(self):
        # O agy-imagem dá 30s de folga além do --timeout; a cópia encurta a folga.
        pasta = self.tmp / "copia"
        pasta.mkdir()
        shutil.copy(SCRIPT, pasta / "agy-imagem")
        midia = SCRIPT.with_name("agy-midia").read_text()
        curto = midia.replace("FOLGA_SUBPROCESSO = 30", "FOLGA_SUBPROCESSO = 0")
        self.assertNotEqual(curto, midia)
        (pasta / "agy-midia").write_text(curto)
        r = self.rodar("--timeout", "1s", "x", passos=[{"dorme": 5, "resposta": "x"}],
                       script=pasta / "agy-imagem")
        self.assertFalhou(r)
        self.assertIn("não terminou em 1s", r.stderr)
        self.assertEqual(len(self.chamadas()), 1)

    def test_falha_do_agy_nao_repete(self):
        r = self.rodar("x", passos=[{"cru": "isto não é json", "rc": 1}])
        self.assertFalhou(r)
        self.assertEqual(len(self.chamadas()), 1)

    def test_funciona_por_symlink_como_no_stow(self):
        elo = self.tmp / "agy-imagem"
        elo.symlink_to(SCRIPT)
        r = self.rodar("x", script=elo)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_timeout_invalido_ou_sem_pedido(self):
        for args in (("--timeout", "0s", "x"), ("",), ()):
            with self.subTest(args):
                self.assertFalhou(self.rodar(*args))
                self.assertEqual(self.chamadas(), [])

    # --- validador do hook -----------------------------------------------

    def hook(self, entrada):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), "--valida-hook"],
                              input=entrada, capture_output=True, text=True)

    def comando(self, comando):
        return self.hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": comando}}))

    def test_hook_libera(self):
        for cmd in ('agy-imagem "um gato; azul | (fofo)"',
                    "agy-imagem --original a.png --saida /tmp/b.jpg 'troque a cor'"):
            with self.subTest(cmd):
                r = self.comando(cmd)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_hook_bloqueia(self):
        for cmd in ("agy-imagem x; ls", "agy-imagem x && ls", "agy-imagem x | cat",
                    "agy-imagem x > o", "agy-imagem x\nls", 'agy-imagem "$HOME"',
                    "agy-imagem `ls`", "./agy-imagem x", "agy-midia a.mp3 x",
                    "agy-imagem2 x", 'agy-imagem "x', "agy-imagem --valida-hook", "ls", ""):
            with self.subTest(cmd):
                r = self.comando(cmd)
                self.assertEqual(r.returncode, 2, f"{cmd!r} passou")
                self.assertIn("agy-imagem: comando bloqueado", r.stderr)
                self.assertIn("Forma aceita: agy-imagem [--original", r.stderr)

    def test_hook_falha_fechada_com_evento_ruim(self):
        for entrada in ("nao e json", "[]", '{"tool_name": "Bash"}',
                        '{"tool_name": "Bash", "tool_input": {"command": 3}}'):
            with self.subTest(entrada):
                self.assertEqual(self.hook(entrada).returncode, 2)


if __name__ == "__main__":
    unittest.main()
