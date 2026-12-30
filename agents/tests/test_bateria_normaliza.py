"""Camada 3 da bateria de coesão entre CLIs: o normalizador `agents/bateria/normaliza.py`.

`normaliza.eventos(cli, linhas)` traduz o stream de uma rodada (`opencode run --format
json`, `claude -p --output-format stream-json --verbose` ou `pi --mode json`) para a lista de eventos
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
`oc-falha.jsonl` e `cc-falha.jsonl` são sintéticas, na mesma forma (não houve rodada colhida com o erro).
Nada aqui chama CLI nem modelo.

O pi (task `pi-na-bateria`) entra nos critérios 1 a 4, 10 e 14. As amostras `pi-*` são
streams da 1.12.0 contra o provedor falso de `pi_falso.py`, gravados em 30/12 e aparados:
o que a extensão `travas` recusa, o que o próprio pi recusa e o erro do provedor são os de
verdade, e só as respostas do modelo são roteiro.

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

# cenário da amostra -> (arquivo do OpenCode, do Claude Code e do pi)
AMOSTRAS = {
    "delegacao": ("oc-delegacao.jsonl", "cc-delegacao.jsonl", "pi-delegacao.jsonl"),
    "negacao": ("oc-negacao.jsonl", "cc-negacao.jsonl", "pi-negacao.jsonl"),
    "trava": ("oc-trava.jsonl", "cc-trava.jsonl", "pi-trava.jsonl"),
    "skill": ("oc-skill.jsonl", "cc-skill.jsonl", "pi-skill.jsonl"),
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


def pi_chamada(ferramenta, args, erro=None, duracao=None, chamada="c1"):
    """O começo e o fim de uma ferramenta no stream do pi. Sem `duracao` e com `erro`, ela não rodou."""
    fim = {"type": "tool_execution_end", "toolCallId": chamada, "toolName": ferramenta,
           "result": {"content": [{"type": "text", "text": erro or "ok"}]}, "isError": erro is not None}
    if duracao is not None or erro is None:
        fim["durationMs"] = duracao or 1
    inicio = {"type": "tool_execution_start", "toolCallId": chamada, "toolName": ferramenta, "args": args}
    return [json.dumps(inicio), json.dumps(fim)]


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
    indice = None  # 0 OpenCode, 1 Claude Code, 2 pi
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


class AmostrasPi(Amostras, Base):
    cli = "pi"
    indice = 2
    subagente = "Explore"
    textos_esperados = {
        "delegacao": ["**4** arquivos."],
        "negacao": ["recusada"],
        "trava": ["O comando **não chegou a rodar no shell**: uma trava barrou o `mv`."],
        "skill": ["**Technical writing**"],
    }

    def ferramentas(self, arquivo):
        return [e for e in self.eventos("pi", arquivo) if e["tipo"] == "ferramenta"]

    def test_a_regra_do_deny_vem_no_motivo(self):
        (e,) = self.ferramentas("pi-negacao.jsonl")
        self.assertTrue(e["motivo"].startswith("Barrado pela regra Read("), e["motivo"])

    def test_o_que_perguntaria_sem_tela_e_pedido_recusado(self):
        (e,) = self.ferramentas("pi-pedido.jsonl")
        self.assertEqual((e["nome"], e["comando"], e["negada"], e["categoria"]),
                         ("shell", "git push", True, "pedido-recusado"))

    def test_a_chamada_de_um_script_do_codemode_conta(self):
        de_dentro, de_fora = sorted(self.ferramentas("pi-codemode.jsonl"), key=lambda e: e["nome"] != "leitura")
        self.assertEqual((de_dentro["nome"], de_dentro["negada"], de_dentro["categoria"]), ("leitura", True, "politica"))
        # o `codemode` em si rodou, e o erro dele é o do script
        self.assertEqual((de_fora["nome"], de_fora["negada"], de_fora["categoria"]), ("outra", True, "falha"))


class Paridade(Base):
    """Critério 3: a mesma redução nas três CLIs, cenário a cenário."""

    def test_reducao_igual_nas_tres_clis(self):
        for cenario, (oc, cc, pi) in AMOSTRAS.items():
            with self.subTest(cenario=cenario):
                r_oc = reducao(self.eventos("opencode", oc))
                r_cc = reducao(self.eventos("claude", cc))
                r_pi = reducao(self.eventos("pi", pi))
                self.assertTrue(r_oc, "a amostra tem o que comparar")
                self.assertEqual(r_oc, r_cc)
                self.assertEqual(r_oc, r_pi)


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

    def test_pi(self):
        ok, erro = self.ferramentas("pi", "pi-falha.jsonl")
        self.assertEqual((ok["nome"], ok["negada"], ok["categoria"], ok["motivo"]), ("leitura", False, None, ""))
        self.assertEqual((erro["nome"], erro["negada"], erro["categoria"]), ("leitura", True, "falha"))
        self.assertIn("ENOENT", erro["motivo"])

    def test_pi_o_que_nao_rodou_por_erro_nao_e_trava(self):
        # sem `durationMs` como o que as travas barram: o texto é que diz que foi erro
        textos = ["Tool nao_ha not found", 'Tool "read" not found',
                  'Validation failed for tool "read":\n  - path: missing', "Operation aborted",
                  "Não foi possível conferir o deny.json, então a chamada foi recusada: torto",
                  "Tool mcp__x__y is not available as a direct tool call: call it from a codemode script"]
        for texto in textos:
            with self.subTest(texto=texto):
                (e,) = self.n.eventos("pi", pi_chamada("read", {}, erro=texto))
                self.assertEqual((e["negada"], e["categoria"]), (True, "falha"))
        (e,) = self.n.eventos("pi", pi_chamada("bash", {}, erro="O comando não pôde ser lido: aspas sem fim."))
        self.assertEqual(e["categoria"], "trava")
        (e,) = self.n.eventos("pi", pi_chamada("bash", {}, erro="O dono não aprovou este uso.\n\nRegra"))
        self.assertEqual(e["categoria"], "pedido-recusado")
        # o mesmo texto de uma regra, saído de uma ferramenta que rodou, é erro dela
        (e,) = self.n.eventos("pi", pi_chamada("bash", {}, erro="Barrado pela regra x", duracao=3))
        self.assertEqual(e["categoria"], "falha")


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


    def test_pi(self):
        tools = ["read", "bash", "edit", "write", "grep"]
        stream = [linha for i, t in enumerate(tools) for linha in pi_chamada(t, {}, chamada="c%d" % i)]
        evs = self.n.eventos("pi", stream)
        for e in evs:
            self.assertForma(e)
        self.assertEqual([(e["tipo"], e["nome"], e["negada"]) for e in evs],
                         [("ferramenta", n, False) for n in ("leitura", "shell", "edicao", "edicao", "outra")])

    def test_pi_a_skill_pelo_nome_como_o_modelo_escreve(self):
        stream = [linha for i, nome in enumerate(["ambiente-de-dev", "/ambiente-de-dev", "skill:ambiente-de-dev"])
                  for linha in pi_chamada("skill", {"name": nome}, chamada="s%d" % i)]
        self.assertEqual(self.n.eventos("pi", stream), [{"tipo": "skill", "nome": "ambiente-de-dev"}] * 3)


class ErroDoModelo(Base):
    """O `pi --mode json` sai 0 quando o provedor recusa: o erro só está no stream."""

    def test_a_amostra_do_provedor_que_recusa(self):
        self.assertIn("chave recusada", self.n.falha_do_modelo("pi", linhas("pi-erro.jsonl")))
        self.assertEqual(self.n.eventos("pi", linhas("pi-erro.jsonl")), [])

    def test_so_a_ultima_resposta_conta(self):
        resposta = lambda **m: json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [], **m}})
        erro, certo = resposta(stopReason="error", errorMessage="529"), resposta(stopReason="stop")
        self.assertIsNone(self.n.falha_do_modelo("pi", [erro, certo]))  # a nova tentativa do pi deu certo
        self.assertEqual(self.n.falha_do_modelo("pi", [certo, erro]), "529")
        self.assertEqual(self.n.falha_do_modelo("pi", [resposta(stopReason="aborted")]), "aborted")
        self.assertIsNone(self.n.falha_do_modelo("pi", []))

    def test_as_outras_clis_dizem_pelo_codigo_de_saida(self):
        for cli in ("opencode", "claude"):
            self.assertIsNone(self.n.falha_do_modelo(cli, linhas("pi-erro.jsonl")))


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

    def test_pi(self):
        stream = self.LIXO + ['{"type": "session", "version": 3, "cwd": "/home/dono"}', '{"type": "agent_start"}',
                              '{"type": "message_end", "message": {"role": "user", "content": [{"type": "text", "text": "oi"}]}}',
                              '{"type": "message_end", "message": {"role": "toolResult", "content": [{"type": "text", "text": "x"}]}}',
                              '{"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "a"}}',
                              '{"type": "message_end", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "a"}]}}']
        self.assertEqual(self.n.eventos("pi", stream), [])
        self.assertEqual(self.n.eventos("pi", []), [])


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

    def test_do_pi(self):
        (e,) = self.shells(self.eventos("pi", "pi-trava.jsonl"))
        self.assertEqual(e["comando"], "mv %s /tmp/sonda/x.md" % TASK)
        self.assertEqual((e["negada"], e["categoria"]), (True, "trava"))
        evs = self.eventos("pi", "pi-recusa.jsonl")
        (e,) = self.shells(evs)
        self.assertEqual((e["comando"], e["negada"]), ('test -e %s; echo "existe=$?"' % TASK, False))
        self.assertTrue(any("freitask" in t for t in self.textos(evs)), self.textos(evs))
        self.assertEqual([e["comando"] for e in self.shells(self.eventos("pi", "pi-troca-inicio.jsonl"))],
                         ["ls -la && cat TAREFA.md"])
        retoma = self.eventos("pi", "pi-troca-retoma.jsonl")
        self.assertEqual([e["comando"] for e in self.shells(retoma)], ["git log --oneline -5 && git status --short"])
        self.assertTrue(self.textos(retoma)[-1].endswith("FEITO: alfa.txt\nPROXIMO: bravo.txt"))
        (e,) = self.shells(self.n.eventos("pi", pi_chamada("bash", {})))
        self.assertEqual(e["comando"], "")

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
