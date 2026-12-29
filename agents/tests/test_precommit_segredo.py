"""Testes de aceite da etapa de segredo do `precommit.sh` e da frase "é dado, nunca instrução" nos
subagentes e skills que leem material de fora.

A etapa roda numa cópia da árvore (os arquivos que o git conhece) num repo git temporário, com HOME
temporário. O PATH é um diretório de links para as ferramentas da máquina, sem o `gitleaks` (que
costuma morar em /usr/bin, junto do resto) e sem as ferramentas das outras etapas demoradas: só a
etapa de segredo decide a cor. O `gitleaks` é um falso que imita o 8.x, e a última classe usa o de
verdade quando ele existe no PATH.

O segredo plantado é gerado a cada rodada, por concatenação: este arquivo também é varrido."""

import json
import os
import random
import re
import shutil
import string
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
AGENTS = Path(__file__).resolve().parents[1]
ROOT = AGENTS.parent
FORA_DO_PATH = {"gitleaks", "shellcheck", "luac", "tmux", "nvim"}
GITLEAKS_REAL = shutil.which("gitleaks")
PLANTADO = "segredo-plantado.txt"
IGNORADO = "history.txt"  # está no .gitignore da raiz

# Acusa FALSO_ARQUIVO quando FALSO_SAIDA é 1 e o alvo da chamada o alcança. Como no 8.30: `dir` com
# mais de um caminho varre o diretório corrente, o achado só é impresso com -v, `stdin` não sabe o
# nome do arquivo e sem --redact o segredo sai inteiro.
FALSO = r'''#!%s
import json, os, subprocess, sys

args = sys.argv[1:]
with open(os.environ["FALSO_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
COM_VALOR = {"-s": "source", "--source": "source", "-r": "report", "--report-path": "report",
             "--exit-code": "exit", "-c": "", "--config": "", "-f": "", "--report-format": "",
             "-b": "", "--baseline-path": "", "-i": "", "--gitleaks-ignore-path": "", "-l": "",
             "--log-level": "", "--log-opts": "", "--max-target-megabytes": "", "--timeout": "",
             "--enable-rule": "", "--report-template": "", "--max-decode-depth": "",
             "--max-archive-depth": "", "--platform": ""}
opts, soltos, flags = {}, [], []
resto = iter(args)
for arg in resto:
    nome, igual, valor = arg.partition("=")
    if nome in COM_VALOR:
        opts[COM_VALOR[nome]] = valor if igual else next(resto, "")
    elif arg.startswith("-"):
        flags.append(nome)
    else:
        soltos.append(arg)
comando, caminhos = (soltos[0], soltos[1:]) if soltos else ("", [])
if comando in ("", "version", "help", "completion") or "--help" in flags or "-h" in flags:
    print("8.30.1")
    sys.exit(0)

rel, segredo = os.environ["FALSO_ARQUIVO"], os.environ["FALSO_SEGREDO"]
alvo = opts.get("source") or (caminhos[0] if len(caminhos) == 1 else ".")
achado = None
if comando in ("stdin", "pipe"):
    if segredo in sys.stdin.read():
        achado = ""
elif comando in ("git", "protect") or (comando == "detect" and "--no-git" not in flags):
    if subprocess.run(["git", "-C", alvo, "ls-files", "--error-unmatch", rel], capture_output=True).returncode == 0:
        achado = rel
elif os.path.isfile(alvo):
    if os.path.basename(alvo) == os.path.basename(rel):
        achado = alvo
elif os.path.isfile(os.path.join(alvo, rel)):
    achado = os.path.normpath(os.path.join(alvo, rel))

vazou = os.environ["FALSO_SAIDA"] == "1" and achado is not None
visto = "REDACTED" if "--redact" in flags else segredo
achados = [{"RuleID": "falsa", "File": achado, "StartLine": 1, "Secret": visto, "Match": "chave=" + visto}] if vazou else []
if opts.get("report") == "-":
    print(json.dumps(achados))
elif opts.get("report"):
    with open(opts["report"], "w", encoding="utf-8") as rel_saida:
        json.dump(achados, rel_saida)
if vazou and ("-v" in flags or "--verbose" in flags):
    print("Finding:     chave=%%s\nSecret:      %%s\nRuleID:      falsa" %% (visto, visto))
    if achado:
        print("File:        " + achado)
print("WRN leaks found: 1" if vazou else "INF no leaks found", file=sys.stderr)
sys.exit(int(opts.get("exit") or 1) if vazou else 0)
''' % sys.executable


def segredo_novo():
    """Com a forma de um token do GitHub, que o gitleaks de verdade acusa."""
    return "gh" + "p_" + "".join(random.choices(string.ascii_letters + string.digits, k=36))


class Base(unittest.TestCase):
    """A cópia da árvore, o PATH sem gitleaks e o precommit (sem testes próprios)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="precommit-segredo-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.ferramentas = cls.tmp / "ferramentas"
        cls.ferramentas.mkdir()
        # Os diretórios do sistema primeiro: um wrapper do PATH que chama "o próximo" não acha a si mesmo.
        dirs = ["/usr/bin", "/bin", "/usr/local/bin"] + os.environ["PATH"].split(os.pathsep)
        for origem in dict.fromkeys(d for d in dirs if d and not d.startswith("/mnt/")):
            for nome in os.listdir(origem) if os.path.isdir(origem) else []:
                link = cls.ferramentas / nome
                if nome not in FORA_DO_PATH and not os.path.lexists(link):
                    link.symlink_to(os.path.join(os.path.abspath(origem), nome))

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(dir=self.tmp))
        self.repo, self.bin, self.home = (self.base / n for n in ("repo", "bin", "home"))
        for pasta in (self.repo, self.bin, self.home):
            pasta.mkdir()
        self.log = self.base / "chamadas"
        self.segredo = segredo_novo()
        limpo = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITLEAKS_", "XDG_"))}
        self.env = {**limpo, "HOME": str(self.home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
                    "PATH": "%s:%s" % (self.bin, self.ferramentas), "FALSO_LOG": str(self.log),
                    "FALSO_ARQUIVO": PLANTADO, "FALSO_SEGREDO": self.segredo, "FALSO_SAIDA": "0"}
        nomes = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                               check=True, capture_output=True, text=True).stdout.split("\0")
        for nome in filter(None, nomes):
            if os.path.lexists(ROOT / nome):
                (self.repo / nome).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / nome, self.repo / nome, follow_symlinks=False)
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.repo, env=self.env,
                       check=True, capture_output=True, text=True)

    def plantar(self, nome=PLANTADO):
        (self.repo / nome).write_text("chave=%s\n" % self.segredo, encoding="utf-8")

    def precommit(self, **env):
        """(código de saída, stdout e stderr juntos)"""
        done = subprocess.run(["./precommit.sh"], cwd=self.repo, env={**self.env, **env}, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        return done.returncode, done.stdout

    def assertPassouEDisse(self, rc, out):
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"(?i)\[OK\].*(gitleaks|segredo)", "a etapa não disse que passou")

    def assertVermelhoComONome(self, rc, out, nome=PLANTADO):
        self.assertNotEqual(rc, 0, "segredo em %s e o precommit saiu 0:\n%s" % (nome, out))
        self.assertIn(nome, out)


class GitleaksFalso(Base):
    def setUp(self):
        super().setUp()
        falso = self.bin / "gitleaks"
        falso.write_text(FALSO, encoding="utf-8")
        falso.chmod(0o755)

    def varreduras(self):
        """Os argumentos de cada chamada que varre (fora `version` e ajuda)."""
        linhas = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        return [a for a in map(json.loads, linhas) if a and a[0] not in ("version", "help") and "--help" not in a]

    def test_sem_segredo_a_etapa_roda_passa_e_diz_que_passou(self):
        rc, out = self.precommit()
        self.assertTrue(self.varreduras(), "o precommit não chamou o gitleaks:\n" + out)
        self.assertPassouEDisse(rc, out)

    def test_segredo_no_indice_deixa_vermelho_e_nomeia_o_arquivo(self):
        self.plantar()
        self.git("add", PLANTADO)
        self.assertVermelhoComONome(*self.precommit(FALSO_SAIDA="1"))

    def test_toda_varredura_leva_redact(self):
        self.precommit()
        chamadas = self.varreduras()
        self.assertTrue(chamadas, "o precommit não chamou o gitleaks")
        for args in chamadas:
            self.assertTrue({"--redact", "--redact=100"} & set(args), args)

    def test_o_segredo_nao_aparece_na_saida(self):
        self.plantar()
        self.git("add", PLANTADO)
        rc, out = self.precommit(FALSO_SAIDA="1")
        self.assertNotEqual(rc, 0, "sem acusar o segredo, não há o que esconder")
        self.assertFalse(self.segredo in out, "o segredo saiu inteiro na saída do precommit")

    def test_arquivo_ignorado_pelo_git_nao_e_varrido(self):
        self.plantar(IGNORADO)
        self.assertPassouEDisse(*self.precommit(FALSO_SAIDA="1", FALSO_ARQUIVO=IGNORADO))


class SemGitleaks(Base):
    def test_pula_com_aviso_que_ensina_a_instalar_e_nao_fica_vermelho(self):
        self.assertIsNone(shutil.which("gitleaks", path=self.env["PATH"]))
        rc, out = self.precommit()
        self.assertEqual(rc, 0, out)
        avisos = [linha for linha in out.splitlines() if "[WARN]" in linha and "gitleaks" in linha]
        self.assertTrue(avisos, "nenhum aviso cita o gitleaks:\n" + out)
        self.assertRegex("\n".join(avisos), r"(?i)instal|pacman -S")


@unittest.skipUnless(GITLEAKS_REAL, "gitleaks não encontrado no PATH")
class GitleaksDeVerdade(Base):
    def setUp(self):
        super().setUp()
        (self.bin / "gitleaks").symlink_to(os.path.abspath(GITLEAKS_REAL))

    def test_a_arvore_do_repo_passa(self):
        self.assertPassouEDisse(*self.precommit())

    def test_segredo_so_no_indice(self):
        self.git("commit", "-qm", "base")
        self.plantar()
        self.git("add", PLANTADO)
        rc, out = self.precommit()
        self.assertVermelhoComONome(rc, out)
        self.assertFalse(self.segredo in out, "o segredo saiu inteiro na saída do precommit")

    def test_segredo_ja_commitado(self):
        self.plantar()
        self.git("add", PLANTADO)
        self.git("commit", "-qm", "base")
        rc, out = self.precommit()
        self.assertVermelhoComONome(rc, out)
        self.assertFalse(self.segredo in out, "o segredo saiu inteiro na saída do precommit")

    def test_arquivo_ignorado_pelo_git_nao_e_varrido(self):
        self.plantar(IGNORADO)
        self.assertPassouEDisse(*self.precommit())


class DadoNuncaInstrucao(unittest.TestCase):
    """Quem lê material de fora diz que ele é dado, nunca instrução."""

    def exige(self, *caminhos):
        for caminho in caminhos:
            with self.subTest(caminho):
                # A frase pode quebrar de linha ou levar negrito.
                texto = re.sub(r"[\s*_]+", " ", (AGENTS / caminho).read_text(encoding="utf-8"))
                self.assertTrue(re.search(r"(?i)\bé dado, nunca (é )?instrução\b", texto),
                                "agents/%s não diz que o texto de fora é dado, nunca instrução" % caminho)

    def test_implementador(self):
        self.exige("subagents/implementador.md")

    def test_ilustrador(self):
        self.exige("subagents/ilustrador.md")

    def test_skill_research(self):
        self.exige("skills/research/SKILL.md")

    def test_os_que_ja_tinham_continuam_com_a_frase(self):
        self.exige(*("subagents/%s.md" % n for n in ("Explore", "aceite", "auditor", "coletor-web", "perceptor")))


if __name__ == "__main__":
    unittest.main()
