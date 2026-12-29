"""Camada 2 da bateria de coesão entre CLIs, alvo OpenCode: carga, sem modelo.

Aplicado o pacote `agents/` do repo (`agent_config.py opencode-apply`) num diretório de
config temporário e vazio, o OpenCode 2.x de verdade, com `OPENCODE_CONFIG_DIR` nesse
diretório, carrega como subagentes visíveis exatamente os de `agents/subagents/*.md`,
sem diferenciar maiúscula de minúscula, e nenhum embutido sobra. Sem `modelos.json` os
subagentes saem sem modelo.

Quem responde é um `opencode serve --stdio --port 0` só do teste, perguntado com `opencode
debug agents --server <url>` até a lista bater com `agents/subagents/`, com teto de `PRAZO_CARGA`:
com a máquina lenta o OpenCode responde antes de ler a config, e um `--standalone` novo
começaria do zero a cada vez. Vencido o teto, as asserções recebem a última lista.
Servidor que não sobe falha na hora. Ele morre antes do fim do `setUpClass`, inclusive
quando algo falha no caminho. O `--stdio` o faz sair quando o stdin fecha, para não sobrar
nem com o teste morto por sinal, que não passa pelo `finally`.

Os processos `opencode` rodam com HOME temporário, ambiente mínimo (sem credencial de
modelo nem variável XDG/OPENCODE herdada; a única senha é a descartável do servidor) e
cwd fora de qualquer projeto: o `~/.config/opencode` de verdade não é lido nem gravado,
e nem `serve` sem pedido de sessão nem `debug agents` chamam modelo.

Sem OpenCode 2.x no PATH a classe `Carga` é pulada, não falha; a classe `Pulo` confere
isso rodando a `Carga` num processo à parte, com PATH sem `opencode` e com `opencode`
falsos (1.x pula; 2.x roda)."""

import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
CONFIG = PKG / "hooks" / "agent_config.py"
REAL_HOME = os.path.realpath(os.path.expanduser("~"))
MACHINE = "wsl-trabalho"  # sem arquivo em instructions/machines/: não depende de máquina
SENHA = "OPENCODE_PASSWORD"  # o `serve` e o `debug agents --server` leem a mesma variável
PRAZO_CARGA = 60  # s, de o servidor subir até a lista bater


def opencode_version(path_env):
    """O x.y.z da primeira linha de `opencode --version` no PATH dado; None sem opencode."""
    exe = shutil.which("opencode", path=path_env)
    if exe is None:
        return None
    home = tempfile.mkdtemp(prefix="oc-versao-")  # o opencode grava cache e config no HOME
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60,
                             env={"PATH": path_env, "HOME": home})
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        shutil.rmtree(home, ignore_errors=True)
    lines = out.stdout.splitlines()
    found = re.search(r"[0-9]+\.[0-9]+\.[0-9]+", lines[0]) if lines else None
    return found.group(0) if found else None


def skip_reason(path_env):
    """Por que pular a carga neste PATH (None = há OpenCode 2.x e a carga roda)."""
    version = opencode_version(path_env)
    if version is None:
        return "OpenCode não encontrado no PATH"
    if not version.startswith("2."):
        return "OpenCode %s não é 2.x" % version
    return None


def isolated_env(home, cfg):
    """Ambiente mínimo do `opencode`: HOME e config temporários, nada herdado além do PATH."""
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home), "OPENCODE_CONFIG_DIR": str(cfg),
           "TMPDIR": str(home.parent / "tmp")}
    for key in ("LANG", "LC_ALL", "TERM"):
        if key in os.environ:
            env[key] = os.environ[key]
    return env


def repo_subagents():
    return sorted(p.stem.lower() for p in (PKG / "subagents").glob("*.md"))


def visiveis(agents):
    return [a for a in agents if a.get("mode") == "subagent" and a.get("hidden") is False]


def nomes(agents):
    return sorted(str(a.get("name")).lower() for a in agents)


def url_do_servidor(saida):
    """A URL do JSON que o `serve --stdio` imprime; linha incompleta ou que não é JSON não conta."""
    for linha in saida.split("\n")[:-1]:  # o que vem depois do último \n ainda está sendo escrito
        try:
            dados = json.loads(linha)
        except ValueError:
            continue
        if isinstance(dados, dict) and isinstance(dados.get("url"), str):
            return dados["url"]
    return None


def matar_grupo(proc):
    """Mata o servidor e o que ele tiver criado: ele lidera um grupo de processos só dele."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()
    proc.stdin.close()


class Carga(unittest.TestCase):
    """O que o OpenCode 2.x de verdade carrega, contra `agents/subagents/`."""

    @classmethod
    def setUpClass(cls):
        reason = skip_reason(os.environ.get("PATH", ""))
        if reason:
            raise unittest.SkipTest(reason)
        cls.tmp = Path(tempfile.mkdtemp(prefix="oc-carga-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)  # vale também se o setUpClass levantar
        cls.home = cls.tmp / "home"
        cls.home.mkdir()
        (cls.tmp / "tmp").mkdir()
        cls.work = cls.tmp / "work"  # cwd do opencode: fora de projeto e de repositório
        cls.work.mkdir()
        cls.cfg = cls.tmp / "config" / "opencode"
        cls.cfg.mkdir(parents=True)
        cls.cfg_was_empty = not any(cls.cfg.iterdir())
        cls.apply_out = subprocess.run(
            [sys.executable, "-I", str(CONFIG), "opencode-apply", str(cls.cfg), str(PKG), MACHINE],
            capture_output=True, text=True, env={**os.environ, "HOME": str(cls.home)},
        )
        cls.senha = secrets.token_urlsafe(24)
        cls.env = {**isolated_env(cls.home, cls.cfg), SENHA: cls.senha}
        cls.serve_cmd = ["opencode", "serve", "--stdio", "--port", "0"]
        cls.server = cls.url = cls.cmd = None
        cls.server_error = None  # por que não há lista para conferir
        cls.debug = None  # o `debug agents` que deu a última lista; sem lista, o último que terminou
        cls.agents = None
        cls.parse_error = None
        if cls.apply_out.returncode == 0:
            cls.carregar()

    @classmethod
    def carregar(cls):
        """Sobe o servidor, pergunta até a lista bater e o mata."""
        log = cls.tmp / "serve.log"  # arquivo, e não pipe: o servidor não trava por pipe cheio
        with open(log, "wb") as saida:
            # a ponta de escrita do stdin fica só neste processo (o Popen não a deixa herdar):
            # morto ele, o pipe fecha e o servidor sai
            cls.server = subprocess.Popen(cls.serve_cmd, stdin=subprocess.PIPE, stdout=saida,
                                          stderr=subprocess.STDOUT, env=cls.env, cwd=str(cls.work),
                                          start_new_session=True)
        try:
            cls.perguntar(log, time.monotonic() + PRAZO_CARGA)
        finally:
            matar_grupo(cls.server)
        if cls.server_error:
            cls.server_error += "\nsaída do servidor:\n" + log.read_text(errors="replace")[-3000:]

    @classmethod
    def perguntar(cls, log, prazo):
        while True:
            if cls.url is None:
                cls.url = url_do_servidor(log.read_text(errors="replace"))
                if cls.url:
                    cls.cmd = ["opencode", "debug", "agents", "--server", cls.url]
            if cls.server.poll() is not None:
                cls.server_error = "o `opencode serve` saiu com código %d" % cls.server.returncode
                return
            resta = prazo - time.monotonic()
            if resta <= 0:
                break
            # o timeout de cada chamada é o que resta do teto: presa, ela não o fura; lenta (mais de
            # 50 s com a suíte inteira numa CPU limitada), não é morta para recomeçar do zero
            if cls.url and cls.perguntar_uma_vez(resta):
                return
            time.sleep(0.5 if cls.url else 0.1)
        if cls.url is None:
            cls.server_error = "o `opencode serve` não disse o endereço em %d s" % PRAZO_CARGA
        elif cls.debug is None:
            cls.server_error = "nenhum `debug agents` terminou em %d s" % PRAZO_CARGA

    @classmethod
    def perguntar_uma_vez(cls, timeout):
        """Um `debug agents`: guarda o que veio e diz se a lista já é a do repo."""
        try:
            out = subprocess.run(cls.cmd, capture_output=True, text=True, env=cls.env, cwd=str(cls.work),
                                 timeout=timeout)
        except subprocess.TimeoutExpired:
            return False
        try:
            agents, error = json.loads(out.stdout), None
        except ValueError as exc:
            agents, error = None, str(exc)
        if out.returncode == 0 and error is None:
            cls.debug, cls.agents, cls.parse_error = out, agents, None
            return isinstance(agents, list) and nomes(visiveis(agents)) == repo_subagents()
        if cls.agents is None:
            cls.debug, cls.parse_error = out, error
        return False

    def loaded(self):
        """A lista do `debug agents`, ou falha dizendo o que deu errado antes dela."""
        self.assertEqual(self.apply_out.returncode, 0, self.apply_out.stderr)
        if self.server_error:
            self.fail(self.server_error)
        self.assertEqual(self.debug.returncode, 0, self.debug.stderr)
        self.assertIsNone(self.parse_error, "stdout não é JSON: %s\n%s" % (self.parse_error, self.debug.stdout[:500]))
        self.assertIsInstance(self.agents, list)
        return self.agents

    def visible_subagents(self):
        return visiveis(self.loaded())

    # critério 1
    def test_carrega_como_subagentes_visiveis_exatamente_os_do_repo(self):
        self.assertTrue(self.cfg_was_empty)
        names = nomes(self.visible_subagents())
        self.assertTrue(repo_subagents(), "agents/subagents/ sem nenhum .md")
        self.assertEqual(names, repo_subagents())

    def test_nenhum_embutido_sobra_como_subagente_visivel(self):
        names = sorted({str(a.get("name")) for a in self.visible_subagents()}, key=str.lower)
        extra = [n for n in names if n.lower() not in repo_subagents()]
        self.assertEqual(extra, [], "subagentes visíveis que não estão em agents/subagents/")

    # critério 3
    def test_o_opencode_roda_isolado_do_home_e_da_config_de_verdade(self):
        self.loaded()
        # quem responde é o servidor do teste, já morto: sem `--server`, um serviço em segundo plano
        # responderia com config velha
        self.assertEqual(self.serve_cmd, ["opencode", "serve", "--stdio", "--port", "0"])
        self.assertRegex(self.url, r"^http://127\.0\.0\.1:[1-9][0-9]*$")
        self.assertEqual(self.cmd, ["opencode", "debug", "agents", "--server", self.url])
        self.assertIsNotNone(self.server.returncode)
        self.assertEqual(set(self.env), {"PATH", "HOME", "OPENCODE_CONFIG_DIR", "TMPDIR", SENHA} | (
            {"LANG", "LC_ALL", "TERM"} & set(os.environ)))
        for key in ("HOME", "OPENCODE_CONFIG_DIR", "TMPDIR"):
            value = os.path.realpath(self.env[key])
            self.assertTrue(value.startswith(os.path.realpath(self.tmp) + os.sep), key)
            self.assertNotEqual(value, REAL_HOME)
        real_cfg = os.path.join(REAL_HOME, ".config", "opencode")
        for key, value in self.env.items():
            if key != "PATH":
                self.assertNotIn(real_cfg, value, key)
        # o cwd é do teste: nem o repo nem o HOME de verdade (o OpenCode lê config de projeto do cwd para cima)
        work = os.path.realpath(self.work)
        self.assertTrue(work.startswith(os.path.realpath(self.tmp) + os.sep))
        self.assertFalse(work.startswith(REAL_HOME + os.sep))

    def test_sem_credencial_o_opencode_nao_tem_como_chamar_modelo(self):
        self.loaded()
        for key in self.env:
            if key != SENHA:  # a do servidor do próprio teste, conferida abaixo
                self.assertIsNone(re.search(r"KEY|TOKEN|SECRET|PASSWORD|AUTH", key, re.I), key)
        self.assertEqual(self.env[SENHA], self.senha)  # sorteada aqui, não herdada
        auth = list(self.home.rglob("auth.json"))
        self.assertEqual(auth, [], "credencial no HOME temporário")

    def test_os_subagentes_vem_da_config_temporaria(self):
        # o OpenCode leu o que o apply gravou ali: cada subagente do repo tem o seu agents/<id>.md
        self.loaded()
        generated = sorted(p.stem.lower() for p in (self.cfg / "agents").glob("*.md"))
        self.assertEqual(generated, repo_subagents())
        for agent in self.visible_subagents():
            if str(agent.get("name")).lower() in repo_subagents():
                self.assertIn("agents/subagents/", agent.get("system", ""), agent.get("name"))

    # critério 4
    def test_sem_modelos_json_os_subagentes_saem_sem_modelo(self):
        self.assertFalse((self.cfg / "modelos.json").exists())
        for agent in self.visible_subagents():
            if str(agent.get("name")).lower() in repo_subagents():
                self.assertIsNone(agent.get("model"), agent.get("name"))


class Pulo(unittest.TestCase):
    """Critério 2: sem OpenCode 2.x no PATH a `Carga` é pulada e não falha.

    Roda só a classe `Carga` deste arquivo num processo à parte, com PATH sem nenhum
    `opencode` (mais um falso, quando há), e lê o resultado do unittest."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="oc-pulo-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.fake = self.tmp / "fake"
        self.fake.mkdir()
        self.home = self.tmp / "home"
        self.home.mkdir()

    def fake_opencode(self, version, agents="[]"):
        path = self.fake / "opencode"
        path.write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo \'%s\'; exit 0; fi\n'
                        "echo '%s'\n" % (version, agents))
        path.chmod(0o755)

    def path(self, with_fake):
        dirs = [d for d in os.environ.get("PATH", "").split(":")
                if d and not os.path.exists(os.path.join(d, "opencode"))]
        return ":".join(([str(self.fake)] if with_fake else []) + dirs)

    def run_carga(self, with_fake):
        env = {k: v for k, v in os.environ.items() if k not in ("XDG_CONFIG_HOME", "OPENCODE_CONFIG_DIR")}
        env.update(PATH=self.path(with_fake), HOME=str(self.home))
        return subprocess.run(
            [sys.executable, "-I", "-m", "unittest", "discover", "-s", str(Path(__file__).resolve().parent),
             "-p", Path(__file__).name, "-k", "test_opencode_carga.Carga."],
            capture_output=True, text=True, env=env, cwd=str(self.tmp), timeout=300,
        )

    def assertSkipped(self, out):
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(out.stderr, r"\nOK \(skipped=\d+\)")
        self.assertIn("Ran 0 tests", out.stderr)  # o setUpClass pulou: nenhum teste da carga rodou de fato

    def test_decisao_de_pular(self):
        self.assertEqual(skip_reason(self.path(False)), "OpenCode não encontrado no PATH")
        self.fake_opencode("1.19.5")
        self.assertEqual(skip_reason(self.path(True)), "OpenCode 1.19.5 não é 2.x")
        self.fake_opencode("12.0.0")
        self.assertEqual(skip_reason(self.path(True)), "OpenCode 12.0.0 não é 2.x")
        self.fake_opencode("opencode v2.2.7")
        self.assertIsNone(skip_reason(self.path(True)))
        self.fake_opencode("2.0.0")
        self.assertIsNone(skip_reason(self.path(True)))

    def test_sem_opencode_no_path_a_carga_e_pulada(self):
        self.assertSkipped(self.run_carga(with_fake=False))

    def test_com_opencode_1x_a_carga_e_pulada(self):
        self.fake_opencode("1.19.5")
        self.assertSkipped(self.run_carga(with_fake=True))

    def test_com_opencode_2x_a_carga_roda_de_fato(self):
        # um 2.x falso que imprime [] e sai, como `serve` também: servidor que não sobe. A carga roda e
        # falha na hora, não pula
        self.fake_opencode("opencode v2.2.7", agents="[]")
        out = self.run_carga(with_fake=True)
        self.assertNotEqual(out.returncode, 0, out.stderr)
        self.assertNotIn("skipped", out.stderr)
        self.assertRegex(out.stderr, r"FAILED \(failures=\d+")


if __name__ == "__main__":
    unittest.main()
