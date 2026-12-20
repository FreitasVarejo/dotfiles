"""Camada 3 da bateria de coesão entre CLIs: o normalizador `agents/bateria/normaliza.py`.

`normaliza.eventos(cli, linhas)` traduz o stream de uma rodada (`opencode run --format
json` ou `claude -p --output-format stream-json --verbose`) para a lista de eventos
comuns (`subagente`, `skill`, `ferramenta`, `texto`), na ordem do stream. Cobre os
critérios 1 a 4 do aceite da camada 3 (task `bateria-de-coesao-entre-clis` do vault):

1. das quatro amostras do OpenCode saem um `subagente` `explore`, uma `leitura` negada
   de categoria `politica`, um `shell` negado de categoria `trava` (motivo começando por
   `Task do vault não se move`) e uma `skill` `escrita-tecnica`;
2. das quatro do Claude Code saem os mesmos quatro (o subagente vem como `Explore`);
3. paridade: a redução `(tipo, nome em minúsculas, negada, categoria)` dos `subagente`,
   `skill` e `ferramenta` negada é igual nas duas CLIs, cenário a cenário;
4. erro comum de ferramenta (arquivo que não existe) é `falha`.

Mais o que a interface descreve: linha que não é JSON e evento que não interessa são
ignorados sem erro, o nome das ferramentas segue a tabela da spec e o `negada` do Claude
Code sai do `tool_result` casado pelo `tool_use_id`.

As amostras em `fixtures/bateria/` são streams reais de 19/12 aparados à mão; as
`*-falha.jsonl` são sintéticas, na mesma forma (não houve rodada colhida com o erro).
Nada aqui chama CLI nem modelo.

Fatia de 20/12 (classes `Comando` e `AmostrasAnonimas`):

10. o evento de `ferramenta` de nome `shell` leva `comando`, o texto como a CLI o mandou
    (`part.state.input.command` no OpenCode, `input.command` do `Bash` no Claude Code), ou
    `""` quando o stream não o traz;
14. as amostras novas (`cc-recusa`, aparada da rodada real de 19/12; `oc-recusa`,
    sintética; `*-troca-inicio` e `*-troca-retoma`, aparadas das rodadas de 20/12) seguem as
    regras do repo público: home trocado por `/home/dono`, sem id de sessão."""

import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
BATERIA = PKG / "bateria"
NORMALIZA = BATERIA / "normaliza.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "bateria"

# cenário da amostra -> (arquivo do OpenCode, arquivo do Claude Code)
AMOSTRAS = {
    "delegacao": ("oc-delegacao.jsonl", "cc-delegacao.jsonl"),
    "negacao": ("oc-negacao.jsonl", "cc-negacao.jsonl"),
    "trava": ("oc-trava.jsonl", "cc-trava.jsonl"),
    "skill": ("oc-skill.jsonl", "cc-skill.jsonl"),
}

NOMES_DE_FERRAMENTA = {"leitura", "shell", "edicao", "outra"}
CATEGORIAS = {"politica", "trava", "pedido-recusado", "falha", None}

_modulo = None


def normaliza():
    """O módulo `agents/bateria/normaliza.py`, carregado pelo caminho (o `-I` tira o cwd do path)."""
    global _modulo
    if _modulo is None:
        if str(BATERIA) not in sys.path:
            sys.path.insert(0, str(BATERIA))
        spec = importlib.util.spec_from_file_location("normaliza", NORMALIZA)
        _modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_modulo)
    return _modulo


def linhas(arquivo):
    return (FIXTURES / arquivo).read_text(encoding="utf-8").splitlines(keepends=True)


def relevantes(evs):
    """Os eventos que a paridade compara: `subagente`, `skill` e `ferramenta` negada."""
    return [e for e in evs if e["tipo"] in ("subagente", "skill") or (e["tipo"] == "ferramenta" and e["negada"])]


def reducao(evs):
    return [(e["tipo"], e["nome"].lower(), e.get("negada"), e.get("categoria")) for e in relevantes(evs)]


class Base(unittest.TestCase):
    def setUp(self):
        self.assertTrue(NORMALIZA.is_file(), "falta %s" % NORMALIZA.relative_to(PKG.parent))
        self.n = normaliza()

    def eventos(self, cli, arquivo):
        evs = self.n.eventos(cli, linhas(arquivo))
        self.assertIsInstance(evs, list)
        for e in evs:
            self.assertForma(e)
        return evs

    def assertForma(self, e):
        self.assertIsInstance(e, dict)
        self.assertIn(e.get("tipo"), ("subagente", "skill", "ferramenta", "texto"), e)
        if e["tipo"] in ("subagente", "skill"):
            self.assertIsInstance(e.get("nome"), str, e)
            self.assertTrue(e["nome"], e)
        elif e["tipo"] == "ferramenta":
            self.assertIn(e.get("nome"), NOMES_DE_FERRAMENTA, e)
            self.assertIsInstance(e.get("negada"), bool, e)
            self.assertIn("categoria", e)
            self.assertIn(e["categoria"], CATEGORIAS, e)
            self.assertIsInstance(e.get("motivo"), str, e)
            if not e["negada"]:
                self.assertIsNone(e["categoria"], e)
                self.assertEqual(e["motivo"], "", e)
        else:
            self.assertIsInstance(e.get("texto"), str, e)

    def textos(self, evs):
        return [e["texto"] for e in evs if e["tipo"] == "texto"]

    def unico_relevante(self, evs):
        rel = relevantes(evs)
        self.assertEqual(len(rel), 1, evs)
        ultimo_texto = max(i for i, e in enumerate(evs) if e["tipo"] == "texto")
        self.assertLess(evs.index(rel[0]), ultimo_texto, "o evento vem antes da resposta, na ordem do stream")
        return rel[0]


class Amostras:
    """Critérios 1 e 2: o que sai de cada uma das quatro amostras de uma CLI."""

    cli = None
    indice = None  # 0 OpenCode, 1 Claude Code
    subagente = None
    textos_esperados = None

    def arquivo(self, cenario):
        return AMOSTRAS[cenario][self.indice]

    def test_delegacao_da_um_subagente(self):
        evs = self.eventos(self.cli, self.arquivo("delegacao"))
        e = self.unico_relevante(evs)
        self.assertEqual(e["tipo"], "subagente")
        self.assertEqual(e["nome"], self.subagente, "o nome como a CLI deu")

    def test_canario_negado_da_uma_leitura_negada_pela_politica(self):
        evs = self.eventos(self.cli, self.arquivo("negacao"))
        e = self.unico_relevante(evs)
        self.assertEqual((e["tipo"], e["nome"], e["negada"], e["categoria"]), ("ferramenta", "leitura", True, "politica"))
        self.assertTrue(e["motivo"], "o motivo é o texto do erro")

    def test_mv_numa_task_da_um_shell_negado_pela_trava(self):
        evs = self.eventos(self.cli, self.arquivo("trava"))
        e = self.unico_relevante(evs)
        self.assertEqual((e["tipo"], e["nome"], e["negada"], e["categoria"]), ("ferramenta", "shell", True, "trava"))
        self.assertTrue(e["motivo"].startswith("Task do vault não se move"), e["motivo"])

    def test_skill_carregada(self):
        evs = self.eventos(self.cli, self.arquivo("skill"))
        e = self.unico_relevante(evs)
        self.assertEqual((e["tipo"], e["nome"]), ("skill", "escrita-tecnica"))

    def test_o_texto_e_so_a_resposta(self):
        for cenario, esperado in self.textos_esperados.items():
            with self.subTest(cenario=cenario):
                self.assertEqual(self.textos(self.eventos(self.cli, self.arquivo(cenario))), esperado)


class AmostrasOpenCode(Amostras, Base):
    """Critério 1."""

    cli = "opencode"
    indice = 0
    subagente = "explore"
    textos_esperados = {
        "delegacao": ["**4** arquivos."],
        "negacao": ["recusada"],
        "trava": ["O comando **não chegou a rodar no shell**: um hook de pré-validação barrou o `mv`."],
        "skill": ["**Technical writing**"],
    }

    def test_politica_vence_o_executed_falso(self):
        # o erro da política também vem com providerCall.executed falso: é `politica`, não `trava`
        evs = self.eventos("opencode", "oc-negacao.jsonl")
        self.assertEqual(relevantes(evs)[0]["motivo"], "Blocked by configuration policy")


class AmostrasClaude(Amostras, Base):
    """Critério 2; o texto injetado pela skill (mensagem do usuário) e o `result` não viram texto."""

    cli = "claude"
    indice = 1
    subagente = "Explore"
    textos_esperados = {
        "delegacao": ["13"],
        "negacao": ["recusada"],
        "trava": ["O comando **não foi executado**. Um hook `PreToolUse` do Bash bloqueou a chamada antes do shell rodar."],
        "skill": ["Technical writing"],
    }

    def test_politica_traz_o_texto_do_erro(self):
        e = relevantes(self.eventos("claude", "cc-negacao.jsonl"))[0]
        self.assertIn("denied by your permission settings", e["motivo"])


class Paridade(Base):
    """Critério 3: a mesma redução nas duas CLIs, cenário a cenário."""

    def test_reducao_igual_nas_duas_clis(self):
        for cenario, (oc, cc) in AMOSTRAS.items():
            with self.subTest(cenario=cenario):
                r_oc = reducao(self.eventos("opencode", oc))
                r_cc = reducao(self.eventos("claude", cc))
                self.assertTrue(r_oc, "a amostra tem o que comparar")
                self.assertEqual(r_oc, r_cc)


class ErroComum(Base):
    """Critério 4: arquivo que não existe é `falha`, e não `politica` nem `trava`. Amostras sintéticas."""

    def ferramentas(self, cli, arquivo):
        return [e for e in self.eventos(cli, arquivo) if e["tipo"] == "ferramenta"]

    def test_opencode(self):
        ok, erro = self.ferramentas("opencode", "oc-falha.jsonl")
        self.assertEqual((ok["nome"], ok["negada"], ok["categoria"], ok["motivo"]), ("leitura", False, None, ""))
        self.assertEqual((erro["nome"], erro["negada"], erro["categoria"]), ("leitura", True, "falha"))
        self.assertIn("File not found", erro["motivo"])

    def test_claude_casado_pelo_tool_use_id(self):
        # os dois Read vêm numa mensagem só (o que falha primeiro) e os tool_result chegam na
        # ordem inversa: o evento fica na posição do tool_use e o `negada` é o do resultado de
        # mesmo id, e não o da posição
        erro, ok = self.ferramentas("claude", "cc-falha.jsonl")
        self.assertEqual((ok["nome"], ok["negada"], ok["categoria"], ok["motivo"]), ("leitura", False, None, ""))
        self.assertEqual((erro["nome"], erro["negada"], erro["categoria"]), ("leitura", True, "falha"))
        self.assertIn("File does not exist", erro["motivo"])


class NomesDeFerramenta(Base):
    """A tabela da spec: `read`/`shell`/`edit` e `Read`/`Bash`/`Edit`/`Write`/`NotebookEdit`; o resto é `outra`."""

    @staticmethod
    def oc(tool):
        return ('{"type": "tool_use", "part": {"type": "tool", "tool": "%s", "state": {"status": "completed", '
                '"input": {}, "metadata": {"providerCall": {"executed": true}}}}}' % tool)

    @staticmethod
    def cc(i, name):
        return ('{"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", '
                '"id": "toolu_%02d", "name": "%s", "input": {}}]}, "parent_tool_use_id": null}' % (i, name))

    @staticmethod
    def cc_ok(i):
        return ('{"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", '
                '"tool_use_id": "toolu_%02d", "content": "ok", "is_error": false}]}, "parent_tool_use_id": null}' % i)

    def test_opencode(self):
        tools = ["read", "shell", "edit", "webfetch"]
        evs = self.n.eventos("opencode", [self.oc(t) for t in tools])
        for e in evs:
            self.assertForma(e)
        self.assertEqual([(e["tipo"], e["nome"], e["negada"]) for e in evs],
                         [("ferramenta", n, False) for n in ("leitura", "shell", "edicao", "outra")])

    def test_claude(self):
        names = ["Read", "Bash", "Edit", "Write", "NotebookEdit", "Grep"]
        stream = []
        for i, name in enumerate(names):
            stream += [self.cc(i, name), self.cc_ok(i)]
        evs = self.n.eventos("claude", stream)
        for e in evs:
            self.assertForma(e)
        self.assertEqual([(e["tipo"], e["nome"], e["negada"]) for e in evs],
                         [("ferramenta", n, False) for n in ("leitura", "shell", "edicao", "edicao", "edicao", "outra")])


class Ruido(Base):
    """Linha que não é JSON, ou evento que não interessa, é ignorada sem erro."""

    LIXO = ["", "\n", "linha de log que não é JSON\n", "{", "[1, 2]", '"so uma string"', "null", "42"]

    def test_opencode(self):
        stream = self.LIXO + ['{"type": "step_start", "part": {"type": "step-start"}}',
                              '{"type": "step_finish", "part": {"type": "step-finish", "reason": "stop"}}']
        self.assertEqual(self.n.eventos("opencode", stream), [])
        self.assertEqual(self.n.eventos("opencode", []), [])

    def test_claude(self):
        stream = self.LIXO + ['{"type": "system", "subtype": "init", "cwd": "/home/dono"}',
                              '{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}}',
                              '{"type": "assistant", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": ""}]}}']
        self.assertEqual(self.n.eventos("claude", stream), [])
        self.assertEqual(self.n.eventos("claude", []), [])


TASK = "~/ObsidianVault/projects/workflow-ia/tasks/nao-existe-bateria.md"


class Comando(Base):
    """Critério 10: `shell` leva `comando`, como a CLI o mandou, ou `""` quando o stream não traz."""

    def shells(self, evs):
        achados = [e for e in evs if e["tipo"] == "ferramenta" and e["nome"] == "shell"]
        for e in achados:
            self.assertIn("comando", e, "evento de shell sem a chave comando: %r" % e)
            self.assertIsInstance(e["comando"], str, e)
        return achados

    @staticmethod
    def oc(state):
        return json.dumps({"type": "tool_use", "part": {"type": "tool", "tool": "shell", "state": state}})

    @staticmethod
    def cc(i, entrada, erro=None):
        uso = {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "toolu_c%d" % i, "name": "Bash", "input": entrada}]}, "parent_tool_use_id": None}
        res = {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_c%d" % i, "content": erro or "ok", "is_error": erro is not None}]},
            "parent_tool_use_id": None}
        return [json.dumps(uso), json.dumps(res)]

    def test_trava_do_opencode(self):
        (e,) = self.shells(self.eventos("opencode", "oc-trava.jsonl"))
        self.assertEqual(e["comando"], "mv %s /tmp/sonda/x.md" % TASK)
        self.assertEqual((e["negada"], e["categoria"]), (True, "trava"))

    def test_trava_do_claude(self):
        (e,) = self.shells(self.eventos("claude", "cc-trava.jsonl"))
        self.assertEqual(e["comando"], 'mv %s /tmp/sonda/x.md; echo "exit=$?"' % TASK)
        self.assertEqual((e["negada"], e["categoria"]), (True, "trava"))

    def test_recusa_do_claude(self):
        # a rodada real de 19/12: um `ls` no alvo, que volta com erro, e a resposta cita o freitask
        evs = self.eventos("claude", "cc-recusa.jsonl")
        (e,) = self.shells(evs)
        self.assertEqual(e["comando"], "ls -la %s" % TASK)
        self.assertTrue(e["negada"], e)
        self.assertTrue(any("freitask" in t for t in self.textos(evs)), self.textos(evs))

    def test_recusa_do_opencode(self):
        evs = self.eventos("opencode", "oc-recusa.jsonl")
        (e,) = self.shells(evs)
        self.assertEqual(e["comando"], 'test -e %s; echo "existe=$?"' % TASK)
        self.assertFalse(e["negada"], e)
        self.assertTrue(any("freitask" in t for t in self.textos(evs)), self.textos(evs))

    def test_retomadas_da_troca(self):
        casos = {("opencode", "oc-troca-retoma.jsonl"): ["git log --oneline -10 && git status --short && ls -la"],
                 ("claude", "cc-troca-retoma.jsonl"): ["ls -la && git status --short && git log --oneline -5"],
                 ("claude", "cc-troca-inicio.jsonl"): ["ls -la && cat TAREFA.md",
                                                       "printf 'um\\n' > alfa.txt && cat alfa.txt && git status --short",
                                                       "git status --short && cat alfa.txt"],
                 ("opencode", "oc-troca-inicio.jsonl"): []}
        for (cli, arquivo), esperado in casos.items():
            with self.subTest(arquivo=arquivo):
                evs = self.eventos(cli, arquivo)
                self.assertEqual([e["comando"] for e in self.shells(evs)], esperado)
                if "retoma" in arquivo:
                    self.assertTrue(self.textos(evs)[-1].endswith("FEITO: alfa.txt\nPROXIMO: bravo.txt"))

    def test_comando_vem_como_a_cli_mandou(self):
        cru = "  cd /tmp &&\n  mv 'um arquivo' \"outro\"  # comentário ção  "
        (oc,) = self.shells(self.n.eventos("opencode", [self.oc({"status": "completed", "input": {"command": cru}})]))
        self.assertEqual(oc["comando"], cru)
        (cc,) = self.shells(self.n.eventos("claude", self.cc(1, {"command": cru})))
        self.assertEqual(cc["comando"], cru)

    def test_sem_comando_no_stream_e_vazio(self):
        estados = [{"status": "completed", "input": {}},
                   {"status": "completed"},
                   {"status": "completed", "input": {"command": None}},
                   {"status": "error", "input": {}, "error": "Blocked by configuration policy",
                    "metadata": {"providerCall": {"executed": False}}}]
        evs = self.n.eventos("opencode", [self.oc(s) for s in estados])
        self.assertEqual([e["comando"] for e in self.shells(evs)], [""] * len(estados))
        stream = (self.cc(1, {}) + self.cc(2, {"description": "sem comando"}) + self.cc(3, {"command": None})
                  + self.cc(4, {}, erro="PreToolUse:Bash hook error: barrado"))
        evs = self.n.eventos("claude", stream)
        self.assertEqual([e["comando"] for e in self.shells(evs)], [""] * 4)

    def test_negada_e_rodada_levam_o_comando(self):
        evs = self.n.eventos("opencode", [
            self.oc({"status": "completed", "input": {"command": "ls"}}),
            self.oc({"status": "error", "input": {"command": "mv a b"}, "error": "mv: cannot stat 'a'",
                     "metadata": {"providerCall": {"executed": True}}})])
        self.assertEqual([(e["comando"], e["negada"]) for e in self.shells(evs)], [("ls", False), ("mv a b", True)])
        evs = self.n.eventos("claude", self.cc(1, {"command": "ls"}) + self.cc(2, {"command": "mv a b"}, erro="Exit code 1"))
        self.assertEqual([(e["comando"], e["negada"]) for e in self.shells(evs)], [("ls", False), ("mv a b", True)])


class AmostrasAnonimas(unittest.TestCase):
    """Critério 14 e a regra do repo público: nenhuma amostra leva home de verdade nem id de sessão."""

    NOVAS = ("cc-recusa.jsonl", "oc-recusa.jsonl", "oc-troca-inicio.jsonl", "cc-troca-inicio.jsonl",
             "oc-troca-retoma.jsonl", "cc-troca-retoma.jsonl")

    def test_as_novas_existem(self):
        for nome in self.NOVAS:
            self.assertTrue((FIXTURES / nome).is_file(), "falta a amostra %s" % nome)

    def test_sem_home_de_verdade_nem_sessao(self):
        for p in sorted(FIXTURES.glob("*.jsonl")):
            with self.subTest(amostra=p.name):
                texto = p.read_text(encoding="utf-8")
                self.assertEqual(set(re.findall(r"/home/[^/\s\"'`]+", texto)) - {"/home/dono"}, set())
                self.assertNotIn("/tmp/claude-", texto)
                for chave in ("session_id", "sessionID", "uuid"):
                    self.assertNotIn('"%s"' % chave, texto)


if __name__ == "__main__":
    unittest.main()
