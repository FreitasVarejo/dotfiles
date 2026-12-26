"""Testes de aceite: o carimbo da verificação vale só para o que os portões viram.

O `portoes` tira uma foto do que está sujo antes do primeiro portão e carimba essa
foto; o que muda durante eles continua cobrado pela trava `verificacao-no-stop`.
Cada teste monta um repo git temporário cujo portão roda um script de fora dele,
que faz o papel de quem mexe no meio, e observa pela interface pública: a saída do
`portoes`, o `pendente` e o Stop. Os códigos C1 a C11 são os critérios da spec; S4
é a suposição dela sobre a foto que falha.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1]
PORTOES = AGENTS / "skills" / "verificar" / "scripts" / "portoes"
TRAVA = AGENTS / "travas" / "verificacao-no-stop"
MINHA = "sessao-minha"
OUTRA = "sessao-outra"
ACENTO = "anotação de março.txt"

# O nome dos arquivos fica nos scripts, fora da linha do portão: o relatório imprime
# o comando, e ali um nome apareceria sem ser aviso.
ADAPTER = """# Verificação

```portoes
*  bash "$APOIO/primeiro.sh"
*  bash "$APOIO/segundo.sh"
```
"""


def git(root, *args):
    return subprocess.run(["git", "-C", root, *args], check=True,
                          capture_output=True, text=True).stdout


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        self.apoio = os.path.join(self.base, "apoio")
        os.makedirs(self.apoio)
        self.env = {**os.environ,
                    "XDG_RUNTIME_DIR": os.path.join(self.base, "run"),
                    "APOIO": self.apoio,
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CEILING_DIRECTORIES": self.base}
        self.root = os.path.join(self.base, "repo")
        self.write("docs/agents/verificacao.md", ADAPTER)
        for rel in ("alfa.txt", "beta.txt", "gama.txt"):
            self.write(rel, "um\n")
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.name", "Teste")
        git(self.root, "config", "user.email", "teste@exemplo.invalid")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        self.portao()

    def write(self, rel, text):
        path = Path(self.root, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def portao(self, primeiro="", segundo=""):
        """O que cada um dos dois portões faz, em bash, na raiz do repo."""
        for name, body in (("primeiro", primeiro), ("segundo", segundo)):
            Path(self.apoio, name + ".sh").write_text(
                'set -e\ntouch "$APOIO/rodou-%s"\n%s\n' % (name, body), encoding="utf-8")

    def rodou(self, name):
        return os.path.exists(os.path.join(self.apoio, "rodou-" + name))

    def trava(self, *args, stdin=b""):
        r = subprocess.run([sys.executable, "-I", str(TRAVA), *args], input=stdin,
                           capture_output=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, "trava %s: %s" % (args, r.stderr.decode()))
        return r.stdout

    def toca(self, session, *rels):
        """A sessão anota que mexe nestes caminhos (o PreToolUse do Write)."""
        for rel in rels:
            self.trava("marca", stdin=json.dumps({
                "session_id": session, "tool_name": "Write",
                "tool_input": {"file_path": os.path.join(self.root, rel)}}).encode())

    def edita(self, session, rel, text):
        self.toca(session, rel)
        self.write(rel, text)

    def portoes(self, script=PORTOES):
        return subprocess.run([sys.executable, "-I", str(script), self.root], cwd=self.root,
                              capture_output=True, text=True, env=self.env, timeout=120)

    def portoes_verdes(self):
        r = self.portoes()
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertTrue(self.rodou("primeiro") and self.rodou("segundo"), self.show(r))
        return r

    def show(self, r):
        return "saída %d\n--- stdout\n%s\n--- stderr\n%s" % (r.returncode, r.stdout, r.stderr)

    def carimbo(self):
        gd = git(self.root, "rev-parse", "--absolute-git-dir").strip()
        return Path(gd, "verificar.carimbo")

    def stop(self, session):
        return self.trava(stdin=json.dumps({
            "session_id": session, "cwd": self.root, "hook_event_name": "Stop",
            "stop_hook_active": False}).encode()).decode().strip()

    def assert_cobrada(self, session, quantos=1):
        """O `pendente` conta `quantos` arquivos desta sessão, e o Stop dela bloqueia."""
        self.assertEqual(self.trava("pendente", session).decode(),
                         "%d\t%s\n" % (quantos, self.root), "pendente de %s" % session)
        out = self.stop(session)
        self.assertTrue(out, "o Stop de %s não bloqueou" % session)
        data = json.loads(out)
        self.assertEqual(data.get("decision"), "block")
        self.assertIn(self.root, data.get("reason", ""))

    def assert_livre(self, session):
        self.assertEqual(self.trava("pendente", session).decode(), "", "pendente de %s" % session)
        self.assertEqual(self.stop(session), "", "o Stop de %s bloqueou" % session)

    def sem_a_lista(self, r):
        """A saída sem a linha `Mudou (N): …`, que lista o que já estava sujo antes."""
        lines = r.stdout.split("\n")
        i = next((i for i, l in enumerate(lines) if l.startswith("Mudou (")), None)
        self.assertIsNotNone(i, self.show(r))
        return "\n".join(lines[:i] + lines[i + 1:])


class MudaDuranteOPortao(Base):
    def test_sujo_que_muda_no_meio_continua_cobrado(self):
        """C1: o arquivo já estava sujo e muda durante um portão verde."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.portao(segundo="echo tres >> alfa.txt")
        self.portoes_verdes()
        self.assert_cobrada(MINHA)

    def test_mudanca_no_primeiro_portao_tambem_conta(self):
        """C1: a foto é de antes do primeiro portão, não de antes do último."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.portao(primeiro="echo tres >> alfa.txt")
        self.portoes_verdes()
        self.assert_cobrada(MINHA)

    def test_arquivo_novo_no_meio_e_cobrado_de_quem_criou(self):
        """C2: outra sessão cria um arquivo durante um portão."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.toca(OUTRA, "novo.txt")
        self.portao(primeiro="echo novo > novo.txt")
        self.portoes_verdes()
        self.assert_cobrada(OUTRA)

    def test_limpo_que_muda_no_meio_e_cobrado_de_quem_mudou(self):
        """C3: outra sessão muda, durante um portão, um rastreado que estava limpo."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.portao(primeiro="echo dois >> beta.txt")
        self.portoes_verdes()
        self.toca(OUTRA, "beta.txt")
        self.assert_cobrada(OUTRA)

    def test_sujo_que_ninguem_mexeu_sai_carimbado(self):
        """C4: a mudança de outra sessão no meio não prende quem ficou parado, nem
        quando o nome do arquivo tem espaço e acento."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.edita(MINHA, ACENTO, "novo\n")
        self.edita(OUTRA, "beta.txt", "dois\n")
        self.portao(primeiro="echo tres >> beta.txt")
        self.portoes_verdes()
        self.assert_livre(MINHA)
        self.assert_cobrada(OUTRA)

    def test_sujo_apagado_no_meio_continua_cobrado(self):
        """C7: rastreado e sujo, apagado durante um portão: ainda difere do HEAD."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.portao(primeiro="rm alfa.txt")
        self.portoes_verdes()
        self.assert_cobrada(MINHA)

    def test_portao_que_formata_pede_segunda_rodada(self):
        """C11: o portão reescreve o arquivo só na primeira vez: a primeira rodada
        deixa cobrado, a segunda limpa."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.portao(primeiro="grep -q formatado alfa.txt || echo formatado >> alfa.txt")
        self.portoes_verdes()
        self.assert_cobrada(MINHA)
        self.portoes_verdes()
        self.assert_livre(MINHA)


class Relatorio(Base):
    def test_sem_mudanca_no_meio_tudo_como_hoje(self):
        """C5: saída 0, `Carimbo gravado`, nada pendente e nenhum aviso."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.edita(MINHA, "novo.txt", "novo\n")
        r = self.portoes_verdes()
        self.assertIn("Carimbo gravado", r.stdout)
        resto = self.sem_a_lista(r)
        for rel in ("alfa.txt", "novo.txt"):
            self.assertNotIn(rel, resto)
        self.assertNotRegex(resto.lower(), r"\bdurante\b|\bno meio\b|\benquanto\b")
        self.assert_livre(MINHA)

    def test_aviso_nomeia_so_o_que_mudou_no_meio(self):
        """C6: portões verdes com mudança no meio: saída 0, e o relatório nomeia o
        sujo que mudou, o novo e o limpo que mudou, e não o que ficou parado."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.edita(MINHA, "gama.txt", "dois\n")
        self.edita(MINHA, "parado.txt", "novo\n")
        self.portao(primeiro="echo tres >> alfa.txt\necho novo > novo.txt",
                    segundo="echo dois >> beta.txt")
        resto = self.sem_a_lista(self.portoes_verdes())
        for rel in ("alfa.txt", "novo.txt", "beta.txt"):
            self.assertIn(rel, resto)
        for rel in ("gama.txt", "parado.txt"):
            self.assertNotIn(rel, resto)


class Foto(Base):
    def test_foto_so_le(self):
        """C8: `foto` imprime e não cria o carimbo, nem altera o que já existe."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.assertIn(b"alfa.txt", self.trava("foto", self.root))
        self.assertFalse(self.carimbo().exists(), "a foto criou o carimbo")
        self.trava("carimba", self.root)
        self.edita(MINHA, "beta.txt", "dois\n")
        antes = self.carimbo().read_bytes(), self.carimbo().stat().st_mtime_ns
        self.assertIn(b"beta.txt", self.trava("foto", self.root))
        self.assertEqual((self.carimbo().read_bytes(), self.carimbo().stat().st_mtime_ns), antes)

    def test_carimba_foto_vale_para_a_hora_da_foto(self):
        """C8: a foto entregue ao `carimba --foto` limpa o que não mudou depois dela
        e deixa cobrado o que mudou ou nasceu depois."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.edita(MINHA, ACENTO, "dois\n")
        self.edita(OUTRA, "beta.txt", "dois\n")
        foto = self.trava("foto", self.root)
        self.edita(OUTRA, "beta.txt", "três\n")
        self.edita(OUTRA, "novo depois.txt", "novo\n")
        self.trava("carimba", self.root, "--foto", stdin=foto)
        self.assertTrue(self.carimbo().exists(), "`carimba --foto` não gravou o carimbo")
        self.assert_livre(MINHA)
        self.assert_cobrada(OUTRA, quantos=2)

    def test_nome_com_espaco_e_acento_que_muda_depois_da_foto(self):
        """C8: o nome com espaço e acento também é cobrado quando muda depois."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.edita(OUTRA, ACENTO, "dois\n")
        foto = self.trava("foto", self.root)
        self.edita(OUTRA, ACENTO, "três\n")
        self.trava("carimba", self.root, "--foto", stdin=foto)
        self.assert_livre(MINHA)
        self.assert_cobrada(OUTRA)

    def test_carimba_sem_foto_carimba_o_momento(self):
        """C9: `carimba <raiz>` cobre o estado de agora, com o que mudou depois da foto."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.trava("foto", self.root)
        self.edita(MINHA, "alfa.txt", "três\n")
        self.edita(MINHA, ACENTO, "novo\n")
        self.trava("carimba", self.root)
        self.assert_livre(MINHA)

    def test_sem_foto_nao_ha_carimbo(self):
        """S4: a foto falha: os portões rodam, nada é carimbado e o relatório o diz.

        Uma cópia da skill e das travas, com a trava trocada por uma que falha só no
        `foto` e passa o resto à de verdade.
        """
        copia = Path(self.base, "agents")
        shutil.copytree(AGENTS / "skills" / "verificar", copia / "skills" / "verificar")
        shutil.copytree(AGENTS / "travas", copia / "travas")
        falsa = copia / "travas" / "verificacao-no-stop"
        falsa.write_text(
            "#!%s\nimport os, sys\n"
            "if sys.argv[1:2] == ['foto']:\n    sys.exit('foto quebrada de propósito')\n"
            "os.execv(sys.executable, [sys.executable, '-I', %r] + sys.argv[1:])\n"
            % (sys.executable, str(TRAVA)), encoding="utf-8")
        falsa.chmod(0o755)
        self.edita(MINHA, "alfa.txt", "dois\n")
        r = self.portoes(copia / "skills" / "verificar" / "scripts" / "portoes")
        self.assertTrue(self.rodou("primeiro") and self.rodou("segundo"), self.show(r))
        self.assertFalse(self.carimbo().exists(), "gravou carimbo sem foto\n" + self.show(r))
        self.assertNotIn("Carimbo gravado", r.stdout)
        self.assertTrue(re.search("carimbo", r.stdout, re.I), self.show(r))
        self.assert_cobrada(MINHA)


class PortaoQueFalha(Base):
    def test_falha_nao_cria_carimbo(self):
        """C10: portão falha sem carimbo anterior: nenhum é gravado."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.portao(segundo="exit 3")
        r = self.portoes()
        self.assertEqual(r.returncode, 1, self.show(r))
        self.assertFalse(self.carimbo().exists())
        self.assert_cobrada(MINHA)

    def test_falha_preserva_o_carimbo_anterior(self):
        """C10: o carimbo de uma rodada verde fica byte a byte depois de uma que falha."""
        self.edita(MINHA, "alfa.txt", "dois\n")
        self.portoes_verdes()
        antes = self.carimbo().read_bytes()
        self.edita(OUTRA, "beta.txt", "dois\n")
        self.portao(segundo="exit 3")
        r = self.portoes()
        self.assertEqual(r.returncode, 1, self.show(r))
        self.assertEqual(self.carimbo().read_bytes(), antes)
        self.assert_livre(MINHA)
        self.assert_cobrada(OUTRA)


if __name__ == "__main__":
    unittest.main()
