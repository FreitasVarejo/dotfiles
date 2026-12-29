"""Aceite da task `portoes-com-verde-falso`: três portões que davam verde sem olhar o
arquivo que mudou (os scripts testados em `agents/tests`, o tmux e o nvim).

Tudo roda numa cópia da árvore versionada, num repo git temporário, com HOME temporário.

- `Alcance`: na cópia, cada arquivo de teste vira um dublê que só deixa uma marca com o
  próprio nome, e o `portoes` de verdade roda os comandos de verdade do
  `docs/agents/verificacao.md`. "O portão alcança test_x.py" é "a marca de test_x.py
  apareceu", seja qual for o comando que o escolheu.
- `Tmux` e `Nvim`: planta um defeito na cópia e roda o `./precommit.sh` dela. As etapas
  que não estão em prova são dublês no PATH, para o vermelho só poder vir da que está.
  O nvim carrega o `nvim/` da cópia com um lazy.nvim de mentira no HOME temporário: sem
  plugin instalado, sem rede e sem tocar no `~/.config` nem no `~/.local` do dono.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PORTOES = REPO / "agents" / "skills" / "verificar" / "scripts" / "portoes"
TIMEOUT = 600  # só para não pendurar; a máquina roda outras suítes ao mesmo tempo

LOGO = "bash/.local/bin/logo"
VINCULOS = "vault/.local/bin/vault-vinculos"
ARQUIVAVEIS = "vault/.local/bin/vault-arquivaveis"
TESTES_DO_LOGO = {"test_logo_comando.py", "test_logo_endurecimento.py", "test_logo_limpeza.py",
                  "test_logo_site.py", "test_diagrama_logo.py"}
# Medido em 29/12 com cada script trocado por um que só falha: o `vault-vinculos` quebrado derruba o
# `test_pendencias`; o `test_lote` usa um falso, e nenhum dos dois exercita o `vault-arquivaveis`.
TESTES_DO_VAULT_EM_AGENTS = {"test_pendencias.py"}

DUBLE_PY = '''\
import os
import unittest


class Duble(unittest.TestCase):
    def test_marca(self):
        open(os.path.join(%(marcas)r, %(nome)r), "a").close()
        self.assertNotIn(%(nome)r, %(vermelhos)r)


if __name__ == "__main__":
    unittest.main()
'''

ERRO_TMUX = "\nbind x {\n"  # chave que não fecha: `source-file -n` responde "syntax error"
ERRO_NVIM = '\nerror("DEFEITO-PLANTADO")\n'  # sintaxe válida: o luac passa, só carregar mostra
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def versionados():
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         cwd=REPO, env=sem_git(), check=True, capture_output=True, text=True).stdout
    return sorted({f for f in out.split("\0") if f and os.path.lexists(REPO / f)})


def sem_git():
    """O ambiente sem o que um hook do git, um tmux ou o XDG do dono poria no caminho."""
    return {k: v for k, v in os.environ.items()
            if not k.startswith(("GIT_", "XDG_", "TMUX", "NVIM", "VIM"))}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.arvore = self.base / "arvore"
        self.home = self.base / "home"
        self.bin = self.base / "bin"
        self.tmux_tmp = self.base / "t"
        run = self.base / "run"
        for d in (self.arvore, self.home, self.bin, self.tmux_tmp, run):
            d.mkdir(mode=0o700)
        self.env = {**sem_git(),
                    "HOME": str(self.home),
                    "PATH": "%s:%s" % (self.bin, os.environ["PATH"]),
                    "XDG_RUNTIME_DIR": str(run),
                    "TMUX_TMPDIR": str(self.tmux_tmp),
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CEILING_DIRECTORIES": str(self.base),
                    "GIT_ALLOW_PROTOCOL": "file"}  # nada de clone pela rede
        for rel in versionados():
            destino = self.arvore / rel
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / rel, destino, follow_symlinks=False)

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                       cwd=self.arvore, env=self.env, check=True, capture_output=True, text=True)

    def commit(self):
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")

    def duble(self, nome):
        """Um comando no PATH que não faz nada e sai 0, no lugar da etapa que não está em prova."""
        alvo = self.bin / nome
        alvo.write_text("#!/bin/sh\nexit 0\n")
        alvo.chmod(0o755)

    def acrescenta(self, rel, texto, raiz=None):
        with open((raiz or self.arvore) / rel, "a", encoding="utf-8") as f:
            f.write(texto)

    def precommit(self, raiz=None):
        raiz = raiz or self.arvore
        r = subprocess.run(["./precommit.sh"], cwd=raiz, env=self.env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace", timeout=TIMEOUT)
        self.saida = ANSI.sub("", r.stdout + r.stderr)
        return r.returncode

    def assert_vermelho(self, rc, motivo):
        self.assertNotEqual(rc, 0, "o precommit deu verde com %s:\n%s" % (motivo, self.saida))

    def assert_verde(self, rc, motivo):
        self.assertEqual(rc, 0, "o precommit deu vermelho com %s:\n%s" % (motivo, self.saida))


class Alcance(Base):
    """Mudar só um script roda os testes dele, onde quer que morem."""

    def setUp(self):
        super().setUp()
        self.marcas = self.base / "marcas"
        self.marcas.mkdir()

    def monta(self, vermelhos=()):
        """Troca os testes da cópia por dublês e o precommit por um que passa; comita."""
        nomes = set()
        for p in self.arvore.rglob("*"):
            if "tests" not in p.relative_to(self.arvore).parts[:-1] or not p.is_file():
                continue
            if p.name.startswith("test_") and p.suffix == ".py":
                p.write_text(DUBLE_PY % {"marcas": str(self.marcas), "nome": p.name,
                                         "vermelhos": tuple(vermelhos)})
            elif p.name == "vault-vinculos.sh":
                p.write_text("#!/bin/bash\n: >'%s/%s'\n" % (self.marcas, p.name))
            else:
                continue
            nomes.add(p.name)
        (self.arvore / "precommit.sh").write_text("#!/bin/bash\nexit 0\n")
        self.commit()
        return nomes

    def portoes(self, mudado):
        self.acrescenta(mudado, "\n# mudou\n")
        r = subprocess.run([sys.executable, "-I", str(PORTOES), str(self.arvore)], cwd=self.base, env=self.env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
        self.saida = r.stdout + r.stderr
        self.assertIn("Mudou (1): %s\n" % mudado, self.saida)
        return r.returncode

    def assert_alcanca(self, mudado, testes):
        existem = self.monta()
        self.assertLessEqual(testes, existem, "teste do contrato que não existe na árvore")
        rc = self.portoes(mudado)
        faltam = testes - {p.name for p in self.marcas.iterdir()}
        self.assertFalse(faltam, "mudar só %s não rodou %s:\n%s" % (mudado, sorted(faltam), self.saida))
        self.assertEqual(rc, 0, self.saida)

    def test_mudar_o_logo_roda_os_testes_do_logo(self):
        self.assert_alcanca(LOGO, TESTES_DO_LOGO)

    def test_mudar_o_vault_vinculos_roda_os_testes_dele(self):
        self.assert_alcanca(VINCULOS, TESTES_DO_VAULT_EM_AGENTS | {"vault-vinculos.sh"})

    def test_mudar_o_vault_arquivaveis_roda_os_testes_dele(self):
        self.assert_alcanca(ARQUIVAVEIS, {"test_vault_arquivaveis.py"})

    def test_teste_do_logo_vermelho_deixa_o_portao_vermelho(self):
        self.monta(vermelhos=["test_logo_limpeza.py"])
        self.assertEqual(self.portoes(LOGO), 1, self.saida)


class Tmux(Base):
    """Erro de sintaxe em qualquer config do pacote `tmux` deixa o precommit vermelho, com o nome."""

    def setUp(self):
        super().setUp()
        if not shutil.which("tmux"):
            self.skipTest("sem tmux: o precommit pula a etapa")
        for nome in ("shellcheck", "luac", "nvim"):
            self.duble(nome)
        self.addCleanup(self.derruba_servidores)

    def derruba_servidores(self):
        for sock in self.tmux_tmp.glob("tmux-*/*"):
            subprocess.run(["tmux", "-S", str(sock), "kill-server"], env=self.env, capture_output=True)

    def assert_acusa(self, rel):
        rc = self.precommit()
        self.assert_vermelho(rc, "erro de sintaxe em %s" % rel)
        nome = Path(rel).name
        acusam = [l for l in self.saida.splitlines() if nome in l and "[OK]" not in l]
        self.assertTrue(acusam, "vermelho sem o nome de %s:\n%s" % (rel, self.saida))

    def test_erro_em_cada_config_versionada(self):
        confs = [f for f in versionados() if f.startswith("tmux/") and f.endswith(".conf")]
        self.assertLessEqual({"tmux/tmux.conf", "tmux/bindings.conf", "tmux/statusline.conf"}, set(confs))
        self.commit()
        for rel in confs:
            with self.subTest(rel):
                alvo = self.arvore / rel
                original = alvo.read_bytes()
                self.acrescenta(rel, ERRO_TMUX)
                try:
                    self.assert_acusa(rel)
                finally:
                    alvo.write_bytes(original)

    def test_erro_em_config_nova_ainda_nao_versionada(self):
        self.commit()
        (self.arvore / "tmux" / "novinha.conf").write_text("set -g status on\n" + ERRO_TMUX)
        self.assert_acusa("tmux/novinha.conf")

    def test_sem_erro_o_precommit_fica_verde(self):
        self.commit()
        self.assert_verde(self.precommit(), "a árvore sem defeito")


class Nvim(Base):
    """O precommit carrega o `nvim/` da árvore em que roda, não o `~/.config/nvim`."""

    def setUp(self):
        super().setUp()
        if not shutil.which("nvim"):
            self.skipTest("sem nvim: o precommit pula a etapa")
        for nome in ("shellcheck", "tmux"):
            self.duble(nome)
        # O config.lazy da árvore acha este lazy.nvim no lugar de clonar o verdadeiro.
        lazy = self.home / ".local" / "share" / "nvim" / "lazy" / "lazy.nvim" / "lua" / "lazy"
        lazy.mkdir(parents=True)
        (lazy / "init.lua").write_text("return { setup = function() end }\n")

    def instala(self, texto):
        """Um `~/.config/nvim` instalado que não é o da árvore."""
        cfg = self.home / ".config" / "nvim"
        cfg.mkdir(parents=True)
        (cfg / "init.lua").write_text(texto)

    def instala_link(self, raiz):
        """O `~/.config/nvim` como o stow deixa: apontando para o `nvim/` de um checkout."""
        (self.home / ".config").mkdir()
        (self.home / ".config" / "nvim").symlink_to(raiz / "nvim")

    def test_erro_na_arvore_sem_config_instalada(self):
        self.commit()
        self.acrescenta("nvim/init.lua", ERRO_NVIM)
        self.assert_vermelho(self.precommit(), "init.lua com erro e sem ~/.config/nvim")

    def test_erro_na_arvore_com_config_instalada_saudavel(self):
        self.commit()
        self.instala("vim.g.instalada = 1\n")
        self.acrescenta("nvim/init.lua", ERRO_NVIM)
        self.assert_vermelho(self.precommit(), "init.lua com erro e ~/.config/nvim saudável")

    def test_erro_de_sintaxe_na_arvore_pega_sem_o_luac(self):
        self.duble("luac")
        self.commit()
        self.acrescenta("nvim/init.lua", "\nlocal = = 1\n")
        self.assert_vermelho(self.precommit(), "init.lua com erro de sintaxe")

    def test_erro_na_worktree_com_a_main_instalada(self):
        """O caso da task: a main está saudável e instalada, o defeito está na worktree."""
        self.commit()
        self.instala_link(self.arvore)
        wt = self.base / "wt"
        self.git("worktree", "add", "-q", "-b", "outra", str(wt))
        self.acrescenta("nvim/init.lua", ERRO_NVIM, raiz=wt)
        self.assert_vermelho(self.precommit(wt), "init.lua com erro na worktree")

    def test_erro_na_main_instalada(self):
        self.commit()
        self.instala_link(self.arvore)
        self.acrescenta("nvim/init.lua", ERRO_NVIM)
        self.assert_vermelho(self.precommit(), "init.lua com erro na main")

    def test_sem_erro_fica_verde_sem_config_instalada(self):
        self.commit()
        self.assert_verde(self.precommit(), "a árvore sem defeito e sem ~/.config/nvim")

    def test_config_instalada_quebrada_nao_pesa(self):
        self.commit()
        self.instala(ERRO_NVIM)
        self.assert_verde(self.precommit(), "a árvore sem defeito e ~/.config/nvim quebrado")


if __name__ == "__main__":
    unittest.main()
