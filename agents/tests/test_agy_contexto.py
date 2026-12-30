"""O hook de partida do Antigravity CLI (agents/agy/contexto/): o agy recebe o que o Claude Code carrega e ele
não lê sozinho.

`partida.ts` e `contexto.ts` rodam no Node, sem o agy, num HOME temporário: nada do $HOME real entra."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
PARTIDA = PKG / "agy" / "contexto" / "partida.ts"
NODE = shutil.which("node")
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


@unittest.skipUnless(NODE, "node não encontrado: o hook só se testa com ele")
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="agy-contexto-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.proj = self.home / "proj"
        self.proj.mkdir()

    def grava(self, rel, text):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
        return path

    def git(self, *args, cwd=None):
        subprocess.run(["git", "-C", str(cwd or self.proj), *args], check=True, capture_output=True,
                       env={**os.environ, **GIT_ENV})

    def confia(self, *pastas):
        self.grava(".gemini/antigravity-cli/settings.json", json.dumps({"trustedWorkspaces": [str(p) for p in pastas]}))

    def roda(self, stdin):
        env = {**os.environ, **GIT_ENV, "HOME": str(self.home)}
        done = subprocess.run([NODE, "--no-warnings", str(PARTIDA)], input=stdin, capture_output=True, text=True,
                              env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def texto(self, cwd=None, **evento):
        """O texto injetado para uma sessão em `cwd`; "" quando a saída é `{}`."""
        out = self.roda(json.dumps({"conversationId": "c1", "cwd": str(cwd or self.proj), **evento}))
        if out == {}:
            return ""
        self.assertEqual(list(out), ["injectSteps"])
        (step,) = out["injectSteps"]
        self.assertEqual(list(step), ["systemMessage"])
        self.assertEqual(list(step["systemMessage"]), ["systemMessage"])
        return step["systemMessage"]["systemMessage"]


class Projeto(Base):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        self.grava(".claude/CLAUDE.md", "USUARIO-CLAUDE\n")
        self.grava(".claude/rules/maquina.md", "REGRA-DA-MAQUINA\n")
        self.grava(".claude/rules/py.md", '---\npaths: ["**/*.py"]\n---\nCORPO-PY-DO-USUARIO\n')
        self.grava("proj/AGENTS.md", "AGENTS-TEXTO\n")
        self.grava("proj/CLAUDE.md", "@AGENTS.md\n\nCLAUDE-PROPRIO\n\n@docs/a.md\n\n@~/.claude/CLAUDE.md\n")
        self.grava("proj/docs/a.md", "DOC-IMPORTADO\n")
        self.grava("proj/.claude/CLAUDE.md", "DOT-CLAUDE-TEXTO\n")
        self.grava("proj/CLAUDE.local.md", "LOCAL-TEXTO\n")
        self.grava("proj/.claude/rules/sempre.md", "---\ndescription: sem paths\n---\nREGRA-SEMPRE\n")
        self.grava("proj/.claude/rules/bash.md", '---\npaths:\n  - "bash/**"\n---\nCORPO-DO-BASH\n')
        self.grava("proj/bash/CLAUDE.md", "CORPO-DA-SUBPASTA\n")
        self.grava("proj/solto/CLAUDE.md", "NAO-VERSIONADO\n")
        self.git("add", "AGENTS.md", "CLAUDE.md", "bash/CLAUDE.md", ".claude")

    def test_o_que_o_agy_nao_le_entra_uma_vez_cada_e_na_ordem(self):
        texto = self.texto()
        ordem = ["CLAUDE-PROPRIO", "DOC-IMPORTADO", "DOT-CLAUDE-TEXTO", "LOCAL-TEXTO", "REGRA-DA-MAQUINA",
                 "REGRA-SEMPRE", "/py.md (do usuário): **/*.py", "/bash.md (do projeto): bash/**", "- bash/CLAUDE.md",
                 "ainda sem MEMORY.md"]
        for trecho in ordem:
            self.assertEqual(texto.count(trecho), 1, trecho)
        self.assertEqual(sorted(ordem, key=texto.index), ordem)
        for fora in ("AGENTS-TEXTO", "USUARIO-CLAUDE", "CORPO-PY-DO-USUARIO", "CORPO-DO-BASH", "CORPO-DA-SUBPASTA",
                     "NAO-VERSIONADO", "solto/", "description: sem paths", "claude-passagem"):
            self.assertNotIn(fora, texto)

    def test_o_gemini_md_que_e_link_para_o_claude_md_nao_se_repete(self):
        os.remove(self.proj / "AGENTS.md")
        os.symlink("CLAUDE.md", self.proj / "GEMINI.md")
        texto = self.texto()
        self.assertNotIn("CLAUDE-PROPRIO", texto)
        self.assertIn("DOT-CLAUDE-TEXTO", texto)

    def test_numa_subpasta_vale_o_agents_md_de_cima_e_a_subpasta_sai_do_indice(self):
        texto = self.texto(cwd=self.proj / "bash")
        self.assertIn("CORPO-DA-SUBPASTA", texto)
        self.assertNotIn("- bash/CLAUDE.md", texto)
        self.assertNotIn("AGENTS-TEXTO", texto)
        self.assertIn("CLAUDE-PROPRIO", texto)

    def test_o_indice_de_subpastas_tem_teto(self):
        for n in range(45):
            self.grava("proj/d%02d/CLAUDE.md" % n, "x\n")
        self.git("add", "-A")
        texto = self.texto()
        self.assertEqual(texto.count("/CLAUDE.md\n- "), 39)
        self.assertIn("há mais ", texto)

    def test_sem_cwd_vale_o_primeiro_workspace(self):
        out = self.roda(json.dumps({"workspacePaths": [str(self.proj)]}))
        self.assertIn("CLAUDE-PROPRIO", json.dumps(out))

    def test_a_memoria_entra_quando_ha_memory_md(self):
        slug = "".join(c if c.isalnum() else "-" for c in str(self.proj))
        self.grava(".claude/projects/%s/memory/MEMORY.md" % slug, "- [fato](f.md) MEMORIA-INDICE\n")
        texto = self.texto()
        self.assertIn("MEMORIA-INDICE", texto)
        self.assertNotIn("ainda sem MEMORY.md", texto)
        self.assertIn("Diretório por extenso: %s/.claude/projects/%s/memory" % (self.home, slug), texto)

    def test_a_sessao_do_claude_code_vira_uma_linha_so_com_stat(self):
        slug = "".join(c if c.isalnum() else "-" for c in str(self.proj))
        sessao = self.grava(".claude/projects/%s/abc.jsonl" % slug, "CONTEUDO-DO-TRANSCRITO\n")
        quando = time.mktime((2026, 12, 29, 14, 5, 0, 0, 0, -1))
        os.utime(sessao, (quando, quando))
        sessao.chmod(0)  # não se abre
        texto = self.texto(cwd=self.proj / "docs")
        self.assertIn("2026-12-29 14:05", texto)
        self.assertIn("claude-passagem", texto)
        self.assertNotIn("CONTEUDO-DO-TRANSCRITO", texto)


class Confianca(Base):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        self.grava("fora/nota.md", "NOTA-DE-FORA\n")
        self.grava("fora/regra.md", "REGRA-LINKADA\n")
        self.grava(".config/gh/hosts.yml", "SEGREDO-DE-MENTIRA\n")
        self.grava("proj/CLAUDE.md", "DO-REPO\n\n@~/fora/nota.md\n\n@~/.config/gh/hosts.yml\n")
        (self.proj / ".claude" / "rules").mkdir(parents=True)
        os.symlink(self.home / "fora" / "regra.md", self.proj / ".claude" / "rules" / "r.md")

    def test_sem_confianca_o_que_sai_do_repo_fica_de_fora(self):
        for settings in (None, "isto não é json", json.dumps({"trustedWorkspaces": [str(self.home / "outra")]}),
                         json.dumps({"trustedWorkspaces": "x"})):
            with self.subTest(settings=settings):
                if settings is not None:
                    self.grava(".gemini/antigravity-cli/settings.json", settings)
                texto = self.texto()
                self.assertIn("DO-REPO", texto)
                self.assertNotIn("NOTA-DE-FORA", texto)
                self.assertNotIn("REGRA-LINKADA", texto)
                self.assertIn("pasta sem confiança", texto)

    def test_num_workspace_confiavel_entra(self):
        self.confia(self.home)
        texto = self.texto()
        self.assertIn("NOTA-DE-FORA", texto)
        self.assertIn("REGRA-LINKADA", texto)

    def test_o_que_o_deny_json_barra_nao_entra_nunca(self):
        self.confia(self.proj)
        os.symlink(self.home / ".config/gh/hosts.yml", self.proj / "CLAUDE.local.md")
        slug = "".join(c if c.isalnum() else "-" for c in str(self.proj))
        memoria = self.home / ".claude" / "projects" / slug / "memory"
        memoria.mkdir(parents=True)
        os.symlink(self.home / ".config/gh/hosts.yml", memoria / "MEMORY.md")
        texto = self.texto()
        self.assertNotIn("SEGREDO-DE-MENTIRA", texto)
        self.assertIn("barrado pelo deny.json", texto)


class Vazio(Base):
    def test_pasta_sem_nada_sai_vazio_mesmo_com_regra_do_usuario(self):
        self.grava(".claude/CLAUDE.md", "USUARIO-CLAUDE\n")
        self.grava(".claude/rules/maquina.md", "REGRA-DA-MAQUINA\n")
        temp = self.tmp / "agy-busca-x"
        temp.mkdir()
        self.assertEqual(self.texto(cwd=temp), "")

    def test_sem_git_nao_ha_linha_de_memoria(self):
        self.grava("proj/CLAUDE.md", "SO-ISTO\n")
        texto = self.texto()
        self.assertIn("SO-ISTO", texto)
        self.assertNotIn("Memória", texto)

    def test_erro_vira_objeto_vazio(self):
        self.grava("proj/CLAUDE.md", "SO-ISTO\n")
        for stdin in ("", "lixo", "[]", "null", "{}", json.dumps({"cwd": 3}), json.dumps({"cwd": "relativa"}),
                      json.dumps({"cwd": str(self.tmp / "nao-existe")})):
            with self.subTest(stdin=stdin):
                self.assertEqual(self.roda(stdin), {})


class Teto(Base):
    def test_o_texto_para_em_60_kb_e_diz_o_que_ficou_de_fora(self):
        self.git("init", "-q")
        self.grava("proj/CLAUDE.md", "INICIO\n" + "ção " * 30000 + "\nFIM-DO-CLAUDE\n")
        self.grava("proj/CLAUDE.local.md", "LOCAL-TEXTO\n")
        texto = self.texto()
        self.assertLessEqual(len(texto.encode("utf-8")), 60 * 1024)
        self.assertGreater(len(texto.encode("utf-8")), 55 * 1024)
        self.assertIn("INICIO", texto)
        self.assertNotIn("\ufffd", texto)
        aviso = texto[texto.index("[contexto cortado no teto de 60 KB"):]
        self.assertIn(str(self.proj / "CLAUDE.md"), aviso)
        self.assertIn(str(self.proj / "CLAUDE.local.md"), aviso)


if __name__ == "__main__":
    unittest.main()
