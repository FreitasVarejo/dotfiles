"""Testes de `agents/travas/toques.py`, o dono dos toques: o ciclo das duas listas e o caminho inteiro,
gravado pela trava `verificacao-no-stop` e lido pelo `pendencias` da `fechar`. Tudo num repo git e num
`XDG_RUNTIME_DIR` temporários."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
TRAVA = PKG / "travas" / "verificacao-no-stop"
SESSION = "sessao.teste"
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def load(name, path):
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


toques = load("toques", PKG / "travas" / "toques.py")
pendencias = load("pendencias_dos_toques", PKG / "skills" / "fechar" / "scripts" / "pendencias")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.runtime = self.tmp / "run" / "claude-travas"
        patcher = unittest.mock.patch.dict(os.environ, {**GIT_ENV, "XDG_RUNTIME_DIR": str(self.tmp / "run"),
                                                        "GIT_CEILING_DIRECTORIES": str(self.tmp)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def git(self, root, *args):
        subprocess.run(["git", "-C", root, *args], check=True, capture_output=True)

    def repo(self, name, optou=True):
        root = self.tmp / name
        root.mkdir()
        if optou:
            (root / "docs" / "agents").mkdir(parents=True)
            (root / "docs" / "agents" / "verificacao.md").write_text("# Verificação\n")
        (root / "a.txt").write_text("um\n")
        self.git(str(root), "init", "-q")
        self.git(str(root), "add", ".")
        self.git(str(root), "commit", "-qm", "base")
        return str(root)

    def lists(self):
        return sorted(p.read_text() for p in self.runtime.glob("verif-*"))


class DaTravaAoPendencias(Base):
    def edit(self, root, rel, text="dois\n"):
        event = {"session_id": SESSION, "tool_name": "Edit", "tool_input": {"file_path": os.path.join(root, rel)}}
        subprocess.run([sys.executable, "-I", str(TRAVA), "marca"], input=json.dumps(event), text=True,
                       capture_output=True, check=True)
        Path(root, rel).write_text(text)

    def test_edit_em_repo_que_optou(self):
        root = self.repo("optou")
        (Path(root) / "alheio.txt").write_text("de outra sessão\n")
        self.edit(root, "a.txt")
        lists = pendencias.session_lists(SESSION)
        self.assertEqual(lists, {root: {"a.txt"}})
        self.assertEqual(toques.touched_files(SESSION, root, lists), {"a.txt"})
        self.assertEqual(toques.touched_files(SESSION, root), {"a.txt"})
        self.assertEqual(sorted(pendencias.dirty_entries(root)), [" M a.txt", "?? alheio.txt"])

    def test_repo_que_optou_e_a_sessao_nao_tocou(self):
        self.assertEqual(toques.touched_files(SESSION, self.repo("intocado")), set())

    def test_edit_em_repo_que_nao_optou(self):
        root = self.repo("nao-optou", optou=False)
        self.edit(root, "a.txt")
        self.assertEqual(pendencias.session_lists(SESSION), {root: set()})
        self.assertIsNone(toques.touched_files(SESSION, root))
        self.assertEqual(self.lists(), ["%s\n# toques v2\n" % root])

    def test_sem_id_de_sessao_nao_sabe(self):
        root = self.repo("optou")
        self.edit(root, "a.txt")
        for sid in ("", None):
            self.assertEqual(pendencias.session_lists(sid), {})
            self.assertIsNone(toques.touched_files(sid, root))
            self.assertIsNone(pendencias.vault_toques(sid))


class CicloDasListas(Base):
    def test_grava_le_e_descarta(self):
        root = self.repo("r")
        toques.add(SESSION, root, {"b", "a", "", ".", "..", "../fora"})
        toques.add(SESSION, root, {"c"})
        self.assertEqual(self.lists(), ["%s\n# toques v2\na\nb\nc\n" % root])
        self.assertEqual(list(toques.session_lists(SESSION)), [(root, {"a", "b", "c"})])
        # `b` saiu do sujo; o que entrou depois da leitura fica.
        toques.add(SESSION, root, {"d"})
        toques.discard(SESSION, root, listed={"a", "b", "c"}, still={"a", "c"})
        self.assertEqual(dict(toques.session_lists(SESSION)), {root: {"a", "c", "d"}})
        toques.note_root(SESSION, root)
        self.assertEqual(dict(toques.session_lists(SESSION)), {root: {"a", "c", "d"}})

    def test_so_a_sessao_pedida(self):
        toques.add("uma", "/r/um", {"a"})
        toques.add("outra", "/r/um", {"b"})
        toques.add("uma", "/r/dois", {"c"})
        self.assertEqual(dict(toques.session_lists("uma")), {"/r/um": {"a"}, "/r/dois": {"c"}})

    def test_nome_que_termina_em_espaco_ou_nao_e_utf8_volta_inteiro(self):
        rels = {" começa", "z ", os.fsdecode(b"y\xff")}
        toques.add(SESSION, "/r", rels)
        self.assertEqual(dict(toques.session_lists(SESSION)), {"/r": rels})

    def test_lista_do_formato_antigo_vale_como_vazia(self):
        self.runtime.mkdir(parents=True)
        Path(toques.list_path(SESSION, "/r")).write_text("/r\nabc123\ta.txt\n")
        self.assertEqual(dict(toques.session_lists(SESSION)), {"/r": set()})
        toques.add(SESSION, "/r", {"b"})
        self.assertEqual(self.lists(), ["/r\n# toques v2\nb\n"])

    def test_nomes_dos_arquivos(self):
        self.assertEqual(toques.runtime_file("vault", "a.b/c"), str(self.runtime / "vault-a_b_c"))
        self.assertEqual(toques.runtime_file("prebash", "s", "t.1"), str(self.runtime / "prebash-s-t_1"))
        self.assertRegex(toques.list_path("a.b", "/r"), r"/verif-a_b-[0-9a-f]{16}$")

    def test_toques_do_vault(self):
        self.assertEqual(toques.vault_toques(SESSION), [])
        toques.add_vault_toques(SESSION, ["task um", "arquivo p/n.md"])
        toques.add_vault_toques(SESSION, ["task um", "task dois"])
        self.assertEqual((self.runtime / "toques-vault-sessao_teste").read_text(),
                         "task um\narquivo p/n.md\ntask um\ntask dois\n")
        self.assertEqual(pendencias.vault_toques(SESSION), ["task um", "arquivo p/n.md", "task dois"])


class OGit(Base):
    def test_as_duas_visoes_do_status(self):
        root = self.repo("r")
        Path(root, "a.txt").write_text("dois\n")
        (Path(root) / "nova").mkdir()
        Path(root, "nova", "n").write_text("n\n")
        self.assertEqual(toques.dirty(root), {"a.txt", "nova/n"})
        self.assertEqual(sorted(pendencias.dirty_entries(root)), [" M a.txt", "?? nova/n"])

    def test_git_que_falha(self):
        root = str(self.tmp / "nao-e-repo")
        os.mkdir(root)
        self.assertIsNone(toques.dirty(root))
        self.assertEqual(pendencias.dirty_entries(root), [])


if __name__ == "__main__":
    unittest.main()
