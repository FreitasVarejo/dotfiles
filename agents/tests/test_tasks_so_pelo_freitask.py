"""Testes da trava `agents/travas/tasks-so-pelo-freitask`: o que ela nega e o que deixa passar, num
vault falso com `projects/p/tasks/` e `projects/_encerrados/q/tasks/`.

O script não tem `.py`; roda de verdade, com `python3 -I` e o JSON do evento no stdin, como o Claude
Code o chama. O HOME é falso e o vault mora dentro dele, para o `~/ObsidianVault/...` dos comandos
cair no vault falso, nunca no real."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve().parents[1] / "travas" / "tasks-so-pelo-freitask"


class Trava(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        self.vault = self.home / "ObsidianVault"
        for d in ("projects/p/tasks/archived/done", "projects/p/anexos/a", "projects/_encerrados/q/tasks",
                  "projects/_encerrados/q/anexos", "projects/vazio", "research/r"):
            (self.vault / d).mkdir(parents=True)
        for f in ("projects/p/tasks/a.md", "projects/p/tasks/archived/done/old.md", "projects/p/p.md",
                  "projects/p/anexos/a/x.pdf", "projects/_encerrados/q/tasks/b.md", "projects/_encerrados/q/q.md",
                  "research/r/index.md"):
            (self.vault / f).write_text("x\n")
        self.env = {**os.environ, "HOME": str(self.home), "TRAVAS_VAULT": str(self.vault)}

    def run_trava(self, event, env=None):
        done = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=json.dumps(event), capture_output=True,
                              text=True, env=env or self.env, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout) if done.stdout.strip() else None

    def bash(self, command, cwd="/"):
        return self.run_trava({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd})

    def denied(self, command, cwd="/"):
        out = self.bash(command, cwd)
        self.assertIsNotNone(out, f"{command!r} (cwd {cwd}) passou; tem de ser negado")
        hook = out["hookSpecificOutput"]
        self.assertEqual((hook["hookEventName"], hook["permissionDecision"]), ("PreToolUse", "deny"), command)
        return hook["permissionDecisionReason"]

    def passes(self, command, cwd="/"):
        out = self.bash(command, cwd)
        self.assertIsNone(out, f"{command!r} (cwd {cwd}) foi negado; tem de passar: {out}")


class AlvosNegados(Trava):
    def test_task_do_projeto_ativo(self):
        v = self.vault
        for target in (f"{v}/projects/p/tasks/a.md", f"{v}/projects/p/tasks/nao-existe.md",
                       f"{v}/projects/p/tasks/archived/done/old.md", f"{v}/projects/p/tasks/archived",
                       f"{v}/projects/p/tasks"):
            with self.subTest(target=target):
                self.denied(f"rm {target}")

    def test_task_de_projeto_encerrado(self):
        v = self.vault
        for target in (f"{v}/projects/_encerrados/q/tasks/b.md", f"{v}/projects/_encerrados/q/tasks"):
            with self.subTest(target=target):
                self.denied(f"rm {target}")

    def test_pasta_que_contem_um_tasks(self):
        v = self.vault
        for target in (f"{v}/projects/p", f"{v}/projects/_encerrados/q", f"{v}/projects/_encerrados",
                       f"{v}/projects", str(v)):
            with self.subTest(target=target):
                self.denied(f"rm -rf {target}")

    def test_os_dois_bugs_de_rm_rf_de_projeto_encerrado(self):
        self.denied("rm -rf ~/ObsidianVault/projects/_encerrados/q")
        self.denied(f"rm -rf {self.vault}/projects/_encerrados/q")

    def test_o_motivo_cita_as_duas_familias_de_comando(self):
        reason = self.denied(f"rm -rf {self.vault}/projects/_encerrados/q")
        for word in ("freitask archive", "encerrar", "reabrir", "freitask help", "AGENTS.md"):
            self.assertIn(word, reason)

    def test_cada_verbo(self):
        v = self.vault
        self.denied(f"mv {v}/projects/p/tasks/a.md /tmp")
        self.denied(f"mv /tmp/x {v}/projects/p/tasks/")
        self.denied(f"rmdir {v}/projects/_encerrados/q/tasks")
        self.denied(f"unlink {v}/projects/p/tasks/a.md")
        self.denied(f"git mv {v}/projects/p/tasks/a.md {v}/projects/p/tasks/b.md")
        self.denied(f"git rm {v}/projects/_encerrados/q/tasks/b.md")
        self.denied(f"git -C {v}/projects/p rm tasks/a.md")

    def test_prefixo_til_e_pasta_corrente(self):
        v = self.vault
        self.denied("sudo rm ~/ObsidianVault/projects/p/tasks/a.md")
        self.denied("X=1 rm ~/ObsidianVault/projects/p/tasks/a.md")
        self.denied("rm -f tasks/a.md", f"{v}/projects/p")
        self.denied("rm a.md", f"{v}/projects/p/tasks")
        self.denied("rm -rf q", f"{v}/projects/_encerrados")
        self.denied("cd ~/ObsidianVault/projects/_encerrados && rm -rf q")
        self.denied("cd ~/ObsidianVault/projects/p\nrm tasks/a.md")

    def test_encadeado_e_com_redirecionamento_no_comando_que_importa(self):
        v = self.vault
        self.denied(f"echo ok && rm {v}/projects/p/tasks/a.md")
        self.denied(f"rm {v}/projects/p/tasks/a.md > /dev/null 2>&1")
        self.denied(f"> /dev/null rm {v}/projects/p/tasks/a.md")
        self.denied(f"echo $(rm {v}/projects/p/tasks/a.md)")
        self.denied(f"echo `rm {v}/projects/p/tasks/a.md`")


class AlvosQuePassam(Trava):
    def test_o_que_nao_e_task_nem_contem_tasks(self):
        v = self.vault
        for target in (f"{v}/projects/p/anexos/a/x.pdf", f"{v}/projects/p/anexos", f"{v}/projects/p/p.md",
                       f"{v}/projects/_encerrados/q/anexos", f"{v}/projects/_encerrados/q/q.md",
                       f"{v}/projects/vazio", f"{v}/research/r", f"{v}/research", "/tmp/x", str(self.home)):
            with self.subTest(target=target):
                self.passes(f"rm -rf {target}")

    def test_comando_que_nao_move_nem_apaga(self):
        v = self.vault
        for command in (f"ls {v}/projects/p/tasks", f"cat {v}/projects/p/tasks/a.md", f"git status {v}",
                        f"git -C {v}/projects/p log", f"echo rm {v}/projects/p/tasks/a.md",
                        f"cp {v}/projects/p/tasks/a.md /tmp"):
            with self.subTest(command=command):
                self.passes(command)

    def test_rm_fora_do_vault_com_redirecionamento(self):
        v = self.vault
        for command, cwd in (("rm /tmp/x > /dev/null", f"{v}/projects"),
                             ("rm -f /tmp/x 2>&1", f"{v}/projects"),
                             ("rm /tmp/x > /dev/null", f"{v}/projects/p/tasks"),
                             ("rm /tmp/x &> /dev/null", f"{v}/projects/_encerrados"),
                             ("2>/dev/null rm /tmp/x", f"{v}/projects"),
                             (f"cd {v}/projects && rm /tmp/x > /dev/null", "/"),
                             ("cd ~/ObsidianVault/projects && rm -f /tmp/x 2>&1", "/")):
            with self.subTest(command=command, cwd=cwd):
                self.passes(command, cwd)

    def test_cd_sai_da_pasta_do_vault(self):
        self.passes(f"cd {self.vault}/projects/p/tasks && cd /tmp && rm x")

    def test_rm_de_pasta_do_vault_que_nao_e_projeto_com_cwd_em_projects(self):
        self.passes("rm -rf vazio", f"{self.vault}/projects")


class Entrada(Trava):
    def test_outra_ferramenta_ou_entrada_torta(self):
        target = f"{self.vault}/projects/p/tasks/a.md"
        self.assertIsNone(self.run_trava({"tool_name": "Read", "tool_input": {"file_path": target}}))
        self.assertIsNone(self.run_trava({"tool_name": "Bash", "tool_input": {}}))
        self.assertIsNone(self.run_trava({"tool_name": "Bash"}))
        for stdin in ("", "{ nao"):
            done = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=stdin, capture_output=True, text=True,
                                  env=self.env)
            self.assertEqual((done.returncode, done.stdout), (0, ""), stdin)

    def test_sem_vault_na_maquina_nao_faz_nada(self):
        env = {**self.env, "TRAVAS_VAULT": str(self.home / "nao-existe")}
        event = {"tool_name": "Bash", "tool_input": {"command": f"rm {self.vault}/projects/p/tasks/a.md"}, "cwd": "/"}
        self.assertIsNone(self.run_trava(event, env))


if __name__ == "__main__":
    unittest.main()
