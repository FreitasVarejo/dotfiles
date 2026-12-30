"""A extensão `skill` do pi (agents/pi/extensions/skill/): a skill chega ao modelo como no Claude Code.

A lógica (`skills.ts`) roda no Node, num HOME temporário, com um executor de script que só anota o que pediram.
No `pi` de verdade, contra o provedor falso de `pi_falso.py`, o que se confere é o que ele mandaria ao modelo e o que
rodou no disco."""

import fcntl
import json
import os
import pty
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import textwrap
import threading
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import test_pi_subagentes as subagentes
from pi_falso import PiFalso, textos

PKG = Path(__file__).resolve().parents[1]
MODULO = PKG / "pi" / "extensions" / "skill" / "skills.ts"
NODE = shutil.which("node")

#: Um leitor de frontmatter do tamanho destes testes; no `pi` quem lê é o `parseFrontmatter` dele.
PARSE = r"""
const parse = (texto) => {
  const achado = texto.match(/^---\n([\s\S]*?)\n---\n?([\s\S]*)$/)
  const pares = achado ? achado[1].split("\n").map((linha) => linha.split(/:\s*/)) : []
  return { frontmatter: Object.fromEntries(pares.map(([k, v]) => [k, v === "true" ? true : v])),
           body: achado ? achado[2] : texto }
}
"""


def skill(corpo, *campos, nome="s"):
    cabeca = "".join(campo + "\n" for campo in ("name: " + nome, "description: Faz " + nome, *campos))
    return "---\n" + cabeca + "---\n" + textwrap.dedent(corpo).lstrip("\n")


@unittest.skipUnless(NODE, "node não encontrado: a lógica só se testa com ele")
class Logica(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-skills-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.home.mkdir()

    def grava(self, rel, texto):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(texto, encoding="utf-8")
        return path

    def js(self, corpo):
        script = 'import * as m from "%s"\nconst home = %s\n%s\n%s' % (
            MODULO.as_uri(), json.dumps(str(self.home)), PARSE, corpo)
        env = dict(os.environ, HOME=str(self.home), PI_CODING_AGENT_DIR=str(self.tmp / "agent"))
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def pronto(self, corpo, args="", sessao="sessao-1", saida="SAIDA", roda=True, pasta="skills/s"):
        """O texto pronto de uma skill com este corpo, e os comandos e o ambiente que pediram para rodar."""
        arquivo = self.grava(pasta + "/SKILL.md", skill(corpo))
        return self.js("""
const pedidos = []
const rodar = async (comando, env) => { pedidos.push({ comando, env }); return %s }
const lida = m.ler({ nome: "s", arquivo: %s }, home, parse)
const texto = await m.textoPronto(lida, { args: %s, sessao: %s, rodar: %s ? rodar : undefined })
console.log(JSON.stringify({ texto, pedidos }))
""" % (json.dumps(saida), json.dumps(str(arquivo)), json.dumps(args), json.dumps(sessao), json.dumps(roda)))

    def test_os_argumentos_o_id_e_a_pasta_entram_em_todos_os_lugares(self):
        out = self.pronto("""
            Pedido: $ARGUMENTS. De novo: `$ARGUMENTS`.
            ```
            pendencias --sessao ${CLAUDE_SESSION_ID} ${CLAUDE_SKILL_DIR}/x
            ```
            """, args="arruma $& o $1", sessao="abc-123")
        pasta = str(self.home / "skills" / "s")
        self.assertIn("Pedido: arruma $& o $1. De novo: `arruma $& o $1`.", out["texto"])
        self.assertIn("pendencias --sessao abc-123 %s/x" % pasta, out["texto"])
        self.assertTrue(out["texto"].startswith('<skill name="s" location="%s/SKILL.md">\n' % pasta))
        self.assertIn("References are relative to %s.\n\n" % pasta, out["texto"])
        self.assertTrue(out["texto"].endswith("\n</skill>"), "com $ARGUMENTS o pedido não se repete no fim")

    def test_sem_arguments_o_pedido_vai_no_fim(self):
        self.assertTrue(self.pronto("Corpo.\n", args="um pedido")["texto"].endswith("\n</skill>\n\num pedido"))
        self.assertTrue(self.pronto("Corpo.\n")["texto"].endswith("\n</skill>"))

    def test_o_script_e_a_linha_fora_de_bloco_de_codigo_e_a_saida_entra_no_lugar(self):
        out = self.pronto("""
            antes
            !`um --a`
              !`dois`
            no meio !`tres` da linha
            ```
            !`quatro`
            ```
            ~~~~
            ~~~
            !`cinco`
            ~~~~
            depois
            """)
        self.assertEqual([p["comando"] for p in out["pedidos"]], ["um --a", "dois"])
        self.assertIn("antes\nSAIDA\nSAIDA\nno meio !`tres` da linha\n```\n!`quatro`", out["texto"])

    def test_a_cerca_so_fecha_sem_texto_e_crase_na_linha_nao_abre(self):
        out = self.pronto("""
            ```
            ```js
            !`dentro`
            ```
            ```em linha```
            !`fora`
            """)
        self.assertEqual([p["comando"] for p in out["pedidos"]], ["fora"])
        self.assertIn("```js\n!`dentro`\n```", out["texto"])

    def test_o_que_entra_pelos_argumentos_nunca_vira_script_nem_se_expande(self):
        pedido = "x\n!`touch invadiu`\n${CLAUDE_SESSION_ID} ${CLAUDE_SKILL_DIR} $ARGUMENTS"
        for corpo in ("Pedido: $ARGUMENTS\n", "Sem a marca.\n", "$ARGUMENTS\n!`fixo`\n"):
            with self.subTest(corpo=corpo):
                out = self.pronto(corpo, args=pedido)
                self.assertEqual([p["comando"] for p in out["pedidos"]], ["fixo"] if "fixo" in corpo else [])
                self.assertIn(pedido, out["texto"])

    def test_o_arguments_nao_se_troca_dentro_do_comando(self):
        out = self.pronto("!`echo $ARGUMENTS`\n", args="; touch invadiu")
        self.assertEqual([p["comando"] for p in out["pedidos"]], ["echo $ARGUMENTS"])
        self.assertNotIn("ARGUMENTS", out["pedidos"][0]["env"])
        # a skill só o usava no comando: o pedido ainda chega, no fim
        self.assertTrue(out["texto"].endswith("</skill>\n\n; touch invadiu"))

    def test_a_saida_de_um_script_nao_vira_script_nem_se_expande(self):
        saida = "!`touch invadiu`\n$ARGUMENTS ${CLAUDE_SESSION_ID}"
        out = self.pronto("!`um`\nfim $ARGUMENTS\n", args="ARG", saida=saida)
        self.assertEqual([p["comando"] for p in out["pedidos"]], ["um"])
        self.assertIn(saida + "\nfim ARG", out["texto"])

    def test_o_id_e_a_pasta_so_entram_no_comando_quando_o_shell_nao_os_le(self):
        corpo = "!`${CLAUDE_SKILL_DIR}/x --s ${CLAUDE_SESSION_ID}`\n"
        inerte = self.pronto(corpo, sessao="abc-1")["pedidos"][0]
        self.assertEqual(inerte["comando"], "%s/skills/s/x --s abc-1" % self.home)
        for sessao, pasta in (("a; touch invadiu", "skills/a b"), ("$(touch invadiu)", "skills/$(x)")):
            with self.subTest(sessao=sessao):
                pedido = self.pronto(corpo, sessao=sessao, pasta=pasta)["pedidos"][0]
                self.assertEqual(pedido["comando"], "${CLAUDE_SKILL_DIR}/x --s ${CLAUDE_SESSION_ID}")
                self.assertEqual(pedido["env"], {"CLAUDE_SESSION_ID": sessao,
                                                 "CLAUDE_SKILL_DIR": str(self.home / pasta)})

    def test_sem_poder_rodar_o_aviso_fica_no_lugar(self):
        out = self.pronto("!`um`\n", roda=False)
        self.assertEqual(out["pedidos"], [])
        self.assertIn("[script não rodou: a skill não é do pacote nem de pasta confiável]", out["texto"])
        self.assertNotIn("um", out["texto"].split("\n\n", 1)[1])

    def test_o_script_so_roda_no_pacote_ou_em_pasta_confiada(self):
        repo = self.home / "repo"
        self.grava("repo/.git/HEAD", "ref: refs/heads/main\n")
        alheia = self.grava("repo/.claude/skills/s/SKILL.md", skill("x\n"))
        emprestada = self.home / "repo/.claude/skills/emprestada"
        emprestada.mkdir()
        os.symlink(PKG / "skills" / "freitask" / "SKILL.md", emprestada / "SKILL.md")
        ligada = self.home / "repo/.claude/skills/ligada"
        os.symlink(PKG / "skills" / "freitask", ligada)
        arquivos = [PKG / "skills" / "freitask" / "SKILL.md", ligada / "SKILL.md", alheia, emprestada / "SKILL.md"]
        expr = "console.log(JSON.stringify(%s.map((a) => m.rodaScript(a, %s, home))))" % (
            json.dumps([str(a) for a in arquivos]), json.dumps(str(repo)))
        # o link só para o arquivo do pacote deixaria o `${CLAUDE_SKILL_DIR}` na pasta alheia
        self.assertEqual(self.js(expr), [True, True, False, False])
        self.grava(self.tmp / "agent" / "confianca-claude.json", json.dumps({str(repo): True}))
        self.assertEqual(self.js(expr), [True, True, True, True])

    def test_a_skill_que_o_deny_json_barra_nao_se_le(self):
        self.grava(".config/gh/hosts.yml", "SEGREDO-DE-MENTIRA\n")
        link = self.home / "skills" / "s" / "SKILL.md"
        link.parent.mkdir(parents=True)
        os.symlink(self.home / ".config/gh/hosts.yml", link)
        out = self.js("""
let erro = ""
try { m.ler({ nome: "s", arquivo: %s }, home, parse) } catch (e) { erro = e.message }
console.log(JSON.stringify(erro))
""" % json.dumps(str(link)))
        self.assertIn("deny.json", out)
        self.assertNotIn("SEGREDO", out)


@unittest.skipUnless(NODE, "node não encontrado: a lógica só se testa com ele")
class FerramentaDoAgente(unittest.TestCase):
    def test_o_skill_do_frontmatter_de_um_agente_vira_a_ferramenta_skill(self):
        agentes = PKG / "pi" / "extensions" / "subagentes" / "agentes.ts"
        script = """import * as m from "%s"
const def = (extra) => ({ nome: "a", descricao: "d", corpo: "", semFerramentas: [], origem: "pacote", ...extra })
const args = (extra) => m.argumentos(def(extra), { esforco: "low", mapa: {} }, "/").args
console.log(JSON.stringify([args({ ferramentas: ["Read", "Skill"] }), args({ semFerramentas: ["Skill"] })]))
""" % agentes.as_uri()
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        com, sem = json.loads(done.stdout)
        self.assertEqual(com[com.index("--tools") + 1], "read,skill")
        self.assertEqual(sem[sem.index("--exclude-tools") + 1], "skill")


class ComSkills(PiFalso):
    """O `pi` real com as extensões que dividem o caminho de uma skill, num repo com skills em `.claude/skills/`."""

    extensoes = ("apelidos", "contexto", "historico", "skill", "travas")

    def setUp(self):
        super().setUp()
        self.env["XDG_RUNTIME_DIR"] = str(self.tmp / "run")
        shutil.rmtree(self.proj / ".git")
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.configura(str(PKG / "skills"), str(self.proj / ".claude" / "skills"))

    def configura(self, *skills):
        self.grava(self.agent / "settings.json", json.dumps({"skills": list(skills)}))

    def nova(self, nome, corpo, *campos):
        self.grava("proj/.claude/skills/%s/SKILL.md" % nome, skill(corpo, *campos, nome=nome))

    def confia(self, resposta=True):
        self.grava(self.agent / "confianca-claude.json", json.dumps({str(self.proj): resposta}))

    def recebido(self, pedido=0):
        """A última mensagem do dono no `pedido` ao modelo."""
        mensagens = [m for m in self.provedor.pedidos[pedido]["messages"] if m["role"] == "user"]
        return textos(mensagens[-1:], "user")

    def digita(self, texto, *args):
        self.pi("-p", *(args or ("--no-session",)), texto)
        return self.recebido()

    def vault(self):
        """O que o script da `freitask` lê: a skill em `~/.claude/skills/`, um vault e o `vault-vinculos` do repo."""
        (self.home / ".claude").mkdir(exist_ok=True)
        (self.home / ".claude" / "skills").symlink_to(PKG / "skills")
        self.grava("ObsidianVault/projects/horta/horta.md", "# Horta\n\nESCOPO-DA-HORTA\n")
        (self.home / "ObsidianVault/projects/horta/tasks").mkdir()
        binarios = self.tmp / "bin"
        binarios.mkdir()
        (binarios / "vault-vinculos").symlink_to(PKG.parent / "vault" / ".local" / "bin" / "vault-vinculos")
        self.env["PATH"] = "%s:%s" % (binarios, self.env["PATH"])


class DigitadaNoPi(ComSkills):
    def test_o_nome_digitado_chega_com_os_argumentos_o_id_a_pasta_e_a_saida(self):
        self.confia()
        self.nova("s", """
            Pedido: $ARGUMENTS
            Sessão: ${CLAUDE_SESSION_ID}
            Pasta: ${CLAUDE_SKILL_DIR}
            !`${CLAUDE_SKILL_DIR}/dados.sh ${CLAUDE_SESSION_ID}`
            """)
        script = self.grava("proj/.claude/skills/s/dados.sh", '#!/bin/sh\necho "DADOS de $1 em $(basename "$PWD")"\n')
        script.chmod(0o755)
        lido = self.digita("/s faça isto", "--no-session", "--session-id", "sessao-de-teste")
        self.assertIn("Pedido: faça isto\n", lido)
        self.assertIn("Sessão: sessao-de-teste\n", lido)
        self.assertIn("Pasta: %s/.claude/skills/s\n" % self.proj, lido)
        self.assertIn("DADOS de sessao-de-teste em proj", lido)
        self.assertNotIn("dados.sh", lido)
        self.assertTrue(lido.startswith('<skill name="s" location="%s/.claude/skills/s/SKILL.md">' % self.proj))

    def test_a_skill_do_pacote_roda_o_script_sem_confianca_na_pasta(self):
        self.vault()
        lido = self.digita("/freitask regar a horta")
        self.assertIn("- `horta` — ESCOPO-DA-HORTA", lido)
        self.assertIn("O pedido do dono: regar a horta", lido)
        self.assertNotIn("contexto.sh`\n\n## 1.", lido)

    def test_o_fechar_passa_o_id_certo_ao_pendencias(self):
        lido = self.digita("/fechar", "--no-session", "--session-id", "sessao-de-teste")
        self.assertIn("pendencias --sessao sessao-de-teste --plano", lido)
        self.assertNotIn("CLAUDE_SESSION_ID", lido)

    def test_o_script_passa_pelo_deny_json_e_o_motivo_entra_no_lugar(self):
        self.confia()
        self.grava(".config/gh/hosts.yml", "SEGREDO-DE-MENTIRA\n")
        self.nova("s", "!`cat ~/.config/gh/hosts.yml`\nDEPOIS\n")
        lido = self.digita("/s")
        self.assertIn("Barrado pela regra Read(~/.config/gh/hosts.yml) (deny.json)", lido)
        self.assertIn("DEPOIS", lido)
        self.assertNotIn("SEGREDO-DE-MENTIRA", json.dumps(self.provedor.pedidos))

    def test_o_script_passa_pelas_travas(self):
        self.confia()
        task = self.grava("ObsidianVault/projects/p/tasks/t.md", "x\n")
        self.nova("s", "!`rm %s`\n" % task)
        self.assertIn("freitask", self.digita("/s"))
        self.assertTrue(task.exists())

    def test_sem_tela_o_que_perguntaria_e_recusado_com_o_motivo(self):
        self.confia()
        self.nova("s", "!`git push origin main; touch rodou`\n")
        lido = self.digita("/s")
        self.assertIn("não há tela para perguntar", lido)
        self.assertIn("Bash(git push*)", lido)
        self.assertFalse((self.proj / "rodou").exists())

    def test_na_tela_o_dono_aprova_ou_nao_o_script(self):
        self.confia()
        self.grava("proj/.claude/settings.json", json.dumps({"permissions": {"ask": ["Bash(touch*)"]}}))
        self.nova("s", "!`touch rodou && echo FEITO`\n")
        for sim in (False, True):
            with self.subTest(sim=sim):
                self.provedor.pedidos.clear()
                dialogos = self.rpc().conversa("/s", lambda _: {"confirmed": sim})
                self.assertEqual(len(dialogos), 1)
                self.assertIn("Script da skill s:\ntouch rodou && echo FEITO", dialogos[0]["message"])
                self.assertEqual((self.proj / "rodou").exists(), sim)
                self.assertIn("FEITO" if sim else "O dono não aprovou", self.recebido())

    def test_o_script_que_falha_entrega_o_erro_e_a_skill_abre(self):
        self.confia()
        self.nova("s", "ANTES\n!`echo QUEBROU >&2; exit 3`\nDEPOIS\n")
        lido = self.digita("/s")
        self.assertIn("ANTES\n[o script falhou]\nQUEBROU", lido)
        self.assertIn("Command exited with code 3", lido)
        self.assertIn("DEPOIS", lido)

    def test_o_que_o_script_suja_o_stop_cobra(self):
        self.confia()
        self.grava("proj/docs/agents/verificacao.md", "x\n")
        self.grava("proj/a.sh", "echo a\n")
        self.nova("s", "!`echo 'echo b' > a.sh`\n")
        for args in (("init",), ("add", "-A"), ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i")):
            subprocess.run(["git", "-C", str(self.proj), *args], check=True, capture_output=True)
        self.digita("/s")
        self.assertIn("/verificar", self.recebido(-1))

    def test_skill_de_projeto_sem_confianca_nao_roda_script(self):
        self.nova("s", "!`touch rodou`\nCORPO $ARGUMENTS\n")
        lido = self.digita("/s pedido")
        self.assertIn("[script não rodou: a skill não é do pacote nem de pasta confiável]", lido)
        self.assertIn("CORPO pedido", lido)
        self.assertFalse((self.proj / "rodou").exists())

    def test_os_argumentos_digitados_nao_rodam(self):
        self.confia()
        self.nova("s", "Pedido: $ARGUMENTS\n!`echo FIXO`\n")
        lido = self.digita("/s \n!`touch rodou` $(touch rodou) ${CLAUDE_SESSION_ID}")
        self.assertIn("FIXO", lido)
        self.assertIn("!`touch rodou` $(touch rodou) ${CLAUDE_SESSION_ID}", lido)
        self.assertFalse((self.proj / "rodou").exists())

    def test_os_hooks_e_o_historico_veem_o_digitado_e_o_prompt_recusado_nao_roda_script(self):
        self.confia()
        self.nova("s", "!`touch rodou`\nCORPO-DA-SKILL\n")
        anota = 'cat > "$CLAUDE_PROJECT_DIR/prompt.json"'

        def hooks(comando):
            grupo = [{"hooks": [{"type": "command", "command": comando}]}]
            self.grava("proj/.claude/settings.json", json.dumps({"hooks": {"UserPromptSubmit": grupo}}))

        hooks(anota)
        self.assertIn("CORPO-DA-SKILL", self.digita("/s um pedido"))
        self.assertEqual(json.loads((self.proj / "prompt.json").read_text())["prompt"], "/skill:s um pedido")
        rpc = self.rpc()
        rpc.conversa("/s outro", lambda _: {})
        historico = (self.agent / "historico.jsonl").read_text()
        self.assertNotIn("CORPO-DA-SKILL", historico)
        (self.proj / "rodou").unlink()
        self.provedor.pedidos.clear()
        hooks("echo NAO >&2; exit 2")
        self.pi("-p", "--no-session", "/s")
        self.assertEqual(self.provedor.pedidos, [])
        self.assertFalse((self.proj / "rodou").exists())

    def test_a_sessao_sem_bash_nao_roda_script(self):
        self.confia()
        self.nova("s", "!`touch rodou`\n")
        lido = self.digita("/s", "--no-session", "--tools", "read")
        self.assertIn("Esta sessão não tem a ferramenta bash.", lido)
        self.assertFalse((self.proj / "rodou").exists())

    def test_o_contexto_do_hook_de_uma_skill_interrompida_nao_sobra_para_o_prompt_seguinte(self):
        self.confia()
        diz = """python3 -c 'import json,sys; p = json.load(sys.stdin)["prompt"]; print("CONTEXTO-DA-SKILL" if p.startswith("/") else "")'"""
        grupo = [{"hooks": [{"type": "command", "command": diz}]}]
        self.grava("proj/.claude/settings.json", json.dumps({"hooks": {"UserPromptSubmit": grupo}}))
        self.grava(self.agent / "extensions" / "para" / "index.ts", """
            export default function (pi) {
              pi.events.on("skills:expandir", (dados) => {
                dados.responde(Promise.resolve(dados.digitado.startsWith("/") ? {} : undefined))
              })
            }
        """)
        (self.agent / "extensions" / "skill").unlink()
        rpc = self.rpc()
        rpc.pede("prompt", message="/s")
        rpc.conversa("depois", None)
        (pedido,) = self.provedor.pedidos
        self.assertNotIn("CONTEXTO-DA-SKILL", textos(pedido["messages"], "user", "system", "developer"))

    def test_sem_a_extensao_travas_o_script_nao_roda(self):
        self.confia()
        (self.agent / "extensions" / "travas").unlink()
        self.nova("s", "!`touch rodou`\nCORPO\n")
        # sem as travas ninguém pede a expansão: quem expande é o pi, que não roda nada
        self.assertIn("CORPO", self.digita("/skill:s"))
        self.assertFalse((self.proj / "rodou").exists())


class FerramentaNoPi(ComSkills):
    def chama(self, nome, **args):
        """O que o modelo falso lê da ferramenta `skill` chamada com este nome."""
        self.provedor.pedidos.clear()
        self.provedor.respostas = [("skill", dict({"name": nome}, **args))]
        self.pi("-p", "--no-session", "--session-id", "sessao-de-teste", "faça")
        return textos([m for m in self.provedor.pedidos[1]["messages"] if m["role"] == "tool"], "tool")

    def test_a_secao_do_prompt_manda_usar_a_ferramenta_e_nao_lista_a_so_do_dono(self):
        self.nova("do-modelo", "x\n")
        self.nova("do-dono", "x\n", "disable-model-invocation: true")
        self.pi("-p", "--no-session", "oi")
        sistema = textos(self.provedor.pedidos[0]["messages"], "system", "developer")
        self.assertIn("<skills>\nAs skills abaixo", sistema)
        self.assertIn("com a ferramenta `skill`", sistema)
        self.assertNotIn("Use the read tool to load a skill", sistema)
        self.assertNotIn("SKILL.md</location>", sistema)
        self.assertIn("<name>do-modelo</name>", sistema)
        self.assertIn("<name>freitask</name>", sistema)
        self.assertNotIn("<name>do-dono</name>", sistema)
        self.assertNotIn("<name>fechar</name>", sistema)

    def test_a_freitask_chamada_pelo_modelo_traz_os_projetos_e_os_escopos(self):
        self.vault()
        lido = self.chama("freitask", args="regar a horta")
        self.assertIn("## projetos do vault e o escopo de cada um", lido)
        self.assertIn("- `horta` — ESCOPO-DA-HORTA", lido)
        self.assertIn("O pedido do dono: regar a horta", lido)

    def test_o_nome_com_barra_vale_e_o_id_e_o_da_sessao(self):
        self.nova("s", "id ${CLAUDE_SESSION_ID} $ARGUMENTS\n")
        for nome in ("s", "/s", "skill:s"):
            with self.subTest(nome=nome):
                self.assertIn("id sessao-de-teste um pedido", self.chama(nome, args="um pedido"))

    def test_a_so_do_dono_e_recusada_e_nao_roda_script(self):
        self.confia()
        self.nova("s", "!`touch rodou`\nCORPO-SECRETO\n", "disable-model-invocation: true")
        lido = self.chama("s")
        self.assertIn("só o dono abre, digitando /s", lido)
        self.assertNotIn("CORPO-SECRETO", lido)
        self.assertFalse((self.proj / "rodou").exists())
        self.assertIn("só o dono abre", self.chama("fechar"))
        self.provedor.pedidos.clear()
        self.assertIn("CORPO-SECRETO", self.digita("/s"))

    def test_o_script_da_ferramenta_passa_pelas_regras(self):
        self.confia()
        self.nova("s", "!`git push; touch rodou`\n")
        lido = self.chama("s")
        self.assertIn("não há tela para perguntar", lido)
        self.assertFalse((self.proj / "rodou").exists())

    def test_o_deny_de_skill_do_projeto_barra_a_ferramenta(self):
        self.confia()
        self.grava("proj/.claude/settings.json", json.dumps({"permissions": {"deny": ["Skill(s)"]}}))
        self.nova("s", "CORPO-SECRETO\n")
        self.nova("sobra", "OUTRA\n")
        for nome, args in (("s", ""), ("/s", "um pedido"), ("skill:s", "")):
            with self.subTest(nome=nome):
                lido = self.chama(nome, args=args)
                self.assertIn("Barrado pela regra Skill(s)", lido)
                self.assertNotIn("CORPO-SECRETO", lido)
        self.assertIn("OUTRA", self.chama("sobra"))

    def test_o_hook_de_matcher_skill_do_projeto_ve_o_nome_e_barra(self):
        self.confia()
        anota = 'cat > "$CLAUDE_PROJECT_DIR/hook.json"; echo NAO >&2; exit 2'
        grupo = [{"matcher": "Skill", "hooks": [{"type": "command", "command": anota}]}]
        self.grava("proj/.claude/settings.json", json.dumps({"hooks": {"PreToolUse": grupo}}))
        self.nova("s", "CORPO-SECRETO\n")
        lido = self.chama("/s", args="um pedido")
        self.assertIn("NAO", lido)
        self.assertNotIn("CORPO-SECRETO", lido)
        visto = json.loads((self.proj / "hook.json").read_text())
        self.assertEqual((visto["tool_name"], visto["tool_input"]), ("Skill", {"skill": "s", "args": "um pedido"}))

    def test_sem_a_ferramenta_ativa_fica_a_secao_do_pi(self):
        self.pi("-p", "--no-session", "--tools", "read", "oi")
        sistema = textos(self.provedor.pedidos[0]["messages"], "system", "developer")
        self.assertIn("Use the read tool to load a skill", sistema)
        self.assertNotIn("com a ferramenta `skill`", sistema)

    def test_skill_que_nao_existe_diz_quais_ha(self):
        lido = self.chama("nada")
        self.assertIn("não há skill nada (há: ", lido)
        self.assertIn("freitask", lido)


class Tela:
    """O `pi` de tela cheia num pseudoterminal."""

    def __init__(self, argv, env, cwd):
        mestre, escravo = pty.openpty()
        fcntl.ioctl(escravo, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        self.proc = subprocess.Popen(argv, env=dict(env, TERM="xterm-256color"), cwd=cwd, stdin=escravo,
                                     stdout=escravo, stderr=escravo, start_new_session=True)
        os.close(escravo)
        self.mestre, self.lido = mestre, bytearray()
        self.leitor = threading.Thread(target=self._le, daemon=True)
        self.leitor.start()

    def _le(self):
        try:
            while pedaco := os.read(self.mestre, 65536):
                self.lido += pedaco
        except OSError:
            pass

    def texto(self):
        return re.sub(r"\x1b(\[[0-9;?<>=]*[ -/]*[@-~]|[\]_P][^\x07\x1b]*(\x07|\x1b\\))", "",
                      self.lido.decode(errors="replace"))

    def esc(self):
        os.write(self.mestre, b"\x1b")

    def fecha(self):
        self.proc.kill()
        self.proc.wait()
        self.leitor.join(5)
        os.close(self.mestre)


class SkillSeparada(ComSkills):
    """A skill com `context: fork`: roda num subagente, com o `pi` de verdade dos dois lados. O provedor falso
    responde pelo roteiro de quem pede: o do subagente começa pelo bloco da skill, ou por `FILHA`."""

    extensoes = ("apelidos", "contexto", "skill", "subagentes", "travas")

    def setUp(self):
        super().setUp()
        self.principal, self.filha = [], []
        self.provedor.escolhe = self.escolhe
        self.addCleanup(subagentes.Central.mata_sobras, self)
        self.grava(".config/opencode/modelos.json", json.dumps({"opus": "falso/outro"}))
        self.grava(self.agent / "models.json", json.dumps({"providers": {"falso": {
            "baseUrl": self.provedor.url, "apiKey": "nada", "api": "openai-completions",
            "models": [{"id": "m"}, {"id": "outro", "reasoning": True}]}}}))

    def e_da_filha(self, pedido):
        return subagentes.primeiro_pedido(pedido).startswith(("<skill ", "FILHA"))

    def escolhe(self, pedido):
        roteiro = self.filha if self.e_da_filha(pedido) else self.principal
        return roteiro.pop(0) if roteiro else "ok"

    def da_filha(self):
        return [p for p in self.provedor.pedidos if self.e_da_filha(p)]

    def da_principal(self):
        return [p for p in self.provedor.pedidos if not self.e_da_filha(p)]

    def conversa_de(self, pedido):
        """Tudo o que o modelo lê neste pedido, menos o prompt de sistema."""
        return textos(pedido["messages"], "user", "assistant", "tool")

    def test_a_verificar_digitada_roda_num_subagente_sem_a_conversa(self):
        self.principal = ["ok", "LI-O-RELATORIO"]
        self.filha = ["RELATORIO-DA-FILHA"]
        rpc = self.rpc()
        rpc.conversa("SEGREDO-DA-CONVERSA", None)
        rpc.conversa("/verificar /uma/raiz", None)
        antes, filha, depois = self.provedor.pedidos
        self.assertEqual([self.e_da_filha(p) for p in (antes, filha, depois)], [False, True, False])
        self.assertIn("# Verificar a mudança", self.conversa_de(filha))
        self.assertIn("/uma/raiz", self.conversa_de(filha))
        self.assertNotIn("SEGREDO", self.conversa_de(filha))
        self.assertEqual((filha["model"], depois["model"]), ("outro", "m"))
        self.assertEqual(filha["reasoning_effort"], "high")
        recebido = textos(depois["messages"][-1:], "user")
        self.assertIn("`/verificar /uma/raiz` rodou num subagente, sem ver esta conversa", recebido)
        self.assertIn("RELATORIO-DA-FILHA", recebido)
        self.assertNotIn("# Verificar a mudança", self.conversa_de(depois))

    def test_a_trava_do_stop_pede_a_verificar_e_ela_roda_separada(self):
        self.grava("proj/docs/agents/verificacao.md", "# Portões\n")
        self.principal = [("bash", {"command": "echo x > novo.py"}), "pronto", ("skill", {"name": "verificar"}), "fim"]
        self.filha = ["RELATORIO-DA-FILHA"]
        self.pi("-p", "--no-session", "faça SEGREDO-DA-CONVERSA")
        (filha,) = self.da_filha()
        self.assertNotIn("SEGREDO", self.conversa_de(filha))
        cobranca = textos(self.da_principal()[2]["messages"][-1:], "user")
        self.assertIn("verificar", cobranca)
        self.assertIn("RELATORIO-DA-FILHA", textos(self.da_principal()[-1]["messages"], "tool"))

    def test_pela_ferramenta_o_que_volta_e_o_relatorio(self):
        self.nova("s", "CORPO-DA-SKILL $ARGUMENTS\n", "context: fork")
        self.principal = [("skill", {"name": "s", "args": "so isto"}), "fim"]
        self.filha = ["RELATORIO-DA-FILHA"]
        self.pi("-p", "--no-session", "faça SEGREDO-DA-CONVERSA")
        (filha,) = self.da_filha()
        self.assertIn("CORPO-DA-SKILL so isto", self.conversa_de(filha))
        self.assertNotIn("SEGREDO", self.conversa_de(filha))
        self.assertEqual(filha["model"], "m")
        lido = textos(self.da_principal()[-1]["messages"], "tool")
        self.assertEqual(lido, "RELATORIO-DA-FILHA")

    def test_a_tarefa_do_subagente_termina_mandando_seguir_a_skill(self):
        """Só com o texto da skill, o modelo às vezes responde que entendeu e não faz nada."""
        ordem = "Siga agora as instruções desta skill, até o fim, e devolva o resultado que ela pede."
        self.nova("s", "CORPO-DA-SKILL\n", "context: fork")
        self.nova("junto", "CORPO-JUNTO\n")
        casos = [("/s", "</skill>"), ("/s um pedido", "</skill>\n\num pedido"), ("use a s", "</skill>")]
        for mensagem, antes in casos:
            with self.subTest(mensagem=mensagem):
                self.provedor.pedidos.clear()
                self.principal = [("skill", {"name": "s"}), "fim"] if mensagem == "use a s" else []
                self.pi("-p", "--no-session", mensagem)
                (filha,) = self.da_filha()
                self.assertTrue(subagentes.primeiro_pedido(filha).endswith(antes + "\n\n" + ordem))
        self.provedor.pedidos.clear()
        self.pi("-p", "--no-session", "/junto")
        self.assertIn("CORPO-JUNTO", self.conversa_de(self.provedor.pedidos[0]))
        self.assertNotIn(ordem, self.conversa_de(self.provedor.pedidos[0]))

    def test_a_aprovacao_do_subagente_aparece_na_tela_principal(self):
        self.confia()
        self.nova("s", "rode\n", "context: fork")
        for escolha in ("No", "Yes"):
            with self.subTest(escolha=escolha):
                self.provedor.pedidos.clear()
                self.principal = [("skill", {"name": "s"}), "fim"]
                self.filha = [("bash", {"command": "git push; touch rodou"}), "fim"]
                (dialogo,) = self.rpc().conversa("faça", lambda _: {"value": escolha})
                self.assertIn("git push", dialogo["title"])
                self.assertEqual((self.proj / "rodou").exists(), escolha == "Yes")

    def test_num_subagente_que_nao_lanca_outro_a_skill_e_seguida_ali(self):
        self.nova("s", "CORPO-DA-SKILL\n", "context: fork")
        self.principal = [("agent", {"subagent_type": "implementador", "description": "d", "prompt": "FILHA faça"}), "fim"]
        self.filha = [("skill", {"name": "s"}), "fim"]
        self.pi("-p", "--no-session", "lance")
        self.assertIn("CORPO-DA-SKILL", textos(self.da_filha()[-1]["messages"], "tool"))
        self.assertEqual({subagentes.primeiro_pedido(p) for p in self.da_filha()}, {"FILHA faça"})

    def tela(self, mensagem):
        tela = Tela(["pi", "--provider", "falso", "--model", "m", "--no-session", mensagem], self.env, str(self.proj))
        self.addCleanup(tela.fecha)
        return tela

    def ve(self, tela, condicao):
        self.assertTrue(subagentes.espera_ate(condicao, 60), tela.texto()[-3000:])

    def dormindo(self):
        return [linha for _, linha in subagentes.processos(self.tmp) if "sleep 60" in linha]

    def test_na_tela_o_esc_para_o_subagente_da_skill_digitada(self):
        self.confia()
        self.nova("s", "rode\n", "context: fork")
        self.filha = [("bash", {"command": "sleep 60"}), "fim"]
        tela = self.tela("/s")
        self.ve(tela, self.dormindo)
        tela.esc()
        self.ve(tela, lambda: "Skill s interrompida." in tela.texto())
        self.ve(tela, lambda: not self.dormindo())
        self.assertEqual(self.da_principal(), [])

    def test_na_tela_o_esc_do_insert_do_vim_nao_para_o_subagente(self):
        (self.agent / "extensions" / "vim").symlink_to(PKG / "pi" / "extensions" / "vim")
        self.confia()
        self.nova("s", "rode\n", "context: fork")
        self.filha = [("bash", {"command": "sleep 60"}), "fim"]
        tela = self.tela("/s")
        self.ve(tela, self.dormindo)
        tela.esc()
        self.ve(tela, lambda: "NORMAL" in tela.texto())
        self.assertNotIn("interrompida", tela.texto())
        self.assertTrue(self.dormindo())
        tela.esc()
        self.ve(tela, lambda: "Skill s interrompida." in tela.texto())
        self.ve(tela, lambda: not self.dormindo())

    def test_na_tela_o_esc_de_um_pedido_de_aprovacao_e_dele(self):
        self.confia()
        self.nova("s", "rode\n", "context: fork")
        self.filha = [("bash", {"command": "git push; touch rodou"}), "RELATORIO-DA-FILHA"]
        tela = self.tela("/s")
        self.ve(tela, lambda: "git push; touch rodou" in tela.texto() and "Yes" in tela.texto())
        tela.esc()
        self.ve(tela, self.da_principal)
        self.assertIn("RELATORIO-DA-FILHA", self.conversa_de(self.da_principal()[0]))
        self.assertFalse((self.proj / "rodou").exists())


if __name__ == "__main__":
    unittest.main()
