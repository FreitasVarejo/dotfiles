"""Testes de aceitação de `claude-uso repertorio` num diretório `--projetos` sintético.

Os transcritos, as skills (`--skills`) e os subagentes (`--agentes`) instalados são
escritos pelo próprio teste num diretório temporário; nada vem de `~/.claude`. Todo
timestamp é ao meio-dia UTC, que cai no mesmo dia em qualquer fuso do Brasil.

Dias: D1 < D2 < D3. O que o fixture conta (sem `--desde`):

Skills (instaladas: verificar, fechar, revisar, arquivar, delegada, parada, ligada;
`ligada` é link simbólico para pasta; `rascunho` não tem SKILL.md):
  verificar  modelo 2 (D3 vem antes de D1 no arquivo), dono 2 (D2: string e lista
             de blocos)                                  -> 2 2 4 D3
  fechar     modelo 1 e dono 2 em D1/D2, com a linha de modelo e uma de dono
             repetidas (mesmo uuid)                      -> 1 2 3 D2
  revisar    modelo `plugx:revisar` D2 e `revisar` D1, dono `/plugx:revisar` D3
                                                         -> 2 1 3 D3
  explorar   não instalada: modelo D2, dono D3 (outro projeto) -> 1 1 2 D3
  delegada   só dentro de transcrito de subagente, D2    -> 1 0 1 D2
  arquivar   modelo D1                                   -> 1 0 1 D1
  velha      não instalada, modelo D1                    -> 1 0 1 D1
  parada, ligada: nunca
  /clear, /model e /sumida (não instalada, nunca pelo modelo): não contam

Subagentes (instalados: implementador, auditor, aceite; `notas.txt` não é subagente):
  implementador 2 (D1, D3); auditor 1 (D2, de dentro de transcrito de subagente);
  (sem tipo) 1 (D2); pesquisa 1 (D1, não instalado); aceite nunca

Travas:
  Stop 2 (D3 antes de D1 no arquivo); PreToolUse:Bash 2 (D2 string, D3 lista de
  blocos); PreToolUse:Edit 1 (D1, o texto só contém o prefixo); PreToolUse:Write 1
  (D2, em transcrito de subagente). Um `tool_result` sem `is_error` com
  `PreToolUse:Read hook error:` e um erro comum não contam.
"""

import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".local" / "bin" / "claude-uso"
D1, D2, D3 = "2026-11-02", "2026-11-05", "2026-11-09"
RESUMO = "Nunca usadas no período:"

_seq = itertools.count(1)


def ts(dia):
    return f"{dia}T12:00:00.000Z"


def evento(tipo, dia, content, **extra):
    """Uma linha de transcrito, com uuid distinto."""
    n = next(_seq)
    return json.dumps(
        {"type": tipo, "timestamp": ts(dia), "uuid": f"uuid-{n:04d}",
         "message": {"role": tipo, "content": content}, **extra},
        ensure_ascii=False,
    )


def tool_use(dia, nome, entrada, **extra):
    n = next(_seq)
    return evento("assistant", dia, [{"type": "tool_use", "id": f"toolu_{n:04d}", "name": nome, "input": entrada}],
                  **extra)


def skill_modelo(nome, dia, **extra):
    return tool_use(dia, "Skill", {"skill": nome}, **extra)


def comando_dono(nome, dia, lista=False, **extra):
    texto = f"<command-name>/{nome}</command-name>\n<command-message>{nome}</command-message>"
    content = [{"type": "text", "text": texto}] if lista else texto
    return evento("user", dia, content, **extra)


def agente(dia, tipo=None, **extra):
    entrada = {"description": "x", "prompt": "y"}
    if tipo is not None:
        entrada["subagent_type"] = tipo
    return tool_use(dia, "Agent", entrada, **extra)


def stop(dia):
    return evento("user", dia, "Stop hook feedback:\nEsta sessão mudou código sem verificação em: a.py")


def resultado(dia, texto, erro=True, lista=False, **extra):
    n = next(_seq)
    bloco = {"type": "tool_result", "tool_use_id": f"toolu_r{n:04d}",
             "content": [{"type": "text", "text": texto}] if lista else texto}
    if erro:
        bloco["is_error"] = True
    return evento("user", dia, [bloco], **extra)


def escreve(caminho, linhas):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")


class RepertorioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        t = cls.tmp

        # skills instaladas
        skills = t / "skills"
        for nome in ("verificar", "fechar", "revisar", "arquivar", "delegada", "parada"):
            (skills / nome).mkdir(parents=True)
            (skills / nome / "SKILL.md").write_text(f"---\nname: {nome}\n---\n")
        real = t / "fora" / "ligada"
        real.mkdir(parents=True)
        (real / "SKILL.md").write_text("---\nname: ligada\n---\n")
        os.symlink(real, skills / "ligada")
        (skills / "rascunho").mkdir()  # sem SKILL.md: não é skill instalada
        (skills / "rascunho" / "notas.md").write_text("x\n")

        # subagentes instalados
        agentes = t / "agentes"
        agentes.mkdir()
        for nome in ("implementador", "auditor", "aceite"):
            (agentes / f"{nome}.md").write_text(f"---\nname: {nome}\n---\n")
        (agentes / "notas.txt").write_text("não é subagente\n")

        proj_a = t / "projetos" / "-proj-a"
        fechar_modelo = skill_modelo("fechar", D2)
        fechar_dono = comando_dono("fechar", D2)
        principal = [
            # verificar: D3 antes de D1, para o `último` não ser o último lido
            skill_modelo("verificar", D3),
            skill_modelo("verificar", D1),
            comando_dono("verificar", D2),
            comando_dono("verificar", D2, lista=True),
            # fechar, com duas linhas repetidas (mesmo uuid)
            comando_dono("fechar", D1),
            fechar_dono,
            fechar_dono,
            fechar_modelo,
            fechar_modelo,
            # prefixo de plugin
            skill_modelo("plugx:revisar", D2),
            skill_modelo("revisar", D1),
            comando_dono("plugx:revisar", D3),
            # explorar: não instalada, mas usada pelo modelo
            skill_modelo("explorar", D2),
            # só antes de D2
            skill_modelo("arquivar", D1),
            skill_modelo("velha", D1),
            # comandos que não são skill
            comando_dono("clear", D1),
            comando_dono("model", D2),
            comando_dono("sumida", D2),
            # subagentes
            agente(D1, "implementador"),
            agente(D3, "implementador"),
            agente(D2),
            agente(D1, "pesquisa"),
            # travas
            stop(D3),
            stop(D1),
            resultado(D2, "PreToolUse:Bash hook error: [trava] comando bloqueado"),
            resultado(D3, "PreToolUse:Bash hook error: [trava] outro bloqueio", lista=True),
            resultado(D1, "Error: PreToolUse:Edit hook error: [trava] arquivo protegido"),
            resultado(D2, "PreToolUse:Read hook error: texto citado", erro=False),
            resultado(D2, "Exit code 1\nfalhou"),
        ]
        escreve(proj_a / "sessao1.jsonl", principal)

        sub = [
            skill_modelo("delegada", D2, isSidechain=True),
            agente(D2, "auditor", isSidechain=True),
            resultado(D2, "PreToolUse:Write hook error: [trava] escrita bloqueada", isSidechain=True),
        ]
        escreve(proj_a / "sessao1" / "subagents" / "agent-a1.jsonl", sub)
        (proj_a / "sessao1" / "subagents" / "agent-a1.meta.json").write_text(
            json.dumps({"agentType": "implementador"}))

        escreve(t / "projetos" / "-proj-b" / "sessao2.jsonl", [comando_dono("explorar", D3)])

        (t / "vazio").mkdir()
        (t / "home").mkdir()
        cls.env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TZ": "America/Sao_Paulo",
            "HOME": str(t / "home"), "LC_ALL": "C.UTF-8",
        }

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ------------------------------------------------------------------
    # auxiliares

    def roda(self, *extra, projetos=None, skills=None, agentes=None):
        t = self.tmp
        r = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "repertorio",
             "--projetos", str(projetos or t / "projetos"),
             "--skills", str(skills or t / "skills"),
             "--agentes", str(agentes or t / "agentes"), *extra],
            capture_output=True, text=True, env=self.env,
        )
        self.assertEqual(r.returncode, 0, f"saída {r.returncode}\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}")
        return r.stdout

    def secoes(self, saida):
        """{'Skills': [linhas], 'Subagentes': [...], 'Travas': [...], 'resumo': linha}."""
        linhas = saida.splitlines()
        inicio = []
        i = 0
        for palavra in ("Skills", "Subagentes", "Travas"):
            while i < len(linhas) and palavra not in linhas[i]:
                i += 1
            self.assertLess(i, len(linhas), f"sem título com '{palavra}' (na ordem) em:\n{saida}")
            inicio.append(i)
            i += 1
        resumo = [j for j in range(inicio[2] + 1, len(linhas)) if linhas[j].strip().startswith(RESUMO)]
        self.assertTrue(resumo, f"sem linha '{RESUMO}' depois das tabelas em:\n{saida}")
        fim = inicio[1:] + [resumo[0]]
        out = {nome: linhas[a + 1:b] for nome, a, b in zip(("Skills", "Subagentes", "Travas"), inicio, fim)}
        out["resumo"] = linhas[resumo[0]].strip()
        return out

    @staticmethod
    def acha(secao, nome):
        """Índice da linha que começa com o nome, ou None."""
        for i, l in enumerate(secao):
            s = l.strip()
            if s == nome or s.startswith(nome + " ") or s.startswith(nome + "\t"):
                return i
        return None

    def linha(self, secao, nome, ncols):
        """(marcas depois do nome, últimas ncols colunas) da linha do nome."""
        i = self.acha(secao, nome)
        self.assertIsNotNone(i, f"sem linha para '{nome}' em:\n" + "\n".join(secao))
        resto = secao[i].strip()[len(nome):].split()
        self.assertGreaterEqual(len(resto), ncols, secao[i])
        return " ".join(resto[:-ncols]), resto[-ncols:]

    def skill(self, s, nome):
        return self.linha(s["Skills"], nome, 4)

    def nomes_do_resumo(self, s):
        return set(re.findall(r"[\w:()-]+", s["resumo"][len(RESUMO):]))

    # ------------------------------------------------------------------
    # critérios

    def test_R1_conta_modelo_e_dono_com_total(self):
        """R1. Contagem por skill, separando `modelo` e `dono`, com o total certo."""
        s = self.secoes(self.roda())
        marca, cols = self.skill(s, "verificar")
        self.assertEqual(cols, ["2", "2", "4", D3])
        self.assertNotIn("não instalada", marca)
        marca, cols = self.skill(s, "arquivar")
        self.assertEqual(cols, ["1", "0", "1", D1])

    def test_R1_dono_conta_skill_nao_instalada_que_o_modelo_usou(self):
        """R1. Skill pelo dono conta quando o nome já apareceu como Skill pelo modelo,
        e a usada que não está instalada leva a marca `(não instalada)`."""
        s = self.secoes(self.roda())
        marca, cols = self.skill(s, "explorar")
        self.assertEqual(cols, ["1", "1", "2", D3])
        self.assertIn("(não instalada)", marca)

    def test_R1_ordem_por_total_e_nome_com_as_nunca_no_fim(self):
        """R1/Saída. Ordem das skills: total decrescente, depois nome; as instaladas com
        zero uso no fim."""
        sk = self.secoes(self.roda())["Skills"]
        ordem = [self.acha(sk, n) for n in ("verificar", "explorar", "arquivar", "velha", "ligada", "parada")]
        self.assertNotIn(None, ordem, "\n".join(sk))
        self.assertEqual(ordem, sorted(ordem), "\n".join(sk))
        usadas = [self.acha(sk, n) for n in ("fechar", "revisar", "delegada")]
        self.assertNotIn(None, usadas, "\n".join(sk))
        self.assertLess(max(usadas + ordem[:4]), min(ordem[4:]), "\n".join(sk))

    def test_R2_ultimo_e_a_data_mais_recente(self):
        """R2. `último` é a data mais recente, mesmo quando ela vem antes no arquivo."""
        s = self.secoes(self.roda())
        self.assertEqual(self.skill(s, "verificar")[1][3], D3)
        self.assertEqual(self.linha(s["Travas"], "Stop", 2)[1], ["2", D3])

    def test_R2_desde_nao_conta_nem_mostra_o_anterior(self):
        """R2. Uso mais antigo que `--desde` não conta nem aparece."""
        s = self.secoes(self.roda("--desde", D2))
        self.assertEqual(self.skill(s, "verificar")[1], ["1", "2", "3", D3])
        self.assertIsNone(self.acha(s["Skills"], "velha"), "\n".join(s["Skills"]))
        self.assertEqual(self.skill(s, "arquivar")[1], ["0", "0", "0", "nunca"])
        self.assertIn("arquivar", self.nomes_do_resumo(s))
        self.assertIsNone(self.acha(s["Subagentes"], "pesquisa"), "\n".join(s["Subagentes"]))
        self.assertEqual(self.linha(s["Subagentes"], "implementador", 2)[1], ["1", D3])
        self.assertIsNone(self.acha(s["Travas"], "PreToolUse:Edit"), "\n".join(s["Travas"]))
        self.assertEqual(self.linha(s["Travas"], "Stop", 2)[1], ["1", D3])

    def test_R3_instalada_nunca_usada_tem_zero_nunca_e_resumo(self):
        """R3. Skill instalada e nunca usada aparece com `0` e `nunca`, e entra no resumo;
        link simbólico para pasta conta, pasta sem SKILL.md não."""
        s = self.secoes(self.roda())
        for nome in ("parada", "ligada"):
            marca, cols = self.skill(s, nome)
            self.assertEqual(cols, ["0", "0", "0", "nunca"], nome)
            self.assertNotIn("não instalada", marca)
        self.assertIsNone(self.acha(s["Skills"], "rascunho"), "\n".join(s["Skills"]))
        nomes = self.nomes_do_resumo(s)
        self.assertTrue({"parada", "ligada", "aceite"} <= nomes, s["resumo"])
        usados = {"verificar", "fechar", "revisar", "arquivar", "delegada", "implementador", "auditor"}
        self.assertFalse(usados & nomes, s["resumo"])
        self.assertNotIn("rascunho", nomes)
        self.assertNotIn("nenhuma", nomes)

    def test_R4_comando_embutido_nao_vira_skill(self):
        """R4. Comando embutido (`/clear`, `/model`) não vira skill; nem comando que não é
        skill instalada nem apareceu como Skill pelo modelo."""
        saida = self.roda()
        s = self.secoes(saida)
        for nome in ("clear", "/clear", "model", "/model", "sumida", "/sumida"):
            self.assertIsNone(self.acha(s["Skills"], nome), f"{nome}:\n" + "\n".join(s["Skills"]))
        self.assertNotIn("sumida", saida)

    def test_R5_prefixo_de_plugin_soma_no_sufixo(self):
        """R5. Prefixo de plugin soma no sufixo (Skill pelo modelo)."""
        s = self.secoes(self.roda())
        self.assertEqual(self.skill(s, "revisar")[1][0], "2")
        self.assertIsNone(self.acha(s["Skills"], "plugx:revisar"), "\n".join(s["Skills"]))
        self.assertNotIn("plugx", "\n".join(s["Skills"]))

    def test_R5_prefixo_de_plugin_no_comando_do_dono(self):
        """R5. `/plugx:revisar` digitado pelo dono soma em `revisar`, coluna `dono`."""
        s = self.secoes(self.roda())
        self.assertEqual(self.skill(s, "revisar")[1], ["2", "1", "3", D3])

    def test_R6_subagente_por_tipo_sem_tipo_e_instalado_sem_chamada(self):
        """R6. Subagente por `subagent_type`, com `(sem tipo)` e os instalados sem chamada."""
        sub = self.secoes(self.roda())["Subagentes"]
        self.assertEqual(self.linha(sub, "implementador", 2)[1], ["2", D3])
        self.assertEqual(self.linha(sub, "(sem tipo)", 2)[1], ["1", D2])
        self.assertEqual(self.linha(sub, "pesquisa", 2)[1], ["1", D1])
        self.assertEqual(self.linha(sub, "aceite", 2)[1], ["0", "nunca"])
        self.assertIsNone(self.acha(sub, "notas"), "\n".join(sub))
        usados = [self.acha(sub, n) for n in ("implementador", "(sem tipo)", "pesquisa", "auditor")]
        self.assertNotIn(None, usados, "\n".join(sub))
        self.assertLess(max(usados), self.acha(sub, "aceite"), "\n".join(sub))

    def test_R7_uso_em_transcrito_de_subagente_conta(self):
        """R7. Uso feito dentro de transcrito de subagente (`subagents/agent-*.jsonl`) conta."""
        s = self.secoes(self.roda())
        marca, cols = self.skill(s, "delegada")
        self.assertEqual(cols, ["1", "0", "1", D2])
        self.assertEqual(self.linha(s["Subagentes"], "auditor", 2)[1], ["1", D2])
        self.assertEqual(self.linha(s["Travas"], "PreToolUse:Write", 2)[1], ["1", D2])
        self.assertNotIn("delegada", self.nomes_do_resumo(s))
        self.assertNotIn("auditor", self.nomes_do_resumo(s))

    def test_R8_travas_por_evento_com_ultima_data(self):
        """R8. Travas: Stop e PreToolUse contados por evento, com a última data."""
        tr = self.secoes(self.roda())["Travas"]
        self.assertEqual(self.linha(tr, "Stop", 2)[1], ["2", D3])
        self.assertEqual(self.linha(tr, "PreToolUse:Bash", 2)[1], ["2", D3])
        self.assertEqual(self.linha(tr, "PreToolUse:Edit", 2)[1], ["1", D1])
        # sem is_error, ou erro que não é de hook, não conta
        self.assertIsNone(self.acha(tr, "PreToolUse:Read"), "\n".join(tr))
        primeiras = {l.split()[0] for l in tr if l.strip()}
        self.assertFalse({p for p in primeiras if p.startswith("PreToolUse")}
                         - {"PreToolUse:Bash", "PreToolUse:Edit", "PreToolUse:Write"}, "\n".join(tr))

    def test_R9_linha_repetida_conta_uma_vez(self):
        """R9. A mesma linha repetida no arquivo (mesmo `uuid`) conta uma vez."""
        s = self.secoes(self.roda())
        self.assertEqual(self.skill(s, "fechar")[1], ["1", "2", "3", D2])

    def test_R10_transcritos_vazios(self):
        """R10. Diretório de transcritos vazio: saída 0, as três tabelas com os instalados
        em `nunca`."""
        s = self.secoes(self.roda(projetos=self.tmp / "vazio"))
        instaladas = ("verificar", "fechar", "revisar", "arquivar", "delegada", "parada", "ligada")
        for nome in instaladas:
            marca, cols = self.skill(s, nome)
            self.assertEqual(cols, ["0", "0", "0", "nunca"], nome)
        agentes = ("implementador", "auditor", "aceite")
        for nome in agentes:
            self.assertEqual(self.linha(s["Subagentes"], nome, 2)[1], ["0", "nunca"], nome)
        self.assertIsNone(self.acha(s["Skills"], "explorar"))
        self.assertIsNone(self.acha(s["Travas"], "Stop"))
        self.assertTrue(set(instaladas + agentes) <= self.nomes_do_resumo(s), s["resumo"])

    def test_R11_help_cita_repertorio(self):
        """R11. `claude-uso --help` cita `repertorio`."""
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--help"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("repertorio", r.stdout)

    def test_R12_skills_e_agentes_inexistentes(self):
        """R12. `--skills` e `--agentes` apontando para pasta que não existe: saída 0, sem
        instalados (não é erro)."""
        nada = self.tmp / "nao-existe"
        s = self.secoes(self.roda(skills=nada / "skills", agentes=nada / "agentes"))
        for nome in ("Skills", "Subagentes"):
            for l in s[nome]:
                self.assertNotEqual(l.split()[-1:], ["nunca"], l)
        self.assertEqual(self.nomes_do_resumo(s), {"nenhuma"}, s["resumo"])
        marca, cols = self.skill(s, "verificar")
        self.assertIn("(não instalada)", marca)
        self.assertEqual(cols[0], "2")

    def test_R12_so_skills_inexistente(self):
        """R12. Só `--skills` inexistente: saída 0, nenhuma skill instalada, e os
        subagentes instalados seguem valendo."""
        s = self.secoes(self.roda(skills=self.tmp / "nao-existe"))
        for l in s["Skills"]:
            self.assertNotEqual(l.split()[-1:], ["nunca"], l)
        self.assertIsNone(self.acha(s["Skills"], "parada"))
        self.assertEqual(self.linha(s["Subagentes"], "aceite", 2)[1], ["0", "nunca"])
        self.assertIn("aceite", self.nomes_do_resumo(s))
        self.assertNotIn("parada", self.nomes_do_resumo(s))

    def test_R12_so_agentes_inexistente(self):
        """R12. Só `--agentes` inexistente: saída 0, nenhum subagente instalado, e as
        skills instaladas seguem valendo."""
        s = self.secoes(self.roda(agentes=self.tmp / "nao-existe"))
        for l in s["Subagentes"]:
            self.assertNotEqual(l.split()[-1:], ["nunca"], l)
        self.assertIsNone(self.acha(s["Subagentes"], "aceite"))
        self.assertEqual(self.skill(s, "parada")[1], ["0", "0", "0", "nunca"])
        self.assertIn("parada", self.nomes_do_resumo(s))
        self.assertNotIn("aceite", self.nomes_do_resumo(s))


if __name__ == "__main__":
    unittest.main()
