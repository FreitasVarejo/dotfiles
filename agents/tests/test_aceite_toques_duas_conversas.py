"""Testes de aceite da task `toques-da-sessao`, Q2: duas conversas no mesmo repo.

Escritos antes do código, só a partir da spec, e congelados. A `verificacao-no-stop` roda como o
Claude Code a chama, num repo git e num runtime temporários, com os eventos de duas conversas
intercalados. O Edit e o Write declaram o arquivo; o Bash só o deduz:

- o que a outra declarou durante o Bash desta fica só na lista da outra;
- declaração de antes do Bash não tira nada, e o que esta também declarou alguma vez continua dela;
- se as duas só deduziram, as duas cobram;
- nenhum arquivo sujo fica sem quem o cobre.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

VERIFICACAO = Path(__file__).resolve().parents[1] / "travas" / "verificacao-no-stop"
UM, DOIS, TRES = "conversa-um", "sessao-dois", "terceira"


class DuasConversas(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.root = self.tmp / "repo"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(XDG_RUNTIME_DIR=str(self.tmp / "run"), HOME=str(self.tmp / "home"),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        (self.tmp / "home").mkdir()
        (self.root / "docs" / "agents").mkdir(parents=True)
        (self.root / "docs" / "agents" / "verificacao.md").write_text("# Verificação\n")
        for rel in ("x.txt", "y.txt"):
            (self.root / rel).write_text("um\n")
        self.git("init", "-q")
        self.commit()

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                       capture_output=True, env=self.env)

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def run_script(self, *args, event=None):
        done = subprocess.run([sys.executable, "-I", str(VERIFICACAO), *args], input=json.dumps(event or {}),
                              capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def write(self, rel, text):
        (self.root / rel).write_text(text)

    def declara(self, session, rel, tool="Edit"):
        self.run_script("marca", event={"session_id": session, "tool_use_id": "e1", "cwd": str(self.root),
                                        "tool_name": tool, "tool_input": {"file_path": str(self.root / rel)}})

    def edit(self, session, rel, text, tool="Edit"):
        self.declara(session, rel, tool)
        self.write(rel, text)

    def abre_bash(self, session, tool_use_id="b1", **tool_input):
        self.bash("marca", session, tool_use_id, tool_input)

    def fecha_bash(self, session, tool_use_id="b1", **tool_input):
        self.bash("pos-bash", session, tool_use_id, tool_input)

    def bash(self, verb, session, tool_use_id, tool_input):
        self.run_script(verb, event={"session_id": session, "tool_use_id": tool_use_id, "cwd": str(self.root),
                                     "tool_name": "Bash", "tool_input": {"command": "x", **tool_input}})

    def cobrados(self, session):
        """Quantos arquivos a conversa deve; confere que o Stop dela bloqueia se, e só se, deve algum."""
        out = self.run_script(event={"session_id": session, "stop_hook_active": False})
        listed = self.run_script("pendente", session)
        self.assertEqual(bool(out.strip()), bool(listed), out + listed)
        return int(listed.split("\t")[0]) if listed else 0


class DeclaradoPelaOutraDuranteOBash(DuasConversas):
    def test_fica_so_na_lista_de_quem_declarou(self):
        for tool, rel in (("Edit", "x.txt"), ("Write", "novo.txt")):
            with self.subTest(tool=tool):
                self.abre_bash(UM)
                self.edit(DOIS, rel, "da dois\n", tool)
                self.fecha_bash(UM)
                self.assertEqual(self.cobrados(UM), 0)
        self.assertEqual(self.cobrados(DOIS), 2)

    def test_o_que_mais_o_bash_sujou_segue_de_quem_o_rodou(self):
        self.abre_bash(UM)
        self.edit(DOIS, "x.txt", "da dois\n")
        self.write("y.txt", "da um\n")
        self.fecha_bash(UM)
        self.assertEqual(self.cobrados(UM), 1)
        self.assertEqual(self.cobrados(DOIS), 1)

    def test_vale_para_arquivo_que_a_outra_ja_tinha_declarado_antes(self):
        self.edit(DOIS, "x.txt", "da dois\n")
        self.abre_bash(UM)
        self.edit(DOIS, "x.txt", "da dois, de novo\n")
        self.fecha_bash(UM)
        self.assertEqual(self.cobrados(UM), 0)
        self.assertEqual(self.cobrados(DOIS), 1)

    def test_vale_para_o_bash_que_so_o_stop_assenta(self):
        for tool_input in ({"run_in_background": True}, {}):
            with self.subTest(tool_input=tool_input):
                self.abre_bash(UM, **tool_input)
                if tool_input:
                    self.fecha_bash(UM, **tool_input)
                self.edit(DOIS, "x.txt", "da dois %s\n" % tool_input)
                self.assertEqual(self.cobrados(UM), 0)
                self.assertEqual(self.cobrados(DOIS), 1)

    def test_duas_que_deduzem_e_uma_terceira_que_declara(self):
        self.abre_bash(UM)
        self.abre_bash(DOIS)
        self.edit(TRES, "x.txt", "da três\n")
        self.fecha_bash(UM)
        self.fecha_bash(DOIS)
        self.assertEqual([self.cobrados(s) for s in (UM, DOIS, TRES)], [0, 0, 1])


class ContinuaDeQuemRodouOBash(DuasConversas):
    def test_declaracao_de_antes_do_bash_nao_tira_nada(self):
        self.edit(DOIS, "x.txt", "da dois\n")
        self.abre_bash(UM)
        self.write("x.txt", "da um\n")
        self.fecha_bash(UM)
        self.assertEqual(self.cobrados(UM), 1)

    def test_a_outra_declarou_comitou_e_encerrou_antes_do_bash(self):
        self.edit(DOIS, "x.txt", "da dois\n")
        self.commit()
        self.assertEqual(self.cobrados(DOIS), 0)
        self.abre_bash(UM)
        self.write("x.txt", "da um\n")
        self.fecha_bash(UM)
        self.assertEqual(self.cobrados(UM), 1)

    def test_declaracao_feita_num_bash_anterior_nao_vale_para_o_seguinte(self):
        self.abre_bash(UM, "b1")
        self.edit(DOIS, "x.txt", "da dois\n")
        self.fecha_bash(UM, "b1")
        self.abre_bash(UM, "b2")
        self.write("x.txt", "da um\n")
        self.fecha_bash(UM, "b2")
        self.assertEqual(self.cobrados(UM), 1)

    def test_o_que_esta_tambem_declarou_continua_dela(self):
        self.edit(UM, "x.txt", "da um\n")
        self.abre_bash(UM)
        self.edit(DOIS, "x.txt", "da dois\n")
        self.fecha_bash(UM)
        self.assertEqual(self.cobrados(UM), 1)
        self.assertEqual(self.cobrados(DOIS), 1)

    def test_o_que_esta_declarou_durante_o_proprio_bash_continua_dela(self):
        self.abre_bash(UM)
        self.edit(UM, "x.txt", "da um\n")
        self.edit(DOIS, "x.txt", "da dois\n")
        self.fecha_bash(UM)
        self.assertEqual(self.cobrados(UM), 1)
        self.assertEqual(self.cobrados(DOIS), 1)

    def test_o_que_esta_declarou_alguma_vez_continua_dela_mesmo_depois_de_comitado(self):
        self.edit(UM, "x.txt", "da um\n")
        self.commit()
        self.assertEqual(self.cobrados(UM), 0)
        self.abre_bash(UM)
        self.edit(DOIS, "x.txt", "da dois\n")
        self.fecha_bash(UM)
        self.assertEqual(self.cobrados(UM), 1)
        self.assertEqual(self.cobrados(DOIS), 1)


class NinguemFicaSemCobranca(DuasConversas):
    def test_se_as_duas_so_deduziram_as_duas_cobram(self):
        self.abre_bash(UM)
        self.abre_bash(DOIS)
        self.write("x.txt", "de alguém\n")
        self.fecha_bash(UM)
        self.fecha_bash(DOIS)
        self.assertEqual(self.cobrados(UM), 1)
        self.assertEqual(self.cobrados(DOIS), 1)

    def test_as_duas_declaram_o_mesmo_arquivo_uma_no_bash_da_outra(self):
        self.abre_bash(UM)
        self.abre_bash(DOIS)
        self.declara(UM, "x.txt")
        self.declara(DOIS, "x.txt")
        self.write("x.txt", "das duas\n")
        self.fecha_bash(UM)
        self.fecha_bash(DOIS)
        self.assertEqual(self.cobrados(UM), 1)
        self.assertEqual(self.cobrados(DOIS), 1)

    def test_a_outra_declarou_e_o_edit_nao_gravou_mas_o_bash_sim(self):
        self.abre_bash(UM)
        self.declara(DOIS, "x.txt")
        self.write("x.txt", "da um\n")
        self.fecha_bash(UM)
        self.assertGreater(self.cobrados(UM) + self.cobrados(DOIS), 0)

    def test_a_outra_declarou_e_encerrou_antes_de_o_bash_sujar_o_arquivo(self):
        # O Stop da outra vê o arquivo limpo e o tira da lista dela.
        self.abre_bash(UM)
        self.declara(DOIS, "x.txt")
        self.assertEqual(self.cobrados(DOIS), 0)
        self.write("x.txt", "da um\n")
        self.fecha_bash(UM)
        self.assertGreater(self.cobrados(UM) + self.cobrados(DOIS), 0)

    def test_a_outra_comitou_o_dela_e_o_bash_sujou_o_arquivo_de_novo(self):
        self.abre_bash(UM)
        self.edit(DOIS, "x.txt", "da dois\n")
        self.commit()
        self.assertEqual(self.cobrados(DOIS), 0)
        self.write("x.txt", "da um\n")
        self.fecha_bash(UM)
        self.assertGreater(self.cobrados(UM) + self.cobrados(DOIS), 0)


if __name__ == "__main__":
    unittest.main()
