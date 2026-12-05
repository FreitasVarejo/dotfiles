"""Testes do `bash/.local/bin/agy-midia`.

Um `agy` e um `yt-dlp` falsos ficam na frente do PATH: gravam os argumentos e o
cwd que receberam num log JSON e devolvem o que o teste mandar por variável de
ambiente. Sem rede e sem o `agy` de verdade."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".local" / "bin" / "agy-midia"

AGY_FALSO = f"""#!{sys.executable}
import json, os, sys
alvo = os.path.join(os.environ["LOG_DIR"], "agy.json")
cwd = os.getcwd()
arquivos = {{}}
for nome in os.listdir(cwd):
    p = os.path.join(cwd, nome)
    arquivos[nome] = os.path.realpath(p) if os.path.islink(p) else "(arquivo)"
json.dump({{"args": sys.argv[1:], "cwd": cwd, "arquivos": arquivos,
           "stdin_tty": sys.stdin.isatty()}}, open(alvo, "w"))
sys.stdout.write(os.environ.get("FAKE_AGY_STDOUT", ""))
sys.stderr.write(os.environ.get("FAKE_AGY_STDERR", ""))
sys.exit(int(os.environ.get("FAKE_AGY_RC", "0")))
"""

YTDLP_FALSO = f"""#!{sys.executable}
import json, os, sys
json.dump({{"args": sys.argv[1:]}}, open(os.path.join(os.environ["LOG_DIR"], "ytdlp.json"), "w"))
rc = int(os.environ.get("FAKE_YTDLP_RC", "0"))
if rc:
    sys.stderr.write("ERROR: download falhou")
    sys.exit(rc)
modelo = sys.argv[sys.argv.index("-o") + 1]
ext = os.environ.get("FAKE_YTDLP_EXT") or ("mp4" if "--merge-output-format" in sys.argv else "m4a")
open(modelo.replace("%(ext)s", ext), "w").write("dados")
"""


def sucesso(resposta="Olá mundo.", **extra):
    d = {
        "conversation_id": "c1", "status": "SUCCESS", "response": resposta,
        "duration_seconds": 12.5, "num_turns": 2,
        "usage": {"input_tokens": 100, "output_tokens": 20, "thinking_tokens": 5,
                  "cache_read_tokens": 7, "total_tokens": 132},
    }
    d.update(extra)
    return json.dumps(d)


class AgyMidiaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.fakebin = cls.tmp / "bin"
        cls.fakebin.mkdir()
        for nome, texto in (("agy", AGY_FALSO), ("yt-dlp", YTDLP_FALSO)):
            f = cls.fakebin / nome
            f.write_text(texto)
            f.chmod(0o755)
        cls.log = cls.tmp / "log"
        cls.log.mkdir()
        cls.audio = cls.tmp / "fala.mp3"
        cls.audio.write_text("áudio")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def rodar(self, *args, agy_out=None, agy_rc=0, agy_err="", ytdlp_rc=0, path=None, ytdlp_ext=""):
        for f in self.log.iterdir():
            f.unlink()
        env = {
            "HOME": str(self.tmp),
            "PATH": path if path is not None else f"{self.fakebin}:/usr/bin:/bin",
            "LOG_DIR": str(self.log),
            "FAKE_AGY_STDOUT": sucesso() if agy_out is None else agy_out,
            "FAKE_AGY_RC": str(agy_rc),
            "FAKE_AGY_STDERR": agy_err,
            "FAKE_YTDLP_RC": str(ytdlp_rc),
            "FAKE_YTDLP_EXT": ytdlp_ext,
        }
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], env=env,
                              capture_output=True, text=True)

    def chamada(self, nome="agy"):
        return json.loads((self.log / f"{nome}.json").read_text())

    # --- modo normal -----------------------------------------------------

    def test_trava_e_json_em_toda_chamada(self):
        r = self.rodar(str(self.audio), "Transcreva.")
        self.assertEqual(r.returncode, 0, r.stderr)
        args = self.chamada()["args"]
        i = args.index("--settings")
        cfg = json.loads(args[i + 1])
        self.assertEqual(cfg["permissions"]["deny"],
                         ["write_file(*)", "command(*)", "execute_url(*)", "mcp(*)"])
        self.assertEqual(args[args.index("--output-format") + 1], "json")
        self.assertEqual(args[args.index("--print-timeout") + 1], "5m")
        self.assertIn("-p", args)
        self.assertIn("Transcreva.", args[args.index("-p") + 1])

    def test_timeout_repassado(self):
        self.rodar("--timeout", "90s", str(self.audio), "x")
        args = self.chamada()["args"]
        self.assertEqual(args[args.index("--print-timeout") + 1], "90s")

    def test_timeout_invalido_nao_chama_o_agy(self):
        for ruim in ("abc", "0s", "0m"):
            with self.subTest(timeout=ruim):
                r = self.rodar("--timeout", ruim, str(self.audio), "x")
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("--timeout inválido", r.stderr)
                self.assertFalse((self.log / "agy.json").exists())

    def test_local_vira_symlink_e_cwd_e_a_pasta_temporaria(self):
        self.rodar(str(self.audio), "x")
        c = self.chamada()
        self.assertEqual(c["arquivos"], {"midia.mp3": os.path.realpath(self.audio)})
        self.assertNotEqual(os.path.realpath(c["cwd"]), os.path.realpath(self.audio.parent))
        self.assertIn("midia.mp3", c["args"][c["args"].index("-p") + 1])
        self.assertFalse(c["stdin_tty"])

    def test_pasta_temporaria_some_no_sucesso_e_na_falha(self):
        self.rodar(str(self.audio), "x")
        self.assertFalse(Path(self.chamada()["cwd"]).exists())
        r = self.rodar(str(self.audio), "x", agy_rc=3, agy_out=json.dumps(
            {"status": "ERROR", "response": "", "error": "timeout"}))
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(Path(self.chamada()["cwd"]).exists())

    def test_extensao_fora_da_lista_nao_chama_o_agy(self):
        for nome in ("segredo.txt", "chave.pem", "semextensao", "audio.mp3.txt"):
            with self.subTest(nome):
                f = self.tmp / nome
                f.write_text("conteudo")
                r = self.rodar(str(f), "x")
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("extensão recusada", r.stderr)
                self.assertFalse((self.log / "agy.json").exists())

    def test_symlink_vale_a_extensao_do_arquivo_real(self):
        real = self.tmp / "segredo.txt"
        real.write_text("conteudo")
        elo = self.tmp / "foto.png"
        if elo.is_symlink():
            elo.unlink()
        elo.symlink_to(real)
        r = self.rodar(str(elo), "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(".txt", r.stderr)
        self.assertFalse((self.log / "agy.json").exists())

    def test_extensao_em_maiuscula_e_aceita(self):
        f = self.tmp / "FALA.MP3"
        f.write_text("audio")
        r = self.rodar(str(f), "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.chamada()["arquivos"], {"midia.mp3": os.path.realpath(f)})

    def test_download_com_extensao_fora_da_lista_falha(self):
        r = self.rodar("https://exemplo.com/v", "x", ytdlp_ext="html")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("extensão recusada", r.stderr)
        self.assertFalse((self.log / "agy.json").exists())

    def test_arquivo_inexistente_ou_pasta(self):
        for alvo in (str(self.tmp / "nao-existe.mp3"), str(self.tmp)):
            r = self.rodar(alvo, "x")
            self.assertNotEqual(r.returncode, 0)
            self.assertFalse((self.log / "agy.json").exists())

    def test_url_baixa_audio(self):
        r = self.rodar("https://exemplo.com/v", "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        args = self.chamada("ytdlp")["args"]
        self.assertEqual(args[args.index("-f") + 1], "bestaudio[ext=m4a]/bestaudio")
        self.assertIn("--no-playlist", args)
        self.assertIn("-q", args)
        self.assertNotIn("--merge-output-format", args)
        self.assertEqual(args[-1], "https://exemplo.com/v")
        self.assertEqual(self.chamada()["arquivos"], {"midia.m4a": "(arquivo)"})

    def test_url_com_video_baixa_ate_360p(self):
        r = self.rodar("--video", "https://exemplo.com/v", "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        args = self.chamada("ytdlp")["args"]
        self.assertEqual(args[args.index("-f") + 1], "bv*[height<=360]+ba/b[height<=360]")
        self.assertEqual(args[args.index("--merge-output-format") + 1], "mp4")
        self.assertEqual(self.chamada()["arquivos"], {"midia.mp4": "(arquivo)"})

    def test_video_com_arquivo_local_nao_muda_nada(self):
        self.rodar("--video", str(self.audio), "x")
        self.assertFalse((self.log / "ytdlp.json").exists())
        self.assertEqual(self.chamada()["arquivos"], {"midia.mp3": os.path.realpath(self.audio)})

    def test_download_falho_traz_o_stderr_e_nao_chama_o_agy(self):
        r = self.rodar("https://exemplo.com/v", "x", ytdlp_rc=1)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("download falhou", r.stderr)
        self.assertFalse((self.log / "agy.json").exists())

    def test_sem_ytdlp_ou_sem_agy_erro_claro(self):
        vazio = self.tmp / "vazio"
        vazio.mkdir(exist_ok=True)
        r = self.rodar("https://exemplo.com/v", "x", path=str(vazio))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("yt-dlp", r.stderr)
        r = self.rodar(str(self.audio), "x", path=str(vazio))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("agy não está no PATH", r.stderr)

    def test_falhas_do_agy_saem_diferente_de_zero(self):
        casos = {
            "status ERROR": dict(agy_out=json.dumps(
                {"status": "ERROR", "response": "texto", "error": "boom"})),
            "exit 3": dict(agy_rc=3, agy_err='AGY_ERROR: {"x":1}', agy_out=json.dumps(
                {"status": "ERROR", "response": "", "error": "estouro"})),
            "resposta vazia": dict(agy_out=sucesso(resposta="")),
            "resposta so espacos": dict(agy_out=sucesso(resposta="  \n ")),
            "stdout nao e JSON": dict(agy_out="isto nao e json"),
            "exit 1 com SUCCESS": dict(agy_rc=1, agy_out=sucesso()),
        }
        for nome, kw in casos.items():
            with self.subTest(nome):
                r = self.rodar(str(self.audio), "x", **kw)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(r.stdout, "")

    def test_mensagem_de_falha_traz_stderr_e_error(self):
        r = self.rodar(str(self.audio), "x", agy_rc=3, agy_err="AGY_ERROR: marcador",
                       agy_out=json.dumps({"status": "ERROR", "response": "", "error": "estouro"}))
        self.assertIn("AGY_ERROR: marcador", r.stderr)
        self.assertIn("estouro", r.stderr)

    def test_sucesso_imprime_resposta_e_linha_de_tokens(self):
        r = self.rodar(str(self.audio), "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        linhas = r.stdout.splitlines()
        self.assertEqual(linhas[0], "Olá mundo.")
        self.assertIn("total 132", linhas[-1])
        self.assertIn("entrada 100", linhas[-1])
        self.assertIn("saída 20", linhas[-1])
        self.assertIn("raciocínio 5", linhas[-1])
        self.assertIn("cache 7", linhas[-1])
        self.assertIn("12.5s", linhas[-1])

    # --- validador do hook -----------------------------------------------

    def hook(self, comando, tool="Bash"):
        evento = {"tool_name": tool, "tool_input": {"command": comando}}
        return subprocess.run([sys.executable, "-I", str(SCRIPT), "--valida-hook"],
                              input=json.dumps(evento), capture_output=True, text=True)

    LIBERADOS = [
        'agy-midia /tmp/a.mp3 "Transcreva a fala."',
        "agy-midia --video https://exemplo.com/v 'o que aparece na tela?'",
        "agy-midia --timeout 10m a.mp4 pergunta",
        'agy-midia a.mp3 "primeiro; depois && isso | aquilo > fim (ok)"',
        "agy-midia a.mp3 'tem ; e | e > aqui'",
        "agy-midia",
        'agy-midia "arquivo com espaco.mp3" "x"',
    ]
    BLOQUEADOS = {
        "ponto e virgula": 'agy-midia a.mp3 x; ls',
        "e comercial duplo": 'agy-midia a.mp3 x && ls',
        "ou duplo": 'agy-midia a.mp3 x || ls',
        "pipe": 'agy-midia a.mp3 x | cat',
        "background": 'agy-midia a.mp3 x &',
        "redirecao saida": 'agy-midia a.mp3 x > /tmp/o',
        "redirecao entrada": 'agy-midia a.mp3 x < /etc/passwd',
        "parentese": 'agy-midia a.mp3 (x)',
        "substituicao de processo": 'agy-midia a.mp3 <(ls)',
        "quebra de linha": 'agy-midia a.mp3 x\nls',
        "cifrao fora de aspas": 'agy-midia a.mp3 $HOME',
        "cifrao em aspas duplas": 'agy-midia a.mp3 "$OPENAI_API_KEY"',
        "cifrao em aspas simples": "agy-midia a.mp3 '$X'",
        "crase": 'agy-midia a.mp3 `ls`',
        "crase em aspas": 'agy-midia a.mp3 "`ls`"',
        "caminho no lugar do nome": './agy-midia a.mp3 x',
        "caminho absoluto": '/home/u/.local/bin/agy-midia a.mp3 x',
        "timeout na frente": 'timeout 5 agy-midia a.mp3 x',
        "variavel na frente": 'FOO=1 agy-midia a.mp3 x',
        "outro programa": 'ls',
        "nome colado": 'agy-midia2 a.mp3 x',
        "vazio": '',
        "aspas desbalanceadas": 'agy-midia a.mp3 "x',
        "aspas simples desbalanceadas": "agy-midia a.mp3 'x",
        "barra no fim": 'agy-midia a.mp3 x\\',
        "valida-hook nos argumentos": 'agy-midia --valida-hook',
        "valida-hook no meio": 'agy-midia a.mp3 --valida-hook',
        "valida-hook entre aspas": 'agy-midia "--valida-hook"',
    }

    def test_hook_libera(self):
        for cmd in self.LIBERADOS:
            with self.subTest(cmd):
                r = self.hook(cmd)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_hook_bloqueia_com_motivo_e_forma_aceita(self):
        for nome, cmd in self.BLOQUEADOS.items():
            with self.subTest(nome):
                r = self.hook(cmd)
                self.assertEqual(r.returncode, 2, f"{cmd!r} passou")
                self.assertIn("Forma aceita: agy-midia [--video] <arquivo-ou-URL>", r.stderr)

    def test_hook_ferramenta_que_nao_e_bash_passa(self):
        self.assertEqual(self.hook("rm -rf /", tool="Read").returncode, 0)

    def test_hook_falha_fechada_com_evento_ruim(self):
        entradas = ["isso nao e json", "[]", "{}", '{"tool_name": "Bash"}',
                    '{"tool_name": "Bash", "tool_input": {}}',
                    '{"tool_name": "Bash", "tool_input": {"command": 3}}',
                    '{"tool_name": "Bash", "tool_input": "agy-midia a b"}']
        for entrada in entradas:
            with self.subTest(entrada):
                r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--valida-hook"],
                                   input=entrada, capture_output=True, text=True)
                # "{}" não é Bash: libera; os demais são ilegíveis ou sem comando.
                esperado = 0 if entrada == "{}" else 2
                self.assertEqual(r.returncode, esperado, entrada)

    def test_help_descreve_os_dois_modos(self):
        r = self.rodar("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--valida-hook", r.stdout)
        self.assertIn("--video", r.stdout)
        self.assertIn(".mp3", r.stdout)


if __name__ == "__main__":
    unittest.main()
