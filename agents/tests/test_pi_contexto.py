"""A extensão `contexto` do pi (agents/pi/extensions/contexto/): o pi recebe o que o Claude Code carrega.

A lógica (`contexto.ts`) roda no Node, num HOME temporário. Os ganchos (`index.ts`) rodam no `pi` de verdade
contra o provedor falso de `pi_falso.py`: o que se confere é o que ele mandaria ao modelo."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
from pi_falso import PiFalso, textos

PKG = Path(__file__).resolve().parents[1]
MODULO = PKG / "pi" / "extensions" / "contexto" / "contexto.ts"
NODE = shutil.which("node")


def projeto(t):
    """Um HOME com tudo o que o Claude Code carrega num repo, e uma regra com `paths:` que só entra depois."""
    t.grava(".claude/CLAUDE.md", "# Do usuário\n\nUSUARIO-TEXTO\n\n@extra.md\n")
    t.grava(".claude/extra.md", "USUARIO-IMPORTADO\n")
    t.grava(".claude/rules/maquina.md", "REGRA-DA-MAQUINA\n")
    t.grava(".claude/rules/do-usuario-py.md", '---\npaths: ["**/*.py"]\n---\nREGRA-PY-DO-USUARIO\n')
    t.grava("proj/AGENTS.md", "AGENTS-TEXTO\n")
    t.grava("proj/CLAUDE.md", "@AGENTS.md\n\nCLAUDE-PROPRIO\n\n@docs/a.md\n")
    t.grava("proj/docs/a.md", "DOC-IMPORTADO\n")
    t.grava("proj/CLAUDE.local.md", "LOCAL-TEXTO\n")
    t.grava("proj/.claude/CLAUDE.md", "DOT-CLAUDE-TEXTO\n")
    t.grava("proj/.claude/rules/sempre.md", "---\ndescription: sem paths\n---\nREGRA-SEMPRE\n")
    t.grava("proj/.claude/rules/bash.md", '---\npaths:\n  - "bash/**"\n---\nREGRA-DO-BASH\n')
    t.grava("proj/bash/x.sh", "echo x\n")
    t.grava("proj/bash/y.sh", "echo y\n")


NA_PARTIDA = ("USUARIO-TEXTO", "USUARIO-IMPORTADO", "REGRA-DA-MAQUINA", "AGENTS-TEXTO", "CLAUDE-PROPRIO",
              "DOC-IMPORTADO", "LOCAL-TEXTO", "DOT-CLAUDE-TEXTO", "REGRA-SEMPRE")


class ComProjeto(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-contexto-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        projeto(self)
        self.proj = self.home / "proj"

    def grava(self, rel, text):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")



@unittest.skipUnless(NODE, "node não encontrado: a lógica só se testa com ele")
class Logica(ComProjeto):
    def js(self, expr):
        script = 'import * as m from "%s"\nconst home = %s, proj = %s\nconsole.log(JSON.stringify(%s))' % (
            MODULO.as_uri(), json.dumps(str(self.home)), json.dumps(str(self.proj)), expr)
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, env=dict(os.environ, HOME=str(self.home)), timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def arquivos(self, native):
        lista = [{"path": str(self.home / rel), "content": (self.home / rel).read_text()} for rel in native]
        return self.js("m.contextFiles(proj, home, %s)" % json.dumps(lista))

    def test_o_que_o_claude_code_carrega_uma_vez_cada_na_ordem(self):
        files = self.arquivos(["proj/AGENTS.md"])
        tudo = "\n".join(f["content"] for f in files)
        for trecho in NA_PARTIDA:
            self.assertEqual(tudo.count(trecho), 1, trecho)
        self.assertNotIn("REGRA-DO-BASH", tudo)
        self.assertNotIn("REGRA-PY-DO-USUARIO", tudo)
        self.assertNotIn("description: sem paths", tudo)
        caminhos = [f["path"].replace(str(self.home) + "/", "") for f in files]
        self.assertEqual(caminhos, [".claude/CLAUDE.md", ".claude/rules/maquina.md", "proj/AGENTS.md",
                                    "proj/CLAUDE.md", "proj/.claude/CLAUDE.md", "proj/CLAUDE.local.md",
                                    "proj/.claude/rules/sempre.md"])

    def test_o_claude_md_que_o_pi_leu_cru_volta_com_os_imports(self):
        (self.proj / "AGENTS.md").unlink()
        (self.proj / "CLAUDE.md").write_text("CLAUDE-PROPRIO\n\n@docs/a.md\n")
        files = self.arquivos(["proj/CLAUDE.md"])
        do_projeto = [f for f in files if f["path"] == str(self.proj / "CLAUDE.md")]
        self.assertEqual(len(do_projeto), 1)
        self.assertIn("DOC-IMPORTADO", do_projeto[0]["content"])

    def imports(self):
        self.grava(".config/gh/hosts.yml", "SEGREDO-DE-MENTIRA\n")
        self.grava("ObsidianVault/nota.md", "NOTA-DO-VAULT @~/ObsidianVault/filha.md\n")
        self.grava("ObsidianVault/filha.md", "NOTA-FILHA\n")
        self.grava(".claude/CLAUDE.md", "DO-DONO @~/ObsidianVault/filha.md @~/.config/gh/hosts.yml\n")
        (self.proj / "CLAUDE.md").write_text("@docs/a.md @~/.config/gh/hosts.yml\n")
        (self.proj / "CLAUDE.local.md").write_text("@~/ObsidianVault/nota.md\n")
        os.symlink(self.home / "ObsidianVault/filha.md", self.proj / "atalho.md")
        (self.proj / "docs/a.md").write_text("DOC-DO-REPO @../atalho.md\n")

    def texto(self, trusted, native=()):
        lista = [{"path": str(self.home / rel), "content": "CRU-DO-PI"} for rel in native]
        files = self.js("m.contextFiles(proj, home, %s, %s)" % (json.dumps(lista), json.dumps(trusted)))
        return "\n".join(f["content"] for f in files)

    def test_o_import_de_fora_do_repo_so_entra_com_confianca(self):
        self.imports()
        tudo = self.texto(False)
        self.assertIn("DOC-DO-REPO", tudo)
        self.assertNotIn("NOTA-DO-VAULT", tudo)
        self.assertIn("[import ignorado, pasta sem confiança: @~/ObsidianVault/nota.md em ", tudo)
        # o link de dentro do repo que leva para fora, na cadeia
        self.assertIn("[import ignorado, pasta sem confiança: @../atalho.md em ", tudo)
        # o do usuário não depende da confiança
        self.assertIn("DO-DONO", tudo)
        self.assertEqual(tudo.count("NOTA-FILHA"), 1)
        tudo = self.texto(True)
        self.assertIn("NOTA-DO-VAULT", tudo)
        self.assertNotIn("sem confiança", tudo)

    def test_o_que_o_deny_json_barra_nao_entra_com_nem_sem_confianca(self):
        self.imports()
        os.symlink(self.home / ".config/gh/hosts.yml", self.proj / "AGENTS.override.md")
        for trusted in (False, True):
            tudo = self.texto(trusted, ["proj/AGENTS.override.md"])
            self.assertNotIn("SEGREDO-DE-MENTIRA", tudo)
            self.assertNotIn("CRU-DO-PI", tudo)
            self.assertEqual(tudo.count("[import barrado pelo deny.json: @~/.config/gh/hosts.yml em "), 2)

    def test_os_imports_de_fora_que_a_pergunta_cita(self):
        self.imports()
        achados = self.js("m.outsideImports(proj, home)")
        self.assertEqual(sorted(achados), ["@../atalho.md", "@~/ObsidianVault/nota.md"])

    def links(self):
        """Um repo cujos arquivos de instrução são link para fora dele, e um link que fica dentro."""
        (self.proj / ".git").mkdir()
        for rel, text in (("fora/claude.md", "LINK-CLAUDE @~/fora/filha.md\n"), ("fora/filha.md", "FILHA-DO-LINK\n"),
                          ("fora/local.md", "LINK-LOCAL\n"), ("fora/dot.md", "LINK-DOT\n"),
                          ("fora/regra.md", "LINK-REGRA\n"),
                          ("fora/regras/py.md", '---\npaths: ["**/*.py"]\n---\nLINK-REGRA-PY\n')):
            self.grava(rel, text)
        fora = self.home / "fora"
        for rel, alvo in (("CLAUDE.md", "claude.md"), ("CLAUDE.local.md", "local.md"), (".claude/CLAUDE.md", "dot.md"),
                          (".claude/rules/sempre.md", "regra.md")):
            (self.proj / rel).unlink()
            os.symlink(fora / alvo, self.proj / rel)
        # a pasta inteira que é link também conta
        os.symlink(fora / "regras", self.proj / ".claude/rules/pasta")
        os.symlink(self.proj / "docs/a.md", self.proj / ".claude/rules/de-dentro.md")
        self.grava("proj/a.py", "x\n")

    DE_FORA = ("LINK-CLAUDE", "FILHA-DO-LINK", "LINK-LOCAL", "LINK-DOT", "LINK-REGRA")

    def test_o_link_para_fora_do_repo_so_entra_com_confianca(self):
        self.links()
        # o pi lê o `CLAUDE.md` sozinho, e a leitura dele também sai
        tudo = self.texto(False, ["proj/CLAUDE.md"])
        for trecho in self.DE_FORA + ("CRU-DO-PI",):
            self.assertNotIn(trecho, tudo)
        for rel in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md"):
            aviso = "[arquivo ignorado, link para fora do repo em pasta sem confiança: %s]" % (self.proj / rel)
            self.assertIn(aviso, tudo)
        # o link que não sai do repo, e o do usuário
        self.assertIn("DOC-IMPORTADO", tudo)
        self.assertIn("USUARIO-TEXTO", tudo)
        tudo = self.texto(True, ["proj/CLAUDE.md"])
        for trecho in self.DE_FORA:
            self.assertIn(trecho, tudo)
        self.assertNotIn("sem confiança", tudo)

    def test_o_claude_md_do_usuario_e_o_da_config_do_pi_podem_ser_link(self):
        (self.proj / ".git").mkdir()
        dotfiles = self.tmp / "dotfiles"
        dotfiles.mkdir()
        (dotfiles / "user.md").write_text("DO-DONO-LINKADO\n")
        (dotfiles / "regra.md").write_text("REGRA-DO-DONO-LINKADA\n")
        (dotfiles / "pi.md").write_text("x\n")
        for rel, alvo in ((".claude/CLAUDE.md", "user.md"), (".claude/rules/maquina.md", "regra.md")):
            (self.home / rel).unlink()
            os.symlink(dotfiles / alvo, self.home / rel)
        (self.home / ".pi/agent").mkdir(parents=True)
        os.symlink(dotfiles / "pi.md", self.home / ".pi/agent/CLAUDE.md")
        tudo = self.texto(False, [".pi/agent/CLAUDE.md"])
        for trecho in ("DO-DONO-LINKADO", "REGRA-DO-DONO-LINKADA", "CRU-DO-PI"):
            self.assertIn(trecho, tudo)
        self.assertNotIn("sem confiança", tudo)

    def test_o_link_que_ficou_de_fora_nao_esconde_o_destino_que_o_pi_leu(self):
        (self.proj / ".git").mkdir()
        self.grava("AGENTS.md", "AGENTS-DA-HOME\n")
        (self.proj / "CLAUDE.md").unlink()
        os.symlink(self.home / "AGENTS.md", self.proj / "CLAUDE.md")
        self.assertIn("CRU-DO-PI", self.texto(False, ["AGENTS.md"]))

    def agents_link(self, nome="AGENTS.md", alvo="fora/agents.md"):
        """O `nome` do repo é link para fora dele; o `CLAUDE.md` ao lado o importa."""
        (self.proj / ".git").mkdir(exist_ok=True)
        self.grava(alvo, "LINK-AGENTS\n")
        (self.proj / "AGENTS.md").unlink()
        os.symlink(self.home / alvo, self.proj / nome)
        (self.proj / "CLAUDE.md").write_text("@%s\n\nCLAUDE-PROPRIO\n" % nome)

    def aviso(self, path):
        return "[arquivo ignorado, link para fora do repo em pasta sem confiança: %s]" % path

    def test_o_agents_md_que_e_link_para_fora_so_entra_com_confianca(self):
        for nome in ("AGENTS.md", "AGENTS.override.md", "AGENTS.MD"):
            with self.subTest(nome=nome):
                for sobra in ("AGENTS.md", "AGENTS.override.md", "AGENTS.MD"):
                    (self.proj / sobra).unlink(missing_ok=True)
                (self.proj / "AGENTS.md").write_text("x\n")
                self.agents_link(nome)
                # lido pelo pi sozinho, e pelo `@import` do `CLAUDE.md`
                tudo = self.texto(False, ["proj/" + nome])
                self.assertNotIn("CRU-DO-PI", tudo)
                self.assertNotIn("LINK-AGENTS", tudo)
                self.assertIn(self.aviso(self.proj / nome), tudo)
                self.assertIn("[import ignorado, pasta sem confiança: @%s em " % nome, tudo)
                self.assertIn("CLAUDE-PROPRIO", tudo)
                tudo = self.texto(True, ["proj/" + nome])
                self.assertEqual((tudo.count("CRU-DO-PI"), tudo.count("LINK-AGENTS")), (1, 0))
                self.assertIn("CLAUDE-PROPRIO", tudo)
                self.assertNotIn("sem confiança", tudo)
                # sem o pi o ter lido, o `@import` é o único caminho
                self.assertNotIn("LINK-AGENTS", self.texto(False))
                self.assertIn("LINK-AGENTS", self.texto(True))

    def test_o_claude_md_que_so_importa_o_agents_de_fora_fica_com_o_aviso(self):
        self.agents_link()
        (self.proj / "CLAUDE.md").write_text("@AGENTS.md\n")
        tudo = self.texto(False, ["proj/AGENTS.md"])
        self.assertNotIn("LINK-AGENTS", tudo)
        self.assertIn("[import ignorado, pasta sem confiança: @AGENTS.md em ", tudo)

    def test_o_agents_md_da_config_do_pi_e_o_link_de_dentro_do_repo_entram(self):
        (self.proj / ".git").mkdir()
        (self.tmp / "dotfiles.md").write_text("x\n")
        (self.home / ".pi/agent").mkdir(parents=True)
        os.symlink(self.tmp / "dotfiles.md", self.home / ".pi/agent/AGENTS.md")
        (self.proj / "AGENTS.md").unlink()
        os.symlink(self.proj / "docs/a.md", self.proj / "AGENTS.md")
        for rel in (".pi/agent/AGENTS.md", "proj/AGENTS.md"):
            tudo = self.texto(False, [rel])
            self.assertIn("CRU-DO-PI", tudo, rel)
            self.assertNotIn("sem confiança", tudo)
        # nem a pergunta o cita, numa sessão aberta na própria config do pi
        config = json.dumps(str(self.home / ".pi/agent"))
        self.assertEqual(self.js("m.outsideLinks(%s, home)" % config), [])

    def test_o_agents_md_de_fora_nao_leva_o_claude_md_da_pasta_que_a_cadeia_nao_alcanca(self):
        # fora da home a cadeia só tem a pasta da sessão, e o pi sobe até a raiz; `CLAUDE.MD` ela não procura
        for nome in ("CLAUDE.md", "CLAUDE.MD"):
            with self.subTest(nome=nome):
                repo = self.tmp / ("repo-" + nome)
                (repo / ".git").mkdir(parents=True)
                (repo / "sub").mkdir()
                (repo / nome).write_text("CLAUDE-DE-CIMA\n")
                (self.tmp / "segredo.md").write_text("LINK-AGENTS\n")
                os.symlink(self.tmp / "segredo.md", repo / "AGENTS.md")
                lido = json.dumps([{"path": str(repo / "AGENTS.md"), "content": "CRU-DO-PI"}])
                expr = "m.contextFiles(%s, home, %s, %%s)" % (json.dumps(str(repo / "sub")), lido)
                tudo = "\n".join(f["content"] for f in self.js(expr % "false"))
                self.assertNotIn("CRU-DO-PI", tudo)
                self.assertIn(self.aviso(repo / "AGENTS.md"), tudo)
                self.assertEqual(tudo.count("CLAUDE-DE-CIMA"), 1)
                # com confiança o pi ficou no `AGENTS.md`, como sempre
                tudo = "\n".join(f["content"] for f in self.js(expr % "true"))
                self.assertIn("CRU-DO-PI", tudo)
                self.assertNotIn("CLAUDE-DE-CIMA", tudo)

    def test_os_links_de_agents_md_que_a_pergunta_cita(self):
        self.agents_link()
        for nome in ("AGENTS.override.md", "AGENTS.MD"):
            os.symlink(self.home / "fora/agents.md", self.proj / nome)
        self.assertEqual(sorted(self.js("m.outsideLinks(proj, home)")),
                         ["~/proj/%s -> ~/fora/agents.md" % n for n in ("AGENTS.MD", "AGENTS.md", "AGENTS.override.md")])

    def test_os_links_que_a_pergunta_cita(self):
        self.links()
        self.grava(".config/gh/hosts.yml", "SEGREDO-DE-MENTIRA\n")
        os.symlink(self.home / ".config/gh/hosts.yml", self.proj / ".claude/rules/barrada.md")
        achados = self.js("m.outsideLinks(proj, home)")
        self.assertEqual(sorted(achados), [
            "~/proj/.claude/CLAUDE.md -> ~/fora/dot.md",
            "~/proj/.claude/rules/pasta/py.md -> ~/fora/regras/py.md",
            "~/proj/.claude/rules/sempre.md -> ~/fora/regra.md",
            "~/proj/CLAUDE.local.md -> ~/fora/local.md",
            "~/proj/CLAUDE.md -> ~/fora/claude.md",
        ])
        # o `@import` de fora escrito no arquivo linkado entra com o "Sim": a pergunta o cita
        self.assertEqual(self.js("m.outsideImports(proj, home)"), ["@~/fora/filha.md"])

    def test_a_regra_com_paths_que_e_link_para_fora_so_entra_com_confianca(self):
        self.links()
        expr = 'm.pathRules(proj, home, "read", {path: "a.py"}, %s).map((r) => r.text).join()'
        self.assertNotIn("LINK-REGRA-PY", self.js(expr % "false"))
        self.assertIn("REGRA-PY-DO-USUARIO", self.js(expr % "false"))
        self.assertIn("LINK-REGRA-PY", self.js(expr % "true"))

    def test_o_que_o_pi_leu_e_o_resto_nao_cobre_fica(self):
        self.grava("acima/CLAUDE.md", "DE-FORA\n")
        files = self.arquivos(["acima/CLAUDE.md"])
        self.assertIn("DE-FORA\n", [f["content"] for f in files])

    def test_sessao_na_home_nao_repete_o_do_usuario(self):
        files = self.js("m.contextFiles(home, home, [])")
        tudo = "\n".join(f["content"] for f in files)
        self.assertEqual((tudo.count("USUARIO-TEXTO"), tudo.count("REGRA-DA-MAQUINA")), (1, 1))

    def test_a_memoria_e_a_do_repo_principal_tambem_num_worktree(self):
        slug = str(self.proj).replace("/", "-").replace(".", "-").replace("_", "-")
        self.grava(".claude/projects/%s/memory/MEMORY.md" % slug, "- [Fato](fato.md) — MEMORIA-DO-REPO\n")
        self.grava("wt/.git", "gitdir: %s/.git/worktrees/wt\n" % self.proj)
        for cwd in (self.proj, self.home / "wt"):
            self.assertIn("MEMORIA-DO-REPO", self.js("m.memory(%s, home)" % json.dumps(str(cwd))), cwd)

    def regras(self, tool, path):
        return [r["text"] for r in self.js("m.pathRules(proj, home, %s, %s)" % (json.dumps(tool), json.dumps({"path": path})))]

    def subpastas(self):
        self.grava("proj/back/CLAUDE.md", "BACK-TEXTO\n\n@AGENTS.md\n\n@../AGENTS.md\n")
        self.grava("proj/back/AGENTS.md", "BACK-AGENTS\n")
        self.grava("proj/back/CLAUDE.local.md", "BACK-LOCAL\n")
        self.grava("proj/back/api/CLAUDE.md", "API-TEXTO\n\n@../AGENTS.md\n")
        self.grava("proj/back/api/x.py", "x\n")
        (self.proj / ".git").mkdir(exist_ok=True)

    def docs(self, caminho, ja=(), confiaveis=(), ferramenta="read"):
        return self.js("m.folderDocs(proj, home, %s, {path: %s}, new Set(%s), (d) => %s.includes(d))"
                       % (json.dumps(ferramenta), json.dumps(caminho), json.dumps([str(self.home / p) for p in ja]),
                          json.dumps([str(self.home / p) for p in confiaveis])))

    def test_o_claude_md_de_cada_pasta_ate_a_do_arquivo_com_os_imports_uma_vez(self):
        self.subpastas()
        docs = self.docs("back/api/x.py", ja=["proj/AGENTS.md"])
        self.assertEqual([d["file"] for d in docs], [str(self.proj / p) for p in (
            "back/CLAUDE.md", "back/CLAUDE.local.md", "back/api/CLAUDE.md")])
        tudo = "".join(d["text"] for d in docs)
        for trecho in ("BACK-TEXTO", "BACK-AGENTS", "BACK-LOCAL", "API-TEXTO"):
            self.assertEqual(tudo.count(trecho), 1, trecho)
        self.assertNotIn("AGENTS-TEXTO", tudo)
        self.assertEqual([d["outra"] for d in docs], [False] * 3)

    def test_os_dois_arquivos_da_pasta_nao_repetem_o_mesmo_import(self):
        self.grava("proj/back/CLAUDE.md", "UM\n\n@AGENTS.md\n")
        self.grava("proj/back/CLAUDE.local.md", "DOIS\n\n@AGENTS.md\n")
        self.grava("proj/back/AGENTS.md", "BACK-AGENTS\n")
        self.grava("proj/back/x.py", "x\n")
        tudo = "".join(d["text"] for d in self.docs("back/x.py"))
        self.assertEqual(tudo.count("BACK-AGENTS"), 1)
        self.assertIn("DOIS", tudo)

    def test_de_fora_da_pasta_da_sessao_e_de_outra_ferramenta_nada_entra(self):
        self.subpastas()
        self.grava("vizinho/CLAUDE.md", "VIZINHO\n")
        self.grava("vizinho/x.py", "x\n")
        os.symlink(self.home / "vizinho", self.proj / "atalho")
        for caminho in ("../vizinho/x.py", "~/vizinho/x.py", "atalho/x.py", "bash/x.sh", "x.py", "back"):
            with self.subTest(caminho=caminho):
                self.assertEqual(self.docs(caminho), [])
        self.assertEqual(self.docs("back/api/x.py", ferramenta="bash"), [])
        self.assertEqual(len(self.docs("file://%s/back/novo.py" % self.proj, ferramenta="write")), 2)

    def test_outro_repo_abaixo_entra_sem_confianca_e_o_que_sai_dele_so_com_a_dele(self):
        self.grava("ObsidianVault/nota.md", "NOTA-DO-VAULT\n")
        self.grava("proj/dentro/.git/HEAD", "ref: refs/heads/main\n")
        self.grava("proj/dentro/CLAUDE.md", "DENTRO-TEXTO\n\n@~/ObsidianVault/nota.md\n\n@../docs/a.md\n")
        self.grava("proj/dentro/x.py", "x\n")
        (self.proj / ".git").mkdir()
        for confiaveis, entra in ((["proj"], False), (["proj/dentro"], True)):
            with self.subTest(confiaveis=confiaveis):
                (doc,) = self.docs("dentro/x.py", confiaveis=confiaveis)
                self.assertTrue(doc["outra"])
                self.assertIn("DENTRO-TEXTO", doc["text"])
                self.assertEqual("NOTA-DO-VAULT" in doc["text"], entra)
                self.assertEqual("DOC-IMPORTADO" in doc["text"], entra)

    def test_o_link_para_fora_e_o_que_o_deny_json_barra_nao_entram_na_subpasta(self):
        self.grava("ObsidianVault/nota.md", "NOTA-LINKADA\n")
        self.grava(".config/gh/hosts.yml", "SEGREDO-DE-MENTIRA\n")
        self.grava("proj/link/x.py", "x\n")
        self.grava("proj/nega/x.py", "x\n")
        self.grava("proj/nega/CLAUDE.local.md", "@~/.config/gh/hosts.yml\n\nRESTO\n")
        os.symlink(self.home / "ObsidianVault/nota.md", self.proj / "link/CLAUDE.md")
        os.symlink(self.home / ".config/gh/hosts.yml", self.proj / "nega/CLAUDE.md")
        (self.proj / ".git").mkdir()
        (doc,) = self.docs("link/x.py")
        self.assertNotIn("NOTA-LINKADA", doc["text"])
        self.assertIn("link para fora do repo em pasta sem confiança", doc["text"])
        self.assertIn("NOTA-LINKADA", self.docs("link/x.py", confiaveis=["proj"])[0]["text"])
        negados = "".join(d["text"] for d in self.docs("nega/x.py", confiaveis=["proj"]))
        self.assertNotIn("SEGREDO-DE-MENTIRA", negados)
        self.assertIn("arquivo barrado pelo deny.json", negados)
        self.assertIn("import barrado pelo deny.json", negados)

    def test_a_regra_com_paths_casa_com_o_arquivo_tocado(self):
        for path in ("bash/x.sh", str(self.proj / "bash/x.sh"), "~/proj/bash/x.sh", (self.proj / "bash/x.sh").as_uri()):
            with self.subTest(path=path):
                achadas = self.regras("read", path)
                self.assertEqual(len(achadas), 1)
                self.assertIn("REGRA-DO-BASH", achadas[0])
        self.grava("proj/a.py", "x\n")
        do_usuario = self.regras("edit", "a.py")[0]
        self.assertIn("Regra do usuário (.claude/rules/do-usuario-py.md)", do_usuario)
        self.assertIn("REGRA-PY-DO-USUARIO", do_usuario)
        self.assertIn("Regra do projeto (.claude/rules/bash.md)", self.regras("read", "bash/x.sh")[0])
        self.assertEqual(self.regras("read", "docs/a.md"), [])
        self.assertEqual(self.regras("bash", "bash/x.sh"), [])


GANCHOS = """
const hooks = {}, avisos = []
m.default({ on: (nome, fn) => (hooks[nome] = fn) })
const ctx = { cwd: proj, hasUI: true, ui: { notify: (texto) => avisos.push(texto) } }
const turno = () => {
  const options = { contextFiles: [], sections: {} }
  hooks.before_agent_start({ systemPromptOptions: options }, ctx)
  return options.sections.memoria
}
const le = (path, extra) => hooks.tool_result(
  { toolName: "read", toolCallId: "c", input: { path }, content: [], isError: false, ...extra }, ctx)
const fora = (id) => hooks.tool_result({ toolName: "codemode", toolCallId: id, input: {}, content: [] }, ctx)
"""


@unittest.skipUnless(NODE, "node não encontrado: os ganchos só se testam com ele")
class Ganchos(ComProjeto):
    """`index.ts` no Node, com um `pi` falso que só guarda os ganchos."""

    INDEX = MODULO.with_name("index.ts")

    def roda(self, corpo):
        script = 'import * as m from "%s"\nimport { writeFileSync, mkdirSync } from "node:fs"\n' % self.INDEX.as_uri()
        script += "const home = %s, proj = %s\n" % (json.dumps(str(self.home)), json.dumps(str(self.proj)))
        script += GANCHOS + corpo
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, env=dict(os.environ, HOME=str(self.home)), timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_compactar_refaz_a_memoria_e_reentrega_a_regra_e_o_tree_reentrega(self):
        slug = str(self.proj).replace("/", "-").replace(".", "-").replace("_", "-")
        indice = self.home / ".claude" / "projects" / slug / "memory" / "MEMORY.md"
        self.grava(str(indice.relative_to(self.home)), "PRIMEIRA\n")
        out = self.roda("""
const memorias = [turno()], regras = []
writeFileSync(%s, "SEGUNDA\\n")
memorias.push(turno())
regras.push(!!le("bash/x.sh"), !!le("bash/y.sh"))
hooks.session_compact()
memorias.push(turno())
regras.push(!!le("bash/y.sh"), !!le("bash/x.sh"))
hooks.session_tree()
regras.push(!!le("bash/x.sh"))
console.log(JSON.stringify({ memorias: memorias.map((t) => t.split("MEMORY.md:\\n")[1]), regras, avisos }))
""" % json.dumps(str(indice)))
        self.assertEqual(out["memorias"], ["PRIMEIRA", "PRIMEIRA", "SEGUNDA"])
        self.assertEqual(out["regras"], [True, False, True, False, True])
        self.assertEqual(out["avisos"], ["Regra carregada: .claude/rules/bash.md"] * 3)

    def test_compactar_reentrega_o_claude_md_de_subpasta_num_aviso_com_a_regra(self):
        self.grava("proj/bash/CLAUDE.md", "BASH-DA-PASTA\n")
        out = self.roda("""
turno()
const vezes = []
vezes.push(le("bash/x.sh")?.content[0].text ?? "", le("bash/y.sh")?.content[0].text ?? "")
hooks.session_compact()
vezes.push(le("bash/y.sh")?.content[0].text ?? "")
console.log(JSON.stringify({ vezes: vezes.map((t) => t.includes("BASH-DA-PASTA")), avisos }))
""")
        self.assertEqual(out["vezes"], [True, False, True])
        aviso = "CLAUDE.md carregado: bash/CLAUDE.md. Regra carregada: .claude/rules/bash.md"
        self.assertEqual(out["avisos"], [aviso] * 2)

    def test_o_import_comum_a_duas_subpastas_entra_so_com_a_primeira(self):
        self.grava("proj/comum.md", "IMPORT-COMUM\n")
        for pasta in ("a", "b"):
            self.grava("proj/%s/CLAUDE.md" % pasta, "PASTA-%s\n\n@../comum.md\n" % pasta)
            self.grava("proj/%s/x.py" % pasta, "x\n")
        out = self.roda("""
turno()
console.log(JSON.stringify([le("a/x.py").content[0].text, le("b/x.py").content[0].text]))
""")
        self.assertIn("IMPORT-COMUM", out[0])
        self.assertIn("PASTA-b", out[1])
        self.assertNotIn("IMPORT-COMUM", out[1])

    def test_o_destino_de_um_link_retido_na_partida_ainda_entra_por_um_import_confiado(self):
        self.grava("fora/1.md", "CONTEUDO-DE-FORA\n")
        (self.proj / "CLAUDE.md").unlink()
        os.symlink(self.home / "fora/1.md", self.proj / "CLAUDE.md")
        self.grava("proj/ca/.git/HEAD", "ref: refs/heads/main\n")
        self.grava("proj/ca/CLAUDE.md", "CA-TEXTO\n\n@~/fora/1.md\n")
        self.grava("proj/ca/x.py", "x\n")
        confianca = self.home / "agent" / "confianca-claude.json"
        self.grava("agent/confianca-claude.json", json.dumps({str(self.proj): False, str(self.proj / "ca"): True}))
        out = self.roda("""
process.env.PI_CODING_AGENT_DIR = %s
turno()
console.log(JSON.stringify(le("ca/x.py").content[0].text))
""" % json.dumps(str(confianca.parent)))
        self.assertIn("CONTEUDO-DE-FORA", out)

    def test_duas_regras_do_mesmo_arquivo_saem_num_aviso_so(self):
        self.grava("proj/.claude/rules/shell.md", '---\npaths: ["**/*.sh"]\n---\nREGRA-DO-SHELL\n')
        out = self.roda("""
const texto = le("bash/x.sh").content[0].text
console.log(JSON.stringify({ texto, avisos }))
""")
        self.assertIn("REGRA-DO-BASH", out["texto"])
        self.assertIn("REGRA-DO-SHELL", out["texto"])
        self.assertEqual(out["avisos"], ["Regras carregadas: .claude/rules/bash.md, .claude/rules/shell.md"])

    def test_a_regra_de_uma_chamada_aninhada_sobe_para_a_de_fora(self):
        out = self.roda("""
const dentro = le("bash/x.sh", { parentToolCallId: "script" })
const outra = fora("outra")
const saida = fora("script")
console.log(JSON.stringify([dentro ?? null, outra ?? null, saida.content[0].text]))
""")
        self.assertEqual(out[:2], [None, None])
        self.assertIn("REGRA-DO-BASH", out[2])


class NoPi(PiFalso):
    extensoes = ("contexto",)

    def setUp(self):
        super().setUp()
        projeto(self)

    def sistema(self, pedido=0):
        return textos(self.provedor.pedidos[pedido]["messages"], "system", "developer")

    def resultados(self, pedido):
        return textos(self.provedor.pedidos[pedido]["messages"], "tool")

    def test_o_prompt_de_sistema_leva_o_contexto_a_memoria_e_as_instrucoes(self):
        slug = str(self.proj).replace("/", "-").replace(".", "-").replace("_", "-")
        self.grava(".claude/projects/%s/memory/MEMORY.md" % slug, "- [Fato](fato.md) — MEMORIA-DO-REPO\n")
        self.pi("-p", "--no-session", "oi")
        sistema = self.sistema()
        for trecho in NA_PARTIDA:
            self.assertEqual(sistema.count(trecho), 1, trecho)
        self.assertNotIn("REGRA-DO-BASH", sistema)
        self.assertIn("<memoria>", sistema)
        self.assertIn("MEMORIA-DO-REPO", sistema)
        self.assertIn("<instrucoes_do_pi>\n# Instruções só do pi", sistema)

    def test_com_nc_nem_instrucao_nem_regra_so_a_memoria(self):
        self.provedor.respostas = [("read", {"path": "bash/x.sh"})]
        self.pi("-p", "--no-session", "-nc", "leia")
        sistema = self.sistema()
        for trecho in NA_PARTIDA:
            self.assertNotIn(trecho, sistema)
        self.assertIn("<memoria>", sistema)
        self.assertNotIn("REGRA-DO-BASH", self.resultados(1))

    def test_o_import_de_fora_entra_so_na_pasta_confiada_e_o_barrado_nunca(self):
        self.grava(".config/gh/hosts.yml", "SEGREDO-DE-MENTIRA\n")
        self.grava("ObsidianVault/nota.md", "NOTA-DO-VAULT\n")
        (self.proj / "CLAUDE.md").write_text("@~/.config/gh/hosts.yml\n")
        (self.proj / "CLAUDE.local.md").write_text("@~/ObsidianVault/nota.md\n")
        for trusted in (False, True):
            with self.subTest(trusted=trusted):
                self.provedor.pedidos.clear()
                self.grava(self.agent / "confianca-claude.json", json.dumps({str(self.proj): trusted}))
                self.pi("-p", "--no-session", "oi")
                self.assertNotIn("SEGREDO-DE-MENTIRA", json.dumps(self.provedor.pedidos))
                self.assertIn("import barrado pelo deny.json", self.sistema())
                self.assertEqual("NOTA-DO-VAULT" in self.sistema(), trusted)

    def test_o_claude_md_que_e_link_para_fora_entra_so_na_pasta_confiada(self):
        self.grava("ObsidianVault/nota.md", "NOTA-LINKADA\n")
        self.grava("ObsidianVault/regra.md", '---\npaths: ["bash/**"]\n---\nREGRA-LINKADA\n')
        # sem o `AGENTS.md`, é o `CLAUDE.md` que o pi lê sozinho
        (self.proj / "AGENTS.md").unlink()
        (self.proj / "CLAUDE.md").unlink()
        os.symlink(self.home / "ObsidianVault/nota.md", self.proj / "CLAUDE.md")
        os.symlink(self.home / "ObsidianVault/regra.md", self.proj / ".claude/rules/linkada.md")
        for trusted in (False, True):
            with self.subTest(trusted=trusted):
                self.provedor.pedidos.clear()
                self.grava(self.agent / "confianca-claude.json", json.dumps({str(self.proj): trusted}))
                self.provedor.respostas = [("read", {"path": "bash/x.sh"})]
                self.pi("-p", "--no-session", "leia")
                self.assertEqual("NOTA-LINKADA" in json.dumps(self.provedor.pedidos), trusted)
                self.assertEqual("REGRA-LINKADA" in self.resultados(1), trusted)

    def test_o_agents_md_que_e_link_para_fora_entra_so_na_pasta_confiada(self):
        self.grava("ObsidianVault/nota.md", "NOTA-LINKADA\n")
        (self.proj / "AGENTS.md").unlink()
        os.symlink(self.home / "ObsidianVault/nota.md", self.proj / "AGENTS.md")
        # com o `@AGENTS.md` no `CLAUDE.md` e sem ele
        for claude in ("@AGENTS.md\n\nCLAUDE-PROPRIO\n", "CLAUDE-PROPRIO\n"):
            (self.proj / "CLAUDE.md").write_text(claude)
            for trusted in (False, True):
                with self.subTest(claude=claude, trusted=trusted):
                    self.provedor.pedidos.clear()
                    self.grava(self.agent / "confianca-claude.json", json.dumps({str(self.proj): trusted}))
                    self.pi("-p", "--no-session", "oi")
                    self.assertEqual(json.dumps(self.provedor.pedidos).count("NOTA-LINKADA"), int(trusted))
                    self.assertIn("CLAUDE-PROPRIO", self.sistema())

    def test_ler_um_arquivo_de_subpasta_traz_o_claude_md_dela_uma_vez_e_o_cat_nao(self):
        self.grava("proj/back/CLAUDE.md", "BACK-TEXTO\n\n@AGENTS.md\n\n@../AGENTS.md\n")
        self.grava("proj/back/AGENTS.md", "BACK-AGENTS\n")
        self.grava("proj/back/x.py", "x = 1\n")
        self.grava("proj/back/y.py", "y = 2\n")
        self.provedor.respostas = [("bash", {"command": "cat back/x.py"}), ("read", {"path": "back/x.py"}),
                                   ("edit", {"path": "back/y.py", "edits": [{"oldText": "2", "newText": "3"}]})]
        self.pi("-p", "--no-session", "leia")
        self.assertNotIn("BACK-TEXTO", self.resultados(1))
        lido = self.resultados(2)
        self.assertIn("BACK-TEXTO", lido)
        self.assertIn("BACK-AGENTS", lido)
        self.assertNotIn("AGENTS-TEXTO", lido)
        self.assertEqual(self.resultados(3).count("BACK-TEXTO"), 1)
        self.assertEqual((self.proj / "back/y.py").read_text(), "y = 3\n")

    def test_outro_repo_abaixo_da_sessao_entra_com_aviso_na_tela(self):
        self.grava("proj/outro/.git/HEAD", "ref: refs/heads/main\n")
        self.grava("proj/outro/CLAUDE.md", "OUTRO-TEXTO\n")
        self.grava("proj/outro/x.py", "x\n")
        self.grava(self.agent / "confianca-claude.json", json.dumps({str(self.proj): True}))
        self.provedor.respostas = [("read", {"path": "outro/x.py"})]
        rpc = self.rpc()
        rpc.manda("prompt", message="leia")
        avisos = []
        for line in rpc.proc.stdout:
            data = json.loads(line)
            if data.get("method") == "notify":
                avisos.append((data.get("message"), data.get("notifyType")))
            if data.get("type") == "agent_settled":
                break
        do_claude_md = [(texto, tipo) for texto, tipo in avisos if texto.startswith("CLAUDE.md")]
        self.assertEqual(len(do_claude_md), 1, avisos)
        self.assertTrue(do_claude_md[0][0].startswith("CLAUDE.md carregado: outro/CLAUDE.md (de outro repo)"))
        self.assertEqual(do_claude_md[0][1], "warning")
        self.assertIn("OUTRO-TEXTO", self.resultados(1))

    def test_a_regra_vai_no_resultado_da_leitura_e_uma_vez_so(self):
        self.provedor.respostas = [("read", {"path": "bash/x.sh"}), ("read", {"path": "bash/y.sh"})]
        self.pi("-p", "--no-session", "leia")
        self.assertIn("echo x", self.resultados(1))
        self.assertIn("REGRA-DO-BASH", self.resultados(1))
        self.assertEqual(self.resultados(2).count("REGRA-DO-BASH"), 1)
        self.assertNotIn("REGRA-DO-BASH", self.sistema(2))

    def test_leitura_de_dentro_do_codemode_traz_a_regra_no_resultado_dele(self):
        self.grava(self.agent / "settings.json", json.dumps({"defaultTools": ["+codemode"]}))
        self.provedor.respostas = [("codemode", {"code": 'await tools.read({ path: "bash/x.sh" })\ntext("FEITO")'})]
        self.pi("-p", "--no-session", "leia")
        self.assertIn("FEITO", self.resultados(1))
        self.assertIn("REGRA-DO-BASH", self.resultados(1))


if __name__ == "__main__":
    unittest.main()
