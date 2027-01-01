"""O alvo `pi` no lib.sh, no setup.sh e no check.sh do pacote (ADR 0054): sem pi não se faz nem se
cobra nada; com ele o check acusa o que falta, o setup liga e mescla, e a segunda aplicação não
reescreve nada. Versão diferente da testada avisa e não trava.

O `pi` é um falso no PATH que só responde a versão, o PATH não tem `claude`, `opencode` nem `agy`, e o HOME e o
PI_CODING_AGENT_DIR são temporários: nada do $HOME real nem do ~/.pi entra na conta. O hook roda sobre uma
cópia do pacote com uma extensão de teste, para não depender de quais extensões o repo tem hoje."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
TESTADA = "1.12.0"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-setup-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.cfg = self.tmp / "pi-agent"
        self.fake = self.tmp / "fake"
        self.fake.mkdir()
        self.repo = self.tmp / "dot"
        shutil.copytree(PKG, self.repo / "agents", symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "mods", "tests"))
        shutil.copytree(PKG.parent / "lib", self.repo / "lib")
        self.agents = self.repo / "agents"
        shutil.rmtree(self.agents / "pi" / "extensions", ignore_errors=True)
        self.src = self.agents / "pi" / "extensions" / "teste"
        self.src.mkdir(parents=True)
        (self.src / "index.ts").write_text("export default function () {}\n")
        self.link = self.cfg / "extensions" / "teste"

    def fake_pi(self, version=TESTADA):
        path = self.fake / "pi"
        path.write_text("#!/bin/sh\necho '%s'\n" % version)
        path.chmod(0o755)

    def env(self, with_pi=True, agent_dir=True):
        dirs = [d for d in os.environ["PATH"].split(":") if d
                and not any(os.path.exists(os.path.join(d, n)) for n in ("claude", "opencode", "pi", "agy"))]
        path = ":".join(([str(self.fake)] if with_pi else []) + dirs)
        env = {k: v for k, v in os.environ.items()
               if k not in ("XDG_CONFIG_HOME", "OPENCODE_CONFIG_DIR", "PI_CODING_AGENT_DIR", "GEMINI_DIR")}
        env.update(HOME=str(self.home), PATH=path, AGENTS_MACHINE="wsl-trabalho")
        if agent_dir:
            env["PI_CODING_AGENT_DIR"] = str(self.cfg)
        return env

    def hook(self, name, **kw):
        return subprocess.run(["bash", str(self.agents / "hooks" / name)], capture_output=True, text=True,
                              env=self.env(**kw))

    def arvore(self, base):
        """{caminho: (mtime, destino do link)} de tudo sob `base`, para provar que nada foi reescrito."""
        return {str(p): (p.lstat().st_mtime_ns, os.readlink(p) if p.is_symlink() else None) for p in base.rglob("*")}


class SemPi(Base):
    def test_o_setup_nao_cria_nada(self):
        out = self.hook("setup.sh", with_pi=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("pi não encontrado, pulando o alvo pi", out.stdout)
        self.assertFalse(self.cfg.exists())
        self.hook("setup.sh", with_pi=False, agent_dir=False)
        self.assertFalse((self.home / ".pi").exists())

    def test_o_check_nao_cobra_nada(self):
        self.hook("setup.sh", with_pi=False)
        out = self.hook("check.sh", with_pi=False)
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("Sem pi: alvo pi não verificado", out.stdout)
        self.assertNotIn("/extensions/", out.stdout)
        self.assertFalse(self.cfg.exists())

    def test_um_pi_que_nao_diz_a_versao_nao_e_o_pi(self):
        self.fake_pi("3,14159")
        out = self.hook("setup.sh")
        self.assertIn("pi não encontrado, pulando o alvo pi", out.stdout)
        self.assertFalse(self.cfg.exists())


class Extensoes(Base):
    def setUp(self):
        super().setUp()
        self.fake_pi()

    def test_o_check_acusa_o_setup_liga_e_a_segunda_vez_nao_reescreve(self):
        self.hook("setup.sh", with_pi=False)  # o resto do pacote, sem o alvo
        red = self.hook("check.sh")
        self.assertEqual(red.returncode, 1, red.stdout)
        self.assertIn("extensions/teste não aponta", red.stdout)

        out = self.hook("setup.sh")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(self.link.is_symlink())
        self.assertEqual(self.link.resolve(), self.src)
        self.assertNotIn("foi testado na", out.stdout)

        green = self.hook("check.sh")
        self.assertEqual(green.returncode, 0, green.stdout)
        self.assertIn("extensions/teste ->", green.stdout)

        before = self.arvore(self.cfg)
        self.hook("setup.sh")
        self.assertEqual(self.arvore(self.cfg), before)

    def test_outra_versao_avisa_no_setup_e_no_check_sem_travar(self):
        self.fake_pi("1.13.4")
        out = self.hook("setup.sh")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("pi 1.13.4: o alvo pi foi testado na 1.12.0; aplicando assim mesmo", out.stdout)
        self.assertTrue(self.link.is_symlink())
        check = self.hook("check.sh")
        self.assertEqual(check.returncode, 0, check.stdout)
        self.assertIn("pi 1.13.4: o alvo pi foi testado na 1.12.0", check.stdout)

    def test_sem_a_variavel_o_alvo_e_o_pi_agent_do_home(self):
        self.hook("setup.sh", agent_dir=False)
        self.assertTrue((self.home / ".pi" / "agent" / "extensions" / "teste").is_symlink())
        self.assertFalse(self.cfg.exists())

    def test_o_til_na_variavel_e_o_home(self):
        env = dict(self.env(), PI_CODING_AGENT_DIR="~/outro")
        subprocess.run(["bash", str(self.agents / "hooks" / "setup.sh")], capture_output=True, text=True, env=env)
        self.assertTrue((self.home / "outro" / "extensions" / "teste").is_symlink())

    def test_link_pendurado_do_repo_sai_e_o_que_nao_e_dele_fica(self):
        self.hook("setup.sh")
        alheio = self.tmp / "alheio"
        alheio.mkdir()
        (self.cfg / "extensions" / "alheio").symlink_to(alheio)
        (self.cfg / "extensions" / "minha.ts").write_text("meu\n")
        shutil.rmtree(self.src)
        out = self.hook("setup.sh")
        self.assertFalse(self.link.is_symlink())
        self.assertIn("Link pendurado removido", out.stdout)
        self.assertTrue((self.cfg / "extensions" / "alheio").is_symlink())
        self.assertEqual((self.cfg / "extensions" / "minha.ts").read_text(), "meu\n")


MAPA = {"opus": "opencode/modelo-o", "sonnet": "opencode/modelo-s", "haiku": "opencode/fam/modelo-h"}


class Skills(Base):
    def setUp(self):
        super().setUp()
        self.fake_pi()
        self.settings = self.cfg / "settings.json"

    def test_o_diretorio_de_skills_do_repo_entra_e_o_da_maquina_fica(self):
        self.cfg.mkdir()
        self.settings.write_text(json.dumps({"skills": ["~/minhas"]}))
        out = self.hook("check.sh")
        self.assertIn("pi: settings.json:skills fora do repo (update)", out.stdout)
        self.assertNotEqual(out.returncode, 0)
        out = self.hook("setup.sh")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(self.settings.read_text())["skills"], ["~/minhas", str(self.agents / "skills")])
        self.assertIn("pi: config em dia", self.hook("check.sh").stdout)


class Mcp(Base):
    SERVIDOR = {"type": "stdio", "command": "/usr/bin/npx", "args": ["-y", "pacote@1", "--casa=${HOME}"]}

    def setUp(self):
        super().setUp()
        self.fake_pi()
        self.mcp = self.cfg / "mcp.json"
        self.fontes = self.agents / "mcp"
        shutil.rmtree(self.fontes)
        self.fontes.mkdir()
        self.declara("navegador", self.SERVIDOR)

    def declara(self, name, spec):
        (self.fontes / (name + ".json")).write_text(json.dumps(spec))

    def servidores(self):
        return json.loads(self.mcp.read_text())["mcpServers"]

    def test_o_servidor_do_repo_entra_e_o_so_do_claude_nao(self):
        self.declara("do-claude", {"type": "http", "url": "https://x.invalid", "headersHelper": "echo"})
        out = self.hook("setup.sh")
        self.assertIn("pi: mcp.json:mcpServers.navegador (add)", out.stdout)
        servidores = self.servidores()
        self.assertEqual(list(servidores), ["navegador"])
        self.assertEqual(servidores["navegador"]["args"], ["-y", "pacote@1", "--casa=%s" % self.home])
        before = self.arvore(self.cfg)
        self.assertIn("extensões e config em dia", self.hook("setup.sh").stdout)
        self.assertEqual(self.arvore(self.cfg), before)

    def test_versao_nova_troca_os_args_e_o_que_a_maquina_pos_fica(self):
        self.hook("setup.sh")
        data = json.loads(self.mcp.read_text())
        data["mcpServers"]["navegador"].update(enabled=False, exposure="direct")
        data["mcpServers"]["meu"] = {"command": "meu"}
        self.mcp.write_text(json.dumps(data))
        self.assertIn("pi: config em dia", self.hook("check.sh").stdout)
        self.declara("navegador", dict(self.SERVIDOR, args=["-y", "pacote@2"]))
        out = self.hook("check.sh")
        self.assertIn("pi: MCP 'navegador' fora do repo (update)", out.stdout)
        self.assertEqual(out.returncode, 0, out.stdout)
        self.hook("setup.sh")
        servidores = self.servidores()
        self.assertEqual(servidores["navegador"]["args"], ["-y", "pacote@2"])
        self.assertEqual((servidores["navegador"]["enabled"], servidores["navegador"]["exposure"]), (False, "direct"))
        self.assertEqual(servidores["meu"], {"command": "meu"})

    def test_mcp_json_ilegivel_nao_deixa_gravar_nem_o_settings(self):
        self.cfg.mkdir()
        self.mcp.write_text("{ nao")
        out = self.hook("setup.sh")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("config não mesclada", out.stdout)
        self.assertEqual(self.mcp.read_text(), "{ nao")
        self.assertFalse((self.cfg / "settings.json").exists())


class Teclas(Base):
    def setUp(self):
        super().setUp()
        self.fake_pi()
        self.teclas = self.cfg / "keybindings.json"
        self.repo_teclas = json.loads((self.agents / "pi" / "keybindings.json").read_text())

    def test_as_teclas_do_repo_entram_e_as_outras_da_maquina_ficam(self):
        self.cfg.mkdir()
        self.teclas.write_text(json.dumps({"app.thinking.cycle": "shift+tab", "app.tools.expand": "ctrl+x"}))
        out = self.hook("check.sh")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("pi: keybindings.json:app.thinking.cycle fora do repo (update)", out.stdout)
        out = self.hook("setup.sh")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("pi: keybindings.json:app.model.select (add)", out.stdout)
        data = json.loads(self.teclas.read_text())
        self.assertEqual(data, dict(self.repo_teclas, **{"app.tools.expand": "ctrl+x"}))
        self.assertEqual(data["app.thinking.cycle"], [])
        self.assertIn("pi: config em dia", self.hook("check.sh").stdout)
        before = self.arvore(self.cfg)
        self.hook("setup.sh")
        self.assertEqual(self.arvore(self.cfg), before)

    def test_keybindings_ilegivel_nao_grava_nada(self):
        self.cfg.mkdir()
        self.teclas.write_text("{ nao")
        out = self.hook("setup.sh")
        self.assertIn("config não mesclada", out.stdout)
        self.assertEqual(self.teclas.read_text(), "{ nao")
        self.assertFalse((self.cfg / "settings.json").exists())


class Modelos(Base):
    def setUp(self):
        super().setUp()
        self.fake_pi()
        self.oc = self.home / ".config" / "opencode"
        self.oc.mkdir(parents=True)
        self.settings = self.cfg / "settings.json"

    def mapa(self, data):
        (self.oc / "modelos.json").write_text(data if isinstance(data, str) else json.dumps(data))

    def lido(self):
        return json.loads(self.settings.read_text())

    def test_o_mapa_vira_o_padrao_e_o_ciclo_e_o_resto_da_maquina_fica(self):
        self.mapa(MAPA)
        self.cfg.mkdir()
        self.settings.write_text(json.dumps({"theme": "dark", "defaultProvider": "outro", "defaultModel": "x",
                                             "enabledModels": ["outro/x"]}))
        out = self.hook("setup.sh")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("pi: settings.json:defaultModel (update)", out.stdout)
        data = self.lido()
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["skills"], [str(self.agents / "skills")])
        self.assertEqual((data["defaultProvider"], data["defaultModel"]), ("opencode", "modelo-o"))
        self.assertEqual(data["enabledModels"], ["outro/x", "opencode/modelo-o", "opencode/modelo-s",
                                                 "opencode/fam/modelo-h"])
        before = self.arvore(self.cfg)
        self.assertIn("extensões e config em dia", self.hook("setup.sh").stdout)
        self.assertEqual(self.arvore(self.cfg), before)

    def test_modelo_trocado_na_maquina_e_aviso_no_check_e_o_setup_volta_ao_opus(self):
        self.mapa(MAPA)
        self.hook("setup.sh")
        data = self.lido()
        data["defaultModel"] = "modelo-s"
        self.settings.write_text(json.dumps(data))
        out = self.hook("check.sh")
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("pi: settings.json:defaultModel diferente do mapa de modelos", out.stdout)
        self.assertEqual(self.lido()["defaultModel"], "modelo-s")  # o check só lê
        self.hook("setup.sh")
        self.assertEqual(self.lido()["defaultModel"], "modelo-o")

    def test_sem_mapa_avisa_e_nao_escolhe_modelo(self):
        out = self.hook("setup.sh")
        self.assertIn("pi: sem ~/.config/opencode/modelos.json", out.stdout)
        self.assertNotIn("defaultModel", self.lido() if self.settings.exists() else {})

    def test_mapa_ou_settings_ilegivel_nao_grava_nada(self):
        self.cfg.mkdir()
        for mapa, settings in (({"opus": "sem-barra"}, "{}"), (MAPA, "{ nao")):
            with self.subTest(mapa=mapa, settings=settings):
                self.mapa(mapa)
                self.settings.write_text(settings)
                out = self.hook("setup.sh")
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertIn("config não mesclada", out.stdout)
                self.assertEqual(self.settings.read_text(), settings)
                self.assertIn("pi: não deu para comparar", self.hook("check.sh").stdout)


if __name__ == "__main__":
    unittest.main()
