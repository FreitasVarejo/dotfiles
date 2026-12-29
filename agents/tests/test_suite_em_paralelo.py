"""Testes de aceite do `agents/tests/paralelo`: o runner que roda uma suíte de
`unittest` em paralelo, um processo por classe, e responde como portão.

Nenhum teste chama o runner sobre `agents/tests` (ele mesmo roda este arquivo): cada
um monta uma suíte sintética num diretório temporário, `<tmp>/suite`, e passa `-s`
para ela. Os testes sintéticos deixam marcas em `<tmp>/marcas`, um arquivo por id de
teste com uma linha por execução: pid, `sys.flags.isolated` e cwd do processo."""

import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "agents" / "tests" / "paralelo"
ADAPTER = REPO / "docs" / "agents" / "verificacao.md"
TIMEOUT = 60

PRELUDIO = '''\
import os
import sys
import time
import unittest

MARCAS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "marcas")


def marca(caso):
    with open(os.path.join(MARCAS, caso.id()), "a") as f:
        f.write("%d %d %s\\n" % (os.getpid(), sys.flags.isolated, os.getcwd()))

'''

RAN = re.compile(r"^Ran (\d+) tests? in \d+(\.\d+)?s$")


def ultima_linha(texto):
    linhas = [l for l in texto.splitlines() if l.strip()]
    return linhas[-1] if linhas else ""


class Base(unittest.TestCase):
    """Monta a suíte sintética e chama o runner como subprocesso, da raiz do repo."""

    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), "o runner %s não existe" % SCRIPT)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(os.path.realpath(self.tmp.name))
        self.suite = self.raiz / "suite"
        self.marcas = self.raiz / "marcas"
        self.suite.mkdir()
        self.marcas.mkdir()

    def arquivo(self, nome, corpo, preludio=True):
        texto = (PRELUDIO if preludio else "") + textwrap.dedent(corpo)
        (self.suite / nome).write_text(texto)

    def rodar(self, *args, cwd=REPO):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], cwd=str(cwd),
                              capture_output=True, text=True, timeout=TIMEOUT)

    def rodar_suite(self, *args):
        return self.rodar("-s", str(self.suite), *args)

    def discover(self):
        """Roda o discover em série na mesma pasta, da raiz do repo; devolve o total."""
        r = subprocess.run([sys.executable, "-I", "-m", "unittest", "discover", "-s", str(self.suite)],
                           cwd=str(REPO), capture_output=True, text=True, timeout=TIMEOUT)
        m = re.search(r"^Ran (\d+) tests? in ", r.stderr, re.M)
        self.assertIsNotNone(m, "o discover de referência não disse quantos rodou:\n" + r.stderr)
        return int(m.group(1))

    def lidas(self):
        """id do teste -> lista de (pid, isolated, cwd), uma por execução."""
        out = {}
        for p in self.marcas.iterdir():
            out[p.name] = [tuple(l.split(" ", 2)) for l in p.read_text().splitlines()]
        return out

    def limpar_marcas(self):
        for p in self.marcas.iterdir():
            p.unlink()

    def total_rodado(self, r):
        linhas = [l for l in r.stdout.splitlines() if l.strip()]
        ran = [RAN.match(l) for l in linhas]
        ran = [m for m in ran if m]
        self.assertTrue(ran, "sem linha 'Ran N tests in Xs' no stdout:\n" + r.stdout)
        return int(ran[-1].group(1))

    def saida(self, r):
        return "stdout:\n%s\nstderr:\n%s" % (r.stdout, r.stderr)


class Uso(Base):
    """Seção Uso: --help, argumento ruim, -j ruim e -s que não é pasta."""

    def setUp(self):
        super().setUp()
        self.arquivo("test_um.py", '''
            class Um(unittest.TestCase):
                def test_marca(self):
                    marca(self)
        ''')

    def test_e_executavel_python(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK), "o runner não é executável")
        self.assertEqual(SCRIPT.read_text().splitlines()[0], "#!/usr/bin/env python3")

    def test_help_sai_0_sem_rodar_teste(self):
        r = self.rodar_suite("--help")
        self.assertEqual(r.returncode, 0, self.saida(r))
        self.assertTrue((r.stdout + r.stderr).strip(), "o --help não imprimiu o uso")
        self.assertEqual(self.lidas(), {})

    def assert_recusa(self, *args):
        r = self.rodar(*args)
        self.assertEqual(r.returncode, 2, self.saida(r))
        self.assertTrue(r.stderr.strip(), "sem mensagem em stderr:\n" + self.saida(r))
        self.assertEqual(self.lidas(), {}, "rodou teste mesmo recusando os argumentos")

    def test_argumento_desconhecido_sai_2(self):
        self.assert_recusa("-s", str(self.suite), "--nao-existe")

    def test_j_zero_sai_2(self):
        self.assert_recusa("-s", str(self.suite), "-j", "0")

    def test_j_negativo_sai_2(self):
        self.assert_recusa("-s", str(self.suite), "-j", "-3")

    def test_j_nao_inteiro_sai_2(self):
        self.assert_recusa("-s", str(self.suite), "-j", "dois")

    def test_s_inexistente_sai_2(self):
        self.assert_recusa("-s", str(self.raiz / "nao-existe"))

    def test_s_que_e_arquivo_sai_2(self):
        self.assert_recusa("-s", str(self.suite / "test_um.py"))


class C1MesmoConjunto(Base):
    """C1: o runner roda o mesmo conjunto que o `discover` na mesma pasta."""

    def setUp(self):
        super().setUp()
        # Duas classes `Mesma` em arquivos diferentes.
        self.arquivo("test_a.py", '''
            class Mesma(unittest.TestCase):
                def test_um(self):
                    marca(self)

                def test_dois(self):
                    marca(self)
        ''')
        self.arquivo("test_b.py", '''
            class Mesma(unittest.TestCase):
                def test_um(self):
                    marca(self)
        ''')
        # Classe de teste que herda de outra: os herdados rodam também na filha.
        self.arquivo("test_heranca.py", '''
            class Mae(unittest.TestCase):
                def test_da_mae(self):
                    marca(self)


            class Filha(Mae):
                def test_da_filha(self):
                    marca(self)
        ''')
        # Classe base sem método test_*.
        self.arquivo("test_base_vazia.py", '''
            class SemTeste(unittest.TestCase):
                def ajuda(self):
                    return 1


            class UsaABase(SemTeste):
                def test_usa(self):
                    self.assertEqual(self.ajuda(), 1)
                    marca(self)
        ''')
        # Um arquivo que não casa com test*.py fica de fora nos dois.
        self.arquivo("ajudante.py", '''
            class NaoEhSuite(unittest.TestCase):
                def test_nao_roda(self):
                    marca(self)
        ''')

    def test_total_igual_ao_discover(self):
        esperado = self.discover()
        self.assertEqual(esperado, 7)  # sanidade da suíte sintética
        r = self.rodar_suite()
        self.assertEqual(r.returncode, 0, self.saida(r))
        self.assertEqual(self.total_rodado(r), esperado, self.saida(r))

    def test_mesmos_testes_rodados_que_o_discover(self):
        self.discover()
        do_discover = Counter({k: len(v) for k, v in self.lidas().items()})
        self.limpar_marcas()
        r = self.rodar_suite()
        self.assertEqual(r.returncode, 0, self.saida(r))
        do_runner = Counter({k: len(v) for k, v in self.lidas().items()})
        self.assertEqual(do_runner, do_discover)
        self.assertIn("test_heranca.Filha.test_da_mae", do_runner)
        self.assertIn("test_a.Mesma.test_um", do_runner)
        self.assertIn("test_b.Mesma.test_um", do_runner)


class C2IsolamentoPorClasse(Base):
    """C2: cada classe roda num processo próprio do Python, iniciado com -I; uma
    classe que derruba o processo é falha dela e não impede as outras."""

    def test_cada_classe_em_processo_proprio_com_I(self):
        self.arquivo("test_mesmo_arquivo.py", '''
            class Primeira(unittest.TestCase):
                def test_x(self):
                    marca(self)

                def test_y(self):
                    marca(self)


            class Segunda(unittest.TestCase):
                def test_x(self):
                    marca(self)
        ''')
        self.arquivo("test_outro.py", '''
            class Terceira(unittest.TestCase):
                def test_x(self):
                    marca(self)
        ''')
        r = self.rodar_suite("-j", "1")
        self.assertEqual(r.returncode, 0, self.saida(r))
        m = self.lidas()
        pid = {k: v[0][0] for k, v in m.items()}
        por_classe = {}
        for k, p in pid.items():
            por_classe.setdefault(k.rsplit(".", 1)[0], set()).add(p)
        self.assertEqual(set(por_classe), {"test_mesmo_arquivo.Primeira", "test_mesmo_arquivo.Segunda",
                                           "test_outro.Terceira"})
        # Um processo por classe: os testes da mesma classe dividem o pid...
        for classe, pids in por_classe.items():
            self.assertEqual(len(pids), 1, "%s rodou em mais de um processo" % classe)
        # ...e classes diferentes, mesmo no mesmo arquivo, não.
        self.assertEqual(len({next(iter(p)) for p in por_classe.values()}), 3)
        for k, v in m.items():
            self.assertEqual(v[0][1], "1", "%s não rodou num Python com -I" % k)

    def test_os_exit_derruba_so_a_propria_classe(self):
        self.arquivo("test_derruba.py", '''
            class Derruba(unittest.TestCase):
                def test_sai(self):
                    os._exit(3)


            class VizinhaNoArquivo(unittest.TestCase):
                def test_ok(self):
                    marca(self)
        ''')
        self.arquivo("test_sobrevive.py", '''
            class Sobrevive(unittest.TestCase):
                def test_ok(self):
                    marca(self)

                def test_ok_2(self):
                    marca(self)
        ''')
        r = self.rodar_suite("-j", "1")
        self.assertEqual(r.returncode, 1, self.saida(r))
        self.assertTrue(ultima_linha(r.stdout).startswith("FAILED"), self.saida(r))
        self.assertEqual(set(self.lidas()), {"test_derruba.VizinhaNoArquivo.test_ok",
                                             "test_sobrevive.Sobrevive.test_ok",
                                             "test_sobrevive.Sobrevive.test_ok_2"})
        self.assertGreaterEqual(self.total_rodado(r), 3, self.saida(r))

    def test_sys_exit_no_import_nao_impede_as_outras(self):
        self.arquivo("test_sai_no_import.py", '''
            sys.exit(5)


            class NuncaChega(unittest.TestCase):
                def test_x(self):
                    marca(self)
        ''')
        self.arquivo("test_sobrevive.py", '''
            class Sobrevive(unittest.TestCase):
                def test_ok(self):
                    marca(self)

                def test_ok_2(self):
                    marca(self)
        ''')
        r = self.rodar_suite("-j", "1")
        self.assertEqual(r.returncode, 1, self.saida(r))
        self.assertTrue(ultima_linha(r.stdout).startswith("FAILED"), self.saida(r))
        self.assertIn("test_sai_no_import", r.stdout + r.stderr)
        self.assertEqual(set(self.lidas()), {"test_sobrevive.Sobrevive.test_ok",
                                             "test_sobrevive.Sobrevive.test_ok_2"})
        self.assertGreaterEqual(self.total_rodado(r), 2, self.saida(r))


class C3VerdeSaiZero(Base):
    """C3: tudo passando sai 0 e o stdout termina com `Ran N tests in Xs` e `OK`."""

    def test_tudo_verde(self):
        self.arquivo("test_verde.py", '''
            class Uma(unittest.TestCase):
                def test_1(self):
                    pass

                def test_2(self):
                    pass


            class Outra(unittest.TestCase):
                def test_3(self):
                    pass
        ''')
        self.arquivo("test_verde_2.py", '''
            class Mais(unittest.TestCase):
                def test_4(self):
                    pass

                def test_5(self):
                    pass
        ''')
        r = self.rodar_suite()
        self.assertEqual(r.returncode, 0, self.saida(r))
        fim = r.stdout.rstrip().splitlines()[-2:]
        self.assertEqual(len(fim), 2, self.saida(r))
        m = RAN.match(fim[0])
        self.assertIsNotNone(m, self.saida(r))
        self.assertEqual(int(m.group(1)), 5)
        self.assertEqual(fim[1], "OK")


class C4FalhaSaiUm(Base):
    """C4: falha ou erro saem 1, com a saída inteira da classe que falhou; a última
    linha do stdout começa com FAILED; as classes verdes não despejam a saída."""

    def setUp(self):
        super().setUp()
        self.arquivo("test_verdes.py", '''
            class Verde(unittest.TestCase):
                def test_passa(self):
                    print("SAIDA-DA-CLASSE-VERDE")
                    sys.stderr.write("ERRO-DA-CLASSE-VERDE\\n")
        ''')

    def assert_falhou(self, r, *trechos):
        self.assertEqual(r.returncode, 1, self.saida(r))
        tudo = r.stdout + r.stderr
        for t in trechos:
            self.assertIn(t, tudo)
        self.assertIn("Traceback", tudo)
        self.assertTrue(ultima_linha(r.stdout).startswith("FAILED"), self.saida(r))
        self.assertNotIn("SAIDA-DA-CLASSE-VERDE", tudo)
        self.assertNotIn("ERRO-DA-CLASSE-VERDE", tudo)

    def test_falha_de_assert(self):
        self.arquivo("test_vermelho.py", '''
            class Vermelha(unittest.TestCase):
                def test_quebra_de_proposito(self):
                    print("SAIDA-DA-CLASSE-VERMELHA")
                    self.assertEqual(1, 2, "MENSAGEM-DA-FALHA")

                def test_esta_passa(self):
                    pass
        ''')
        r = self.rodar_suite()
        self.assert_falhou(r, "test_quebra_de_proposito", "MENSAGEM-DA-FALHA", "SAIDA-DA-CLASSE-VERMELHA")

    def test_erro_de_excecao(self):
        self.arquivo("test_erro.py", '''
            class ComErro(unittest.TestCase):
                def test_levanta(self):
                    raise RuntimeError("EXCECAO-DE-PROPOSITO")
        ''')
        r = self.rodar_suite()
        self.assert_falhou(r, "test_levanta", "EXCECAO-DE-PROPOSITO")


class C5ErroDeImport(Base):
    """C5: arquivo test_*.py que não importa sai 1 e o nome dele aparece."""

    def setUp(self):
        super().setUp()
        self.arquivo("test_bom.py", '''
            class Bom(unittest.TestCase):
                def test_ok(self):
                    marca(self)
        ''')

    def test_erro_de_sintaxe(self):
        self.arquivo("test_sintaxe_quebrada.py", "def nada(:\n    pass\n", preludio=False)
        r = self.rodar_suite()
        self.assertEqual(r.returncode, 1, self.saida(r))
        self.assertIn("test_sintaxe_quebrada", r.stdout + r.stderr)

    def test_import_error(self):
        self.arquivo("test_import_quebrado.py", '''
            import modulo_que_nao_existe_em_lugar_nenhum


            class X(unittest.TestCase):
                def test_x(self):
                    pass
        ''')
        r = self.rodar_suite()
        self.assertEqual(r.returncode, 1, self.saida(r))
        self.assertIn("test_import_quebrado", r.stdout + r.stderr)


class C6SuiteVazia(Base):
    """C6: pasta sem nenhum teste sai diferente de 0 e diz que não achou teste."""

    NENHUM = re.compile(r"nenhum teste|no tests", re.I)

    def assert_vazia(self, r):
        self.assertNotEqual(r.returncode, 0, self.saida(r))
        self.assertRegex(r.stdout + r.stderr, self.NENHUM)

    def test_pasta_vazia(self):
        self.assert_vazia(self.rodar_suite())

    def test_arquivos_sem_metodo_de_teste(self):
        self.arquivo("test_sem_nada.py", '''
            def test_funcao_solta():
                pass


            class SoAjuda(unittest.TestCase):
                def ajuda(self):
                    pass
        ''')
        self.assertEqual(self.discover(), 0)  # sanidade
        self.assert_vazia(self.rodar_suite())


class C7ParaleloDeVerdade(Base):
    """C7: com -j 4, quatro classes ficam vivas ao mesmo tempo: cada uma avisa que está
    viva e espera ver as outras três, sem medir o tempo do runner. Com -j 1,
    quatro classes de 1 s levam mais de 3,5 s."""

    # Só faz o caso vermelho terminar, não mede desempenho. Quem estoura o teto avisa, e
    # as classes seguintes falham na hora: em série os tetos não se somam, e o runner
    # acaba com folga dentro do TIMEOUT.
    TETO = 30

    def setUp(self):
        super().setUp()
        for i in range(4):
            self.arquivo("test_dorme_%d.py" % i, '''
                class Dorme%d(unittest.TestCase):
                    def test_dorme(self):
                        time.sleep(1)
            ''' % i)

    def cronometrar(self, j):
        t0 = time.monotonic()
        r = self.rodar_suite("-j", j)
        parede = time.monotonic() - t0
        self.assertEqual(r.returncode, 0, self.saida(r))
        self.assertEqual(self.total_rodado(r), 4, self.saida(r))
        return parede

    def test_j4_em_paralelo(self):
        for p in self.suite.iterdir():  # as que dormem são do test_j1_em_serie
            p.unlink()
        for i in range(4):
            self.arquivo("test_viva_%d.py" % i, '''
                class Viva%d(unittest.TestCase):
                    def test_ve_as_outras(self):
                        marca(self)
                        desistiu = os.path.join(os.path.dirname(MARCAS), "desistiu")
                        fim = time.monotonic() + %d
                        while len(os.listdir(MARCAS)) < 4:
                            if os.path.exists(desistiu) or time.monotonic() > fim:
                                open(desistiu, "w").close()
                                self.fail("as quatro classes nao ficaram vivas ao mesmo tempo; "
                                          "ate aqui so comecaram: " + ", ".join(sorted(os.listdir(MARCAS))))
                            time.sleep(0.05)
            ''' % (i, self.TETO))
        r = self.rodar_suite("-j", "4")
        self.assertEqual(r.returncode, 0, self.saida(r))
        self.assertEqual(self.total_rodado(r), 4, self.saida(r))

    def test_j1_em_serie(self):
        self.assertGreater(self.cronometrar("1"), 3.5)


class C8PuladosContam(Base):
    """C8: teste pulado conta como rodado e não faz a saída ser 1."""

    def test_pulados(self):
        self.arquivo("test_pula.py", '''
            class Algumas(unittest.TestCase):
                def test_passa(self):
                    pass

                def test_pula_por_dentro(self):
                    self.skipTest("de proposito")

                @unittest.skip("de proposito")
                def test_pula_decorado(self):
                    pass


            @unittest.skip("a classe toda")
            class Inteira(unittest.TestCase):
                def test_a(self):
                    pass

                def test_b(self):
                    pass
        ''')
        esperado = self.discover()
        self.assertEqual(esperado, 5)  # sanidade
        r = self.rodar_suite()
        self.assertEqual(r.returncode, 0, self.saida(r))
        fim = r.stdout.rstrip().splitlines()[-2:]
        self.assertEqual(len(fim), 2, self.saida(r))
        m = RAN.match(fim[0])
        self.assertIsNotNone(m, self.saida(r))
        self.assertEqual(int(m.group(1)), esperado)
        self.assertRegex(fim[1], r"^OK( \(skipped=4\))?$")


class C9CwdDoProcesso(Base):
    """C9: chamado da raiz do repo, o cwd de cada processo é a raiz do repo, igual ao
    do discover, e não a pasta -s."""

    def test_cwd_e_a_raiz_do_repo(self):
        for i in range(2):
            self.arquivo("test_cwd_%d.py" % i, '''
                class Onde%d(unittest.TestCase):
                    def test_cwd(self):
                        marca(self)
            ''' % i)
        self.discover()
        do_discover = {v[0][2] for v in self.lidas().values()}
        self.assertEqual(do_discover, {str(REPO)})  # sanidade
        self.limpar_marcas()
        r = self.rodar_suite()
        self.assertEqual(r.returncode, 0, self.saida(r))
        m = self.lidas()
        self.assertEqual(len(m), 2, self.saida(r))
        self.assertEqual({v[0][2] for v in m.values()}, {str(REPO)})


class C10Portao(unittest.TestCase):
    """C10: a linha `agents/**` do bloco `portoes` chama o runner, não o discover."""

    def test_linha_do_portao(self):
        texto = ADAPTER.read_text()
        bloco = re.search(r"^```portoes\n(.*?)^```", texto, re.M | re.S)
        self.assertIsNotNone(bloco, "sem bloco portoes em %s" % ADAPTER)
        linhas = [re.split(r"\s{2,}", l.strip(), maxsplit=1) for l in bloco.group(1).splitlines() if l.strip()]
        comandos = [l[1] for l in linhas if l[0] == "agents/**" and len(l) == 2]
        self.assertEqual(len(comandos), 1, bloco.group(1))
        cmd = comandos[0].strip()
        self.assertTrue(re.match(r"^python3 -I agents/tests/paralelo(\s|$)", cmd), cmd)
        self.assertNotIn("discover", cmd)


if __name__ == "__main__":
    unittest.main()
