"""Testes de aceite da task `toques-da-sessao`, Q4: um módulo só responde o que a conversa tocou.

Escritos antes do código, só a partir da spec, e congelados. As travas gravam e o `pendencias` lê,
cada um como subprocesso, com o JSON do evento no stdin e um runtime, um HOME e um vault temporários:

- o que a trava grava, o `pendencias` lê: o que a conversa tocou sai como dela, o resto como de outras;
- sem id de conversa, ou em repo que não optou, a resposta é "não sei", nunca "nada";
- a lista no formato de antes (`# toques v2`) segue lida;
- só `agents/travas/toques.py` conhece a pasta, os nomes e o formato;
- à parte: `freitask archive $t` não anota a task `$t`.
"""

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1]
VERIFICACAO = AGENTS / "travas" / "verificacao-no-stop"
DOCTOR = AGENTS / "travas" / "doctor-no-stop"
FECHAR = AGENTS / "skills" / "fechar"
PENDENCIAS = FECHAR / "scripts" / "pendencias"

MINHA, OUTRA = "conversa-um", "sessao-dois"

HELP_JSON = {
    "json": 1,
    "subcommands": {
        "archive": {"bool_flags": [], "positionals": ["ref", "tipo"], "value_flags": [], "writes": True},
        "rename": {"bool_flags": [], "positionals": ["ref", "novo-id"], "value_flags": [], "writes": True},
        "set": {"bool_flags": [], "positionals": ["ref"], "value_flags": ["status"], "writes": True},
    },
}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.fora, self.vault, bin_dir = (self.tmp / n for n in ("fora", "vault", "bin"))
        for path in (self.fora, bin_dir, self.tmp / "home", self.vault / "projects" / "p" / "tasks"):
            path.mkdir(parents=True)
        payload = json.dumps(HELP_JSON).replace("'", "'\\''")
        fakes = {"freitask": f"[ \"$1\" = help ] && printf '%s\\n' '{payload}'\nexit 0\n",
                 "vault-vinculos": "exit 1\n", "vault-arquivaveis": "exit 1\n"}
        for name, body in fakes.items():
            (bin_dir / name).write_text("#!/bin/sh\n" + body)
            (bin_dir / name).chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(XDG_RUNTIME_DIR=str(self.tmp / "run"), HOME=str(self.tmp / "home"),
                        TRAVAS_VAULT=str(self.vault), FECHAR_VAULT=str(self.vault),
                        PATH=str(bin_dir) + os.pathsep + os.environ["PATH"],
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def run_script(self, script, *args, event=None):
        done = subprocess.run([sys.executable, "-I", str(script), *args], cwd=self.fora, env=self.env, timeout=60,
                              input=json.dumps(event or {}).encode(), capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        return done.stdout.decode("utf-8", "surrogateescape")

    def git(self, root, *args):
        subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                       capture_output=True, env=self.env)

    def repo(self, name="repo", optou=True):
        root = self.tmp / name
        (root / "docs" / "agents").mkdir(parents=True)
        (root / "a.txt").write_text("um\n")
        (root / "b.txt").write_text("um\n")
        if optou:
            (root / "docs" / "agents" / "verificacao.md").write_text("# Verificação\n")
        self.git(root, "init", "-q")
        self.git(root, "add", ".")
        self.git(root, "commit", "-qm", "base")
        return root

    def edit(self, session, path, text="dois\n"):
        event = {"session_id": session, "tool_use_id": "e1", "cwd": str(self.fora), "tool_name": "Edit",
                 "tool_input": {"file_path": str(path)}}
        self.run_script(VERIFICACAO, "marca", event=event)
        path.write_text(text)
        self.run_script(DOCTOR, "marca", event=event)

    def bash_event(self, session, command="x", cwd=None):
        return {"session_id": session, "tool_use_id": "b1", "cwd": str(cwd or self.fora), "tool_name": "Bash",
                "tool_input": {"command": command}}

    def stop(self, session):
        out = self.run_script(VERIFICACAO, event={"session_id": session, "stop_hook_active": False})
        return json.loads(out)["reason"] if out.strip() else ""

    def pendencias(self, *args, script=PENDENCIAS):
        return self.run_script(script, *args, "--sem-rede")

    def repo_report(self, out, root):
        """`(sabe de quem é, arquivos mostrados, quantos são de outras)` do repo no relatório."""
        self.assertIn("### %s\n" % root, out)
        lines = re.split(r"\n(?=#)", out.split("### %s\n" % root)[1])[0].split("\n")
        shown = {l[5:] for l in lines if re.match(r"  [ MADU?]{2} ", l)}
        others = re.search(r"\+(\d+) sem commit de outras sessões", "\n".join(lines))
        return "desta sessão" in lines[0], shown, int(others[1]) if others else 0


class GravaPelaTravaELePeloPendencias(Base):
    def test_o_edit_e_desta_conversa_e_o_que_outra_sujou_e_de_outras(self):
        root = self.repo()
        self.edit(MINHA, root / "a.txt")
        self.edit(OUTRA, root / "b.txt")
        self.assertEqual(self.repo_report(self.pendencias("--sessao", MINHA), root), (True, {"a.txt"}, 1))
        self.assertEqual(self.repo_report(self.pendencias("--sessao", OUTRA), root), (True, {"b.txt"}, 1))

    def test_conversa_que_nada_tocou_ve_tudo_como_de_outras(self):
        root = self.repo()
        self.edit(OUTRA, root / "a.txt")
        out = self.pendencias("--sessao", MINHA, "--repo", str(root))
        self.assertEqual(self.repo_report(out, root), (True, set(), 1))

    def test_o_que_um_bash_sujou_e_desta_conversa_com_qualquer_nome_de_arquivo(self):
        root = self.repo()
        names = {"relatório final.txt", os.fsdecode(b"caf\xe9.txt"), "pasta/novo.txt"}
        self.run_script(VERIFICACAO, "marca", event=self.bash_event(MINHA, cwd=root))
        (root / "pasta").mkdir()
        for name in names:
            (root / name).write_text("novo\n")
        self.run_script(VERIFICACAO, "pos-bash", event=self.bash_event(MINHA, cwd=root))
        (root / "a.txt").write_text("de outra\n")
        self.assertEqual(self.repo_report(self.pendencias("--sessao", MINHA), root), (True, names, 1))

    def test_id_de_conversa_com_caractere_que_nao_cabe_num_nome_de_arquivo(self):
        root = self.repo()
        session = "ses/um:dois três"
        self.edit(session, root / "a.txt")
        self.assertEqual(self.repo_report(self.pendencias("--sessao", session), root), (True, {"a.txt"}, 0))

    def test_o_que_foi_escrito_no_vault_e_de_quem_escreveu(self):
        tasks = self.vault / "projects" / "p" / "tasks"
        self.edit(MINHA, tasks / "minha.md", "> [!todo] Minha\n")
        self.edit(OUTRA, tasks / "alheia.md", "> [!todo] Alheia\n")
        self.edit(MINHA, self.vault / "nota.md", "nota\n")
        out = self.pendencias("--sessao", MINHA)
        self.assertIn("vault: 1 task e 1 outro arquivo escritos", out)
        self.assertIn("p `minha`", out)
        self.assertNotIn("alheia", out)

    def test_o_pendencias_le_pelo_symlink_da_skill(self):
        root = self.repo()
        self.edit(MINHA, root / "a.txt")
        link = self.tmp / "home" / "skills" / "fechar"
        link.parent.mkdir()
        link.symlink_to(FECHAR)
        out = self.pendencias("--sessao", MINHA, script=link / "scripts" / "pendencias")
        self.assertEqual(self.repo_report(out, root), (True, {"a.txt"}, 0))


class NaoSei(Base):
    def test_sem_id_de_conversa_o_relatorio_nao_diz_de_quem_e(self):
        root = self.repo()
        self.edit(MINHA, root / "a.txt")
        (root / "b.txt").write_text("de outra\n")
        for args in ([], ["--sessao"], ["--sessao", ""]):
            with self.subTest(args=args):
                out = self.pendencias("--repo", str(root), *args)
                self.assertEqual(self.repo_report(out, root), (False, {"a.txt", "b.txt"}, 0))
                self.assertIn("vault: não sei", out)

    def test_repo_que_nao_optou_aparece_e_tambem_responde_nao_sei(self):
        root = self.repo(optou=False)
        self.edit(MINHA, root / "a.txt")
        (root / "b.txt").write_text("de outra\n")
        out = self.pendencias("--sessao", MINHA)
        self.assertEqual(self.repo_report(out, root), (False, {"a.txt", "b.txt"}, 0))
        self.assertEqual(self.stop(MINHA), "")

    def test_evento_sem_id_de_conversa_nao_grava_nem_cobra(self):
        root = self.repo()
        self.edit("", root / "a.txt")
        self.assertEqual(self.stop(""), "")
        self.assertEqual(self.repo_report(self.pendencias("--repo", str(root), "--sessao", MINHA), root),
                         (True, set(), 1))


class FormatoDeAntes(Base):
    """Conversa aberta na hora da troca: a lista dela está no disco no formato `# toques v2`."""

    def setUp(self):
        super().setUp()
        self.root = self.repo()
        self.runtime = self.tmp / "run" / "claude-travas"
        self.runtime.mkdir(parents=True)
        key = hashlib.sha1(str(self.root).encode()).hexdigest()[:16]
        (self.runtime / ("verif-%s-%s" % (MINHA, key))).write_text("%s\n# toques v2\na.txt\n" % self.root)
        (self.root / "a.txt").write_text("dois\n")

    def ours(self):
        return self.repo_report(self.pendencias("--sessao", MINHA), self.root)

    def test_segue_lida_pelo_pendencias_e_cobrada_pela_trava(self):
        (self.root / "b.txt").write_text("de outra\n")
        self.assertEqual(self.ours(), (True, {"a.txt"}, 1))
        self.assertEqual(self.run_script(VERIFICACAO, "pendente", MINHA), "1\t%s\n" % self.root)
        self.assertIn(str(self.root), self.stop(MINHA))
        self.assertEqual(self.ours(), (True, {"a.txt"}, 1))

    def test_edit_depois_da_troca_soma_ao_que_ja_estava(self):
        self.edit(MINHA, self.root / "b.txt")
        self.assertEqual(self.ours(), (True, {"a.txt", "b.txt"}, 0))

    def test_bash_depois_da_troca_soma_ao_que_ja_estava(self):
        # O cwd é fora do repo: ele só é fotografado por já estar na lista de antes.
        self.run_script(VERIFICACAO, "marca", event=self.bash_event(MINHA))
        (self.root / "b.txt").write_text("dois\n")
        self.run_script(VERIFICACAO, "pos-bash", event=self.bash_event(MINHA))
        self.assertEqual(self.ours(), (True, {"a.txt", "b.txt"}, 0))

    def test_o_que_foi_escrito_no_vault_antes_da_troca_segue_lido(self):
        (self.vault / "projects" / "p" / "tasks" / "antiga.md").write_text("> [!todo] Antiga\n")
        (self.runtime / ("toques-vault-" + MINHA)).write_text("task antiga\narquivo nota.md\n")
        self.edit(MINHA, self.vault / "projects" / "p" / "tasks" / "nova.md", "> [!todo] Nova\n")
        out = self.pendencias("--sessao", MINHA)
        self.assertIn("vault: 2 tasks e 1 outro arquivo escritos", out)
        self.assertIn("p `antiga`", out)
        self.assertIn("p `nova`", out)


class UmModuloSo(unittest.TestCase):
    CONHECE = re.compile(r"claude-travas|toques v\d|toques-vault|^verif(-|$)")

    def test_o_modulo_fica_ao_lado_do_comando_e_nao_e_uma_trava(self):
        self.assertTrue((AGENTS / "travas" / "toques.py").is_file())
        self.assertNotIn("toques.py", (AGENTS / "travas" / "travas.json").read_text())

    def test_quem_grava_e_quem_le_nao_conhecem_a_pasta_os_nomes_nem_o_formato(self):
        for script in (VERIFICACAO, DOCTOR, PENDENCIAS):
            with self.subTest(script=script.name):
                tree = ast.parse(script.read_text())
                # Texto solto é docstring: pode explicar.
                docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
                texts = [n.value for n in ast.walk(tree)
                         if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]
                self.assertEqual([t for t in texts if self.CONHECE.search(t)], [])


class IdComVariavelNaoEId(Base):
    def anotadas(self, command, session=MINHA):
        """`(quantas tasks, ids que o vault não tem)` que o relatório dá à conversa depois do comando."""
        self.run_script(DOCTOR, "marca", event=self.bash_event(session, command))
        out = self.pendencias("--sessao", session)
        return int(re.search(r"vault: (\d+) tasks?\b", out)[1]), re.findall(r"^  `(.*)` — não existe", out, re.M)

    def test_id_que_so_a_execucao_sabe_nao_e_anotado(self):
        commands = ("for t in a b; do freitask archive $t; done", 'freitask archive "$t" done',
                    "freitask archive ${t} done", "freitask set projects/p/tasks/$t.md --status tip",
                    'freitask archive "$(cat id)" done', 'freitask archive "`cat id`" done',
                    "freitask archive pre-$t done")
        for n, command in enumerate(commands):
            with self.subTest(command=command):
                self.assertEqual(self.anotadas(command, "conversa%d" % n), (0, []))

    def test_o_id_literal_ao_lado_segue_anotado(self):
        self.assertEqual(self.anotadas("freitask archive $t done; freitask rename velha $n"), (1, ["velha"]))

    def test_variavel_so_na_pasta_do_caminho_nao_esconde_o_id(self):
        self.assertEqual(self.anotadas("freitask archive $V/projects/p/tasks/fixa.md done"), (1, ["fixa"]))

    def test_a_conversa_segue_marcada_para_o_doctor(self):
        self.run_script(DOCTOR, "marca", event=self.bash_event(MINHA, "freitask archive $t"))
        self.assertEqual(self.run_script(DOCTOR, "pendente", MINHA), "vault\n")


if __name__ == "__main__":
    unittest.main()
