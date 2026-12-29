"""O que o aceite do `claude-transcritos` não cobre: as linhas que não são conversa,
o bloqueio de trava depois do corte, a requisição sem requestId, o resultado sem
texto, o surrogate solto, o destino dentro da origem e o `--arquivo` padrão do
`claude-uso`.

Tudo é sintético e mora num diretório temporário por teste."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / ".local" / "bin"
DIA = "2026-03-02"


def linha(tipo, content, minuto=0, msg=None, **campos):
    return json.dumps({
        "type": tipo, "timestamp": f"{DIA}T12:{minuto:02d}:00.000Z", **campos,
        "message": {"role": tipo, "content": content, **(msg or {})},
    })


def erro(tid, content):
    return {"type": "tool_result", "tool_use_id": tid, "content": content, "is_error": True}


class ExtraTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.origem = self.tmp / "projetos"
        self.destino = self.tmp / "estado" / "claude-transcritos"
        (self.tmp / "vazio").mkdir()
        self.env = {
            "PATH": str(self.tmp / "vazio"), "TZ": "UTC", "HOME": str(self.tmp / "home"),
            "XDG_STATE_HOME": str(self.tmp / "estado"), "LC_ALL": "C.UTF-8",
        }

    def escreve(self, *linhas):
        caminho = self.origem / "-proj" / "sessao.jsonl"
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
        quando = time.time() - 40 * 86400
        os.utime(caminho, (quando, quando))

    def roda(self, script, *args, espera=0):
        r = subprocess.run([sys.executable, "-I", str(BIN / script), *map(str, args)],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, espera, f"{r.stdout}\n{r.stderr}")
        return r.stdout + r.stderr

    def compacta(self):
        self.roda("claude-transcritos", "compactar", "--origem", self.origem, "--destino", self.destino)
        texto = (self.destino / "-proj" / "sessao.jsonl").read_text(encoding="utf-8")
        return [json.loads(l) for l in texto.splitlines()]

    def uso(self, sub, projetos, arquivo):
        vazio = self.tmp / "vazio"
        extra = ["--skills", vazio, "--agentes", vazio] if sub == "repertorio" else []
        return self.roda("claude-uso", sub, "--projetos", projetos, "--arquivo", arquivo, *extra)

    def test_bloqueio_de_trava_depois_do_corte_continua_contado(self):
        longe = "saída da ferramenta\n" + "x" * 500 + "\nPreToolUse:Bash hook error: barrado\nfim"
        na_borda = "y" * 290 + "\nPreToolUse:Edit hook error: barrado"
        em_lista = [{"type": "text", "text": "z" * 400}, {"type": "text", "text": "\nPreToolUse:Write hook error: n"}]
        sem_marca = "w" * 900
        self.escreve(*(linha("user", [erro(f"t{i}", c)], i, uuid=f"u{i}")
                       for i, c in enumerate((longe, na_borda, em_lista, sem_marca))))
        da_origem = self.uso("repertorio", self.origem, self.tmp / "vazio")
        compacto = self.compacta()
        self.assertEqual(self.uso("repertorio", self.tmp / "vazio", self.destino), da_origem)
        for evento in ("PreToolUse:Bash", "PreToolUse:Edit", "PreToolUse:Write"):
            self.assertIn(evento, da_origem)
        conteudos = [d["message"]["content"][0]["content"] for d in compacto]
        self.assertEqual(conteudos[0], longe[:300] + "\nPreToolUse:Bash hook error: barrado")
        self.assertEqual(conteudos[3], sem_marca[:300])

    def test_so_linhas_de_conversa_e_titulo_ficam(self):
        msg = {"role": "assistant", "content": [{"type": "text", "text": "cópia do pedido"}]}
        self.escreve(json.dumps({"type": "api-request-blob", "hash": "h", "message": msg}),
                     json.dumps({"type": "attachment", "attachment": {"type": "environment"}}),
                     json.dumps({"type": "ai-title", "aiTitle": "título"}),
                     linha("user", "oi"), linha("assistant", []))
        self.assertEqual([d["type"] for d in self.compacta()], ["ai-title", "user", "assistant"])

    def test_fala_do_dono_na_fila_fica_inteira_e_nao_vira_prompt(self):
        texto = "pedido com o Claude ocupado, " + "comprido " * 400 + "FIM-DA-FILA"
        imagem = {"type": "image", "source": {"type": "base64", "data": "DADO"}}
        falado = {"type": "text", "text": "veja a tela"}

        def anexo(**corpo):
            return json.dumps({"type": "attachment", "timestamp": f"{DIA}T12:05:00.000Z",
                               "rendered": "cópia", "attachment": corpo})

        def fila(prompt, origem="human"):
            return anexo(type="queued_command", origin={"kind": origem}, prompt=prompt, delivery_id="d")

        self.escreve(
            linha("user", "oi", promptId="p1"),
            linha("assistant", [], 1, {"model": "claude-opus-5-5", "usage": {"output_tokens": 9}}),
            fila(texto), fila([falado, imagem]),
            fila("de outra sessão", "peer"), fila("aviso", "task-notification"),
            anexo(type="queued_command", prompt="sem origem"),
            anexo(type="environment", origin={"kind": "human"}, prompt="outro tipo"))
        da_origem = {s: self.uso(s, self.origem, self.tmp / "vazio") for s in ("dias", "repertorio")}
        anexos = [d for d in self.compacta() if d["type"] == "attachment"]
        self.assertEqual([d["attachment"]["prompt"] for d in anexos], [texto, [falado]])
        self.assertEqual(anexos[0], {
            "type": "attachment", "timestamp": f"{DIA}T12:05:00.000Z",
            "attachment": {"type": "queued_command", "origin": {"kind": "human"}, "prompt": texto},
        })
        for sub, saida in da_origem.items():
            self.assertEqual(self.uso(sub, self.tmp / "vazio", self.destino), saida)
        tabela = {p[0]: p[1:] for p in (l.split() for l in da_origem["dias"].splitlines()) if p}
        self.assertEqual(tabela[DIA][tabela["dia"].index("prompts")], "1")

    def test_requisicao_sem_request_id_conta_uma_vez(self):
        msg = {"id": "msg_1", "model": "claude-opus-5-5",
               "usage": {"input_tokens": 1_000_000, "output_tokens": 1_000_000}}
        self.escreve(linha("assistant", [{"type": "text", "text": "a"}], 1, msg, uuid="a"),
                     linha("assistant", [{"type": "text", "text": "b"}], 2, msg, uuid="b"))
        da_origem = self.uso("dias", self.origem, self.tmp / "vazio")
        self.compacta()
        self.assertEqual(self.uso("dias", self.tmp / "vazio", self.destino), da_origem)

    def test_resultado_sem_texto_guarda_o_json_sem_a_imagem(self):
        referencia = {"type": "tool_reference", "tool_name": "Exemplo"}
        imagem = {"type": "image", "source": {"type": "base64", "data": "DADO"}}
        self.escreve(linha("user", [erro("a", [referencia, imagem]), erro("b", [imagem])]))
        a, b = self.compacta()[0]["message"]["content"]
        self.assertEqual(json.loads(a["content"]), [referencia])
        self.assertEqual((b["content"], b["tamanho_original"]), ("", 0))

    def test_surrogate_solto_nao_derruba(self):
        self.escreve(linha("user", "corte no meio \ud83d do par"))
        self.assertEqual(self.compacta()[0]["message"]["content"], "corte no meio \ud83d do par")

    def test_destino_dentro_da_origem_e_recusado(self):
        self.escreve(linha("user", "oi"))
        for destino in (self.origem, self.origem / "compactos", self.tmp):
            self.roda("claude-transcritos", "compactar", "--origem", self.origem,
                      "--destino", destino, espera=2)
        self.assertEqual([p.name for p in self.origem.rglob("*")], ["-proj", "sessao.jsonl"])

    def test_claude_uso_sem_arquivo_le_o_padrao(self):
        self.escreve(linha("assistant", [], msg={"model": "claude-opus-5-5", "usage": {"output_tokens": 9}},
                           requestId="r"))
        self.compacta()
        saida = self.roda("claude-uso", "dias", "--projetos", self.tmp / "nao-existe")
        self.assertIn(DIA, saida)


if __name__ == "__main__":
    unittest.main()
