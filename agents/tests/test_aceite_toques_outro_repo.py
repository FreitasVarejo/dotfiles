"""Testes de aceite da task `toques-da-sessao`, Q3: o Bash que escreve em outro repo.

Escritos antes do código, só a partir da spec, e congelados. Cada teste roda o comando de verdade
entre o `marca` e o `pos-bash` da `verificacao-no-stop`, com repos, HOME e runtime temporários, e o
cwd da conversa numa pasta que não é repo:

- conta o repo de cada pasta literal de um `cd`, um `git -C` ou um `git worktree add`, se ele optou;
- na worktree que o próprio Bash cria, tudo o que estiver sujo no fim é da conversa;
- só ler não cobra, repo que não optou não entra, e `cd $W` escapa sem erro; `$HOME` e `~` resolvem.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1]
VERIFICACAO = AGENTS / "travas" / "verificacao-no-stop"
PENDENCIAS = AGENTS / "skills" / "fechar" / "scripts" / "pendencias"
SESSION = "conversa-aceite"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.home = self.tmp / "home"
        self.dev = self.home / "dev"  # o cwd da conversa: não é repo
        self.dev.mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "CDPATH"}
        self.env.update(XDG_RUNTIME_DIR=str(self.tmp / "run"), HOME=str(self.home),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.outro = self.repo("outro")
        self.calls = 0

    def repo(self, name, optou=True):
        root = self.home / name
        (root / "docs" / "agents").mkdir(parents=True)
        (root / "sub").mkdir()
        for rel in ("a.txt", "b.txt", "sub/c.txt", "docs/agents/verificacao.md" if optou else "docs/x.md"):
            (root / rel).write_text("um\n")
        for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "base"]):
            subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                           capture_output=True, env=self.env)
        return root

    def run_script(self, *args, event=None):
        done = subprocess.run([sys.executable, "-I", str(VERIFICACAO), *args], input=json.dumps(event or {}),
                              capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def bash(self, command, cwd=None, pos=True, **variables):
        """Roda `command` como a ferramenta Bash; `variables` só o shell dele conhece, não a trava."""
        self.calls += 1
        cwd = str(cwd or self.dev)
        event = {"session_id": SESSION, "tool_use_id": "b%d" % self.calls, "cwd": cwd, "tool_name": "Bash",
                 "tool_input": {"command": command}}
        self.assertEqual(self.run_script("marca", event=event), "")
        done = subprocess.run(["bash", "-c", command], cwd=cwd, env={**self.env, **variables}, capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        if pos:
            self.assertEqual(self.run_script("pos-bash", event=event), "")

    def cobrados(self):
        """{raiz: quantos arquivos} do que o Stop cobra; confere que ele nomeia cada raiz, ou cala."""
        out = self.run_script(event={"session_id": SESSION, "stop_hook_active": False})
        lines = self.run_script("pendente", SESSION).splitlines()
        found = {root: int(n) for n, root in (l.split("\t") for l in lines)}
        reason = json.loads(out)["reason"] if out.strip() else ""
        self.assertEqual(bool(reason), bool(found))
        for root in found:
            self.assertIn(root, reason)
        return found


class PastaLiteral(Base):
    def assertCobraOutro(self, command, cwd=None):
        self.bash(command, cwd)
        self.assertEqual(self.cobrados(), {str(self.outro): 1}, command)
        self.run_script("carimba", str(self.outro))

    def test_cd(self):
        # Um teste por comando: o repo já tocado contaria sozinho no comando seguinte.
        self.assertCobraOutro("cd %s && echo x >> a.txt" % self.outro)

    def test_cd_relativo_ao_cwd(self):
        self.assertCobraOutro("cd ../outro && echo x >> a.txt")

    def test_cd_numa_subpasta_do_repo(self):
        self.assertCobraOutro("cd %s/sub && echo x >> c.txt" % self.outro)

    def test_cd_relativo_a_outro_cd(self):
        self.assertCobraOutro("cd .. && cd outro && echo x >> a.txt")

    def test_cd_num_subshell_depois_de_outro_comando(self):
        self.assertCobraOutro("true; (cd '%s' && echo x >> a.txt) | cat" % self.outro)

    def test_pasta_com_espaco_entre_aspas(self):
        root = self.repo("meu repo")
        self.bash('cd "%s" && echo x >> a.txt' % root)
        self.assertEqual(self.cobrados(), {str(root): 1})

    def test_git_c(self):
        self.assertCobraOutro("git -C %s rm -q a.txt" % self.outro)

    def test_git_c_relativo_e_depois_de_outra_opcao(self):
        self.assertCobraOutro("git -c core.pager=cat -C ../outro rm -q a.txt")

    def test_a_partir_de_um_repo_que_optou_contam_os_dois(self):
        aqui = self.repo("aqui")
        self.bash("echo x >> a.txt; cd %s && echo x >> a.txt" % self.outro, cwd=aqui)
        self.assertEqual(self.cobrados(), {str(aqui): 1, str(self.outro): 1})

    def test_dois_repos_no_mesmo_comando(self):
        mais = self.repo("mais")
        self.bash("cd %s && echo x >> a.txt; git -C %s rm -q a.txt b.txt" % (self.outro, mais))
        self.assertEqual(self.cobrados(), {str(self.outro): 1, str(mais): 2})

    def test_o_que_ja_estava_sujo_no_outro_repo_nao_e_da_conversa(self):
        (self.outro / "b.txt").write_text("de outra\n")
        self.bash("cd %s && echo x >> a.txt" % self.outro)
        self.assertEqual(self.cobrados(), {str(self.outro): 1})

    def test_bash_interrompido_e_cobrado_no_stop(self):
        self.bash("cd %s && echo x >> a.txt" % self.outro, pos=False)
        self.assertEqual(self.cobrados(), {str(self.outro): 1})


class HomeETil(Base):
    def check(self, command):
        self.bash(command)
        self.assertEqual(self.cobrados(), {str(self.outro): 1}, command)

    def test_cd_com_til(self):
        self.check("cd ~/outro && echo x >> a.txt")

    def test_cd_com_home(self):
        self.check("cd $HOME/outro && echo x >> a.txt")

    def test_cd_com_home_entre_aspas_e_chaves(self):
        self.check('cd "${HOME}/outro" && echo x >> a.txt')

    def test_git_c_com_til(self):
        self.check("git -C ~/outro rm -q a.txt")

    def test_git_c_com_home(self):
        self.check('git -C "$HOME/outro" rm -q a.txt')

    def test_worktree_add_com_til(self):
        self.bash("git -C ~/outro worktree add -q -b nova ~/wt && echo x >> ~/wt/a.txt")
        self.assertEqual(self.cobrados(), {str(self.home / "wt"): 1})


class WorktreeQueOBashCria(Base):
    def setUp(self):
        super().setUp()
        self.wt = self.home / "wt"

    def check(self, command, wt=None):
        """Suja dois arquivos na worktree; o repo de onde ela saiu fica limpo."""
        wt = wt or self.wt
        self.bash("%s && echo x >> %s/a.txt && echo x > %s/novo.txt" % (command, wt, wt))
        self.assertEqual(self.cobrados(), {str(wt): 2}, command)

    def test_depois_de_um_cd(self):
        self.check("cd %s && git worktree add -q %s" % (self.outro, self.wt))

    def test_com_git_c_e_caminho_relativo_a_ele(self):
        self.check("git -C ../outro worktree add -q ../wt")

    def test_com_branch_nova_e_ponto_de_partida(self):
        self.check("cd ~/outro && git worktree add -q -b nova %s HEAD" % self.wt)

    def test_com_a_branch_depois_do_caminho(self):
        self.check("cd ~/outro && git worktree add -q --detach ../wt HEAD")

    def test_a_partir_do_repo_do_cwd(self):
        self.bash("git worktree add -q ../wt && echo x >> ../wt/a.txt", cwd=self.outro)
        self.assertEqual(self.cobrados(), {str(self.wt): 1})

    def test_dentro_da_pasta_do_proprio_repo(self):
        wt = self.outro / "arvores" / "nova"
        self.bash("cd ~/outro && git worktree add -q arvores/nova && echo x >> arvores/nova/a.txt")
        self.assertEqual(self.cobrados().get(str(wt)), 1)

    def test_bash_interrompido_depois_de_criar(self):
        self.bash("cd ~/outro && git worktree add -q ../wt && echo x >> ../wt/a.txt", pos=False)
        self.assertEqual(self.cobrados(), {str(self.wt): 1})

    def test_worktree_limpa_nao_cobra(self):
        self.bash("cd ~/outro && git worktree add -q ../wt")
        self.assertEqual(self.cobrados(), {})

    def test_worktree_que_nao_chega_a_existir_nao_da_erro(self):
        self.bash("cd ~/outro && git worktree add -q ../wt ramo-que-nao-existe || true")
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.cobrados(), {})

    def test_worktree_de_repo_que_nao_optou_nao_entra(self):
        self.repo("alheio", optou=False)
        self.bash("cd ~/alheio && git worktree add -q ../wt && echo x >> ../wt/a.txt")
        self.assertEqual(self.cobrados(), {})


class OQueNaoCobra(Base):
    def test_so_ler_em_outro_repo_mesmo_com_sujeira_de_outra_conversa(self):
        (self.outro / "b.txt").write_text("de outra\n")
        self.bash("cd %s && cat a.txt b.txt && git status --short; git -C ~/outro log --oneline" % self.outro)
        self.assertEqual(self.cobrados(), {})

    def test_repo_que_nao_optou(self):
        root = self.repo("alheio", optou=False)
        self.bash("cd %s && echo x >> a.txt; git -C %s rm -q b.txt" % (root, root))
        self.assertEqual(self.cobrados(), {})
        # Nem aparece no relatório da `fechar` como repo desta conversa.
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for name in ("vault-vinculos", "vault-arquivaveis"):
            (bin_dir / name).write_text("#!/bin/sh\nexit 1\n")
            (bin_dir / name).chmod(0o755)
        env = {**self.env, "FECHAR_VAULT": str(self.tmp / "vault"),
               "PATH": str(bin_dir) + os.pathsep + self.env["PATH"]}
        out = subprocess.run([sys.executable, "-I", str(PENDENCIAS), "--sessao", SESSION, "--sem-rede"], cwd=self.dev,
                             env=env, capture_output=True, text=True, timeout=60, check=True).stdout
        self.assertIn("nenhum repo identificado", out)

    def test_variavel_nao_resolvida_escapa_sem_erro(self):
        for command in ("cd $W && echo x >> a.txt", 'cd "$W" && echo x >> a.txt', "cd ${W}/sub && echo x >> c.txt",
                        "git -C $W rm -q b.txt", 'cd "$(echo $W)" && echo x >> a.txt'):
            with self.subTest(command=command):
                self.bash(command, W=str(self.outro))
                self.assertEqual(self.cobrados(), {})

    def test_worktree_add_com_variavel_escapa_sem_erro(self):
        self.bash("git -C $R worktree add -q $W && echo x >> $W/a.txt", R=str(self.outro), W=str(self.home / "wt"))
        self.assertEqual(self.cobrados(), {})

    def test_a_variavel_nao_esconde_a_pasta_literal_ao_lado(self):
        self.bash("cd $W; cd %s && echo x >> a.txt" % self.outro, W=str(self.dev))
        self.assertEqual(self.cobrados(), {str(self.outro): 1})

    def test_texto_que_so_menciona_o_cd_nao_e_comando(self):
        # Quem suja o repo é outra conversa, enquanto o comando roda.
        for command in ("echo 'cd %s'", "cat <<'FIM'\ncd %s\nFIM", "true # cd %s"):
            with self.subTest(command=command):
                event = {"session_id": SESSION, "tool_use_id": "b1", "cwd": str(self.dev), "tool_name": "Bash",
                         "tool_input": {"command": command % self.outro}}
                self.run_script("marca", event=event)
                (self.outro / "a.txt").write_text("de outra, em %r\n" % command)
                self.run_script("pos-bash", event=event)
                self.assertEqual(self.cobrados(), {})

    def test_comando_torto_ou_pasta_que_nao_existe_nao_da_erro(self):
        for command in ("cd /pasta/que/nao/existe || true", "cd", "cd -", "git -C", "git worktree add",
                        "git worktree", "cd 'sem fechar", "", None):
            with self.subTest(command=command):
                event = {"session_id": SESSION, "tool_use_id": "b1", "cwd": str(self.dev), "tool_name": "Bash",
                         "tool_input": {"command": command}}
                self.run_script("marca", event=event)
                self.run_script("pos-bash", event=event)
                self.assertEqual(self.cobrados(), {})


if __name__ == "__main__":
    unittest.main()
