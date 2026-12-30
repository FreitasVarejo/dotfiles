"""Testes de aceite da task `toques-da-sessao`, Q1: o Stop espera o subagente vivo e cobra depois.

Escritos antes do código, só a partir da spec, e congelados. A `verificacao-no-stop` roda como o
Claude Code a chama, num repo git e num runtime temporários:

- vivo é o item de `background_tasks` com `type` `subagent` e `status` `running`; com um, o Stop não
  bloqueia, e a foto do Bash dele (`agent_id`) fica;
- a cobrança adiada não se perde: o subagente que acabou, falhou ou foi interrompido (sem PostToolUse,
  e fora da lista) é cobrado no Stop seguinte;
- o resto cobra como antes: `shell` e `monitor`, lista ausente ou malformada, `stop_hook_active`,
  `agente_pid`, `pendente` e a `doctor-no-stop`.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TRAVAS = Path(__file__).resolve().parents[1] / "travas"
VERIFICACAO = TRAVAS / "verificacao-no-stop"
DOCTOR = TRAVAS / "doctor-no-stop"
SESSION = "conversa-aceite"
A, B = "a7a0580d0a18c02bc", "b1c2d3e4f5a6b7c8d"
# Só o `running` é vivo; o None é o item sem `status`.
MORTOS = ("failed", "killed", "completed", "stopped", "pending", "", None)


def item(agent_id=A, status="running", kind="subagent"):
    made = {"id": agent_id, "type": kind, "status": status, "description": "uma tarefa", "agent_type": "Explore"}
    return {k: v for k, v in made.items() if v is not None}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(XDG_RUNTIME_DIR=str(self.tmp / "run"), HOME=str(self.tmp / "home"),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        (self.tmp / "home").mkdir()
        self.root = self.new_repo("repo")

    def new_repo(self, name):
        root = self.tmp / name
        (root / "docs" / "agents").mkdir(parents=True)
        (root / "docs" / "agents" / "verificacao.md").write_text("# Verificação\n")
        for rel in ("a.txt", "b.txt", "c.txt"):
            (root / rel).write_text("um\n")
        for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "base"]):
            subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                           capture_output=True, env=self.env)
        return root

    def run_script(self, *args, event=None, script=VERIFICACAO):
        done = subprocess.run([sys.executable, "-I", str(script), *args], input=json.dumps(event or {}),
                              capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def write(self, rel, text="dois\n"):
        (self.root / rel).write_text(text)

    def edit(self, rel, text="dois\n", **extra):
        self.run_script("marca", event={"session_id": SESSION, "tool_use_id": "e1", "cwd": str(self.root),
                                        "tool_name": "Edit", "tool_input": {"file_path": str(self.root / rel)},
                                        **extra})
        self.write(rel, text)

    def bash(self, verb, agent_id=None, tool_use_id="b1", **extra):
        event = {"session_id": SESSION, "tool_use_id": tool_use_id, "cwd": str(self.root), "tool_name": "Bash",
                 "tool_input": {"command": "x"}, **extra}
        if agent_id:
            event["agent_id"] = agent_id
        self.run_script(verb, event=event)

    def stop(self, *tasks, active=False, **extra):
        """O motivo do bloqueio, ou `""` quando o Stop deixa passar."""
        out = self.run_script(event={"session_id": SESSION, "stop_hook_active": active,
                                     "background_tasks": list(tasks), **extra})
        if not out.strip():
            return ""
        answer = json.loads(out)
        self.assertEqual(answer["decision"], "block")
        return answer["reason"]

    def pendente(self):
        return self.run_script("pendente", SESSION)

    def assertCobra(self, reason):
        self.assertIn(str(self.root), reason)

    def assertPendentes(self, n):
        self.assertEqual(self.pendente(), "%d\t%s\n" % (n, self.root) if n else "")


class ComSubagenteVivo(Base):
    def test_o_stop_nao_bloqueia_nem_com_arquivo_da_propria_conversa(self):
        self.edit("a.txt")
        self.assertEqual(self.stop(item()), "")

    def test_a_cobranca_adiada_sai_no_stop_sem_subagente_vivo(self):
        self.edit("a.txt")
        self.assertEqual(self.stop(item()), "")
        self.assertEqual(self.stop(item()), "")
        self.assertCobra(self.stop())

    def test_o_edit_do_subagente_e_adiado_e_cobrado_depois(self):
        self.edit("a.txt", agent_id=A)
        self.assertEqual(self.stop(item()), "")
        self.assertCobra(self.stop())

    def test_o_que_o_bash_dele_grava_depois_do_stop_e_cobrado_no_seguinte(self):
        self.bash("marca", A)
        self.assertEqual(self.stop(item()), "")
        self.write("a.txt")
        self.bash("pos-bash", A)
        self.assertEqual(self.stop(item()), "")
        self.assertCobra(self.stop())
        self.assertPendentes(1)

    def test_o_que_o_bash_dele_grava_antes_e_depois_do_stop_e_cobrado_inteiro(self):
        self.bash("marca", A)
        self.write("a.txt")
        self.assertEqual(self.stop(item()), "")
        self.write("b.txt")
        self.bash("pos-bash", A)
        self.assertCobra(self.stop())
        self.assertPendentes(2)

    def test_o_bash_interrompido_da_propria_conversa_e_cobrado_depois(self):
        self.bash("marca")
        self.write("a.txt")
        self.assertEqual(self.stop(item()), "")
        self.assertCobra(self.stop())

    def test_o_pendente_segue_dizendo_o_que_falta(self):
        self.edit("a.txt")
        self.stop(item())
        self.assertPendentes(1)


class SubagenteQueFalhouOuFoiInterrompido(Base):
    """O Bash dele não tem `pos-bash`: só a foto sabe o que ele sujou."""

    def test_sumiu_da_lista_e_o_que_gravou_depois_do_stop_e_cobrado(self):
        self.bash("marca", A)
        self.assertEqual(self.stop(item()), "")
        self.assertEqual(self.stop(item()), "")
        self.write("a.txt")
        self.assertCobra(self.stop())

    def test_sumiu_da_lista_antes_de_qualquer_stop(self):
        self.bash("marca", A)
        self.write("a.txt")
        self.assertCobra(self.stop())

    def test_status_que_nao_e_running_conta_como_morto(self):
        for n, status in enumerate(MORTOS):
            with self.subTest(status=status):
                self.root = self.new_repo("repo-%d" % n)
                self.bash("marca", A, tool_use_id="b%d" % n)
                self.assertEqual(self.stop(item()), "")
                self.write("a.txt")
                self.assertCobra(self.stop(item(status=status)))

    def test_status_que_nao_e_running_nao_adia_o_arquivo_da_propria_conversa(self):
        self.edit("a.txt")
        for status in MORTOS:
            with self.subTest(status=status):
                self.assertCobra(self.stop(item(status=status)))

    def test_varias_fotos_do_mesmo_subagente_sao_todas_cobradas(self):
        outro = self.new_repo("outro")
        self.bash("marca", A, tool_use_id="b1")
        self.bash("marca", A, tool_use_id="b2", cwd=str(outro))
        self.assertEqual(self.stop(item()), "")
        self.write("a.txt")
        (outro / "a.txt").write_text("dois\n")
        reason = self.stop()
        self.assertCobra(reason)
        self.assertIn(str(outro), reason)

    def test_a_foto_orfa_assentada_nao_cobra_o_que_outra_conversa_suja_depois(self):
        self.bash("marca", A)
        self.assertEqual(self.stop(item()), "")
        self.write("a.txt")
        self.assertCobra(self.stop())
        self.run_script("carimba", str(self.root))
        self.write("b.txt", "de outra\n")
        self.assertEqual(self.stop(), "")
        self.assertPendentes(0)


class UmMortoEOutroVivo(Base):
    def test_espera_o_vivo_e_ja_assenta_o_morto(self):
        for n, tasks in enumerate(([item(A, "failed"), item(B)], [item(B), item(A, "killed")], [item(B)])):
            with self.subTest(tasks=[(t["id"], t["status"]) for t in tasks]):
                self.root = self.new_repo("repo-%d" % n)
                self.bash("marca", A, tool_use_id="morto%d" % n)
                self.write("a.txt")
                self.assertEqual(self.stop(*tasks), "")
                self.assertIn("1\t%s\n" % self.root, self.pendente())
                self.assertCobra(self.stop())

    def test_a_foto_do_morto_nao_espera_o_vivo(self):
        self.bash("marca", A)
        self.write("a.txt")
        self.assertEqual(self.stop(item(A, "failed"), item(B)), "")
        self.write("b.txt", "de outra conversa\n")
        self.assertCobra(self.stop())
        self.assertPendentes(1)

    def test_a_foto_do_vivo_fica_quando_a_do_morto_se_assenta(self):
        self.bash("marca", A, tool_use_id="morto")
        self.bash("marca", B, tool_use_id="vivo")
        self.write("a.txt")
        self.assertEqual(self.stop(item(A, "failed"), item(B)), "")
        self.write("b.txt")
        self.assertCobra(self.stop())
        self.assertPendentes(2)


class OQueNaoAdia(Base):
    def test_item_que_nao_e_subagente(self):
        self.edit("a.txt")
        for kind in ("shell", "monitor", "", None):
            with self.subTest(type=kind):
                self.assertCobra(self.stop(item(kind=kind)))
        self.assertCobra(self.stop(item(kind="shell"), item(B, kind="monitor")))

    def test_shell_ao_lado_do_subagente_vivo_nao_desfaz_a_espera(self):
        self.edit("a.txt")
        self.assertEqual(self.stop(item("s1", kind="shell"), item()), "")

    def test_entrada_sem_background_tasks(self):
        self.edit("a.txt")
        out = self.run_script(event={"session_id": SESSION, "stop_hook_active": False})
        self.assertEqual(json.loads(out)["decision"], "block")

    def test_background_tasks_malformada(self):
        self.edit("a.txt")
        for bad in (None, "running", 3, True, {}, item(), [None], ["subagent"], [3], [[]], [{}],
                    [{"type": ["subagent"], "status": {"running": 1}}]):
            with self.subTest(background_tasks=bad):
                self.assertCobra(self.stop(background_tasks=bad))

    def test_foto_de_subagente_com_a_lista_ausente_ou_malformada_e_cobrada(self):
        for n, extra in enumerate(({}, {"background_tasks": None}, {"background_tasks": "x"})):
            with self.subTest(extra=extra):
                self.root = self.new_repo("repo-%d" % n)
                self.bash("marca", A, tool_use_id="b%d" % n)
                self.write("a.txt")
                out = self.run_script(event={"session_id": SESSION, "stop_hook_active": False, **extra})
                self.assertCobra(json.loads(out)["reason"])


class StopHookActive(Base):
    def test_segue_calando(self):
        self.edit("a.txt")
        self.assertEqual(self.stop(active=True), "")
        self.assertEqual(self.stop(item(), active=True), "")

    def test_a_cobranca_adiada_sai_mesmo_se_o_stop_anterior_era_continuacao(self):
        self.edit("a.txt")
        self.assertCobra(self.stop())
        self.bash("marca", A)
        self.assertEqual(self.stop(item(), active=True), "")
        self.write("b.txt")
        self.assertCobra(self.stop(active=False))
        self.assertPendentes(2)


class OQueNaoMuda(Base):
    def test_o_agente_pid_do_pi_guarda_a_foto_e_nao_adia_a_cobranca(self):
        self.edit("a.txt")
        self.bash("marca", agente_pid=os.getpid())
        out = self.run_script(event={"session_id": SESSION})
        self.assertCobra(json.loads(out)["reason"])
        self.write("b.txt")
        self.bash("pos-bash")
        self.assertPendentes(2)

    def test_a_doctor_no_stop_cobra_com_subagente_vivo(self):
        vault, bin_dir = self.tmp / "vault", self.tmp / "bin"
        vault.mkdir()
        bin_dir.mkdir()
        (bin_dir / "freitask").write_text("#!/bin/sh\necho quebrado\nexit 1\n")
        (bin_dir / "freitask").chmod(0o755)
        self.env.update(TRAVAS_VAULT=str(vault), PATH=str(bin_dir) + os.pathsep + self.env["PATH"])
        self.run_script("marca", script=DOCTOR, event={
            "session_id": SESSION, "tool_name": "Write", "tool_input": {"file_path": str(vault / "nota.md")}})
        out = self.run_script(script=DOCTOR, event={"session_id": SESSION, "stop_hook_active": False,
                                                    "background_tasks": [item()]})
        self.assertEqual(json.loads(out)["decision"], "block")


if __name__ == "__main__":
    unittest.main()
