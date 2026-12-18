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


if __name__ == "__main__":
    unittest.main()
