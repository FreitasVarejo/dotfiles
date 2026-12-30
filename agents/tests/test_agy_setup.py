"""O alvo `agy` (Antigravity CLI) no lib.sh, no setup.sh e no check.sh do pacote: sem agy não se faz nem se
cobra nada; com ele o check acusa o que falta, o setup liga e mescla, e a segunda aplicação não reescreve
nada. O que é da máquina fica, e o deny.json do repo chega traduzido para o que o agy casa. Versão
diferente da testada avisa e não trava.

O `agy` é um falso no PATH que só responde a versão, o PATH não tem `claude`, `opencode` nem `pi`, e o HOME e
o GEMINI_DIR são temporários: nada do $HOME real nem do ~/.gemini entra na conta. O hook roda sobre uma
cópia do pacote."""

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
TESTADA = "1.6.6"
MAQUINA = "maquina-de-teste"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="agy-setup-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.gemini = self.tmp / "gemini"
        self.fake = self.tmp / "fake"
        self.fake.mkdir()
        self.repo = self.tmp / "dot"
        shutil.copytree(PKG, self.repo / "agents", symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "mods", "tests"))
        shutil.copytree(PKG.parent / "lib", self.repo / "lib")
        self.agents = self.repo / "agents"
        self.settings = self.gemini / "antigravity-cli" / "settings.json"
        self.skills = self.gemini / "config" / "skills.json"
        self.mcp = self.gemini / "config" / "mcp_config.json"
        self.hooks = self.gemini / "config" / "hooks.json"
        self.fake_agy()

    def fake_agy(self, version=TESTADA):
        path = self.fake / "agy"
        path.write_text("#!/bin/sh\necho '%s'\n" % version)
        path.chmod(0o755)

    def env(self, with_agy=True, gemini_dir=True, machine=MAQUINA):
        dirs = [d for d in os.environ["PATH"].split(":") if d
                and not any(os.path.exists(os.path.join(d, n)) for n in ("claude", "opencode", "pi", "agy"))]
        path = ":".join(([str(self.fake)] if with_agy else []) + dirs)
        env = {k: v for k, v in os.environ.items()
               if k not in ("XDG_CONFIG_HOME", "OPENCODE_CONFIG_DIR", "PI_CODING_AGENT_DIR", "GEMINI_DIR")}
        env.update(HOME=str(self.home), PATH=path, AGENTS_MACHINE=machine)
        if gemini_dir:
            env["GEMINI_DIR"] = str(self.gemini)
        return env

    def hook(self, name, **kw):
        return subprocess.run(["bash", str(self.agents / "hooks" / name)], capture_output=True, text=True,
                              env=self.env(**kw))

    def setup_ok(self, **kw):
        out = self.hook("setup.sh", **kw)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out

    def arvore(self):
        """{caminho: (mtime, bytes ou destino do link)} do GEMINI_DIR, para provar que nada foi reescrito."""
        return {str(p): (p.lstat().st_mtime_ns,
                         os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
                for p in self.gemini.rglob("*")}

    def grava(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))

    def lido(self, path):
        return json.loads(path.read_text())


class SemAgy(Base):
    def test_o_setup_nao_cria_nada_e_o_check_nao_cobra(self):
        out = self.setup_ok(with_agy=False)
        self.assertIn("agy não encontrado, pulando o alvo agy", out.stdout)
        self.setup_ok(with_agy=False, gemini_dir=False)
        check = self.hook("check.sh", with_agy=False)
        self.assertEqual(check.returncode, 0, check.stdout)
        self.assertIn("Sem agy: alvo agy não verificado", check.stdout)
        self.assertFalse(self.gemini.exists())
        self.assertFalse((self.home / ".gemini").exists())


class Aplicacao(Base):
    def test_o_check_acusa_o_setup_aplica_e_a_segunda_vez_nao_reescreve(self):
        self.setup_ok(with_agy=False)  # o resto do pacote, sem o alvo
        red = self.hook("check.sh")
        self.assertEqual(red.returncode, 1, red.stdout)
        for trecho in ("GEMINI.md não aponta", "agy: settings.json:permissions fora do repo (add)",
                       "agy: skills.json:entries fora do repo (add)", "agy: MCP 'playwright' fora do repo (add)",
                       "agy: hooks.json:dotfiles-travas fora do repo (add)"):
            self.assertIn(trecho, red.stdout)
        self.assertFalse(self.gemini.exists())  # o check só lê

        out = self.setup_ok()
        self.assertNotIn("foi testado na", out.stdout)
        self.assertEqual((self.gemini / "GEMINI.md").resolve(), self.agents / "instructions" / "user.md")
        self.assertEqual((self.gemini / "AGENTS.md").resolve(), self.agents / "agy" / "instructions.md")
        self.assertFalse((self.gemini / "config" / "AGENTS.md").is_symlink())  # máquina sem arquivo próprio
        self.assertEqual(self.lido(self.settings)["editorMode"], "vim")
        self.assertEqual(self.lido(self.skills), {"entries": [{"path": str(self.agents / "skills")}]})
        playwright = self.lido(self.agents / "mcp" / "playwright.json")
        del playwright["type"]
        self.assertEqual(self.lido(self.mcp), {"mcpServers": {"playwright": playwright}})
        hooks = self.lido(self.hooks)
        self.assertEqual(sorted(hooks), ["dotfiles-contexto", "dotfiles-travas"])
        self.assertIn("'%s/travas/adaptador.py' antes" % (self.agents / "agy"),
                      hooks["dotfiles-travas"]["PreToolUse"][0]["hooks"][0]["command"])
        self.assertNotIn("${AGY_DIR}", self.hooks.read_text())

        green = self.hook("check.sh")
        self.assertEqual(green.returncode, 0, green.stdout)
        self.assertIn("agy: config em dia", green.stdout)

        before = self.arvore()
        self.assertIn("instruções e config em dia", self.setup_ok().stdout)
        self.assertEqual(self.arvore(), before)

    def test_sem_a_variavel_o_alvo_e_o_gemini_do_home(self):
        self.setup_ok(gemini_dir=False)
        self.assertTrue((self.home / ".gemini" / "GEMINI.md").is_symlink())
        self.assertTrue((self.home / ".gemini" / "config" / "hooks.json").is_file())
        self.assertFalse(self.gemini.exists())

    def test_arquivo_vazio_ou_so_com_espaco_conta_como_objeto_vazio(self):
        for path, texto in ((self.mcp, ""), (self.hooks, "\n  \n"), (self.skills, ""), (self.settings, " ")):
            self.grava(path, texto)
        out = self.setup_ok()
        self.assertNotIn("config não mesclada", out.stdout)
        self.assertIn("playwright", self.lido(self.mcp)["mcpServers"])
        self.assertIn("dotfiles-travas", self.lido(self.hooks))
        self.assertEqual(self.lido(self.settings)["editorMode"], "vim")
        self.assertEqual(len(self.lido(self.skills)["entries"]), 1)

    def test_json_quebrado_ou_de_outro_tipo_nao_e_sobrescrito_nem_o_resto(self):
        casos = ((self.settings, "{ nao"), (self.skills, "{ nao"), (self.mcp, "{ nao"), (self.hooks, "{ nao"),
                 (self.settings, '{"permissions": "x"}'), (self.settings, '{"permissions": {"ask": "x"}}'),
                 (self.skills, '{"entries": {}}'))
        for path, texto in casos:
            with self.subTest(path=path.name, texto=texto):
                shutil.rmtree(self.gemini, ignore_errors=True)
                self.grava(path, texto)
                out = self.setup_ok()
                self.assertIn("config não mesclada", out.stdout)
                self.assertEqual(path.read_text(), texto)
                for outro in (self.settings, self.skills, self.mcp, self.hooks):
                    if outro != path:
                        self.assertFalse(outro.exists(), outro)
                check = self.hook("check.sh")
                self.assertIn("agy: não deu para comparar", check.stdout)

    def test_o_que_e_da_maquina_fica(self):
        self.grava(self.settings, {"trustedWorkspaces": ["/x"], "editorMode": "normal",
                                   "permissions": {"allow": ["command(ls)"], "deny": ["command(meu)"]}})
        self.grava(self.skills, {"entries": [{"path": "/minhas"}]})
        self.grava(self.mcp, {"mcpServers": {"meu": {"command": "meu"}}})
        self.grava(self.hooks, {"meu-hook": {"Stop": [{"type": "command", "command": "true"}]}})
        self.setup_ok()
        settings = self.lido(self.settings)
        self.assertEqual(settings["trustedWorkspaces"], ["/x"])
        self.assertEqual(settings["editorMode"], "vim")
        self.assertEqual(settings["permissions"]["allow"], ["command(ls)"])
        self.assertEqual(settings["permissions"]["deny"][0], "command(meu)")
        self.assertIn("command(env)", settings["permissions"]["deny"])
        self.assertEqual([e["path"] for e in self.lido(self.skills)["entries"]], ["/minhas", str(self.agents / "skills")])
        self.assertEqual(self.lido(self.mcp)["mcpServers"]["meu"], {"command": "meu"})
        self.assertIn("meu-hook", self.lido(self.hooks))

    def test_o_que_o_dono_ajustou_no_que_e_do_repo_fica(self):
        self.setup_ok()
        skills = self.lido(self.skills)
        skills["entries"][0]["exclude"] = ["uma"]
        self.grava(self.skills, skills)
        mcp = self.lido(self.mcp)
        mcp["mcpServers"]["playwright"]["disabled"] = True
        self.grava(self.mcp, mcp)
        hooks = self.lido(self.hooks)
        hooks["dotfiles-travas"]["enabled"] = False
        self.grava(self.hooks, hooks)
        before = self.arvore()
        self.assertIn("instruções e config em dia", self.setup_ok().stdout)
        self.assertEqual(self.arvore(), before)

        # o repo muda o hook: ele é trocado inteiro, e o desligado continua desligado
        fonte = self.agents / "agy" / "hooks.json"
        novo = json.loads(fonte.read_text())
        del novo["dotfiles-travas"]["Stop"]
        fonte.write_text(json.dumps(novo))
        self.assertIn("agy: hooks.json:dotfiles-travas (update)", self.setup_ok().stdout)
        travas = self.lido(self.hooks)["dotfiles-travas"]
        self.assertEqual((travas["enabled"], "Stop" in travas), (False, False))

    def test_o_hook_nosso_que_saiu_do_repo_sai(self):
        self.grava(self.hooks, {"dotfiles-antigo": {"Stop": []}, "alheio": {"Stop": []}})
        out = self.setup_ok()
        self.assertIn("agy: hooks.json:dotfiles-antigo (remove)", out.stdout)
        self.assertEqual(sorted(self.lido(self.hooks)), ["alheio", "dotfiles-contexto", "dotfiles-travas"])

    def test_outra_versao_avisa_no_setup_e_no_check_sem_travar(self):
        self.fake_agy("1.7.0")
        out = self.setup_ok()
        self.assertIn("agy 1.7.0: o alvo agy foi testado na 1.6.6; aplicando assim mesmo", out.stdout)
        self.assertTrue((self.gemini / "GEMINI.md").is_symlink())
        check = self.hook("check.sh")
        self.assertEqual(check.returncode, 0, check.stdout)
        self.assertIn("agy 1.7.0: o alvo agy foi testado na 1.6.6", check.stdout)


class Instrucoes(Base):
    def test_o_arquivo_da_maquina_entra_e_o_link_sai_quando_ele_some(self):
        host = self.agents / "instructions" / "machines" / (MAQUINA + ".md")
        host.write_text("só aqui\n")
        link = self.gemini / "config" / "AGENTS.md"
        self.setup_ok()
        self.assertEqual(link.resolve(), host)
        host.unlink()
        self.assertIn("sobrou de outra época", self.hook("check.sh").stdout)
        self.setup_ok()
        self.assertFalse(link.is_symlink())

    def test_arquivo_real_ou_link_alheio_nao_e_tocado(self):
        alheio = self.tmp / "alheio.md"
        alheio.write_text("alheio\n")
        self.grava(self.gemini / "GEMINI.md", "meu\n")
        (self.gemini / "AGENTS.md").symlink_to(alheio)
        (self.gemini / "config").mkdir()
        (self.gemini / "config" / "AGENTS.md").symlink_to(alheio)
        out = self.setup_ok()
        self.assertIn("GEMINI.md é arquivo real; não mexo", out.stdout)
        self.assertEqual((self.gemini / "GEMINI.md").read_text(), "meu\n")
        self.assertFalse((self.gemini / "GEMINI.md").is_symlink())
        self.assertEqual((self.gemini / "AGENTS.md").resolve(), alheio)
        self.assertEqual((self.gemini / "config" / "AGENTS.md").resolve(), alheio)


class Permissoes(Base):
    def regras(self):
        self.setup_ok()
        return self.lido(self.settings)["permissions"]

    def test_cada_entrada_do_deny_do_repo_tem_a_traducao(self):
        home = str(self.home)
        regras = self.regras()["deny"]
        self.assertEqual(regras, [
            "read_file(%s/.bashrc.local)" % home,
            "read_file(%s/.config/gh/hosts.yml)" % home,
            "read_file(%s/.config/cloudflare/read-token)" % home,
            "read_file(%s/.config/cloudflare/write-token)" % home,
            "read_file(%s/.config/claude)" % home,
            "read_file(%s/dev/pessoal/gmail/credentials.json)" % home,
            "read_file(%s/dev/pessoal/gmail/token.json)" % home,
            "read_file(%s/dev/pessoal/gmail/dados)" % home,
            "command(env)",
            "command(printenv)",
            "command(gh auth token)",
            "command(gh pr merge)",
            "write_file(%s/ObsidianVault/daily)" % home,
            # `**/*.sync-conflict-*` não tem tradução: quem a segura é o hook das travas.
        ])
        # Uma regra por entrada de read, shell e edit, menos a do `sync-conflict`: `agent` fica de fora.
        deny = json.loads((PKG / "permissions" / "deny.json").read_text())
        self.assertEqual(len(regras), sum(len(deny[k]) for k in ("read", "shell", "edit")) - 1)

    def test_nenhuma_regra_de_arquivo_leva_til_nem_curinga(self):
        regras = self.regras()["deny"]
        arquivos = [r for r in regras if r.startswith(("read_file(", "write_file("))]
        self.assertTrue(arquivos)
        for regra in arquivos:
            self.assertNotIn("~", regra)
            self.assertNotIn("*", regra)
            self.assertTrue(regra.split("(", 1)[1].startswith("/"), regra)

    def test_o_ask_do_repo_vira_prefixo_de_comando(self):
        self.assertEqual(self.regras()["ask"], ["command(cf-write)", "command(git push)", "command(gh pr create)"])
        fragmento = self.agents / "settings" / "claude.json"
        data = json.loads(fragmento.read_text())
        data["permissions"]["ask"] = ["WebFetch(domain:x)", "Bash(docker rm:*)"]
        fragmento.write_text(json.dumps(data))
        self.assertIn("command(docker rm)", self.regras()["ask"])
        self.assertNotIn("WebFetch(domain:x)", self.lido(self.settings)["permissions"]["ask"])

    def test_o_que_o_agy_nao_casa_e_erro_do_repo_e_nada_e_gravado(self):
        fonte = self.agents / "permissions" / "deny.json"
        for spec in ({"read": ["~/a/*.pem"]}, {"read": ["regex:x"]}, {"shell": ["rm * -rf"]}, {}):
            with self.subTest(spec=spec):
                fonte.write_text(json.dumps(spec))
                out = subprocess.run(
                    [sys.executable, "-I", str(self.agents / "hooks" / "agent_config.py"), "agy-apply",
                     str(self.gemini), str(self.agents)],
                    capture_output=True, text=True, env=self.env())
                self.assertEqual(out.returncode, 2, out.stderr)
                self.assertFalse(self.gemini.exists())


if __name__ == "__main__":
    unittest.main()
