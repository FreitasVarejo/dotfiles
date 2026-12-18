"""Testes da trava `agents/travas/doctor-no-stop`: o que `written()` registra e o
que o `marca` grava. O script não tem `.py`, então entra por SourceFileLoader."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True  # o script testado não ganha __pycache__ ao lado
SCRIPT = Path(__file__).resolve().parents[1] / "travas" / "doctor-no-stop"


def load():
    loader = importlib.machinery.SourceFileLoader("doctor_no_stop", str(SCRIPT))
    spec = importlib.util.spec_from_loader("doctor_no_stop", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


trava = load()


def bash(command):
    return {"tool_name": "Bash", "tool_input": {"command": command}}


class Written(unittest.TestCase):
    def check(self, command, expected):
        self.assertEqual(trava.written(bash(command)), expected, command)

    def test_move_registra_so_o_id_da_task(self):
        self.check("freitask move foo bar", ["task foo"])
        self.check("freitask move foo bar 2>&1", ["task foo"])

    def test_redirecionamento_nao_e_id_de_task(self):
        self.check("freitask set --help 2>&1", [])
        self.check("freitask set 2>&1", [])

    def test_redirecionamento_no_fim_nao_atrapalha_a_task(self):
        self.check("freitask set foo --status tip 2>&1", ["task foo"])
        self.check("freitask set foo --title 'x' 2>/dev/null", ["task foo"])
        self.check("freitask set foo --title 'x' > /dev/null", ["task foo"])
        self.check("freitask set foo &> /dev/null", ["task foo"])
        self.check("freitask set foo >> log 2>&1", ["task foo"])

    def test_redirecionamento_nao_cola_comandos(self):
        self.check("freitask doctor 2>&1; freitask set a", ["task a"])
        self.check("freitask set a 2>&1 | tail", ["task a"])

    def test_sinal_dentro_de_argumento_entre_aspas_nao_e_redirecionamento(self):
        self.check("freitask set --title 'a > b' foo", ["task foo"])
        self.check("freitask new proj id-x 'Foo <bar>' 2>&1", ["task id-x"])

    def test_outros_verbos_com_redirecionamento(self):
        self.check("freitask new proj id-x 'T' 2>&1", ["task id-x"])
        self.check("freitask rename a b", ["task a", "task b"])
        self.check("freitask doctor 2>&1", [])


class Marca(unittest.TestCase):
    def test_move_marca_a_sessao_e_anota_a_task(self):
        with tempfile.TemporaryDirectory() as vault, tempfile.TemporaryDirectory() as runtime:
            env = {**os.environ, "TRAVAS_VAULT": vault, "XDG_RUNTIME_DIR": runtime}
            event = {"session_id": "sessao-teste", **bash("freitask move foo bar")}
            subprocess.run([sys.executable, "-I", str(SCRIPT), "marca"], input=json.dumps(event),
                           text=True, env=env, check=True)
            base = Path(runtime) / "claude-travas"
            self.assertTrue((base / "vault-sessao-teste").exists())
            self.assertEqual((base / "toques-vault-sessao-teste").read_text(), "task foo\n")


class Pendente(unittest.TestCase):
    def test_diz_vault_so_com_a_sessao_marcada(self):
        with tempfile.TemporaryDirectory() as vault, tempfile.TemporaryDirectory() as runtime, \
                tempfile.TemporaryDirectory() as bin_dir:
            fake = Path(bin_dir) / "freitask"
            fake.write_text("#!/bin/sh\n")
            fake.chmod(0o755)
            env = {**os.environ, "TRAVAS_VAULT": vault, "XDG_RUNTIME_DIR": runtime,
                   "PATH": bin_dir + os.pathsep + os.environ["PATH"]}

            def pendente():
                return subprocess.run([sys.executable, "-I", str(SCRIPT), "pendente", "sessao-teste"],
                                      capture_output=True, text=True, env=env, check=True).stdout

            self.assertEqual(pendente(), "")
            event = {"session_id": "sessao-teste", **bash("freitask move foo bar")}
            subprocess.run([sys.executable, "-I", str(SCRIPT), "marca"], input=json.dumps(event),
                           text=True, env=env, check=True)
            self.assertEqual(pendente(), "vault\n")


# O `freitask help --json` na forma que o freitask publica, o que a trava lê para saber quem escreve.
HELP_JSON = {
    "json": 1,
    "subcommands": {
        "archive": {"bool_flags": [], "positionals": ["ref", "tipo"], "value_flags": [], "writes": True},
        "delete": {"bool_flags": [], "positionals": ["ref"], "value_flags": [], "writes": True},
        "doctor": {"bool_flags": ["fix", "json", "quiet"], "positionals": [], "value_flags": [], "writes": False},
        "encerrar": {"bool_flags": [], "positionals": ["projeto"], "value_flags": [], "writes": True},
        "move": {"bool_flags": [], "positionals": ["ref", "projeto"], "value_flags": [], "writes": True},
        "new": {"bool_flags": ["json"], "positionals": ["projeto", "id", "título"], "value_flags": ["desc"],
                "writes": True},
        "new-project": {"bool_flags": [], "positionals": ["nome"], "value_flags": [], "writes": True},
        "rebuild": {"bool_flags": [], "positionals": [], "value_flags": [], "writes": True},
        "rename": {"bool_flags": [], "positionals": ["ref", "novo-id"], "value_flags": [], "writes": True},
        "set": {"bool_flags": [], "positionals": ["ref"],
                "value_flags": ["status", "title", "desc", "volta-em", "prazo", "bloqueada-por"], "writes": True},
        "show": {"bool_flags": ["json"], "positionals": ["ref"], "value_flags": [], "writes": False},
    },
}


class FreitaskFalso(unittest.TestCase):
    """Um `freitask` falso na frente do PATH, que responde ao `help --json` e anota cada chamada."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.calls = self.dir / "calls"

    def fake(self, body):
        script = self.dir / "freitask"
        script.write_text(f"#!/bin/sh\necho \"$*\" >> '{self.calls}'\n{body}")
        script.chmod(0o755)
        return str(self.dir) + os.pathsep + os.environ["PATH"]

    def fake_help(self, help_json=HELP_JSON):
        payload = json.dumps(help_json).replace("'", "'\\''")
        return self.fake(f"""if [ "$1" = help ] && [ "$2" = --json ]; then
  printf '%s\\n' '{payload}'
  exit 0
fi
exit 0
""")

    def asked(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def written(self, command, path):
        with mock.patch.dict(os.environ, {"PATH": path}):
            return trava.written(bash(command))


class GramaticaDoFreitask(FreitaskFalso):
    def test_valor_de_opcao_nao_e_o_id(self):
        path = self.fake_help()
        self.assertEqual(self.written("freitask set --prazo 2026-12-01 t", path), ["task t"])
        self.assertEqual(self.written("freitask set --bloqueada-por outra t", path), ["task t"])
        self.assertEqual(self.written("freitask set t --volta-em 2026-12-01", path), ["task t"])
        self.assertEqual(self.written("freitask set --status tip --title 'x y' --desc d t", path), ["task t"])

    def test_opcao_nova_do_freitask_vale_sem_mexer_na_trava(self):
        other = json.loads(json.dumps(HELP_JSON))
        other["subcommands"]["set"]["value_flags"].append("inventada")
        self.assertEqual(self.written("freitask set --inventada v t", self.fake_help(other)), ["task t"])

    def test_os_ids_saem_dos_posicionais_ref_id_e_novo_id(self):
        path = self.fake_help()
        self.assertEqual(self.written("freitask move foo bar", path), ["task foo"])
        self.assertEqual(self.written("freitask rename a b", path), ["task a", "task b"])
        self.assertEqual(self.written("freitask new proj id-x 'T'", path), ["task id-x"])
        self.assertEqual(self.written("freitask archive foo done", path), ["task foo"])
        self.assertEqual(self.written("freitask delete projects/p/tasks/foo.md", path), ["task foo"])

    def test_subcomando_que_escreve_sem_id_de_task_nao_anota(self):
        path = self.fake_help()
        for command in ("freitask encerrar proj", "freitask new-project nome", "freitask rebuild"):
            with self.subTest(command=command):
                self.assertEqual(self.written(command, path), [])

    def test_subcomando_que_so_le_nao_anota(self):
        path = self.fake_help()
        self.assertEqual(self.written("freitask show foo", path), [])
        self.assertEqual(self.written("freitask doctor --fix", path), [])
        self.assertEqual(self.written("freitask inexistente foo", path), [])

    def test_prefixo_redirecionamento_e_encadeado(self):
        path = self.fake_help()
        self.assertEqual(self.written("sudo freitask set --prazo 2026-12-01 t 2>&1", path), ["task t"])
        self.assertEqual(self.written("2>/dev/null freitask set a; freitask delete b", path), ["task a", "task b"])
        self.assertEqual(self.written("echo $(freitask set a)", path), ["task a"])

    def test_so_pergunta_ao_freitask_quando_o_comando_tem_freitask(self):
        path = self.fake_help()
        self.assertEqual(self.written("ls -la; echo freitask", path), [])
        self.assertEqual(self.asked(), [])
        self.written("freitask set a; freitask delete b", path)
        self.assertEqual(self.asked(), ["help --json"])  # uma vez por chamada, não por comando

    def test_o_marca_grava_a_task_no_toques(self):
        path = self.fake_help()
        with tempfile.TemporaryDirectory() as vault, tempfile.TemporaryDirectory() as runtime:
            env = {**os.environ, "TRAVAS_VAULT": vault, "XDG_RUNTIME_DIR": runtime, "PATH": path}
            event = {"session_id": "sessao-teste", **bash("freitask set --prazo 2026-12-01 t")}
            subprocess.run([sys.executable, "-I", str(SCRIPT), "marca"], input=json.dumps(event), text=True,
                           env=env, check=True)
            self.assertEqual((Path(runtime) / "claude-travas" / "toques-vault-sessao-teste").read_text(), "task t\n")


class SemGramatica(FreitaskFalso):
    def test_help_json_que_falha_nao_anota_nada(self):
        path = self.fake("exit 1\n")
        self.assertEqual(self.written("freitask set --prazo 2026-12-01 t", path), [])
        self.assertEqual(self.written("freitask move foo bar", path), [])

    def test_help_json_que_nao_e_json_ou_tem_outra_forma_nao_anota_nada(self):
        for out in ("uso: freitask <cmd>", "[]", "{}", '{"subcommands": []}', '{"subcommands": {"set": 1}}', "null"):
            with self.subTest(out=out):
                path = self.fake(f"echo '{out}'\n")
                self.assertEqual(self.written("freitask set --prazo 2026-12-01 t", path), [])

    def test_sem_freitask_na_maquina_nao_anota_nada(self):
        self.assertEqual(self.written("freitask set --prazo 2026-12-01 t", str(self.dir)), [])

    def test_o_marca_sem_freitask_marca_a_sessao_e_nao_anota(self):
        with tempfile.TemporaryDirectory() as vault, tempfile.TemporaryDirectory() as runtime:
            env = {**os.environ, "TRAVAS_VAULT": vault, "XDG_RUNTIME_DIR": runtime, "PATH": str(self.dir)}
            event = {"session_id": "sessao-teste", **bash("freitask set --prazo 2026-12-01 t")}
            subprocess.run([sys.executable, "-I", str(SCRIPT), "marca"], input=json.dumps(event), text=True,
                           env=env, check=True)
            base = Path(runtime) / "claude-travas"
            self.assertTrue((base / "vault-sessao-teste").exists())
            self.assertFalse((base / "toques-vault-sessao-teste").exists())


_module_fake = {}


def setUpModule():
    """Um `freitask` falso na frente do PATH para o módulo todo: a trava lê o `help --json` dele, e
    os testes não dependem do freitask que a máquina tem (nem de ela ter um)."""
    tmp = tempfile.TemporaryDirectory()
    payload = json.dumps(HELP_JSON).replace("'", "'\\''")
    script = Path(tmp.name) / "freitask"
    script.write_text(f"""#!/bin/sh
if [ "$1" = help ] && [ "$2" = --json ]; then
  printf '%s\\n' '{payload}'
fi
exit 0
""")
    script.chmod(0o755)
    _module_fake.update(tmp=tmp, path=os.environ.get("PATH"))
    os.environ["PATH"] = tmp.name + os.pathsep + os.environ.get("PATH", "")


def tearDownModule():
    os.environ["PATH"] = _module_fake["path"]
    _module_fake["tmp"].cleanup()


if __name__ == "__main__":
    unittest.main()
