"""Testes de aceite da task `travas-leem-depois-do-comentario`.

Escritos antes do código, só a partir da task, e congelados. Cada trava roda de verdade, com
`python3 -I` e o JSON do evento no stdin, como o Claude Code a chama; nenhum comando é executado,
eles só vão no JSON:

- `tasks-so-pelo-freitask` nega o `rm` de uma task que vem depois de um `#`, dentro de `$(…)` entre
  aspas, depois de um heredoc com apóstrofo, depois de uma palavra do shell (decisão 2) e no heredoc
  entregue a um shell (decisão 4); não nega o que está só no comentário nem a nota em heredoc.
- `chave-com-aprovacao` pergunta pelo `chaves` nesses lugares, e continua perguntando pela citação de
  `~/.config/claude` num heredoc (decisão 5).
- `doctor-no-stop marca` anota o `freitask set` que vem depois de um `#`.
- Aspas sem fechar (decisão 3): a trava lê até onde der e não recusa por isso; no pi, a leitura para o
  `deny.json` (`adaptador.py comandos`) continua saindo com erro.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
AGENTS = Path(__file__).resolve().parents[1]
TRAVAS = AGENTS / "travas"
TASKS_SO = TRAVAS / "tasks-so-pelo-freitask"
DOCTOR = TRAVAS / "doctor-no-stop"
CHAVE = TRAVAS / "chave-com-aprovacao"
ADAPTADOR_PI = AGENTS / "pi" / "extensions" / "travas" / "adaptador.py"

SESSION = "sessao-aceite"

# O `freitask help --json` na forma que o freitask publica, só com o que os testes usam.
HELP_JSON = {
    "json": 1,
    "subcommands": {
        "set": {"bool_flags": [], "positionals": ["ref"],
                "value_flags": ["status", "title", "desc", "volta-em", "prazo", "bloqueada-por"], "writes": True},
        "show": {"bool_flags": ["json"], "positionals": ["ref"], "value_flags": [], "writes": False},
    },
}


def run(script, event, env, *args):
    done = subprocess.run([sys.executable, "-I", str(script), *args], input=json.dumps(event),
                          capture_output=True, text=True, env=env, timeout=60)
    if done.returncode != 0:
        raise AssertionError(f"{script.name} saiu {done.returncode}: {done.stderr}")
    return json.loads(done.stdout) if done.stdout.strip() else None


class FakeVault(unittest.TestCase):
    """Um HOME falso com `ObsidianVault/` dentro, que é também o `TRAVAS_VAULT`; `self.task` é uma task dele."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        self.vault = self.home / "ObsidianVault"
        self.tasks = self.vault / "projects" / "p" / "tasks"
        self.tasks.mkdir(parents=True)
        self.task = self.tasks / "a.md"
        self.task.write_text("# a\n")
        self.runtime = self.home / "runtime"
        self.runtime.mkdir()
        self.env = {**os.environ, "HOME": str(self.home), "TRAVAS_VAULT": str(self.vault),
                    "XDG_RUNTIME_DIR": str(self.runtime)}

    def decision(self, script, command, cwd="/"):
        """O `permissionDecision` da trava para este comando, ou None se ela deixou seguir."""
        out = run(script, {"session_id": SESSION, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                           "tool_input": {"command": command}, "cwd": cwd}, self.env)
        return out["hookSpecificOutput"]["permissionDecision"] if out else None

    def expect(self, script, expected, *commands, cwd="/"):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.decision(script, command, cwd), expected)


class TasksSoPeloFreitask(FakeVault):
    def denied(self, *commands, cwd="/"):
        self.expect(TASKS_SO, "deny", *commands, cwd=cwd)

    def allowed(self, *commands, cwd="/"):
        # Controle: a mesma trava, no mesmo vault, nega o `rm` da task (senão o passar seria à toa).
        self.assertEqual(self.decision(TASKS_SO, f"rm {self.task}"), "deny", "controle: rm de task é negado")
        self.expect(TASKS_SO, None, *commands, cwd=cwd)

    # A tabela da task.

    def test_tabela_rm_de_task_e_negado(self):
        self.denied(f"rm {self.task}")

    def test_tabela_rm_na_linha_de_baixo_do_comentario_e_negado(self):
        self.denied(f"# nota\nrm {self.task}")

    def test_tabela_rm_depois_de_cerquilha_no_meio_da_palavra_e_negado(self):
        self.denied(f"echo a#b && rm {self.task}")

    # O comentário e a cerquilha que não abre um.

    def test_rm_na_linha_de_baixo_do_comentario_no_fim_de_um_comando_e_negado(self):
        self.denied(f"ls # nota\nrm {self.task}")

    def test_rm_depois_de_comentario_com_apostrofo_e_negado(self):
        self.denied(f"# it's a note\nrm {self.task}")

    def test_o_cd_de_antes_do_comentario_vale_para_o_rm_de_depois(self):
        self.denied(f"cd {self.tasks}\n# nota\nrm a.md")

    def test_rm_que_esta_so_no_comentario_nao_e_negado(self):
        self.allowed(f"# rm {self.task}", f"ls # rm {self.task}", f"ls # nota; rm {self.task}",
                     f"# nota\n# rm {self.task}\nls")

    # O que a leitura única já trata no pi (decisão 1).

    def test_rm_em_substituicao_entre_aspas_duplas_e_negado(self):
        self.denied(f'echo "$(rm {self.task})"')

    def test_rm_com_continuacao_de_linha_e_negado(self):
        self.denied(f"rm \\\n  {self.task}")

    def test_rm_depois_de_heredoc_com_apostrofo_e_negado(self):
        self.denied(f"cat > nota <<E\nit's a note\nE\nrm {self.task}")

    # A nota em heredoc é dado.

    def test_nota_em_heredoc_que_cita_rm_de_task_nao_e_negada(self):
        self.allowed(f"cat > nota <<E\nPara apagar:\nrm {self.task}\nE")

    def test_nota_em_heredoc_com_delimitador_entre_aspas_nao_e_negada(self):
        self.allowed(f"cat > nota <<'E'\nPara apagar:\nrm {self.task}\nou `rm {self.task}`\nE")

    # Palavras do shell (decisão 2).

    def test_rm_dentro_de_for_e_negado(self):
        self.denied(f"for t in a b; do rm {self.task}; done")

    def test_rm_dentro_de_if_e_negado(self):
        self.denied(f"if true; then rm {self.task}; fi")

    def test_rm_depois_de_else_e_negado(self):
        self.denied(f"if false; then ls; else rm {self.task}; fi")

    def test_rm_na_condicao_do_if_e_negado(self):
        self.denied(f"if rm {self.task}; then ls; fi")

    def test_rm_dentro_de_chaves_e_negado(self):
        self.denied(f"{{ rm {self.task}; }}")

    def test_rm_depois_de_exclamacao_e_negado(self):
        self.denied(f"! rm {self.task}")

    def test_rm_depois_das_outras_palavras_que_o_pi_pula_e_negado(self):
        self.denied(f"if false; then ls; elif rm {self.task}; then ls; fi", f"while rm {self.task}; do ls; done",
                    f"until rm {self.task}; do ls; done", f"coproc rm {self.task}")

    def test_rm_com_prefixo_depois_da_palavra_do_shell_e_negado(self):
        self.denied(f"for t in a; do sudo rm {self.task}; done", f"if true; then X=1 rm {self.task}; fi")

    def test_palavra_do_shell_como_argumento_nao_abre_comando(self):
        self.allowed(f"echo do rm {self.task}", f"echo then rm {self.task}")

    # Heredoc entregue a um shell (decisão 4).

    def test_rm_no_heredoc_entregue_ao_bash_e_negado(self):
        self.denied(f"bash <<E\nrm {self.task}\nE", f"bash <<'E'\nrm {self.task}\nE")

    def test_rm_no_heredoc_entregue_ao_ssh_e_negado(self):
        self.denied(f"ssh pi01 <<E\nrm {self.task}\nE", f"ssh pi01 <<'E'\nrm {self.task}\nE")

    def test_rm_depois_de_comentario_no_heredoc_entregue_a_um_shell_e_negado(self):
        self.denied(f"bash <<'E'\n# nota\nrm {self.task}\nE")

    # Aspas sem fechar (decisão 3).

    def test_rm_antes_das_aspas_sem_fechar_e_negado(self):
        self.denied(f"rm {self.task}\necho 'sem fechar", f'rm {self.task}\necho "sem fechar')

    def test_rm_depois_do_comentario_e_antes_das_aspas_sem_fechar_e_negado(self):
        self.denied(f"# nota\nrm {self.task}\necho 'sem fechar")

    def test_comando_inofensivo_com_aspas_sem_fechar_nao_e_negado(self):
        self.allowed("echo 'sem fechar", 'echo "sem fechar', f"ls {self.task}\necho 'sem fechar")


class ChaveComAprovacao(FakeVault):
    def asks(self, *commands):
        self.expect(CHAVE, "ask", *commands)

    def test_tabela_chaves_pergunta(self):
        self.asks("chaves ler x")

    def test_tabela_chaves_na_linha_de_baixo_do_comentario_pergunta(self):
        self.asks("# nota\nchaves ler x")

    def test_chaves_depois_de_cerquilha_no_meio_da_palavra_pergunta(self):
        self.asks("echo a#b && chaves ler x")

    def test_chaves_em_substituicao_entre_aspas_duplas_pergunta(self):
        self.asks('echo "$(chaves ler x)"')

    def test_chaves_depois_de_heredoc_com_apostrofo_pergunta(self):
        self.asks("cat > nota <<E\nit's a note\nE\nchaves ler x")

    def test_chaves_depois_de_palavra_do_shell_pergunta(self):
        self.asks("for s in a b; do chaves ler $s; done", "if true; then chaves ler x; fi")

    def test_chaves_no_heredoc_entregue_a_um_shell_pergunta(self):
        self.asks("bash <<E\nchaves ler x\nE", "ssh pi01 <<E\nchaves ler x\nE")

    def test_chaves_antes_das_aspas_sem_fechar_pergunta(self):
        self.asks("chaves ler x\necho 'sem fechar")

    def test_heredoc_que_cita_a_pasta_das_chaves_pergunta(self):
        # Decisão 5: a busca pela citação é no texto inteiro, mesmo no corpo que é dado.
        self.asks("cat > nota <<E\nas chaves ficam em ~/.config/claude\nE",
                  "cat > nota <<'E'\nit's em ~/.config/claude/x-api-key\nE")

    def test_chaves_so_no_comentario_ou_na_nota_em_heredoc_nao_pergunta(self):
        self.asks("chaves ler x")  # controle
        self.expect(CHAVE, None, "# chaves ler x", "ls # chaves ler x", "cat > nota <<E\nchaves ler x\nE")


class DoctorNoStopMarca(FakeVault):
    def setUp(self):
        super().setUp()
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        help_json = json.dumps(HELP_JSON)
        fake = bin_dir / "freitask"
        fake.write_text(f"""#!/bin/sh
if [ "$1" = help ] && [ "$2" = --json ]; then
  printf '%s\\n' '{help_json}'
fi
exit 0
""")
        fake.chmod(0o755)
        self.env["PATH"] = str(bin_dir) + os.pathsep + os.environ["PATH"]

    def marca(self, command):
        """O que a `doctor-no-stop marca` anotou deste comando, na lista que a `/fechar` lê."""
        toques = self.runtime / "claude-travas" / f"toques-vault-{SESSION}"
        toques.unlink(missing_ok=True)
        run(DOCTOR, {"session_id": SESSION, "hook_event_name": "PostToolUse", "tool_name": "Bash",
                     "tool_input": {"command": command}, "tool_response": {}, "cwd": "/"}, self.env, "marca")
        return toques.read_text() if toques.exists() else ""

    def test_set_na_linha_de_baixo_do_comentario_e_anotado(self):
        self.assertEqual(self.marca("# nota\nfreitask set --status feita t"), "task t\n")

    def test_set_depois_de_cerquilha_no_meio_da_palavra_e_anotado(self):
        self.assertEqual(self.marca("echo a#b && freitask set --status feita t"), "task t\n")

    def test_set_de_antes_e_de_depois_do_comentario_sao_anotados(self):
        self.assertEqual(self.marca("freitask set --prazo 2026-12-01 a # nota\nfreitask set --status feita b"),
                         "task a\ntask b\n")

    def test_set_depois_de_palavra_do_shell_e_anotado(self):
        for command in ("if true; then freitask set --status feita t; fi",
                        "for s in x; do freitask set --status feita t; done"):
            with self.subTest(command=command):
                self.assertEqual(self.marca(command), "task t\n")

    def test_set_so_no_comentario_ou_na_nota_em_heredoc_nao_e_anotado(self):
        self.assertEqual(self.marca("freitask set --status feita t"), "task t\n", "controle")
        for command in ("# freitask set --status feita t", "cat > nota <<E\nfreitask set --status feita t\nE"):
            with self.subTest(command=command):
                self.assertEqual(self.marca(command), "")

    def test_a_cobranca_do_doctor_continua_a_procurar_no_texto_inteiro(self):
        # A sessão fica marcada mesmo quando o `freitask` só aparece num comentário.
        self.marca("# freitask set --status feita t")
        done = subprocess.run([sys.executable, "-I", str(DOCTOR), "pendente", SESSION], capture_output=True,
                              text=True, env=self.env, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "vault"), done.stderr)


class NoPi(FakeVault):
    """As mesmas travas pelo `adaptador.py` do pi, e a leitura que ele faz para o `deny.json`."""

    def before(self, command):
        return run(ADAPTADOR_PI, {"evento": "antes", "sessao": SESSION, "cwd": str(self.home), "ferramenta": "bash",
                                  "entrada": {"command": command}}, self.env)

    def read(self, command):
        return subprocess.run([sys.executable, "-I", str(ADAPTADOR_PI), "comandos"], capture_output=True, text=True,
                              input=json.dumps({"command": command, "cwd": str(self.home)}), env=self.env, timeout=60)

    def test_as_travas_pelo_pi_leem_depois_do_comentario(self):
        self.assertIn("barra", self.before(f"# nota\nrm {self.task}"))
        self.assertIn("pergunta", self.before("# nota\nchaves ler x"))

    def test_as_travas_pelo_pi_leem_ate_as_aspas_sem_fechar(self):
        self.assertIn("barra", self.before(f"rm {self.task}\necho 'sem fechar"))
        self.assertEqual(self.before("echo 'sem fechar"), {})

    def test_aspas_sem_fechar_continuam_erro_para_o_deny_json(self):
        good = self.read("# nota\nls")
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual([c["words"] for c in json.loads(good.stdout)["comandos"]], [["ls"]])
        for command in ("echo 'sem fechar", 'echo "sem fechar', "ls\necho 'sem fechar"):
            with self.subTest(command=command):
                self.assertNotEqual(self.read(command).returncode, 0)


if __name__ == "__main__":
    unittest.main()
