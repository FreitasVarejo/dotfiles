"""A extensão `rewind` do pi (agents/pi/extensions/rewind/): as cópias de antes de cada `edit` e `write` e o `/rewind`.

`copias.ts` roda no Node sobre uma pasta temporária. O `index.ts` roda no `pi` de verdade em modo RPC, contra o
provedor falso de `pi_falso.py`: o que se confere são os arquivos no disco, os diálogos e o que o modelo lê depois."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import test_pi_subagentes as subagentes
from pi_falso import PiFalso, Rpc, textos

PKG = Path(__file__).resolve().parents[1]
COPIAS = PKG / "pi" / "extensions" / "rewind" / "copias.ts"
NODE = shutil.which("node")
# Bytes que não são UTF-8.
BINARIO = b"\xff\xfe\x00antes\x80\n"

CONVERSA_E_ARQUIVOS = "Conversa e arquivos"
SO_CONVERSA = "Só a conversa"
SO_ARQUIVOS = "Só os arquivos"


def modo(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


@unittest.skipUnless(NODE, "node não encontrado: as cópias só se testam com ele")
class Copias(unittest.TestCase):
    """`copias.ts` no Node: cada teste é um roteiro de JavaScript sobre `c` (as cópias) e `p` (a pasta de trabalho)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-copias-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.work, self.guarda = self.tmp / "work", self.tmp / "rewind" / "s"
        self.work.mkdir()

    def roda(self, corpo):
        script = """
import { Copias, chave, limpar, DIAS } from "%s"
import * as fs from "node:fs"
import { join } from "node:path"
const p = (nome) => join(%s, nome), c = new Copias(%s), out = []
const escreve = (nome, conteudo) => { const id = c.antes(p(nome)); fs.writeFileSync(p(nome), conteudo); c.depois(id) }
const espera = () => { const t = Date.now(); while (Date.now() === t) ; return Date.now() }
const volta = (desde) => c.planejar(desde).filter((i) => !i.naoVolta).map((i) => c.aplicar(i))
%s
console.log(JSON.stringify(out))
""" % (COPIAS.as_uri(), json.dumps(str(self.work)), json.dumps(str(self.guarda)), corpo)
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_volta_os_bytes_e_o_modo_e_apaga_o_que_a_sessao_criou(self):
        (self.work / "bin").write_bytes(BINARIO)
        os.chmod(self.work / "bin", 0o751)
        self.roda("""
const t = espera()
escreve("bin", "depois")
fs.chmodSync(p("bin"), 0o600)
escreve("novo", "criado")
escreve("bin", "outra")
volta(t)
""")
        self.assertEqual((self.work / "bin").read_bytes(), BINARIO)
        self.assertEqual(modo(self.work / "bin"), 0o751)
        self.assertFalse((self.work / "novo").exists())

    def test_o_arquivo_apagado_por_fora_volta_com_o_modo_e_a_pasta(self):
        (self.work / "d").mkdir()
        (self.work / "d" / "a").write_text("um\n")
        os.chmod(self.work / "d" / "a", 0o640)
        porfora = self.roda("""
const t = espera()
escreve("d/a", "dois")
fs.rmSync(p("d"), { recursive: true })
out.push(c.planejar(t)[0].porFora)
volta(t)
""")
        self.assertEqual(porfora, [True])
        self.assertEqual(((self.work / "d" / "a").read_text(), modo(self.work / "d" / "a")), ("um\n", 0o640))

    def test_so_o_dono_le_as_copias_e_elas_ficam_fora_da_pasta_de_trabalho(self):
        (self.work / "a").write_text("segredo\n")
        os.chmod(self.work / "a", 0o644)
        self.roda('escreve("a", "novo")')
        arquivos = [p for p in (self.tmp / "rewind").rglob("*")]
        self.assertTrue(any(p.name == "diario.jsonl" for p in arquivos))
        for path in [self.tmp / "rewind", *arquivos]:
            self.assertEqual(modo(path), 0o700 if path.is_dir() else 0o600, path)

    def test_o_que_mudou_por_fora_depois_ou_entre_as_escritas_fica_marcado(self):
        for nome in ("depois", "entre", "quieto", "igual"):
            (self.work / nome).write_text("0\n")
        marcas = self.roda("""
const t = espera()
for (const n of ["depois", "entre", "quieto", "igual"]) escreve(n, "1")
fs.writeFileSync(p("depois"), "fora")
fs.writeFileSync(p("entre"), "fora")
escreve("entre", "2")
fs.writeFileSync(p("igual"), "0\\n")
out.push(...c.planejar(t).map((i) => [i.caminho.split("/").pop(), i.porFora]))
""")
        # o que já está como antes não entra
        self.assertEqual(sorted(marcas), [["depois", True], ["entre", True], ["quieto", False]])

    def test_a_volta_entra_no_diario_e_nao_marca_o_mesmo_arquivo_de_novo(self):
        (self.work / "a").write_text("0\n")
        out = self.roda("""
const t0 = espera()
escreve("a", "1")
const t1 = espera()
escreve("a", "2")
fs.writeFileSync(p("a"), "fora")
volta(t1)
out.push(fs.readFileSync(p("a"), "utf8"))
espera()
escreve("a", "3")
out.push(c.planejar(t0).map((i) => i.porFora))
volta(t0)
out.push(fs.readFileSync(p("a"), "utf8"))
""")
        self.assertEqual(out, ["1", [False], "0\n"])

    def test_link_simbolico_e_fisico_nao_voltam_e_o_alvo_fica(self):
        (self.work / "alvo").write_text("alvo\n")
        (self.work / "um").write_text("um\n")
        os.symlink("alvo", self.work / "simbolico")
        os.link(self.work / "um", self.work / "dois")
        out = self.roda("""
const t = espera()
escreve("simbolico", "escrito pelo link")
escreve("um", "escrito no fisico")
out.push(...c.planejar(t).map((i) => [i.caminho.split("/").pop(), i.naoVolta]))
volta(t)
""")
        self.assertEqual(out, [["simbolico", "é um link"], ["um", "tem mais de um nome (link físico)"]])
        self.assertEqual((self.work / "alvo").read_text(), "escrito pelo link")
        self.assertEqual((self.work / "dois").read_text(), "escrito no fisico")

    def test_o_link_posto_depois_no_lugar_do_arquivo_ou_da_pasta_nao_e_seguido(self):
        (self.work / "a").write_text("0\n")
        (self.work / "d").mkdir()
        (self.work / "d" / "b").write_text("0\n")
        (self.work / "fora").mkdir()
        (self.work / "fora" / "a").write_text("de fora\n")
        (self.work / "fora" / "b").write_text("de fora\n")
        out = self.roda("""
const t = espera()
escreve("a", "1")
escreve("d/b", "1")
fs.rmSync(p("a"))
fs.symlinkSync(p("fora/a"), p("a"))
fs.rmSync(p("d"), { recursive: true })
fs.symlinkSync(p("fora"), p("d"))
out.push(...c.planejar(t).map((i) => i.naoVolta))
volta(t)
""")
        self.assertEqual(out, ["é um link", "a pasta dele virou um link"])
        self.assertEqual((self.work / "fora" / "a").read_text(), "de fora\n")
        self.assertEqual((self.work / "fora" / "b").read_text(), "de fora\n")

    def test_o_que_muda_entre_a_pergunta_e_a_volta_nao_e_sobrescrito(self):
        (self.work / "a").write_text("0\n")
        out = self.roda("""
const t = espera()
escreve("a", "1")
const [item] = c.planejar(t)
fs.writeFileSync(p("a"), "chegou depois")
try { c.aplicar(item) } catch (e) { out.push(e.message) }
""")
        self.assertEqual(out, ["mudou enquanto se perguntava"])
        self.assertEqual((self.work / "a").read_text(), "chegou depois")

    def test_o_que_nao_da_para_ler_nao_volta_e_o_resto_volta(self):
        (self.work / "d").mkdir()
        (self.work / "d" / "a").write_text("0\n")
        (self.work / "b").write_text("0\n")
        out = self.roda("""
const t = espera()
escreve("d/a", "1")
escreve("b", "1")
fs.rmSync(p("d"), { recursive: true })
fs.writeFileSync(p("d"), "virou arquivo")
out.push(...c.planejar(t).map((i) => i.naoVolta ?? "volta"))
volta(t)
""")
        self.assertEqual(out, ["não dá para ler: ENOTDIR", "volta"])
        self.assertEqual((self.work / "b").read_text(), "0\n")

    def test_a_copia_estragada_nao_e_posta_no_lugar_do_arquivo(self):
        (self.work / "a").write_text("conteudo original inteiro\n")
        out = self.roda("""
const t = espera()
escreve("a", "novo")
const [item] = c.planejar(t)
fs.writeFileSync(join(c.pasta, "copias", item.alvo.hash), "conte")
try { c.aplicar(item) } catch (e) { out.push(e.message) }
out.push(fs.readdirSync(join(c.pasta, "copias")).every((n) => /^[0-9a-f]{64}$/.test(n)))
""")
        self.assertEqual(out, ["a cópia dele está estragada", True])
        self.assertEqual((self.work / "a").read_text(), "novo")

    def test_as_copias_paradas_ha_muito_sao_apagadas_menos_a_atual(self):
        raiz = self.tmp / "rewind"
        for nome in ("velha", "nova", "s"):
            (raiz / nome).mkdir(parents=True)
            (raiz / nome / "diario.jsonl").write_text("")
        for nome in ("velha", "s"):
            os.utime(raiz / nome / "diario.jsonl", (time.time() - 40 * 86400,) * 2)
        self.roda("limpar(%s, c.pasta)" % json.dumps(str(raiz)))
        self.assertEqual(sorted(p.name for p in raiz.iterdir()), ["nova", "s"])


class ComRewind(PiFalso):
    """O `pi` real com `contexto`, `travas` e `rewind`, em modo RPC."""

    extensoes = ("contexto", "travas", "rewind")

    def setUp(self):
        super().setUp()
        self.env["XDG_RUNTIME_DIR"] = str(self.tmp / "run")

    def abre(self, *args):
        rpc = Rpc(["pi", "--mode", "rpc", "--provider", "falso", "--model", "m", *(args or ("--no-session",))],
                  self.env, str(self.proj))
        self.addCleanup(rpc.fecha)
        return rpc

    def pede(self, rpc, mensagem, *roteiro, responde=lambda _: {"value": "Yes"}):
        """Um pedido do dono, com as chamadas que o modelo falso faz; devolve o que ele leu de cada uma."""
        self.provedor.respostas = list(roteiro) + ["feito"]
        antes = len(self.provedor.pedidos)
        rpc.conversa(mensagem, responde)
        return [textos(p["messages"][-1:], "tool") for p in self.provedor.pedidos[antes + 1:]]

    def rewind(self, rpc, *respostas):
        """Manda `/rewind` e responde os diálogos na ordem: cada resposta é o começo (ou um trecho) da opção, ou uma
        função do diálogo. Devolve os diálogos e os avisos."""
        fila, dialogos, avisos = list(respostas), [], []
        rpc.manda("prompt", message="/rewind")
        for line in rpc.proc.stdout:
            data = json.loads(line)
            if data.get("type") == "extension_ui_request" and data.get("method") == "notify":
                avisos.append(data["message"])
            elif data.get("type") == "extension_ui_request" and data.get("method") == "select":
                dialogos.append(data)
                escolha = fila.pop(0) if fila else None
                if callable(escolha):
                    escolha = escolha(data)
                achadas = [o for o in data["options"] if escolha is not None and escolha in o]
                resposta = {"value": achadas[0]} if achadas else {"cancelled": True}
                self.assertTrue(escolha is None or achadas, (escolha, data))
                rpc.proc.stdin.write(json.dumps(
                    {"type": "extension_ui_response", "id": data["id"], **resposta}) + "\n")
                rpc.proc.stdin.flush()
            elif data.get("type") == "response" and data.get("id") == str(rpc.ids):
                return dialogos, avisos
        raise AssertionError("o pi saiu no meio do /rewind: %s" % dialogos)

    def volta_tudo(self, rpc, pedido, o_que=CONVERSA_E_ARQUIVOS):
        passos = [pedido, o_que] + ([] if o_que == SO_CONVERSA else ["Voltar os arquivos"])
        return self.rewind(rpc, *passos)


class RewindNoPi(ComRewind):
    def cenario(self):
        """Dois pedidos: o primeiro edita `a.txt`; o segundo o edita de novo e cria e sobrescreve outros arquivos,
        um fora do projeto e um ignorado pelo git."""
        self.grava("proj/a.txt", "um\n")
        self.grava("fora/b.txt", "de fora\n")
        self.grava("proj/.gitignore", "*.log\n")
        self.grava("proj/x.log", "log\n")
        (self.proj / "bin").write_bytes(BINARIO)
        os.chmod(self.proj / "bin", 0o755)
        rpc = self.abre()
        self.pede(rpc, "PRIMEIRO", ("edit", {"path": "a.txt", "edits": [{"oldText": "um", "newText": "dois"}]}))
        time.sleep(0.01)
        self.pede(rpc, "SEGUNDO",
                  ("edit", {"path": "a.txt", "edits": [{"oldText": "dois", "newText": "tres"}]}),
                  ("write", {"path": "novo/c.txt", "content": "novo\n"}),
                  ("write", {"path": "../fora/b.txt", "content": "mudado\n"}),
                  ("write", {"path": "x.log", "content": "outro\n"}),
                  ("write", {"path": "bin", "content": "texto\n"}))
        self.assertEqual((self.proj / "a.txt").read_text(), "tres\n")
        self.assertEqual((self.proj / "novo" / "c.txt").read_text(), "novo\n")
        return rpc

    def estado(self):
        c = self.proj / "novo" / "c.txt"
        return ((self.proj / "a.txt").read_text(), c.read_text() if c.exists() else None,
                (self.home / "fora" / "b.txt").read_text(), (self.proj / "x.log").read_text(),
                (self.proj / "bin").read_bytes())

    def ultimo_pedido(self):
        return textos(self.provedor.pedidos[-1]["messages"], "user")

    def test_conversa_e_arquivos_voltam_sem_chamar_o_modelo(self):
        rpc = self.cenario()
        chamadas = len(self.provedor.pedidos)
        (pontos, o_que, confirma), avisos = self.volta_tudo(rpc, "SEGUNDO")
        self.assertEqual(len(self.provedor.pedidos), chamadas, "o /rewind chamou o modelo")
        self.assertRegex(pontos["options"][0], r"^1\. \d\d:\d\d SEGUNDO · 5 arquivos$")
        self.assertRegex(pontos["options"][1], r"^2\. \d\d:\d\d PRIMEIRO · 5 arquivos$")
        self.assertEqual(o_que["options"], [CONVERSA_E_ARQUIVOS, SO_CONVERSA, SO_ARQUIVOS, "Cancelar"])
        # o que vai mudar aparece antes do sim, e o primeiro item (o do Enter) não faz nada
        self.assertEqual(confirma["options"][0], "Cancelar")
        for trecho in ("restaura a.txt (+1 −1)", "apaga novo/c.txt", "restaura ~/fora/b.txt", "restaura x.log",
                       "-tres\n+dois", "Binary files"):
            self.assertIn(trecho, confirma["title"])
        self.assertEqual(self.estado(), ("dois\n", None, "de fora\n", "log\n", BINARIO))
        self.assertEqual(modo(self.proj / "bin"), 0o755)
        self.assertIn("Voltaram: ", avisos[-1])
        self.pede(rpc, "TERCEIRO")
        self.assertIn("PRIMEIRO", self.ultimo_pedido())
        self.assertNotIn("SEGUNDO", self.ultimo_pedido())

    def test_voltar_ao_primeiro_pedido_desfaz_as_duas_rodadas(self):
        rpc = self.cenario()
        self.volta_tudo(rpc, "PRIMEIRO")
        self.assertEqual(self.estado(), ("um\n", None, "de fora\n", "log\n", BINARIO))
        self.pede(rpc, "TERCEIRO")
        self.assertNotIn("PRIMEIRO", self.ultimo_pedido())
        self.assertEqual(len([m for m in self.provedor.pedidos[-1]["messages"] if m["role"] == "user"]), 1)

    def test_so_a_conversa_deixa_os_arquivos_e_so_os_arquivos_deixa_a_conversa(self):
        rpc = self.cenario()
        antes = self.estado()
        self.volta_tudo(rpc, "SEGUNDO", SO_CONVERSA)
        self.assertEqual(self.estado(), antes)
        self.pede(rpc, "TERCEIRO")
        self.assertNotIn("SEGUNDO", self.ultimo_pedido())
        self.volta_tudo(rpc, "PRIMEIRO", SO_ARQUIVOS)
        self.assertEqual(self.estado()[0], "um\n")
        self.pede(rpc, "QUARTO")
        self.assertIn("PRIMEIRO", self.ultimo_pedido())
        self.assertIn("TERCEIRO", self.ultimo_pedido())

    def test_cancelar_em_qualquer_passo_nao_muda_nada(self):
        rpc = self.cenario()
        antes = self.estado()
        for passos in ([], ["SEGUNDO"], ["SEGUNDO", "Cancelar"], ["SEGUNDO", SO_ARQUIVOS],
                       ["SEGUNDO", CONVERSA_E_ARQUIVOS, "Cancelar"]):
            self.rewind(rpc, *passos)
            self.assertEqual(self.estado(), antes, passos)
        self.pede(rpc, "TERCEIRO")
        self.assertIn("SEGUNDO", self.ultimo_pedido())

    def test_o_que_mudou_por_fora_aparece_e_o_dono_decide(self):
        self.grava("proj/a.txt", "um\n")
        self.grava("proj/b.txt", "um\n")
        rpc = self.abre()
        self.pede(rpc, "PRIMEIRO", ("write", {"path": "a.txt", "content": "dois\n"}),
                  ("write", {"path": "b.txt", "content": "dois\n"}))
        (self.proj / "a.txt").write_text("dois\nde fora\n")
        dialogos, _ = self.rewind(rpc, "PRIMEIRO", SO_ARQUIVOS, "Manter", "Voltar os arquivos")
        pergunta = dialogos[2]
        self.assertIn("a.txt mudou por fora desta sessão", pergunta["title"])
        self.assertIn("+de fora", pergunta["title"])
        self.assertEqual(pergunta["options"], ["Manter como está", "Sobrescrever com a versão de antes"])
        self.assertNotIn("a.txt", dialogos[3]["title"])
        self.assertEqual(((self.proj / "a.txt").read_text(), (self.proj / "b.txt").read_text()),
                         ("dois\nde fora\n", "um\n"))
        dialogos, _ = self.rewind(rpc, "PRIMEIRO", SO_ARQUIVOS, "Sobrescrever", "Voltar os arquivos")
        self.assertIn("mudou por fora", dialogos[3]["title"])
        self.assertEqual((self.proj / "a.txt").read_text(), "um\n")

    def test_chamada_recusada_ou_que_falha_nao_conta(self):
        self.grava("proj/a.txt", "um\n")
        self.grava("proj/.claude/settings.json", json.dumps({"permissions": {"ask": ["Edit(p.txt)"]}}))
        self.grava(self.agent / "confianca-claude.json", json.dumps({str(self.proj): True}))
        rpc = self.abre()
        lidos = self.pede(rpc, "PRIMEIRO",
                          ("write", {"path": "~/ObsidianVault/daily/d.md", "content": "x"}),
                          ("write", {"path": "p.txt", "content": "x"}),
                          ("edit", {"path": "a.txt", "edits": [{"oldText": "não há", "newText": "x"}]}),
                          responde=lambda _: {"confirmed": False})
        self.assertIn("Barrado pela regra", lidos[0])
        self.assertIn("O dono não aprovou", lidos[1])
        self.assertIn("Could not find", lidos[2])
        dialogos, _ = self.rewind(rpc, "PRIMEIRO")
        self.assertNotIn("arquivo", dialogos[0]["options"][0])
        self.assertEqual(dialogos[1]["options"], [SO_CONVERSA, "Cancelar"])
        self.assertEqual(list((self.agent / "rewind").rglob("diario.jsonl")), [])

    def test_o_link_nao_volta_e_o_alvo_nao_e_tocado_pela_volta(self):
        self.grava("fora/alvo.txt", "alvo\n")
        (self.proj / "link").symlink_to(self.home / "fora" / "alvo.txt")
        rpc = self.abre()
        self.pede(rpc, "PRIMEIRO", ("write", {"path": "link", "content": "pelo link\n"}))
        dialogos, _ = self.rewind(rpc, "PRIMEIRO")
        self.assertIn("Não volta: link (é um link).", dialogos[1]["title"])
        self.assertEqual(dialogos[1]["options"], [SO_CONVERSA, "Cancelar"])
        self.assertEqual((self.home / "fora" / "alvo.txt").read_text(), "pelo link\n")
        self.assertTrue((self.proj / "link").is_symlink())

    def test_com_um_turno_em_andamento_nada_muda(self):
        self.grava("proj/a.txt", "um\n")
        rpc = self.abre()
        self.pede(rpc, "PRIMEIRO", ("write", {"path": "a.txt", "content": "dois\n"}))
        solta = self.tmp / "solta"
        self.provedor.respostas = [("bash", {"command": "while [ ! -e %s ]; do sleep 0.05; done" % solta})]
        rpc.manda("prompt", message="SEGUNDO")
        for line in rpc.proc.stdout:
            if json.loads(line).get("type") == "tool_execution_start":
                break
        dialogos, avisos = self.rewind(rpc)
        solta.touch()
        self.assertEqual(dialogos, [])
        self.assertIn("turno em andamento", avisos[-1])
        self.assertEqual((self.proj / "a.txt").read_text(), "dois\n")

    def test_retomada_a_sessao_volta_o_que_ela_editou_e_outra_sessao_nao(self):
        self.grava("proj/a.txt", "um\n")
        rpc = self.abre("--session-id", "minha")
        self.pede(rpc, "PRIMEIRO", ("write", {"path": "a.txt", "content": "dois\n"}))
        rpc.fecha()

        outra = self.abre("--session-id", "outra")
        self.pede(outra, "PRIMEIRO")
        dialogos, _ = self.rewind(outra, "PRIMEIRO")
        self.assertEqual(dialogos[1]["options"], [SO_CONVERSA, "Cancelar"])
        outra.fecha()

        de_novo = self.abre("--session-id", "minha")
        self.volta_tudo(de_novo, "PRIMEIRO", SO_ARQUIVOS)
        self.assertEqual((self.proj / "a.txt").read_text(), "um\n")
        pasta = self.agent / "rewind" / "minha"
        self.assertEqual((modo(pasta), modo(pasta / "diario.jsonl")), (0o700, 0o600))

    def test_as_copias_de_uma_sessao_que_nao_se_grava_vao_com_ela(self):
        self.provedor.respostas = [("write", {"path": "a.txt", "content": "x"})]
        self.pi("-p", "--no-session", "faça")
        self.assertEqual((self.proj / "a.txt").read_text(), "x")
        self.assertEqual(list((self.agent / "rewind").iterdir()), [])


class RewindComSubagente(ComRewind):
    extensoes = ("contexto", "travas", "rewind", "subagentes")

    def setUp(self):
        super().setUp()
        self.addCleanup(subagentes.Central.mata_sobras, self)
        self.principal, self.filha = [], []
        self.provedor.escolhe = lambda pedido: (lambda r: r.pop(0) if r else "ok")(
            self.filha if subagentes.primeiro_pedido(pedido).startswith("FILHA") else self.principal)

    def test_o_que_o_subagente_editou_nao_volta(self):
        self.grava("proj/a.txt", "um\n")
        self.grava("proj/b.txt", "um\n")
        self.principal = [("agent", {"subagent_type": "implementador", "description": "d", "prompt": "FILHA faça"}),
                          ("write", {"path": "b.txt", "content": "da principal\n"}), "feito"]
        self.filha = [("write", {"path": "a.txt", "content": "da filha\n"}), "mudei"]
        rpc = self.abre()
        rpc.conversa("PRIMEIRO", lambda _: {"value": "Yes"})
        _, avisos = self.volta_tudo(rpc, "PRIMEIRO", SO_ARQUIVOS)
        self.assertEqual(((self.proj / "a.txt").read_text(), (self.proj / "b.txt").read_text()), ("da filha\n", "um\n"))
        self.assertEqual(avisos[-1], "Voltaram: b.txt.")


if __name__ == "__main__":
    unittest.main()
