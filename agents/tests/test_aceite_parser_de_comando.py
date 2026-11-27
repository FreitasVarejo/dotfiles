"""Testes de aceite da task `parser-de-comando-das-travas`: os quatro comandos errados.

Escritos antes do código, só a partir da task, e congelados. Cada trava roda de verdade, com
`python3 -I` e o JSON do evento no stdin, como o Claude Code a chama:

- `tasks-so-pelo-freitask`: a proteção vem do disco (decisão 4). Num vault falso com
  `projects/p/tasks/` e `projects/_encerrados/q/tasks/`, `rm -rf` de um projeto encerrado é
  negado, e o motivo cita `encerrar` e `reabrir`; `cd …/projects && rm /tmp/x > /dev/null` passa.
- `doctor-no-stop marca`: a gramática do freitask vem do `freitask help --json` (decisão 3).
  Com um `freitask` falso no PATH, `freitask set --prazo 2026-12-01 t` anota `task t`; se o
  `help --json` falha ou não há freitask, não anota nada (decisão 6).
- `chave-com-aprovacao`: `2>/dev/null chaves get x` pede aprovação (decisão 7).
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
TRAVAS = Path(__file__).resolve().parents[1] / "travas"
TASKS_SO = TRAVAS / "tasks-so-pelo-freitask"
DOCTOR = TRAVAS / "doctor-no-stop"
CHAVE = TRAVAS / "chave-com-aprovacao"

SESSION = "sessao-aceite"

# O `freitask help --json` na forma que o freitask publica, com o `set` trazendo `prazo` e
# `bloqueada-por` entre as `value_flags`.
HELP_JSON = {
    "json": 1,
    "subcommands": {
        "doctor": {"bool_flags": ["fix", "json", "quiet"], "positionals": [], "value_flags": [], "writes": False},
        "help": {"bool_flags": ["json"], "positionals": [], "value_flags": [], "writes": False},
        "move": {"bool_flags": [], "positionals": ["ref", "projeto"], "value_flags": [], "writes": True},
        "new": {"bool_flags": ["json"], "positionals": ["projeto", "id", "título"], "value_flags": ["desc"],
                "writes": True},
        "rename": {"bool_flags": [], "positionals": ["ref", "novo-id"], "value_flags": [], "writes": True},
        "set": {"bool_flags": [], "positionals": ["ref"],
                "value_flags": ["status", "title", "desc", "volta-em", "prazo", "bloqueada-por"], "writes": True},
        "show": {"bool_flags": ["json"], "positionals": ["ref"], "value_flags": [], "writes": False},
    },
}


def bash(command, cwd="/"):
    return {"session_id": SESSION, "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_input": {"command": command}, "cwd": cwd}


def run(script, event, env, *args):
    done = subprocess.run([sys.executable, "-I", str(script), *args], input=json.dumps(event),
                          capture_output=True, text=True, env=env, timeout=30)
    if done.returncode != 0:
        raise AssertionError(f"{script.name} saiu {done.returncode}: {done.stderr}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def decision(out):
    """(permissionDecision, motivo) da saída de uma trava PreToolUse, ou (None, "") se deixou seguir."""
    if out is None:
        return None, ""
    hook = out["hookSpecificOutput"]
    return hook.get("permissionDecision"), hook.get("permissionDecisionReason", "")


class FakeVault(unittest.TestCase):
    """Um HOME falso com `ObsidianVault/` dentro, que é também o `TRAVAS_VAULT`: assim o `~` dos
    comandos da task (`~/ObsidianVault/projects/…`) cai no vault falso, nunca no real."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        self.vault = self.home / "ObsidianVault"
        (self.vault / "projects" / "p" / "tasks").mkdir(parents=True)
        (self.vault / "projects" / "p" / "tasks" / "a.md").write_text("# a\n")
        (self.vault / "projects" / "_encerrados" / "q" / "tasks").mkdir(parents=True)
        (self.vault / "projects" / "_encerrados" / "q" / "tasks" / "b.md").write_text("# b\n")
        self.runtime = self.home / "runtime"
        self.runtime.mkdir()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.env = {**os.environ, "HOME": str(self.home), "TRAVAS_VAULT": str(self.vault),
                    "XDG_RUNTIME_DIR": str(self.runtime)}


class TasksSoPeloFreitask(FakeVault):
    def check(self, command, cwd="/"):
        return decision(run(TASKS_SO, bash(command, cwd), self.env))

    def test_rm_rf_de_projeto_encerrado_e_negado(self):
        # Comando errado 1: `rm -rf ~/ObsidianVault/projects/_encerrados/<p>` passa; tem de ser negado.
        for command in ("rm -rf ~/ObsidianVault/projects/_encerrados/q",
                        f"rm -rf {self.vault}/projects/_encerrados/q"):
            with self.subTest(command=command):
                got, _ = self.check(command)
                self.assertEqual(got, "deny", f"{command!r} passou pela trava; tem de ser negado")

    def test_motivo_cita_encerrar_e_reabrir(self):
        # Decisão 4: o REASON passa a citar `freitask encerrar|reabrir`.
        got, reason = self.check(f"rm -rf {self.vault}/projects/_encerrados/q")
        self.assertEqual(got, "deny", "rm -rf de projeto encerrado passou pela trava; tem de ser negado")
        self.assertIn("encerrar", reason)
        self.assertIn("reabrir", reason)

    def test_rm_fora_do_vault_com_redirecionamento_passa(self):
        # Comando errado 3: `cd ~/ObsidianVault/projects && rm /tmp/x > /dev/null` é negado; tem de passar.
        # Controle: a mesma trava, no mesmo vault, nega o rm de uma task (senão o passar seria à toa).
        got, _ = self.check(f"rm {self.vault}/projects/p/tasks/a.md")
        self.assertEqual(got, "deny", "controle: rm de task tem de ser negado")
        for command, cwd in (("cd ~/ObsidianVault/projects && rm /tmp/x > /dev/null", "/"),
                             (f"cd {self.vault}/projects && rm /tmp/x > /dev/null", "/"),
                             ("rm /tmp/x > /dev/null", str(self.vault / "projects")),
                             ("rm -f /tmp/x 2>&1", str(self.vault / "projects")),
                             ("rm /tmp/x > /dev/null", str(self.vault / "projects" / "p" / "tasks"))):
            with self.subTest(command=command, cwd=cwd):
                got, reason = self.check(command, cwd)
                self.assertIsNone(got, f"{command!r} (cwd {cwd}) foi negado; tem de passar. Motivo: {reason}")


class DoctorNoStopMarca(FakeVault):
    def fake_freitask(self, body):
        fake = self.bin / "freitask"
        fake.write_text("#!/bin/sh\n" + body)
        fake.chmod(0o755)

    def fake_help(self):
        """`freitask` falso que responde ao `help --json`; devolve o PATH com ele na frente."""
        help_json = json.dumps(HELP_JSON).replace("'", "'\\''")
        self.fake_freitask(f"""if [ "$1" = help ] && [ "$2" = --json ]; then
  printf '%s\\n' '{help_json}'
  exit 0
fi
exit 0
""")
        return str(self.bin) + os.pathsep + os.environ["PATH"]

    def marca(self, command, path):
        env = {**self.env, "PATH": path}
        event = {**bash(command), "hook_event_name": "PostToolUse", "tool_response": {}}
        run(DOCTOR, event, env, "marca")
        toques = self.runtime / "claude-travas" / f"toques-vault-{SESSION}"
        return toques.read_text() if toques.exists() else ""

    def test_set_com_prazo_anota_a_task_e_nao_o_valor(self):
        # Comando errado 2: `freitask set --prazo 2026-12-01 t` anota `task 2026-12-01`; tem de anotar `task t`.
        self.assertEqual(self.marca("freitask set --prazo 2026-12-01 t", self.fake_help()), "task t\n")

    def test_set_com_bloqueada_por_anota_so_a_task(self):
        self.assertEqual(self.marca("freitask set --bloqueada-por outra t", self.fake_help()), "task t\n")

    def test_help_json_que_falha_nao_anota_nada(self):
        # Decisão 6: `freitask help --json` falhou, a doctor não anota nada.
        self.fake_freitask("exit 1\n")
        path = str(self.bin) + os.pathsep + os.environ["PATH"]
        self.assertEqual(self.marca("freitask set --prazo 2026-12-01 t", path), "")

    def test_sem_freitask_nao_anota_nada(self):
        # Decisão 6: sem freitask na máquina, a doctor não anota nada. PATH só com uma pasta vazia.
        self.assertEqual(self.marca("freitask set --prazo 2026-12-01 t", str(self.bin)), "")


class ChaveComAprovacao(unittest.TestCase):
    def test_redirecionamento_antes_do_chaves_pede_aprovacao(self):
        # Comando errado 4: `2>/dev/null chaves get x` passa; tem de pedir aprovação.
        for command in ("2>/dev/null chaves get x", ">/dev/null chaves get x", "2>&1 chaves get x"):
            with self.subTest(command=command):
                got, reason = decision(run(CHAVE, bash(command, "/tmp"), dict(os.environ)))
                self.assertEqual(got, "ask", f"{command!r} passou sem pedir aprovação")
                self.assertIn("roda `chaves`", reason)


if __name__ == "__main__":
    unittest.main()
