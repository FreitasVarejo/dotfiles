"""O `setup.sh` só instala o pacote `es-de` onde há a config do romm-es-de.

Roda o `setup.sh` real numa cópia da árvore, com HOME temporário e pacotes de
brinquedo (nunca os hooks de verdade). O `es-de` de brinquedo tem os mesmos caminhos
do pacote de verdade, com outro conteúdo.

    python3 -I -m unittest discover -s tests
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CONFIG = ".config/romm/romm-es-de.json"
LIMITE = 120


def escrever(caminho, texto="x\n"):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(texto)


def do_pacote():
    """Os arquivos do es-de que vão para o HOME, relativos ao pacote."""
    raiz = REPO / "es-de"
    achados = [a.relative_to(raiz) for a in raiz.rglob("*") if a.is_file()]
    return sorted(a for a in achados
                  if a.parts[0] not in ("hooks", "tests") and a.name != ".stow-local-ignore")


@unittest.skipUnless(shutil.which("stow"), "stow não instalado")
class SetupDoEsDe(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix="setup-es-de-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        self.home, self.repo = tmp / "home", tmp / "repo"
        self.home.mkdir()
        self.repo.mkdir()
        shutil.copy2(REPO / "setup.sh", self.repo)
        shutil.copytree(REPO / "lib", self.repo / "lib")
        mapa = re.search(r"^STOW_TARGETS=\((.*?)^\)", (REPO / "setup.sh").read_text(), re.S | re.M)
        for pacote in re.findall(r'\[([\w-]+)\]=', mapa.group(1)):
            escrever(self.repo / pacote / f"brinquedo-{pacote}")
            escrever(self.repo / pacote / ".stow-local-ignore", "hooks\n")
        self.arquivos = do_pacote()
        for rel in self.arquivos:
            escrever(self.repo / "es-de" / rel, "do repo\n")
        shutil.copy2(REPO / "es-de/.stow-local-ignore", self.repo / "es-de")
        escrever(self.repo / "es-de/hooks/romm-es-de.exemplo.json", "{}\n")
        escrever(self.repo / "es-de/tests/test_de_brinquedo.py")

    def setup(self):
        r = subprocess.run(
            ["bash", str(self.repo / "setup.sh")],
            env={"HOME": str(self.home), "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"},
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=LIMITE,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def instalado(self):
        """Um lançador que já funciona na máquina, em arquivos de verdade."""
        for rel in self.arquivos:
            escrever(self.home / rel, "o que funciona\n")

    def test_o_pacote_tem_o_que_se_espera(self):
        nomes = {a.name for a in self.arquivos}
        self.assertLessEqual({"romm-es-de", "jogo-tela-cheia", "es_systems.xml",
                              "es_find_rules.xml", "org.es_de.frontend.desktop"}, nomes)

    def test_sem_config_nada_do_es_de_e_tocado(self):
        self.instalado()
        saida = self.setup()
        self.assertNotIn("package: es-de", saida)
        self.assertNotIn("Stowed es-de", saida)
        for rel in self.arquivos:
            with self.subTest(arquivo=str(rel)):
                alvo = self.home / rel
                self.assertEqual(alvo.resolve(), alvo)  # nem ele nem um pai é link
                self.assertEqual(alvo.read_text(), "o que funciona\n")
        self.assertEqual(list(self.home.glob("dotfiles_backup_*")), [])

    def test_sem_config_e_sem_instalacao_nada_aparece(self):
        self.setup()
        for rel in self.arquivos:
            self.assertFalse((self.home / rel).exists(), rel)
        self.assertFalse((self.home / "ES-DE").exists())
        self.assertFalse((self.home / ".config/romm").exists())

    def conferir_links(self):
        for rel in self.arquivos:
            with self.subTest(arquivo=str(rel)):
                self.assertEqual((self.home / rel).resolve(), self.repo / "es-de" / rel)
        # o que a máquina grava nestas pastas não pode cair no repo
        for pasta in ("ES-DE", "ES-DE/custom_systems", ".config/romm", ".local/bin",
                      ".local/share/applications"):
            with self.subTest(pasta=pasta):
                alvo = self.home / pasta
                self.assertTrue(alvo.is_dir())
                self.assertEqual(alvo.resolve(), alvo)
        for fora in ("hooks", "tests"):
            self.assertFalse((self.home / fora).exists(), fora)

    def test_com_config_os_links_saem(self):
        escrever(self.home / CONFIG, "{}\n")
        for vez in ("primeira", "segunda"):
            with self.subTest(vez=vez):
                self.assertIn("Stowed es-de", self.setup())
                self.conferir_links()
        self.assertEqual((self.home / CONFIG).read_text(), "{}\n")
        self.assertEqual(list(self.home.glob("dotfiles_backup_*")), [])

    def test_com_config_o_instalado_vai_para_o_backup(self):
        escrever(self.home / CONFIG, "{}\n")
        self.instalado()
        self.setup()
        self.conferir_links()
        [backup] = self.home.glob("dotfiles_backup_*")
        for rel in self.arquivos:
            self.assertEqual((backup / rel).read_text(), "o que funciona\n", rel)


if __name__ == "__main__":
    unittest.main()
