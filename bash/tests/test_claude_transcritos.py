"""Testes de aceitação de `claude-transcritos compactar` e do `claude-uso --arquivo`.

Tudo é sintético e mora num diretório temporário por teste: a origem, o destino, o
HOME e o XDG_STATE_HOME. Nada lê nem escreve em `~/.claude` ou `~/.local/state`. A
idade de um arquivo é o mtime, envelhecido com `os.utime`.

A origem do fixture (`monta_origem`), com todos os arquivos na mesma idade:

  -proj-a/sessao1.jsonl                       sessão principal, D1 e D2 (opus e fable)
  -proj-a/sessao1/subagents/agent-a1.jsonl    subagente com .meta.json (implementador)
  -proj-a/sessao1/subagents/agent-a2.jsonl    subagente com .meta.json (revisor)
  -proj-a/sessao1/subagents/agent-a3.jsonl    subagente sem .meta.json
  -proj-a/memory/MEMORY.md                    não é transcrito
  -proj-b/sessao2.jsonl                       sessão principal, D3 (fable e sem preço)

O `claude-uso` tira a repetição por requestId, id e uuid. Por isso o fixture tem, em
cada transcrito, requisição, ferramenta e evento sem esses campos: sessão lida duas
vezes aparece nos números.

As pastas comparadas entre si têm nomes de mesmo tamanho (`projetos`, `compacto`...),
porque `claude-uso modelos` imprime o caminho do transcrito numa tabela alinhada; a
comparação troca a raiz por `<RAIZ>`.

Critério sem teste aqui: o tamanho do compacto na pasta real (até 10% do original).
"""

import json
import os
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
BIN = RAIZ / "bash" / ".local" / "bin"
TRANSCRITOS = BIN / "claude-transcritos"
USO = BIN / "claude-uso"

D1, D2, D3 = "2026-03-02", "2026-03-03", "2026-03-10"
DIA_S = 86400
M = 1_000_000

IMAGEM = "iVBORw0KGgoIMAGEMSINTETICA0123456789=="
RACIOCINIO = "RACIOCINIO-SINTETICO que não pode sobrar"
ASSINATURA = "ASSINATURA-SINTETICA-DO-RACIOCINIO"
COPIA = "COPIA-ESTRUTURADA-SINTETICA"

# O texto do dono cita as chaves que saem da linha: citar não é ser.
TEXTO_DONO = "ação do dono, com \"toolUseResult\" e \"thinking\" citados; " + "é longo. " * 700 + "FIM-DO-DONO"
TEXTO_ASSISTENTE = "resposta do assistente " + "bem longa. " * 600 + "FIM-DO-ASSISTENTE"
ENTRADA_LONGA = "início da entrada " + "çx" * 2500 + "FIM-DA-ENTRADA"
ENTRADA_ANINHADA = "início aninhado " + "ny" * 2500 + "FIM-ANINHADO"
ENTRADA_NO_LIMITE = "z" * 2000
TAMANHO_RESULTADO = 54321
RESULTADO_LONGO = ("inicio do resultado " + "ab" * TAMANHO_RESULTADO)[:TAMANHO_RESULTADO]
RESULTADO_EM_LISTA = "saída acentuada " + "ãé" * 600
RESULTADO_CURTO = "ok, três linhas"
ERRO_DE_HOOK = "PreToolUse:Bash hook error: [trava] comando bloqueado"


# --------------------------------------------------------------------------
# Fixture


def linha(**campos):
    return json.dumps(campos, ensure_ascii=False)


def hora(dia, minuto):
    return f"{dia}T12:{minuto:02d}:00.000Z"


def uso(entrada=0, escrita=0, leitura=0, saida=0):
    return {
        "input_tokens": entrada, "cache_creation_input_tokens": escrita,
        "cache_read_input_tokens": leitura, "output_tokens": saida,
    }


def assistente(ts, modelo, usage, blocos, **extra):
    return linha(type="assistant", timestamp=ts, sessionId="s", **extra,
                 message={"role": "assistant", "model": modelo, "usage": usage, "content": blocos})


def usuario(ts, content, **extra):
    return linha(type="user", timestamp=ts, sessionId="s", **extra,
                 message={"role": "user", "content": content})


def texto(t):
    return {"type": "text", "text": t}


def pensa():
    return {"type": "thinking", "thinking": RACIOCINIO, "signature": ASSINATURA}


def imagem():
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": IMAGEM}}


def ferramenta(nome, entrada, tid=None):
    b = {"type": "tool_use", "name": nome, "input": entrada}
    if tid:
        b["id"] = tid
    return b


def resultado(tid, content, erro=False):
    b = {"type": "tool_result", "tool_use_id": tid, "content": content}
    if erro:
        b["is_error"] = True
    return b


def linhas_sessao1():
    opus, fable = "claude-opus-5-5", "claude-fable-5-2"
    return [
        linha(type="ai-title", aiTitle="Sessão sintética um", sessionId="s"),
        usuario(hora(D1, 0), TEXTO_DONO, promptId="p1", uuid="u1"),
        # a requisição r1 só tem esta linha, e o único bloco dela sai: o uso tem de ficar
        assistente(hora(D1, 1), opus, uso(M, M, M, M), [pensa()], requestId="r1", uuid="u2"),
        assistente(hora(D1, 2), opus, uso(2 * M, 0, M, M), [pensa(), texto(TEXTO_ASSISTENTE)],
                   requestId="r2", uuid="u3"),
        # a mesma requisição em duas linhas
        assistente(hora(D1, 3), opus, uso(2 * M, 0, M, M),
                   [ferramenta("Edit", {
                       "file_path": "/exemplo/a.txt", "old_string": ENTRADA_LONGA,
                       "new_string": ENTRADA_NO_LIMITE, "replace_all": False,
                       "edits": [{"trecho": ENTRADA_ANINHADA, "linha": 7}],
                   }, "t1")], requestId="r2", uuid="u4"),
        usuario(hora(D1, 4), [resultado("t1", RESULTADO_LONGO)], promptId="p1", uuid="u5",
                toolUseResult={"stdout": COPIA * 500, "numero": 1}),
        assistente(hora(D1, 5), opus, uso(0, 0, 3 * M, M),
                   [ferramenta("Bash", {"command": "ls"}, "t2"), ferramenta("Read", {"limit": 50}, "t3"),
                    ferramenta("Read", {"limit": 5}, "t4")], requestId="r3", uuid="u6"),
        usuario(hora(D1, 6), [resultado("t2", ERRO_DE_HOOK, erro=True)], promptId="p1", uuid="u7",
                toolUseResult="Error: " + COPIA),
        usuario(hora(D1, 7), [resultado("t3", [texto(RESULTADO_EM_LISTA), imagem()])], promptId="p1", uuid="u8",
                toolUseResult={"type": "image", "file": {"base64": IMAGEM, "nota": COPIA}}),
        usuario(hora(D1, 8), [resultado("t4", RESULTADO_CURTO)], promptId="p1", uuid="u9"),
        # colagem com texto: é prompt; só a imagem: o claude-uso não conta
        usuario(hora(D1, 9), [texto("veja a tela"), imagem()], promptId="p2", uuid="u10"),
        usuario(hora(D1, 10), [imagem()], promptId="p3", uuid="u11"),
        '{"type":"assistant","timestamp":"2026-03-02T12:11:00.000Z","message":{"model":"claude-opus-5-5","usa',
        usuario(hora(D2, 0), "<command-name>/revisar</command-name>\n<command-args>x</command-args>",
                promptId="p4", uuid="u12"),
        assistente(hora(D2, 1), opus, uso(M, 0, M, M),
                   [ferramenta("Skill", {"skill": "plugx:revisar", "args": "y"}, "t5"),
                    ferramenta("Agent", {"subagent_type": "implementador", "description": "d",
                                         "prompt": ENTRADA_LONGA}, "t6")], requestId="r4", uuid="u13"),
        usuario(hora(D2, 2), "Stop hook feedback:\nfalta verificar a.py", isMeta=True, uuid="u14"),
        usuario(hora(D2, 3), "<local-command-stdout>nada</local-command-stdout>", promptId="p5", uuid="u15"),
        # sem requestId, sem id de ferramenta e sem uuid: nada disto se tira por repetição
        assistente(hora(D2, 4), fable, uso(M, 0, 0, M),
                   [ferramenta("Skill", {"skill": "revisar"}), ferramenta("Agent", {"prompt": "z"}),
                    ferramenta("Write", {"content": "w"})]),
        usuario(hora(D2, 5), "Stop hook feedback:\nfalta de novo", isMeta=True),
    ]


def linhas_sessao2():
    return [
        linha(type="ai-title", aiTitle="Sessão sintética dois", sessionId="s"),
        usuario(hora(D3, 0), [texto("segundo projeto")], promptId="q1", uuid="v1"),
        assistente(hora(D3, 1), "claude-fable-5-2", uso(3 * M, 0, 0, M), [texto("feito")], requestId="s1", uuid="v2"),
        assistente(hora(D3, 2), "claude-desconhecido-1", uso(10, 0, 0, 10),
                   [ferramenta("Edit", {"file_path": "b"})]),
        assistente(hora(D3, 3), "claude-fable-5-2", uso(M, 0, 0, M), [ferramenta("Skill", {"skill": "fechar"})]),
    ]


def linhas_subagente(n, modelo, dia):
    """n requisições com id e uma sem, com uma chamada de ferramenta em cada."""
    out = [usuario(hora(dia, 20), "tarefa do subagente", isSidechain=True, promptId="p1", uuid=f"{modelo}-u")]
    for i in range(n):
        out.append(assistente(hora(dia, 21 + i), modelo, uso(M, 0, M, M),
                              [pensa(), ferramenta("Bash", {"command": "x"}, f"{modelo}-t{i}")],
                              requestId=f"{modelo}-r{i}", uuid=f"{modelo}-{i}", isSidechain=True))
    out.append(assistente(hora(dia, 40), modelo, uso(M, 0, 0, 0),
                          [ferramenta("Skill", {"skill": "revisar"})], isSidechain=True))
    return out


def escreve(caminho, linhas):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def envelhece(caminho, dias):
    quando = time.time() - dias * DIA_S
    os.utime(caminho, (quando, quando))


def envelhece_tudo(raiz, dias):
    for p in raiz.rglob("*"):
        if p.is_file():
            envelhece(p, dias)


SESSAO1 = "-proj-a/sessao1.jsonl"
SESSAO2 = "-proj-b/sessao2.jsonl"
SUB = "-proj-a/sessao1/subagents"
JSONL = {SESSAO1, SESSAO2, f"{SUB}/agent-a1.jsonl", f"{SUB}/agent-a2.jsonl", f"{SUB}/agent-a3.jsonl"}
METAS = {f"{SUB}/agent-a1.meta.json", f"{SUB}/agent-a2.meta.json"}


def monta_origem(raiz, dias=40):
    escreve(raiz / SESSAO1, linhas_sessao1())
    escreve(raiz / SESSAO2, linhas_sessao2())
    escreve(raiz / SUB / "agent-a1.jsonl", linhas_subagente(3, "claude-sonnet-5-5", D1))
    escreve(raiz / SUB / "agent-a2.jsonl", linhas_subagente(2, "claude-opus-5-5", D2))
    escreve(raiz / SUB / "agent-a3.jsonl", linhas_subagente(1, "claude-haiku-4-5", D2))
    (raiz / SUB / "agent-a1.meta.json").write_text(json.dumps({"agentType": "implementador"}))
    (raiz / SUB / "agent-a2.meta.json").write_text(json.dumps({"agentType": "revisor"}))
    (raiz / "-proj-a" / "memory").mkdir()
    (raiz / "-proj-a" / "memory" / "MEMORY.md").write_text("nota\n")
    envelhece_tudo(raiz, dias)
    return raiz


def retrato(raiz):
    """{caminho relativo: (inode, mtime, modo, conteúdo)}, pastas junto."""
    out = {}
    for p in [raiz, *sorted(raiz.rglob("*"))]:
        s = p.lstat()
        out[str(p.relative_to(raiz))] = (
            s.st_ino, s.st_mtime_ns, s.st_mode, p.read_bytes() if p.is_file() else None)
    return out


def relativos(raiz, final):
    return {str(p.relative_to(raiz)) for p in raiz.rglob("*") if p.name.endswith(final)}


def objetos(caminho):
    """Os objetos JSON de um transcrito, sem as linhas que não são JSON."""
    out = []
    for l in caminho.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def blocos(objs):
    """Todo dict aninhado que tenha `type`, em qualquer profundidade."""
    pilha = list(objs)
    while pilha:
        x = pilha.pop()
        if isinstance(x, dict):
            if "type" in x:
                yield x
            pilha.extend(x.values())
        elif isinstance(x, list):
            pilha.extend(x)


def texto_do_resultado(bloco):
    c = bloco.get("content")
    if isinstance(c, str):
        return c
    return "".join(b.get("text", "") for b in c or [] if isinstance(b, dict))


# --------------------------------------------------------------------------


class Base(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for nome in ("vazio", "home", "bin"):
            (self.tmp / nome).mkdir()
        for nome in ("revisar", "fechar", "parada"):
            (self.tmp / "skills" / nome).mkdir(parents=True)
            (self.tmp / "skills" / nome / "SKILL.md").write_text("x\n")
        (self.tmp / "agentes").mkdir()
        for nome in ("implementador", "aceite"):
            (self.tmp / "agentes" / f"{nome}.md").write_text("x\n")
        # PATH vazio: sem vault-vinculos, git nem gh, os commits e PRs ficam de fora
        self.env = {
            "PATH": str(self.tmp / "bin"), "TZ": "UTC", "HOME": str(self.tmp / "home"),
            "XDG_STATE_HOME": str(self.tmp / "estado"), "LC_ALL": "C.UTF-8",
        }

    def compacta(self, origem, destino, *extra):
        r = subprocess.run(
            [sys.executable, "-I", str(TRANSCRITOS), "compactar",
             "--origem", str(origem), "--destino", str(destino), *extra],
            capture_output=True, text=True, errors="replace", env=self.env,
        )
        self.assertEqual(r.returncode, 0, f"stdout:\n{r.stdout}\nstderr:\n{r.stderr}")
        return r.stdout + r.stderr

    def uso(self, sub, projetos, arquivo, *extra):
        """Saída do claude-uso, com a raiz de cada transcrito trocada por <RAIZ>."""
        cmd = [sys.executable, "-I", str(USO), sub, "--projetos", str(projetos), "--arquivo", str(arquivo), *extra]
        if sub == "repertorio":
            cmd += ["--skills", str(self.tmp / "skills"), "--agentes", str(self.tmp / "agentes")]
        r = subprocess.run(cmd, capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, f"{sub}\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}")
        return r.stdout.replace(str(projetos), "<RAIZ>").replace(str(arquivo), "<RAIZ>")


class CompactarTest(Base):
    def setUp(self):
        super().setUp()
        self.origem = self.tmp / "projetos"
        self.destino = self.tmp / "compacto"

    # ------------------------------------------------------------------
    # o comando

    def test_comando_executavel_e_help(self):
        """O que fazer 1. Comando executável, com `compactar` e as opções no `--help`."""
        self.assertTrue(TRANSCRITOS.is_file(), f"{TRANSCRITOS} não existe")
        self.assertTrue(os.access(TRANSCRITOS, os.X_OK), "não é executável")
        for args, termos in ((["--help"], ("compactar",)),
                             (["compactar", "--help"], ("--dias", "--origem", "--destino", "20"))):
            r = subprocess.run([sys.executable, "-I", str(TRANSCRITOS), *args],
                               capture_output=True, text=True, env=self.env)
            self.assertEqual(r.returncode, 0, r.stderr)
            for termo in termos:
                self.assertIn(termo, r.stdout)

    def test_origem_e_destino_padrao(self):
        """O que fazer 1. Sem opções: de ~/.claude/projects para o diretório de estado,
        com e sem XDG_STATE_HOME (HOME e estado do próprio teste)."""
        casa = self.tmp / "home"
        monta_origem(casa / ".claude" / "projects")
        sem_xdg = {k: v for k, v in self.env.items() if k != "XDG_STATE_HOME"}
        for env, destino in ((self.env, self.tmp / "estado" / "claude-transcritos"),
                             (sem_xdg, casa / ".local" / "state" / "claude-transcritos")):
            with self.subTest(destino=destino.relative_to(self.tmp)):
                r = subprocess.run([sys.executable, "-I", str(TRANSCRITOS), "compactar"],
                                   capture_output=True, text=True, env=env)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(relativos(destino, ".jsonl"), JSONL)

    def test_mesmo_caminho_relativo_e_meta_copiado(self):
        """O que fazer 2. Compacto no mesmo caminho relativo, com cópia do `.meta.json`
        vizinho quando existe; o que não é transcrito não vai."""
        monta_origem(self.origem)
        self.compacta(self.origem, self.destino)
        self.assertEqual(relativos(self.destino, ".jsonl"), JSONL)
        self.assertEqual(relativos(self.destino, ".meta.json"), METAS)
        self.assertEqual(relativos(self.destino, ".md"), set())
        for rel in METAS:
            self.assertFalse((self.destino / rel).is_symlink(), rel)
            self.assertEqual((self.destino / rel).read_bytes(), (self.origem / rel).read_bytes())

    # ------------------------------------------------------------------
    # origem intocada, idade, segunda rodada, atomicidade

    def test_nada_muda_dentro_da_origem(self):
        """Pronto quando 1. Nunca escreve, move nem apaga na origem: nem na primeira
        rodada, nem na segunda, nem ao regravar."""
        monta_origem(self.origem)
        antes = retrato(self.origem)
        self.compacta(self.origem, self.destino)
        self.assertEqual(relativos(self.destino, ".jsonl"), JSONL)
        self.assertEqual(retrato(self.origem), antes)
        self.compacta(self.origem, self.destino)
        for p in self.destino.rglob("*.jsonl"):
            envelhece(p, 60)
        self.compacta(self.origem, self.destino)
        self.assertEqual(retrato(self.origem), antes)

    def test_mais_novo_que_o_limite_nao_e_compactado(self):
        """Pronto quando 2. Arquivo mais novo que N dias fica de fora: padrão de 20 e
        `--dias` explícito. Vale o mtime, não a data das linhas."""
        monta_origem(self.origem, dias=1)
        envelhece(self.origem / SESSAO1, 21)
        envelhece(self.origem / SESSAO2, 19)
        envelhece(self.origem / SUB / "agent-a1.jsonl", 6)
        envelhece(self.origem / SUB / "agent-a2.jsonl", 4)
        for extra, esperado in (([], {SESSAO1}),
                                (["--dias", "20"], {SESSAO1}),
                                (["--dias", "5"], {SESSAO1, SESSAO2, f"{SUB}/agent-a1.jsonl"}),
                                (["--dias", "30"], set())):
            with self.subTest(extra=extra):
                destino = self.tmp / ("destino" + "".join(extra))
                self.compacta(self.origem, destino, *extra)
                self.assertEqual(relativos(destino, ".jsonl"), esperado)

    def test_segunda_rodada_nao_regrava(self):
        """Pronto quando 3. Sem mudança na origem, a segunda rodada não regrava nada."""
        monta_origem(self.origem)
        self.compacta(self.origem, self.destino)
        antes = retrato(self.destino)
        self.assertLessEqual(JSONL | METAS, set(antes))
        self.compacta(self.origem, self.destino)
        self.assertEqual(retrato(self.destino), antes)

    def test_origem_mais_nova_regrava_so_o_que_mudou(self):
        """Pronto quando 3. Origem mais nova que o compacto: ele é regravado, e só ele."""
        monta_origem(self.origem)
        self.compacta(self.origem, self.destino)
        # como se o compacto fosse de 30 dias atrás e a sessão tivesse seguido até 25
        for p in self.destino.rglob("*"):
            if p.is_file():
                envelhece(p, 30)
        with open(self.origem / SESSAO1, "a", encoding="utf-8") as f:
            f.write(usuario(hora(D3, 30), "RETOMADA-DA-SESSAO", promptId="p9", uuid="u99") + "\n")
        envelhece(self.origem / SESSAO1, 25)
        antes = retrato(self.destino)
        self.compacta(self.origem, self.destino)
        depois = retrato(self.destino)
        self.assertIn("RETOMADA-DA-SESSAO", (self.destino / SESSAO1).read_text(encoding="utf-8"))
        self.assertIn("FIM-DO-DONO", (self.destino / SESSAO1).read_text(encoding="utf-8"))
        for rel in JSONL - {SESSAO1}:
            self.assertEqual(depois[rel], antes[rel], rel)

    def test_rodada_interrompida_nao_deixa_compacto_pela_metade(self):
        """Pronto quando 4. A gravação que morre no meio (aqui, o limite de tamanho de
        arquivo do processo, o mesmo efeito do disco cheio) não deixa nada no caminho
        final, preserva o compacto que já existia, e a rodada seguinte completa."""
        limite = 64 * 1024
        rel = "-proj-a/grande.jsonl"
        linhas = [assistente(hora(D1, i % 60), "claude-opus-5-5", uso(1, 0, 0, 1),
                             [texto(f"trecho {i} " + "corpo " * 400)], requestId=f"g{i}", uuid=f"g{i}")
                  for i in range(200)]
        escreve(self.origem / rel, linhas)
        envelhece(self.origem / rel, 40)

        def interrompida():
            subprocess.run(
                [sys.executable, "-I", str(TRANSCRITOS), "compactar",
                 "--origem", str(self.origem), "--destino", str(self.destino)],
                capture_output=True, env=self.env,
                preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (limite, limite)),
            )

        final = self.destino / rel
        interrompida()
        self.assertFalse(final.exists(), "compacto pela metade no caminho final")
        self.compacta(self.origem, self.destino)
        inteiro = final.read_bytes()
        self.assertGreater(len(inteiro), 2 * limite)  # senão o limite não teria interrompido nada
        self.assertEqual(len(objetos(final)), 200)

        # regravação interrompida: o compacto antigo continua inteiro
        envelhece(final, 30)
        with open(self.origem / rel, "a", encoding="utf-8") as f:
            f.write(usuario(hora(D2, 0), "RETOMADA-DA-SESSAO", promptId="p9", uuid="u99") + "\n")
        envelhece(self.origem / rel, 25)
        interrompida()
        self.assertEqual(final.read_bytes(), inteiro)
        self.compacta(self.origem, self.destino)
        self.assertIn(b"RETOMADA-DA-SESSAO", final.read_bytes())

    def test_linha_que_nao_e_json_e_contada_e_nao_derruba(self):
        """Pronto quando 5. Linha que não é JSON não derruba a rodada e entra na
        contagem impressa; as linhas boas do arquivo e os outros arquivos seguem."""
        ruins = [b'{"type":"user","message":{"content":"cortad'] * 36 + [b"\xff\xfe\x00 bytes soltos"]
        boas = [usuario(hora(D1, i), f"boa-{i}", promptId=f"b{i}", uuid=f"b{i}").encode() for i in range(2)]
        estragado = self.origem / "-proj-a" / "estragado.jsonl"
        estragado.parent.mkdir(parents=True)
        estragado.write_bytes(b"\n".join([boas[0], *ruins, boas[1]]) + b"\n")
        escreve(self.origem / SESSAO2, linhas_sessao2())
        envelhece_tudo(self.origem, 40)
        saida = self.compacta(self.origem, self.destino)
        self.assertRegex(saida, r"(?<!\d)37(?!\d)")
        self.assertEqual(relativos(self.destino, ".jsonl"), {"-proj-a/estragado.jsonl", SESSAO2})
        textos = [d["message"]["content"] for d in objetos(self.destino / "-proj-a" / "estragado.jsonl")]
        self.assertEqual(textos, ["boa-0", "boa-1"])

    # ------------------------------------------------------------------
    # o que sai e o que fica na linha

    def compacto_da_sessao1(self):
        monta_origem(self.origem)
        self.compacta(self.origem, self.destino)
        return objetos(self.destino / SESSAO1)

    def test_imagem_raciocinio_e_tool_use_result_saem(self):
        """Pronto quando 8. Nenhum compacto tem o dado da imagem (colada pelo dono, em
        resultado ou em `toolUseResult`), o texto do `thinking` nem o `toolUseResult`."""
        monta_origem(self.origem)
        bruto = "".join((self.origem / rel).read_text(encoding="utf-8") for rel in JSONL)
        self.compacta(self.origem, self.destino)
        compacto = "".join((self.destino / rel).read_text(encoding="utf-8") for rel in JSONL)
        for marca in (IMAGEM, RACIOCINIO[:20], ASSINATURA, COPIA):
            self.assertIn(marca, bruto)
            self.assertNotIn(marca, compacto)
        for rel in JSONL:
            objs = objetos(self.destino / rel)
            self.assertFalse([d for d in objs if "toolUseResult" in d], rel)
            self.assertFalse([b for b in blocos(objs) if b["type"] in ("image", "thinking")], rel)

    def test_resultado_vira_300_caracteres_com_o_tamanho_ao_lado(self):
        """O que fazer 3. `tool_result`: os primeiros 300 caracteres (não bytes), o
        tamanho original ao lado, o erro preservado; o curto fica como está."""
        objs = self.compacto_da_sessao1()
        res = {b["tool_use_id"]: b for b in blocos(objs) if b["type"] == "tool_result"}
        self.assertEqual(set(res), {"t1", "t2", "t3", "t4"})
        self.assertEqual(texto_do_resultado(res["t1"]), RESULTADO_LONGO[:300])
        self.assertEqual(texto_do_resultado(res["t3"]), RESULTADO_EM_LISTA[:300])
        self.assertEqual(texto_do_resultado(res["t4"]), RESULTADO_CURTO)
        self.assertEqual(texto_do_resultado(res["t2"]), ERRO_DE_HOOK)
        self.assertTrue(res["t2"].get("is_error"))
        self.assertFalse(res["t1"].get("is_error"))
        # a spec não dá nome à chave: vale o número em qualquer lugar da mesma linha
        da_linha = [json.dumps(d) for d in objs if any(b is res["t1"] for b in blocos([d]))]
        self.assertRegex(da_linha[0], rf"(?<!\d){TAMANHO_RESULTADO}(?!\d)")

    def test_entrada_de_ferramenta_cortada_em_2000(self):
        """O que fazer 3. Cada texto da entrada de ferramenta é cortado em 2.000
        caracteres, em qualquer nível; o que cabe e o que não é texto ficam."""
        usos = {b.get("id"): b for b in blocos(self.compacto_da_sessao1()) if b["type"] == "tool_use"}
        self.assertEqual(usos["t1"]["name"], "Edit")
        self.assertEqual(usos["t1"]["input"], {
            "file_path": "/exemplo/a.txt", "old_string": ENTRADA_LONGA[:2000],
            "new_string": ENTRADA_NO_LIMITE, "replace_all": False,
            "edits": [{"trecho": ENTRADA_ANINHADA[:2000], "linha": 7}],
        })
        self.assertEqual(usos["t6"]["input"]["prompt"], ENTRADA_LONGA[:2000])
        self.assertEqual(usos["t6"]["input"]["subagent_type"], "implementador")
        self.assertEqual(usos["t3"]["input"], {"limit": 50})

    def test_texto_do_dono_e_do_assistente_fica_inteiro(self):
        """O que fazer 3. O texto do dono e o do assistente ficam inteiros, na forma da
        linha original (tipo, hora, sessão, modelo e tokens)."""
        objs = {d["timestamp"]: d for d in self.compacto_da_sessao1() if d.get("timestamp")}
        self.assertEqual(objs[hora(D1, 0)]["type"], "user")
        self.assertEqual(objs[hora(D1, 0)]["sessionId"], "s")
        self.assertEqual(objs[hora(D1, 0)]["message"]["content"], TEXTO_DONO)
        self.assertIn(texto("veja a tela"), objs[hora(D1, 9)]["message"]["content"])
        resposta = objs[hora(D1, 2)]
        self.assertEqual(resposta["type"], "assistant")
        self.assertIn(texto(TEXTO_ASSISTENTE), resposta["message"]["content"])
        self.assertEqual(resposta["message"]["model"], "claude-opus-5-5")
        for chave, valor in uso(2 * M, 0, M, M).items():
            self.assertEqual(resposta["message"]["usage"][chave], valor)

    # ------------------------------------------------------------------
    # o claude-uso lê o compacto como leria a origem

    def mesma_saida(self, sub, *marcas, extra=()):
        """`marcas` prova que a saída da origem tem o que comparar."""
        monta_origem(self.origem)
        vazio = self.tmp / "vazio"
        da_origem = self.uso(sub, self.origem, vazio, *extra)
        for marca in marcas:
            self.assertIn(marca, da_origem)
        self.compacta(self.origem, self.destino)
        self.assertEqual(self.uso(sub, vazio, self.destino, *extra), da_origem)

    def test_semanas_igual_com_origem_e_compacto(self):
        """Pronto quando 6, `semanas` (sem commits nem PRs)."""
        self.mesma_saida("semanas", "2026-W10", "2026-W11", "requisições sem preço")

    def test_dias_igual_com_origem_e_compacto(self):
        """Pronto quando 6, `dias` (sem commits nem PRs), com e sem `--desde`."""
        self.mesma_saida("dias", D1, D2, D3)
        self.assertEqual(self.uso("dias", self.tmp / "vazio", self.destino, "--desde", D2),
                         self.uso("dias", self.origem, self.tmp / "vazio", "--desde", D2))

    def test_subagentes_igual_com_origem_e_compacto(self):
        """Pronto quando 6, `subagentes`: o tipo vem do `.meta.json` copiado."""
        self.mesma_saida("subagentes", "implementador", "revisor", "desconhecido")

    def test_modelos_igual_com_origem_e_compacto(self):
        """Pronto quando 6, `modelos`: título, custo e caminho relativo."""
        self.mesma_saida("modelos", "Sessão sintética um", "Sessão sintética dois", SESSAO1)

    def test_repertorio_igual_com_origem_e_compacto(self):
        """Pronto quando 6, `repertorio`: skill, subagente, trava do Stop e de PreToolUse."""
        self.mesma_saida("repertorio", "revisar", "implementador", "(sem tipo)", "Stop", "PreToolUse:Bash")


class UsoComDuasPastasTest(Base):
    """`claude-uso --projetos VIVA --arquivo COMPACTOS`. A pasta dos compactos é uma
    cópia da origem: o que se testa aqui é a leitura das duas, não o recorte."""

    SUBCOMANDOS = ("semanas", "dias", "subagentes", "modelos", "repertorio")

    def setUp(self):
        super().setUp()
        self.viva = monta_origem(self.tmp / "projetos")
        self.arquivo = self.tmp / "arquivos"
        self.vazio = self.tmp / "vazio"
        shutil.copytree(self.viva, self.arquivo)

    def test_help_cita_arquivo_e_o_padrao(self):
        """O que fazer 4. `--arquivo` no `--help`, com o padrão no diretório de estado."""
        r = subprocess.run([sys.executable, "-I", str(USO), "--help"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--arquivo", r.stdout)
        self.assertIn("claude-transcritos", r.stdout)

    def test_sessao_nas_duas_pastas_conta_uma_vez(self):
        """Pronto quando 7. A mesma sessão nas duas pastas não conta em dobro."""
        for sub in self.SUBCOMANDOS:
            with self.subTest(sub):
                self.assertEqual(self.uso(sub, self.viva, self.arquivo), self.uso(sub, self.viva, self.vazio))

    def test_sessao_nas_duas_pastas_vale_a_viva(self):
        """O que fazer 4. Com conteúdo diferente nas duas, vale só o da viva: a sessão
        seguiu depois do compacto, e o que só o compacto tem não entra."""
        outras = [l.replace('"output_tokens": 1000000', '"output_tokens": 5000000')
                  .replace("Sessão sintética um", "Sessão com outro nome") for l in linhas_sessao1()]
        outras.append(assistente(hora(D3, 50), "claude-opus-5-5", uso(M, 0, 0, M),
                                 [ferramenta("Skill", {"skill": "so-no-compacto"}, "x1")],
                                 requestId="x1", uuid="x1"))
        escreve(self.arquivo / SESSAO1, outras)
        with open(self.viva / SESSAO1, "a", encoding="utf-8") as f:
            f.write(assistente(hora(D3, 55), "claude-fable-5-2", uso(M, 0, 0, M),
                               [ferramenta("Skill", {"skill": "so-na-viva"}, "x2")],
                               requestId="x2", uuid="x2") + "\n")
        for sub in self.SUBCOMANDOS:
            with self.subTest(sub):
                self.assertEqual(self.uso(sub, self.viva, self.arquivo), self.uso(sub, self.viva, self.vazio))

    def test_sessao_so_nos_compactos_conta(self):
        """O que fazer 4. O que já saiu da pasta viva é lido dos compactos, somado ao que
        ficou nela, arquivo a arquivo (a principal viva, um subagente só no compacto)."""
        parcial = self.tmp / "parciais"
        for sumiu in ({SESSAO1}, {SESSAO2}, {f"{SUB}/agent-a1.jsonl", f"{SUB}/agent-a1.meta.json"}):
            shutil.rmtree(parcial, ignore_errors=True)
            shutil.copytree(self.viva, parcial)
            for rel in sumiu:
                (parcial / rel).unlink()
            for sub in self.SUBCOMANDOS:
                with self.subTest(sub, sumiu=sorted(sumiu)):
                    self.assertEqual(self.uso(sub, parcial, self.arquivo), self.uso(sub, self.viva, self.vazio))


class TimerTest(unittest.TestCase):
    """Só o que se lê dos arquivos de unidade; nenhum pacote nem nome é fixado."""

    @staticmethod
    def unidade(caminho):
        """[(chave, valor)] das linhas de uma unidade do systemd."""
        corpo = re.sub(r"\\\n", " ", caminho.read_text(encoding="utf-8"))
        pares = []
        for l in corpo.splitlines():
            l = l.strip()
            if "=" in l and l[0] not in "#;[":
                chave, _, valor = l.partition("=")
                pares.append((chave.strip(), valor.strip()))
        return pares

    def servicos(self):
        corpo = re.search(r"^STOW_TARGETS=\((.*?)^\)", (RAIZ / "setup.sh").read_text(encoding="utf-8"), re.M | re.S)
        pacotes = re.findall(r"^\s*\[([\w-]+)\]=", corpo.group(1), re.M)
        self.assertIn("bash", pacotes)
        achados = [p for pacote in pacotes for p in (RAIZ / pacote).rglob("*.service")
                   if any(k == "ExecStart" and re.search(r"claude-transcritos[\"']?\s+compactar\b", v)
                          for k, v in self.unidade(p))]
        self.assertTrue(achados, "nenhum .service de pacote do stow chama `claude-transcritos compactar`")
        return achados

    def timer(self):
        for servico in self.servicos():
            for t in servico.parent.glob("*.timer"):
                pares = self.unidade(t)
                alvo = dict(pares).get("Unit") or t.stem + ".service"
                if alvo == servico.name:
                    return pares
        self.fail("nenhum .timer aciona o serviço")

    def test_servico_chama_o_comando(self):
        """O que fazer 5. Há um `.service` cujo ExecStart é `claude-transcritos compactar`."""
        self.servicos()

    def test_timer_diario(self):
        """O que fazer 5. O timer dispara uma vez por dia."""
        quando = [v for k, v in self.timer() if k == "OnCalendar" and v]
        self.assertEqual(len(quando), 1, quando)
        self.assertRegex(quando[0], r"^(daily|(\*-\*-\* )?\d{1,2}:\d{2}(:\d{2})?)$")

    def test_timer_recupera_rodada_perdida(self):
        """O que fazer 5. `Persistent=true`: a rodada perdida com a máquina desligada."""
        self.assertIn(dict(self.timer()).get("Persistent", "").lower(), ("true", "yes", "on", "1"))


if __name__ == "__main__":
    unittest.main()
