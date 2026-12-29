"""Aceite da task `travas-leem-prefixo-com-valor`: o prefixo cuja opção leva um valor à parte (`sudo -u root`,
`env -u V`, `nice -n 5`…) não muda o veredito da `chave-com-aprovacao` nem da `tasks-so-pelo-freitask`, e a tabela
dessas opções tem um dono só, o `comando.py`, que o adaptador do pi usa.

As travas e o adaptador rodam de verdade, com o JSON do evento no stdin. O HOME é falso e o vault mora dentro
dele: nenhum comando daqui é executado, só lido."""

import ast
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
TRAVAS = PKG / "travas"
ADAPTADOR = PKG / "pi" / "extensions" / "travas" / "adaptador.py"

# Os prefixos da spec. `{}` é o valor da opção.
COM_NOME = ("sudo -u {}", "sudo --user {}", "sudo --user={}", "sudo -Hu {}", "doas -u {}", "env -u {}")
PREFIXOS = tuple(p.format("V" if p.startswith("env") else "root") for p in COM_NOME) + ("nice -n 5",)


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


comando = load("comando_aceite_prefixo", TRAVAS / "comando.py")
adaptador = load("adaptador_aceite_prefixo", ADAPTADOR)


class ComVault(unittest.TestCase):
    """Um HOME temporário com um vault falso que tem `projects/p/tasks/a.md`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        self.vault = self.home / "ObsidianVault"
        (self.vault / "projects" / "p" / "tasks").mkdir(parents=True)
        (self.vault / "projects" / "p" / "tasks" / "a.md").write_text("x\n")
        (self.home / ".claude").mkdir()
        self.env = {**os.environ, "HOME": str(self.home), "TRAVAS_VAULT": str(self.vault),
                    "XDG_RUNTIME_DIR": str(self.home / "run"),
                    "CLAUDE_SETTINGS": str(self.home / ".claude" / "settings.json")}
        self.task = f"{self.vault}/projects/p/tasks/a.md"

    def roda(self, script, pedido, *args):
        done = subprocess.run([sys.executable, "-I", str(script), *args], input=json.dumps(pedido),
                              capture_output=True, text=True, env=self.env, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout) if done.stdout.strip() else None


class Trava(ComVault):
    SCRIPT = None

    def saida(self, command, cwd="/"):
        return self.roda(TRAVAS / self.SCRIPT, {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd})

    def mesmo_veredito(self, esperado, comandos, prefixos=PREFIXOS, cwd="/"):
        """Cada comando dá `esperado` sozinho (None: passa), e a mesma saída depois de cada prefixo."""
        for base in comandos:
            sem = self.saida(base, cwd)
            decisao = sem and sem["hookSpecificOutput"]["permissionDecision"]
            self.assertEqual(decisao, esperado, f"sem prefixo: {base!r}")
            for prefixo in prefixos:
                with self.subTest(prefixo=prefixo, comando=base):
                    self.assertEqual(self.saida(f"{prefixo} {base}", cwd), sem)


class ChaveComAprovacao(Trava):
    SCRIPT = "chave-com-aprovacao"

    def test_o_comando_que_pergunta_segue_perguntando(self):
        self.mesmo_veredito("ask", ("chaves jellyfin", "~/.local/bin/chaves", "cat ~/.config/claude/x-api-key"))

    def test_o_comando_que_passa_segue_passando(self):
        self.mesmo_veredito(None, ("ls chaves/", "grep chaves x", "echo chaves"))

    def test_o_valor_da_opcao_nao_e_o_programa(self):
        self.mesmo_veredito(None, ("ls -la",), [p.format("chaves") for p in COM_NOME])

    def test_encadeado_com_outro_comando(self):
        for command in ("echo ok && sudo -u root chaves x", "echo $(sudo -u root chaves x)",
                        "if true; then sudo -u root chaves x; fi"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.saida(command))


class TasksSoPeloFreitask(Trava):
    SCRIPT = "tasks-so-pelo-freitask"

    def test_o_comando_barrado_segue_barrado(self):
        self.mesmo_veredito("deny", (f"rm {self.task}", f"mv {self.task} /tmp", f"git rm {self.task}",
                                     "rm -rf ~/ObsidianVault/projects/p"))

    def test_o_alvo_relativo_segue_a_pasta(self):
        self.mesmo_veredito("deny", ("rm tasks/a.md",), cwd=f"{self.vault}/projects/p")

    def test_o_comando_que_passa_segue_passando(self):
        self.mesmo_veredito(None, ("rm /tmp/x", f"ls {self.vault}/projects/p/tasks", f"echo rm {self.task}",
                                   f"git -C {self.vault}/projects/p log"))

    def test_o_valor_da_opcao_nao_e_o_programa(self):
        self.mesmo_veredito(None, (f"ls {self.task}",), [p.format("rm") for p in COM_NOME])

    def test_encadeado_com_outro_comando(self):
        for command in (f"echo ok && sudo -u root rm {self.task}", f"echo $(sudo -u root rm {self.task})",
                        f"if true; then sudo -u root rm {self.task}; fi",
                        "cd ~/ObsidianVault/projects/p && sudo -u root rm tasks/a.md"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.saida(command))

    def test_o_valor_que_vem_de_uma_substituicao_nao_engole_o_programa(self):
        # Solta, a substituição some das palavras; o `rm` não é o valor do `-u`.
        self.mesmo_veredito("deny", (f"rm {self.task}",), ("sudo -u $(id -un)", 'sudo -u "$(id -un)"'))


class StripPrefixes(unittest.TestCase):
    def confere(self, prefixos, resto=("rm", "x")):
        for prefixo in prefixos:
            with self.subTest(prefixo=prefixo):
                tirados = prefixo.split()
                self.assertEqual(tuple(map(list, comando.strip_prefixes(tirados + list(resto)))),
                                 (tirados, list(resto)))

    def test_os_prefixos_da_spec(self):
        self.confere(PREFIXOS)

    def test_as_outras_opcoes_com_valor(self):
        self.confere(("sudo -g wheel", "sudo --group wheel", "env --unset V", "env -C /tmp", "env --chdir /tmp",
                      "nice --adjustment 5", "exec -a nome", "time -o saida", "doas -C conf"))

    def test_opcoes_e_prefixos_juntos(self):
        self.confere(("sudo -H -u root", "sudo -u root -H", "sudo -u root -g wheel", "sudo -u root --",
                      "/usr/bin/sudo -u root", "sudo -u root X=1", "X=1 sudo -u root",
                      "sudo -u root env -u V nice -n 5"))

    def test_a_opcao_sem_valor_a_parte_nao_leva_o_programa(self):
        # `-uroot` e `-ugit` trazem o valor colado, e acabam numa letra que também é opção com valor (`-t`).
        self.confere(("sudo", "sudo -H", "sudo -n", "sudo -uroot", "sudo -ugit", "sudo -Huroot", "sudo --",
                      "env -i", "env -uV", "env --unset=V", "nice -n5", "nice -5", "nice --adjustment=5", "time -p",
                      "nohup", "command"))

    def test_o_argumento_do_env_s_e_o_comeco_do_comando(self):
        self.confere(("env -S",))

    def test_a_opcao_sem_nada_depois_nao_levanta(self):
        self.confere(("sudo -u", "sudo -u root", "env -u V"), ())


class AdaptadorDoPi(ComVault):
    def test_nao_tem_tabela_propria(self):
        """Toda tabela por prefixo que o módulo tem é o mesmo objeto do `comando.py` que ele carregou: usar o nome
        de lá, ou dar outro nome a ele, vale; uma cópia não."""
        do_comando = [v for v in vars(adaptador.comando).values() if isinstance(v, Mapping)]
        proprias = [nome for nome, v in vars(adaptador).items()
                    if isinstance(v, Mapping) and not nome.startswith("__") and set(v) & comando.PREFIXES
                    and not any(v is d for d in do_comando)]
        self.assertEqual(proprias, [])

    def test_nao_escreve_as_opcoes_dos_prefixos(self):
        """Pega a cópia que não esteja num nome do módulo: estas opções só existem nos prefixos, nunca nos outros
        comandos que o adaptador lê. Comentário e docstring não contam."""
        so_de_prefixo = {"--unset", "--argv0", "--adjustment", "--close-from", "--other-user", "--command-timeout"}
        textos = {n.value for n in ast.walk(ast.parse(ADAPTADOR.read_text(encoding="utf-8")))
                  if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        self.assertEqual(textos & so_de_prefixo, set())

    def test_segue_lendo_o_comando_depois_do_prefixo(self):
        for prefixo in PREFIXOS:
            with self.subTest(prefixo=prefixo):
                pedido = {"command": f"{prefixo} git push", "cwd": "/"}
                lidos = self.roda(ADAPTADOR, pedido, "comandos")["comandos"]
                self.assertIn(["git", "push"], [c["words"] for c in lidos])

    def test_as_travas_pelo_adaptador(self):
        for prefixo in PREFIXOS:
            for chave, comando_da_trava in (("barra", f"rm {self.task}"), ("pergunta", "chaves jellyfin"),
                                            (None, "ls -la")):
                with self.subTest(prefixo=prefixo, comando=comando_da_trava):
                    resposta = self.roda(ADAPTADOR, {"evento": "antes", "sessao": "s", "cwd": str(self.home),
                                                     "ferramenta": "bash",
                                                     "entrada": {"command": f"{prefixo} {comando_da_trava}"}})
                    self.assertEqual(list(resposta), [chave] if chave else [])


if __name__ == "__main__":
    unittest.main()
