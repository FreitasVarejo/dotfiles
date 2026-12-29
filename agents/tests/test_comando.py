"""Testes de `agents/travas/comando.py`, o leitor de comando que as travas dividem: cada comando
simples sai com as palavras (sem aspas, redirecionamento nem prefixos) e a pasta em que roda.
O arquivo entra por caminho (SourceFileLoader), como as travas o carregam."""

import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve().parents[1] / "travas" / "comando.py"


def load():
    loader = importlib.machinery.SourceFileLoader("comando", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("comando", loader))
    loader.exec_module(module)
    return module


comando = load()


class Leitor(unittest.TestCase):
    def words(self, command):
        # Só os comandos que têm palavra de comando: `X=1` ou `> f` sozinhos saem vazios.
        return [c.words for c in comando.simple_commands(command, "/") if c.words]

    def check(self, command, expected):
        self.assertEqual(self.words(command), expected, command)


class Separadores(Leitor):
    def test_um_comando_so(self):
        self.check("rm -rf a b", [["rm", "-rf", "a", "b"]])
        self.check("", [])
        self.check("   ", [])

    def test_ponto_e_virgula_e_e_comercial_e_pipe(self):
        self.check("a x; b y", [["a", "x"], ["b", "y"]])
        self.check("a && b || c", [["a"], ["b"], ["c"]])
        self.check("a | b |& c", [["a"], ["b"], ["c"]])
        self.check("a & b", [["a"], ["b"]])
        self.check("a x&&b y", [["a", "x"], ["b", "y"]])

    def test_varias_linhas(self):
        self.check("cd /tmp\nrm x\n\nls", [["cd", "/tmp"], ["rm", "x"], ["ls"]])

    def test_subshell_e_substituicao(self):
        self.check("echo $(chaves get x)", [["echo"], ["chaves", "get", "x"]])
        self.check("(cd x; ls)", [["cd", "x"], ["ls"]])
        self.check("diff <(a x) <(b y)", [["diff"], ["a", "x"], ["b", "y"]])
        self.check("X=$(cmd a) b", [["cmd", "a"], ["b"]])

    def test_crase(self):
        self.check("echo `chaves get x`", [["echo"], ["chaves", "get", "x"]])
        self.check("echo `a` `b`", [["echo"], ["a"], ["b"]])

    def test_separador_entre_aspas_nao_separa(self):
        self.check("echo 'a; b' \"c && d\"", [["echo", "a; b", "c && d"]])
        self.check("freitask set t --title 'a > b'", [["freitask", "set", "t", "--title", "a > b"]])

    def test_aspas_sem_fechar_o_trecho_quebrado_nao_rende_comando(self):
        self.check("echo \"abc", [])
        self.check("ls; echo 'abc", [["ls"]])


class Redirecionamento(Leitor):
    def test_no_fim(self):
        self.check("rm /tmp/x > /dev/null", [["rm", "/tmp/x"]])
        self.check("rm -f /tmp/x 2>&1", [["rm", "-f", "/tmp/x"]])
        self.check("ls 2>/dev/null", [["ls"]])
        self.check("ls >>log 2>&1", [["ls"]])
        self.check("ls &> out", [["ls"]])
        self.check("ls >&2", [["ls"]])
        self.check("ls >| out", [["ls"]])

    def test_no_comeco(self):
        self.check("2>/dev/null chaves get x", [["chaves", "get", "x"]])
        self.check(">/dev/null chaves get x", [["chaves", "get", "x"]])
        self.check("< in cat", [["cat"]])
        self.check("2>&1 chaves get x", [["chaves", "get", "x"]])

    def test_no_meio(self):
        self.check("rm > log -f x", [["rm", "-f", "x"]])

    def test_entrada_aqui_documento_e_aqui_texto(self):
        self.check("cat < in", [["cat"]])
        self.check("cat <<EOF", [["cat"]])
        self.check("cat <<< texto", [["cat"]])

    def test_nao_cola_comandos(self):
        self.check("a 2>&1; b x", [["a"], ["b", "x"]])
        self.check("a 2>&1 | tail", [["a"], ["tail"]])
        self.check("(a x)>f; b", [["a", "x"], ["b"]])
        self.check("a&&>f b", [["a"], ["b"]])

    def test_sinal_dentro_de_palavra_nao_e_redirecionamento(self):
        self.check("freitask new proj id-x 'Foo <bar>' 2>&1", [["freitask", "new", "proj", "id-x", "Foo <bar>"]])
        self.check("echo a>b", [["echo", "a"]])
        self.check("echo 'a>b'", [["echo", "a>b"]])

    def test_digito_logo_antes_do_redirecionamento_e_o_fd(self):
        self.check("echo 2 > f", [["echo"]])  # limite aceito: o shlex não diz se havia espaço
        self.check("echo 22 x", [["echo", "22", "x"]])

    def test_os_alvos_ficam_em_redirects(self):
        cmd = next(comando.simple_commands("sudo X=1 cat a < ~/in 2>/dev/null", "/"))
        self.assertEqual(cmd.words, ["cat", "a"])
        self.assertEqual(cmd.prefixes, ["sudo", "X=1"])
        self.assertEqual(cmd.redirects, ["~/in", "/dev/null"])
        self.assertEqual(cmd.all_words, ["sudo", "X=1", "cat", "a", "~/in", "/dev/null"])

    def test_alvo_sem_aspas_no_meio_do_caminho(self):
        cmd = next(comando.simple_commands("echo oi > ~/.config/\"claude\"/k", "/"))
        self.assertEqual(cmd.redirects, ["~/.config/claude/k"])

    def test_so_redirecionamento_rende_comando_sem_palavras(self):
        cmds = list(comando.simple_commands("> ~/f", "/"))
        self.assertEqual([(c.words, c.redirects) for c in cmds], [([], ["~/f"])])


class Prefixos(Leitor):
    def test_sudo_env_e_atribuicao(self):
        self.check("sudo rm x", [["rm", "x"]])
        self.check("env X=1 Y=2 rm x", [["rm", "x"]])
        self.check("X=1 rm x", [["rm", "x"]])
        self.check("nice -n 5 mv a b", [["mv", "a", "b"]])
        self.check("sudo env X=1 bash -c 'ls'", [["bash", "-c", "ls"]])
        self.check("/usr/bin/sudo rm x", [["rm", "x"]])

    def test_prefixo_sozinho(self):
        cmds = list(comando.simple_commands("X=1; sudo", "/"))
        self.assertEqual([(c.words, c.prefixes) for c in cmds], [([], ["X=1"]), ([], ["sudo"])])

    def test_a_substituicao_no_valor_da_opcao_nao_engole_o_programa(self):
        # Colada e sem aspas, sem o que a substituição põe a palavra é só `-u`.
        for command in ("sudo -u$(id -un) rm x", "sudo -Hu`id -un` rm x", "if sudo -u $(id -un) rm x; then :; fi",
                        "sudo -u $(id -un) -g $(id -gn) rm x", "$(true) sudo -u $(id -un) rm x"):
            with self.subTest(command=command):
                self.assertIn(["rm", "x"], self.words(command))

    def test_so_o_prefixo_do_comeco_sai(self):
        self.check("ls sudo X=1", [["ls", "sudo", "X=1"]])
        self.check("env X=chaves ls", [["ls"]])

    def test_cada_comando_tem_os_seus(self):
        cmds = list(comando.simple_commands("sudo a; X=1 b", "/"))
        self.assertEqual([c.prefixes for c in cmds], [["sudo"], ["X=1"]])


class Pasta(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        (self.home / "a" / "b").mkdir(parents=True)
        (self.home / "c").mkdir()

    def cwds(self, command, cwd=None):
        return [(c.words[0], c.cwd) for c in comando.simple_commands(command, cwd or str(self.home)) if c.words]

    def test_sem_cd_e_a_pasta_de_partida(self):
        self.assertEqual(self.cwds("ls"), [("ls", str(self.home))])

    def test_cd_acompanha_os_comandos_seguintes(self):
        a = str(self.home / "a")
        self.assertEqual(self.cwds("cd a && rm x"), [("cd", str(self.home)), ("rm", a)])
        self.assertEqual(self.cwds("cd a; ls; cd b; ls"),
                         [("cd", str(self.home)), ("ls", a), ("cd", a), ("ls", str(self.home / "a" / "b"))])

    def test_cd_absoluto_relativo_e_pelo_home(self):
        old = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old else os.environ.pop("HOME", None))
        self.assertEqual(self.cwds("cd ~/c\nrm x")[1], ("rm", str(self.home / "c")))
        self.assertEqual(self.cwds("cd $HOME/c && rm x")[1], ("rm", str(self.home / "c")))
        self.assertEqual(self.cwds(f"cd {self.home}/c && rm x", "/")[1], ("rm", str(self.home / "c")))
        self.assertEqual(self.cwds("cd && rm x", "/")[1], ("rm", str(self.home)))

    def test_cd_com_redirecionamento_e_prefixo(self):
        a = str(self.home / "a")
        self.assertEqual(self.cwds("cd a 2>/dev/null && rm x")[1], ("rm", a))
        self.assertEqual(self.cwds("sudo cd a; rm x")[1], ("rm", a))

    def test_cd_de_pasta_que_nao_existe_segue_o_texto(self):
        self.assertEqual(self.cwds("cd nao/existe && rm x")[1], ("rm", str(self.home / "nao" / "existe")))

    def test_o_proprio_cd_roda_na_pasta_de_antes(self):
        self.assertEqual(self.cwds("cd a")[0], ("cd", str(self.home)))


class OQueOShellNaoRoda(Leitor):
    def test_comentario(self):
        self.check("# rm a\nrm b # rm c\nrm d", [["rm", "b"], ["rm", "d"]])
        self.check("echo a#b; echo \\ #c; echo '# d' \\# e",
                   [["echo", "a#b"], ["echo", " #c"], ["echo", "# d", "#", "e"]])

    def test_heredoc_e_dado_salvo_o_que_um_shell_le(self):
        self.check("cat <<E\nit's\nrm a\nE\nrm b", [["cat"], ["rm", "b"]])
        self.check("bash <<E\n# nota\nrm a\nE", [["bash"], ["rm", "a"]])
        self.check("cat <<E\n$(rm a)\nE", [["cat"], ["rm", "a"]])
        self.check("cat <<'E'\n$(rm a)\nE", [["cat"]])

    def test_continuacao_de_linha(self):
        self.check("rm \\\n  a", [["rm", "a"]])


class Substituicao(Leitor):
    def test_entre_aspas_duplas_sai_como_comando(self):
        self.check('echo "a $(rm b) c" `d`', [["echo", "a $() c"], ["rm", "b"], ["d"]])

    def test_solta_some_e_entre_aspas_deixa_a_marca(self):
        self.check('rm a$(x)b $(y) "$(z)"', [["rm", "ab", "$()"], ["x"], ["y"], ["z"]])

    def test_na_pasta_do_comando_que_a_contem_e_o_cd_dela_nao_sai(self):
        cmds = comando.simple_commands("cd /a; echo $(cd /b; rm x) y; rm z", "/")
        self.assertEqual([(c.words[0], c.cwd) for c in cmds],
                         [("cd", "/"), ("echo", "/a"), ("cd", "/a"), ("rm", "/b"), ("rm", "/a")])


class PalavrasDoShell(Leitor):
    def test_saem_das_palavras(self):
        self.check("if a; then ! b; elif c; then { d; }; fi", [["a"], ["b"], ["c"], ["d"], ["}"], ["fi"]])
        self.check("for t in x; do sudo rm $t; done", [["for", "t", "in", "x"], ["rm", "$t"], ["done"]])
        self.check("function f { a; }; coproc N { b; }", [["a"], ["}"], ["b"], ["}"]])


class Torto(Leitor):
    def test_os_comandos_de_antes_saem_e_o_trecho_torto_nao(self):
        for torto in ("echo 'x", 'echo "x', "echo $(rm b", "echo `rm b", 'echo "$(rm b', "b $(", "# n\nb 'x",
                      "cat <<E\nit's\nE\nb 'x"):
            with self.subTest(torto=torto):
                words = self.words("rm a\n" + torto)
                self.assertEqual(words[0], ["rm", "a"])
                self.assertNotIn("b", [w[0] for w in words])
                self.assertNotIn(["rm", "b"], words)

    def test_o_motivo_diz_qual_sinal_ficou_aberto(self):
        casos = {
            "aspas simples (')": ["echo 'a", "echo $'a", 'echo "$(ls \'a', "echo `ls 'a", "bash <<E\nls 'a\nE"],
            'aspas duplas (")': ['echo "a', 'echo "$(git push"', "echo \"it's", "echo `ls \"a`"],
            "parêntese (()": ["echo $(ls", 'echo "$(ls)" $(ls', "echo $(echo ')'", "echo $((1+1)", "cat <<E\n$(ls\nE"],
            "crase (`)": ["echo `ls", 'echo "a" `ls', "echo $(echo `ls)"],
        }
        for sinal, comandos in casos.items():
            for command in comandos:
                with self.subTest(command=command):
                    with self.assertRaises(comando.Unreadable) as caught:
                        comando.clean(command, [])
                    self.assertEqual(str(caught.exception), sinal + " sem fechar")

    def test_o_heredoc_torto_nao_para_o_que_vem_depois(self):
        self.check("bash <<E\nrm a\necho 'x\nE\nrm b", [["bash"], ["rm", "a"], ["rm", "b"]])
        self.check("cat <<E\n$(\nE\nrm b", [["cat"], ["rm", "b"]])

    def test_aninhamento_fundo_nao_levanta(self):
        for fundo in ("$(" * 2000 + ")" * 2000, "$(" * 2000, "$((" * 2000):
            with self.subTest(fundo=fundo[:6]):
                self.assertEqual(self.words("rm a; echo " + fundo)[0], ["rm", "a"])

    def test_caractere_de_controle_nao_levanta_nem_esconde(self):
        self.check("echo \x029\x02 \x05; cd \x00; rm a",
                   [["echo", "\ufffd9\ufffd", "\ufffd"], ["cd", "\ufffd"], ["rm", "a"]])

    def test_quebra_de_linha_entre_aspas_fica_na_palavra(self):
        self.check("ssh h '# n\nchaves x'", [["ssh", "h", "# n\nchaves x"]])


if __name__ == "__main__":
    unittest.main()
