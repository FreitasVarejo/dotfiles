"""Aceite da task `ajustes-pequenos-do-ambiente`: cinco defeitos do ambiente.

Cada classe cobre um item do "Pronto quando". Tudo roda com HOME temporário e
sem rede: o `delta` e o `tmux` são falsos, o `setup.sh` roda numa cópia com
pacotes de brinquedo (nunca os hooks de verdade), e o yazi e o Neovim leem a
config desta árvore, não a instalada na máquina.

    python3 -I -m unittest discover -s tests
"""

import fcntl
import json
import os
import re
import select
import shutil
import struct
import subprocess
import tempfile
import termios
import time
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
YAZI = shutil.which("yazi")
NVIM = shutil.which("nvim")
STOW = shutil.which("stow")
# Folga larga de propósito: só existe para um processo travado não prender a
# suíte. Nenhum teste mede tempo.
LIMITE = 120


def sem_cor(texto):
    return re.sub(r"\x1b\[[0-9;]*m", "", texto)


def executavel(caminho, corpo):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(corpo)
    caminho.chmod(0o755)


class ComTmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ajustes-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.home.mkdir()

    def rodar(self, cmd, **env):
        """Roda `cmd` e devolve (código de saída, stdout+stderr sem cor)."""
        base = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}
        r = subprocess.run(
            [str(c) for c in cmd], env=base | env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=LIMITE,
        )
        return r.returncode, sem_cor(r.stdout)


class DeltaNoCheckDoGit(ComTmp):
    """`git/hooks/check.sh` exige o `delta` que o `git/config` manda usar."""

    INSTALADOR = "instalador-de-teste instale"

    def setUp(self):
        super().setUp()
        # Espelho de /usr/bin sem o delta: o resultado não muda quando a
        # máquina passar a ter o delta instalado.
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for prog in Path("/usr/bin").iterdir():
            if prog.name != "delta":
                (self.bin / prog.name).symlink_to(prog)
        self.gitconfig = self.tmp / "gitconfig"
        self.gitconfig.write_text("[user]\n\tname = Teste\n\temail = teste@example.com\n")

    def check(self):
        # O core.hooksPath vai por ambiente: num clone sem o portão ligado o
        # check sairia vermelho por outro motivo que não o delta.
        return self.rodar(
            ["bash", REPO / "git/hooks/check.sh"],
            PATH=str(self.bin), PM_INSTALL=self.INSTALADOR,
            GIT_CONFIG_GLOBAL=str(self.gitconfig), GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.hooksPath",
            GIT_CONFIG_VALUE_0=".githooks",
        )

    def test_sem_delta_sai_vermelho_e_cita_o_delta(self):
        rc, saida = self.check()
        self.assertIn("delta", saida)
        self.assertNotEqual(rc, 0, saida)

    def test_sem_delta_sugere_a_instalacao_no_padrao_dos_checks(self):
        _, saida = self.check()
        sugestoes = [
            linha for linha in saida.splitlines()
            if "Sugestão:" in linha and "delta" in linha
        ]
        self.assertTrue(sugestoes, f"sem linha 'Sugestão:' para o delta:\n{saida}")
        self.assertTrue(
            any(self.INSTALADOR in linha for linha in sugestoes),
            f"a sugestão não usa $PM_INSTALL: {sugestoes}",
        )

    def test_com_delta_sai_verde_e_nao_o_cita_como_falta(self):
        executavel(self.bin / "delta", "#!/bin/bash\nexec cat\n")
        rc, saida = self.check()
        self.assertEqual(rc, 0, saida)
        for linha in saida.splitlines():
            if "delta" in linha:
                self.assertNotRegex(linha, r"MISSING|WARN|OPTIONAL|ERROR|não encontrado|Sugestão")


class ConfigDoYazi(ComTmp):
    """O yazi lê a seção `[mgr]`; `[manager]` ele ignora sem avisar."""

    def toml(self, nome):
        return tomllib.loads((REPO / "yazi" / nome).read_text())

    def test_nenhum_toml_do_pacote_tem_a_secao_manager(self):
        arquivos = sorted((REPO / "yazi").rglob("*.toml"))
        self.assertTrue(arquivos)
        com_manager = [
            str(a.relative_to(REPO)) for a in arquivos
            if "manager" in tomllib.loads(a.read_text())
        ]
        self.assertEqual(com_manager, [])

    def test_ratio_ordenacao_e_atalhos_estao_na_secao_mgr(self):
        # Apagar a seção também tiraria o [manager]; o conteúdo tem de seguir lá.
        mgr = self.toml("yazi.toml").get("mgr", {})
        self.assertIn("ratio", mgr)
        self.assertIn("sort_by", mgr)
        atalhos = self.toml("keymap.toml").get("mgr", {}).get("prepend_keymap", [])
        teclas = [a["on"] if isinstance(a["on"], str) else "".join(a["on"]) for a in atalhos]
        self.assertIn("q", teclas)
        self.assertIn("Q", teclas)

    @unittest.skipUnless(YAZI, "yazi não instalado")
    def test_yazi_instalado_carrega_a_config_sem_erro(self):
        # Config inválida: o --debug imprime o erro, pede <Enter> e sai 1.
        rc, saida = self.rodar(
            [YAZI, "--debug"], YAZI_CONFIG_HOME=str(REPO / "yazi"), TERM="xterm-256color",
        )
        self.assertEqual(rc, 0, saida)
        self.assertNotIn("continue with preset settings", saida)
        for nome in ("yazi.toml", "keymap.toml", "theme.toml"):
            self.assertRegex(saida, re.escape(str(REPO / "yazi" / nome)) + r" \(\d+ chars\)")

    def sair_do_yazi_com(self, tecla):
        """Abre o yazi num pty, sai com `tecla` e diz se ele gravou o --cwd-file."""
        cwd_file = self.tmp / f"cwd-{ord(tecla)}"
        mestre, escravo = os.openpty()
        fcntl.ioctl(escravo, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        proc = subprocess.Popen(
            [YAZI, "--cwd-file", str(cwd_file), str(self.home)],
            stdin=escravo, stdout=escravo, stderr=escravo, start_new_session=True,
            env={
                "HOME": str(self.home), "PATH": "/usr/bin:/bin", "TERM": "xterm-256color",
                "YAZI_CONFIG_HOME": str(REPO / "yazi"),
            },
        )
        os.close(escravo)
        try:
            # A tecla é repetida até ele sair: não depende de quanto a
            # inicialização demora nem de a primeira se perder nela.
            prazo, desenhou, ultima = time.monotonic() + LIMITE, False, 0.0
            while proc.poll() is None:
                self.assertLess(time.monotonic(), prazo, f"o yazi não saiu com {tecla!r}")
                if select.select([mestre], [], [], 0.2)[0]:
                    try:
                        desenhou = bool(os.read(mestre, 65536)) or desenhou
                    except OSError:  # o yazi fechou o terminal
                        break
                if desenhou and time.monotonic() - ultima > 0.5:
                    os.write(mestre, tecla.encode())
                    ultima = time.monotonic()
            self.assertEqual(proc.wait(timeout=LIMITE), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(mestre)
        return cwd_file.exists()

    @unittest.skipUnless(YAZI, "yazi não instalado")
    def test_q_sai_sem_mudar_de_diretorio(self):
        self.assertFalse(self.sair_do_yazi_com("q"), "q gravou o --cwd-file")

    @unittest.skipUnless(YAZI, "yazi não instalado")
    def test_Q_sai_e_muda_para_o_diretorio_atual(self):
        self.assertTrue(self.sair_do_yazi_com("Q"), "Q não gravou o --cwd-file")


@unittest.skipUnless(STOW, "stow não instalado")
class SetupAcusaFalhaDoStow(ComTmp):
    """O `setup.sh` real, numa cópia da árvore com pacotes de brinquedo."""

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        shutil.copy2(REPO / "setup.sh", self.repo)
        shutil.copytree(REPO / "lib", self.repo / "lib")
        # Os nomes vêm do mapa do próprio script: pacote do mapa sem pasta
        # faria o stow falhar por outro motivo.
        mapa = re.search(r"^STOW_TARGETS=\((.*?)^\)", (REPO / "setup.sh").read_text(), re.S | re.M)
        self.assertTrue(mapa, "STOW_TARGETS não encontrado no setup.sh")
        self.pacotes = dict(re.findall(r'\[([\w-]+)\]="([^"]*)"', mapa.group(1)))
        for pacote in self.pacotes:
            self.escrever(self.repo / pacote / f"brinquedo-{pacote}")
            (self.repo / pacote / ".stow-local-ignore").write_text("hooks\n")
        self.escrever(self.repo / "yazi/flavors/sabor.yazi/README.md")
        self.escrever(self.repo / "yazi/flavors/sabor.yazi/flavor.toml")
        self.escrever(self.repo / "tmux/scripts/tarefa")

    @staticmethod
    def escrever(caminho, texto="x\n"):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(texto)

    def setup(self):
        return self.rodar(["bash", self.repo / "setup.sh"])

    def conferir_falha(self, pacote, caminho):
        rc, saida = self.setup()
        linhas = saida.splitlines()
        with self.subTest("mostra o erro do stow"):
            self.assertTrue(
                any("existing target" in li and caminho in li for li in linhas), saida,
            )
        with self.subTest("nomeia o pacote que falhou"):
            # Fora as linhas de andamento, que nomeiam todos, e as do stow.
            acusam = [
                li for li in linhas
                if not re.match(r"\[(INFO|OK)\]", li)
                and "existing target" not in li and "would cause conflicts" not in li
                and re.search(rf"(?<![\w/.-]){pacote}(?![\w/-])", li)
            ]
            self.assertTrue(acusam, saida)
            self.assertNotIn(f"Stowed {pacote}", saida)
        with self.subTest("não termina dizendo que deu certo"):
            self.assertNotIn("Deployment complete", saida)
        with self.subTest("sai diferente de 0"):
            self.assertNotEqual(rc, 0, saida)

    def test_readme_real_no_destino_do_yazi(self):
        # O caso reproduzido na task: o README.md não vai para o backup.
        real = self.home / ".config/yazi/flavors/sabor.yazi/README.md"
        self.escrever(real, "do dono\n")
        self.conferir_falha("yazi", "flavors/sabor.yazi/README.md")
        self.assertEqual(real.read_text(), "do dono\n")

    def test_arquivo_real_no_lugar_de_uma_pasta_do_pacote(self):
        self.escrever(self.home / ".config/tmux/scripts", "do dono\n")
        self.conferir_falha("tmux", "scripts")

    def test_sem_conflito_sai_0_e_linka_tudo(self):
        for vez in ("primeira", "segunda"):
            with self.subTest(vez=vez):
                rc, saida = self.setup()
                self.assertEqual(rc, 0, saida)
                self.assertNotIn("Failed", saida)
                for pacote, destino in self.pacotes.items():
                    if destino:
                        link = Path(destino.replace("$HOME", str(self.home))) / f"brinquedo-{pacote}"
                        self.assertEqual(link.resolve(), self.repo / pacote / f"brinquedo-{pacote}")


class HostsDoConfigLocal(ComTmp):
    """`t ssh` e o completar enxergam o arquivo que o `Include` traz."""

    # A forma do `ssh/.ssh/config` do repo e a relativa, que o ssh resolve em ~/.ssh.
    INCLUDES = ("~/.ssh/config.local", "config.local")

    def setUp(self):
        super().setUp()
        self.log = self.tmp / "tmux.log"
        executavel(self.tmp / "bin/tmux", '#!/bin/bash\necho "$*" >>"$LOG_TMUX"\n')
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh/config.local").write_text(
            "Host casa-local apelido-local\n    HostName 192.0.2.1\n\nHost curinga-*\n    User x\n"
        )

    def config(self, include):
        (self.home / ".ssh/config").write_text(
            f"Include {include}\n\nHost direto-no-config\n    HostName 192.0.2.2\n\n"
            "Host *\n    Compression no\n"
        )

    def shell(self, script):
        # Carrega o ~/.bashrc.d inteiro, como o .bashrc; o PATH volta a ser o
        # falso depois, para nenhum deles pôr outro tmux na frente.
        caminho = f"{self.tmp / 'bin'}:/usr/bin:/bin"
        return self.rodar(
            ["bash", "-c",
             'for rc in "$0"/*; do [[ -f "$rc" ]] && . "$rc"; done >/dev/null 2>&1\n'
             f'PATH="{caminho}"; hash -r\n{script}',
             REPO / "bash/.bashrc.d"],
            PATH=caminho, LOG_TMUX=str(self.log),
        )

    def t_ssh(self, host):
        self.log.write_text("")
        _, saida = self.shell(f"t ssh sessao {host}")
        self.assertIn(f"new-session -s sessao ssh -t {host}", self.log.read_text())
        return saida

    def completar(self, prefixo=""):
        _, saida = self.shell(
            f'COMP_WORDS=(t ssh sessao "{prefixo}"); COMP_CWORD=3; _t_completion\n'
            'printf "%s\\n" "${COMPREPLY[@]}"'
        )
        return set(saida.split())

    def test_host_so_do_config_local_nao_avisa(self):
        for include in self.INCLUDES:
            self.config(include)
            for host in ("casa-local", "apelido-local"):
                with self.subTest(include=include, host=host):
                    self.assertNotIn("not found", self.t_ssh(host))

    def test_host_do_proprio_config_segue_sem_aviso(self):
        self.config(self.INCLUDES[0])
        self.assertNotIn("not found", self.t_ssh("direto-no-config"))

    def test_host_que_nao_existe_segue_avisando(self):
        self.config(self.INCLUDES[0])
        self.assertIn("not found", self.t_ssh("nao-existe"))

    def test_completar_oferece_os_hosts_dos_dois_arquivos(self):
        for include in self.INCLUDES:
            with self.subTest(include=include):
                self.config(include)
                self.assertEqual(
                    self.completar(), {"casa-local", "apelido-local", "direto-no-config"},
                )

    def test_completar_filtra_pelo_que_ja_foi_digitado(self):
        self.config(self.INCLUDES[0])
        self.assertEqual(self.completar("casa"), {"casa-local"})


LUA = r"""
local arg_json = vim.json.decode(_G.arg[1])
local raiz = arg_json.nvim
vim.opt.runtimepath:prepend(raiz)
package.path = raiz .. "/lua/?.lua;" .. raiz .. "/lua/?/init.lua;" .. package.path

local avisos = {}
vim.notify = function(msg) table.insert(avisos, msg) end

-- Janela flutuante: em -l, mudar 'columns' não redimensiona a janela.
vim.api.nvim_open_win(0, true, { relative = "editor", row = 0, col = 0, width = 40, height = 20, style = "minimal" })
vim.wo.wrap = true
vim.api.nvim_buf_set_lines(0, 0, -1, false, arg_json.linhas)

-- Os mapas do LazyVim, que na config real já existem quando o cowboy() roda.
vim.keymap.set({ "n", "x" }, "j", "v:count == 0 ? 'gj' : 'j'", { expr = true, silent = true })
vim.keymap.set({ "n", "x" }, "k", "v:count == 0 ? 'gk' : 'k'", { expr = true, silent = true })
require("config.custom-mode.discipline").cowboy()
require("config.custom-mode.pairmode").enabled = arg_json.par

vim.api.nvim_win_set_cursor(0, arg_json.inicio)
local cursores = {}
for _, teclas in ipairs(arg_json.passos) do
  vim.api.nvim_feedkeys(teclas, "mx", false)
  table.insert(cursores, vim.api.nvim_win_get_cursor(0))
end
io.stdout:write("RESULTADO " .. vim.json.encode({
  largura = vim.api.nvim_win_get_width(0), cursores = cursores, avisos = avisos,
}) .. "\n")
"""


@unittest.skipUnless(NVIM, "nvim não instalado")
class LinhaDeTelaNoNeovim(ComTmp):
    """`discipline.lua` sozinho num Neovim limpo, numa janela de 40 colunas."""

    LONGA = "x" * 60  # duas linhas de tela
    AVISO = "Hold it Cowboy!"

    def nvim(self, passos, inicio, linhas, par=False):
        script = self.tmp / "cenario.lua"
        script.write_text(LUA)
        cenario = {
            "nvim": str(REPO / "nvim"), "linhas": linhas, "inicio": inicio,
            "passos": passos, "par": par,
        }
        rc, saida = self.rodar(
            [NVIM, "--clean", "-n", "--headless", "-u", "NONE", "-l", script, json.dumps(cenario)],
            TERM="xterm-256color",
        )
        achado = re.search(r"RESULTADO (.*)", saida)
        self.assertTrue(rc == 0 and achado, f"rc={rc}\n{saida}")
        dados = json.loads(achado.group(1))
        self.assertEqual(dados["largura"], 40)
        return dados

    def cursor(self, teclas, inicio, **kw):
        return self.nvim([teclas], inicio, [self.LONGA] * 6, **kw)["cursores"][-1]

    def test_j_desce_uma_linha_de_tela(self):
        self.assertEqual(self.cursor("j", [1, 0]), [1, 40])

    def test_k_sobe_uma_linha_de_tela(self):
        self.assertEqual(self.cursor("k", [1, 40]), [1, 0])

    def test_com_contagem_anda_por_linha_do_arquivo(self):
        self.assertEqual(self.cursor("3j", [1, 0]), [4, 0])
        self.assertEqual(self.cursor("3k", [5, 0]), [2, 0])

    def test_vale_tambem_com_o_pair_mode_ligado(self):
        self.assertEqual(self.cursor("j", [1, 0], par=True), [1, 40])
        self.assertEqual(self.cursor("k", [1, 40], par=True), [1, 0])
        self.assertEqual(self.cursor("3j", [1, 0], par=True), [4, 0])

    def test_aviso_do_cowboy_segue_na_decima_primeira_repeticao(self):
        curtas = ["linha"] * 30
        for tecla, inicio, parada in (("j", 1, 11), ("k", 30, 20)):
            with self.subTest(tecla=tecla):
                dados = self.nvim([tecla * 10, tecla], [inicio, 0], curtas)
                # Dez andam; a décima primeira avisa e não move.
                self.assertEqual(dados["cursores"], [[parada, 0], [parada, 0]])
                self.assertEqual(dados["avisos"], [self.AVISO])


if __name__ == "__main__":
    unittest.main()
