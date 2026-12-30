"""`claude-passagem`: a sessão do Claude Code resumida para outro agente.

Transcritos de mentira num HOME temporário; o comando roda como o dono o chama. Os segredos de mentira são
montados em tempo de execução, para o gitleaks não os ver no arquivo."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMANDO = Path(__file__).resolve().parents[1] / ".local" / "bin" / "claude-passagem"
SID = "11111111-aaaa-bbbb-cccc-000000000001"


def slug(path):
    return "".join(c if c.isascii() and c.isalnum() else "-" for c in str(path))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="passagem-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.proj = self.home / "proj"
        self.proj.mkdir(parents=True)
        self.n = 0

    # linhas de transcrito

    def linha(self, tipo, minuto=0, **campos):
        self.n += 1
        return {"type": tipo, "uuid": "u%d" % self.n, "timestamp": "2026-12-30T12:%02d:00.000Z" % minuto,
                "cwd": str(self.proj), "gitBranch": "minha-branch", "isSidechain": False, **campos}

    def dono(self, content, minuto=0, **campos):
        return self.linha("user", minuto, message={"role": "user", "content": content}, **campos)

    def claude(self, content, minuto=0, **campos):
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        return self.linha("assistant", minuto, message={"role": "assistant", "model": "m", "content": content}, **campos)

    def uso(self, name, call_id="t1", **entrada):
        return self.claude([{"type": "tool_use", "id": call_id, "name": name, "input": entrada}])

    def resultado(self, texto, call_id="t1", **campos):
        return self.dono([{"type": "tool_result", "tool_use_id": call_id, "content": texto}], **campos)

    def sessao(self, linhas, sid=SID, pasta=None, cauda=""):
        path = self.home / ".claude" / "projects" / slug(pasta or self.proj) / (sid + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(d) + "\n" for d in linhas) + cauda, encoding="utf-8")
        return path

    def roda(self, *args, cwd=None):
        env = {**os.environ, "HOME": str(self.home), "TZ": "UTC"}
        return subprocess.run([sys.executable, str(COMANDO), *args], capture_output=True, text=True, env=env,
                              cwd=str(cwd or self.proj), timeout=60)

    def saida(self, *args, cwd=None):
        done = self.roda(*args, cwd=cwd)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout


class Conteudo(Base):
    def test_o_que_sai_e_o_que_nao_sai(self):
        linhas = [
            {"type": "ai-title", "aiTitle": "Título da sessão", "sessionId": SID},
            self.dono("ANTES-DA-COMPACTACAO"),
            self.claude("resposta velha"),
            self.dono("RESUMO-DA-COMPACTACAO", isCompactSummary=True, isVisibleInTranscriptOnly=True),
            self.dono("PEDIDO-DO-DONO <system-reminder>LEMBRETE-INJETADO</system-reminder>", 1),
            self.claude([{"type": "thinking", "thinking": "RACIOCINIO"}]),
            self.claude("TEXTO-DO-ASSISTENTE"),
            self.uso("Read", file_path="/r/lido.py"),
            self.resultado("CONTEUDO-DO-ARQUIVO", toolUseResult={"stdout": "CONTEUDO-DO-ARQUIVO"}),
            self.uso("Edit", "t2", file_path="/r/editado.py", old_string="VELHO", new_string="NOVO"),
            self.uso("Bash", "t3", command="echo um\n" + "x" * 500),
            self.uso("Agent", "t4", prompt="PROMPT-DO-AGENTE"),
            self.dono([{"type": "image", "source": {"data": "IMAGEM-EM-BASE64"}}, {"type": "text", "text": "COM-IMAGEM"}]),
            self.claude("DO-SUBAGENTE", isSidechain=True),
            self.dono("META-INJETADO", isMeta=True),
            self.dono("<local-command-stdout>SAIDA-LOCAL</local-command-stdout>"),
            self.dono("<bash-input>ls /tmp</bash-input>"),
            self.dono("<bash-stdout>SAIDA-DO-BASH</bash-stdout><bash-stderr></bash-stderr>"),
            self.dono("Stop hook feedback:\nTRAVA-FALOU"),
            self.dono("<task-notification>AVISO-DE-TAREFA</task-notification>", origin={"kind": "task-notification"}),
            self.dono("<command-message>x</command-message>\n<command-name>/implementar</command-name>\n"
                      "<command-args>a-task</command-args>", origin={"kind": "human"}),
            self.dono("Another Claude session sent a message:\n" + "R" * 3000, isMeta=True, origin={"kind": "peer"}),
            self.linha("attachment", attachment={"type": "queued_command", "commandMode": "prompt",
                                                 "origin": {"kind": "human"}, "prompt": "DIGITADO-COM-ELE-OCUPADO"}),
            self.claude("ERRO-DA-API", isApiErrorMessage=True),
        ]
        self.sessao(linhas, cauda='{"type": "assistant", "timestamp": "2026-12-30T13:00:00Z", "mess')
        out = self.saida()
        for trecho in ("# Passagem de sessão do Claude Code: Título da sessão", SID, "2026-12-30 12:00",
                       "`%s`" % self.proj, "`minha-branch`", "RESUMO-DA-COMPACTACAO", "PEDIDO-DO-DONO",
                       "TEXTO-DO-ASSISTENTE", "- Read /r/lido.py", "- Edit /r/editado.py", "- Bash echo um x", "- Agent",
                       "COM-IMAGEM", "! ls /tmp", "/implementar a-task", "DIGITADO-COM-ELE-OCUPADO",
                       "**Outro agente:**", "[mensagem cortada]", "## Arquivos editados\n\n- /r/editado.py"):
            self.assertIn(trecho, out)
        for fora in ("ANTES-DA-COMPACTACAO", "resposta velha", "LEMBRETE-INJETADO", "RACIOCINIO",
                     "CONTEUDO-DO-ARQUIVO", "VELHO", "PROMPT-DO-AGENTE", "IMAGEM-EM-BASE64", "DO-SUBAGENTE",
                     "META-INJETADO", "SAIDA-LOCAL", "SAIDA-DO-BASH", "TRAVA-FALOU", "AVISO-DE-TAREFA",
                     "ERRO-DA-API", "x" * 201, "R" * 1500):
            self.assertNotIn(fora, out)

    def test_lista_de_tarefas(self):
        self.sessao([
            self.dono("faça"),
            self.uso("TaskCreate", "c1", subject="primeira"),
            self.resultado("Task #7 RESULTADO", "c1", toolUseResult={"task": {"id": "7", "subject": "primeira"}}),
            self.uso("TaskCreate", "c2", subject="segunda"),
            self.uso("TaskUpdate", "c3", taskId="7", status="completed"),
        ])
        out = self.saida()
        self.assertIn("## Tarefas\n\n- [completed] primeira\n- [pending] segunda", out)
        self.assertNotIn("RESULTADO", out)
        self.sessao([self.dono("faça"),
                     self.uso("TodoWrite", todos=[{"content": "velha", "status": "pending"}]),
                     self.uso("TodoWrite", todos=[{"content": "nova", "status": "in_progress"}])])
        out = self.saida()
        self.assertIn("- [in_progress] nova", out)
        self.assertNotIn("velha", out)

    def test_o_que_tem_cara_de_segredo_sai_mascarado(self):
        corpo = "Ab1" * 14
        segredos = ["ghp" + "_" + corpo, "github" + "_pat_" + corpo, "sk" + "-" + corpo, "AI" + "za" + corpo,
                    "xox" + "b-" + corpo, "ey" + "Jz9." + corpo, "senhadaurora123", "chaveprivadamuitolonga",
                    "segredo-entre-aspas 9", "valordachave99"]
        pem = "-----BEGIN RSA " + "PRIVATE KEY-----\n" + "MIIEsegredo\n" + "-----END RSA " + "PRIVATE KEY-----"
        texto = "\n".join(segredos[:5] + ["Authorization: Bearer " + segredos[5], "DB_PASSWORD=" + segredos[6], pem,
                                          "API_KEY = " + segredos[7], 'client_secret="%s"' % segredos[8]])
        self.sessao([
            self.dono("RESUMO " + texto, isCompactSummary=True),
            self.dono(texto),
            self.claude(texto),
            self.uso("Bash", command="MY_TOKEN=%s curl x" % segredos[9]),
            self.dono("o sorted(key=len) e o $TOKEN e TOKEN=$OUTRO e Bearer authentication ficam"),
        ])
        out = self.saida()
        for segredo in segredos + ["MIIEsegredo"]:
            self.assertNotIn(segredo, out)
        self.assertIn("[segredo omitido]", out)
        self.assertIn("DB_PASSWORD=[segredo omitido]", out)
        self.assertIn("sorted(key=len) e o $TOKEN e TOKEN=$OUTRO e Bearer authentication ficam", out)


class Mascara(Base):
    """Cada forma de segredo e a prosa que se parece com ela."""

    def formas(self):
        """(texto, o segredo que não pode sair, o que tem de sobrar)."""
        v = "Zq7" + "segredoXy"
        aws = "AK" + "IA" + "ABCDEFGHIJ234567"
        jwt = ".".join(("ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "Jzdac3ViIjoiMSJ9", "c2lnbmF0dXJh_-x"))
        return [
            ('{"token": "%s"}' % v, v, '{"token": "[segredo omitido]"}'),
            ("{'password': '%s uma'}" % v, v, "{'password': '[segredo omitido]'}"),
            ('curl -d "{\\"client_secret\\": \\"%s\\"}" x' % v, v, "client_secret"),
            ('"apiKey": "curta",', "curta", '"apiKey": "[segredo omitido]",'),
            ('  "senha": 12345678,', "12345678", '"senha": [segredo omitido],'),
            ("password: hunter" + "dois", "hunter" + "dois", "password: [segredo omitido]"),
            ("  - Passwd: abacate", "abacate", "Passwd: [segredo omitido]"),
            ("a senha: %s, anote" % v, v, "a senha: [segredo omitido], anote"),
            ("**Senha:** %s" % v, v, "**Senha:** [segredo omitido]"),
            ("o token: `%s` venceu" % v, v, "o token: `[segredo omitido]` venceu"),
            ("aws_secret_access_key = %s" % v, v, "aws_secret_access_key = [segredo omitido]"),
            ("Private_Key=%s" % v, v, "Private_Key=[segredo omitido]"),
            ("x --token %s --fim" % v, v, "--token [segredo omitido] --fim"),
            ("x --password=%s" % v, v, "--password=[segredo omitido]"),
            ('x --api-key "%s com espaço"' % v, v, '--api-key "[segredo omitido]"'),
            ("curl -u dono:%s https://h" % v, v, "curl -u dono:[segredo omitido] https://h"),
            (("cu" + "rl -sS \\\n  --us" + "er 'dono:%s x' h") % v, v, "--user 'dono:[segredo omitido]'"),
            ("git clone https://dono:%s@host/r.git" % v, v, "https://dono:[segredo omitido]@host/r.git"),
            ("redis://:p@ss%s@h:6379" % v, v, "redis://:[segredo omitido]@h:6379"),
            ("chave %s aqui" % aws, aws, "chave [segredo omitido] aqui"),
            ("o jwt é %s." % jwt, jwt, "o jwt é [segredo omitido]"),
        ]

    PROSA = [
        "o token expira em uma hora", "gastou 16 mil tokens", "tokens: 28788", "max_token: 4096",
        "o problema é o token: ele expira", "a senha: não sei bem", "ele desenha: caixas e setas",
        "use --token para autenticar", "gh auth login --password-stdin", "password: str = None",
        'payload = {"password": password}', "token = getpass.getpass()", "token: Optional[str]",
        "secrets: inherit", "o `password`: a chave do usuário", "sorted(itens, key=len)",
        "docker run -u 1000:1000 img", "git push -u origin main", "http://localhost:8080/a@b",
        "Authorization: Bearer $TOKEN", 'curl -u "$USER:$PASS" h', "AKIA é o prefixo das chaves da AWS",
    ]

    def test_cada_forma_e_mascarada_so_no_valor(self):
        for texto, segredo, sobra in self.formas():
            with self.subTest(texto=texto):
                self.sessao([self.dono(texto)])
                out = self.saida()
                self.assertNotIn(segredo, out)
                self.assertIn(sobra, out)

    def test_a_prosa_comum_fica(self):
        self.sessao([self.claude(texto) for texto in self.PROSA])
        out = self.saida()
        for texto in self.PROSA:
            self.assertIn(texto, out)
        self.assertNotIn("segredo omitido", out)

    def test_vale_para_tudo_o_que_sai(self):
        v = "Zq7" + "segredoXy"
        par = "password=" + v
        self.sessao([
            {"type": "ai-title", "aiTitle": "título com " + par},
            self.dono("resumo com " + par, isCompactSummary=True, gitBranch=par),
            self.dono(par),
            self.claude(par, gitBranch=par),
            self.uso("Bash", command="x --token abcdef"),
            self.uso("Edit", "t2", file_path="/r/" + par),
            self.uso("TaskCreate", "t3", subject="tarefa " + par),
        ])
        for out in (self.saida(), self.saida("--lista")):
            self.assertNotIn(v, out)
            self.assertNotIn("abcdef", out)
            self.assertIn("[segredo omitido]", out)

    def test_mascara_antes_de_cortar(self):
        v = "Zq7" + "segredoXy" * 20
        for tamanho in range(150, 205, 5):
            with self.subTest(tamanho=tamanho):
                self.sessao([self.dono("faça"),
                             self.uso("Bash", command="echo " + "a" * tamanho + " https://d:" + v + "@h")])
                self.assertNotIn("Zq7", self.saida())
        for tamanho in (1400, 1440, 1480):
            with self.subTest(agente=tamanho):
                texto = "a" * tamanho + " https://d:" + v + "@h"
                self.sessao([self.dono(texto, isMeta=True, origin={"kind": "peer"})])
                self.assertNotIn("Zq7", self.saida())
        self.sessao([self.dono("oi"), self.claude("a" * 500 + " password=" + v)])
        for teto in ("400", "500", "600"):
            with self.subTest(teto=teto):
                self.assertNotIn("segredoXy", self.saida("--max", teto))


class Teto(Base):
    def conversa(self, resumo=None):
        linhas = [self.dono(resumo, isCompactSummary=True)] if resumo else []
        for n in range(200):
            linhas += [self.dono("PEDIDO-%03d " % n + "p" * 100), self.claude("RESPOSTA-%03d " % n + "r" * 100)]
        linhas.append(self.uso("Write", file_path="/r/a.py"))
        self.sessao(linhas)

    def test_a_conversa_e_cortada_pelo_comeco(self):
        self.conversa("O-RESUMO")
        out = self.saida("--max", "3000")
        self.assertLessEqual(len(out), 3000)
        for trecho in ("# Passagem", "O-RESUMO", "RESPOSTA-199", "- /r/a.py"):
            self.assertIn(trecho, out)
        self.assertNotIn("PEDIDO-000", out)
        self.assertRegex(out, r"conversa cortada pelo começo: saíram \d+ mensagens\]")

    def test_o_teto_padrao(self):
        self.conversa()
        out = self.saida()
        self.assertLessEqual(len(out), 40000)
        self.assertGreater(len(out), 39000)

    def test_o_resumo_que_nao_cabe_e_cortado_e_avisado(self):
        self.conversa("COMECO-DO-RESUMO " + "s" * 9000 + " FIM-DO-RESUMO")
        out = self.saida("--max", "3000")
        self.assertLessEqual(len(out), 3000)
        for trecho in ("COMECO-DO-RESUMO", "FIM-DO-RESUMO", "resumo de compactação cortado", "saíram 400 mensagens"):
            self.assertIn(trecho, out)

    def test_a_ultima_mensagem_maior_que_o_teto_sai_pelo_fim(self):
        self.sessao([self.dono("oi"), self.claude("a" * 9000 + "FIM-DA-RESPOSTA")])
        out = self.saida("--max", "2000")
        self.assertLessEqual(len(out), 2000)
        self.assertIn("FIM-DA-RESPOSTA", out)
        self.assertIn("sem o começo", out)

    def test_teto_minusculo_ainda_e_respeitado(self):
        self.conversa("resumo")
        self.assertLessEqual(len(self.saida("--max", "50")), 50)


class Escolha(Base):
    def outra(self, sid, minuto, texto, pasta=None):
        return self.sessao([self.dono(texto, minuto), self.claude("ok", minuto)], sid=sid, pasta=pasta)

    def test_vale_a_ultima_linha_com_timestamp_e_nao_o_mtime(self):
        nova = self.outra("22222222-nova", 30, "A-MAIS-NOVA")
        velha = self.outra("33333333-velha", 10, "A-MAIS-VELHA")
        os.utime(nova, (1000, 1000))
        with velha.open("a") as f:
            f.write(json.dumps({"type": "mode", "mode": "x"}) + "\n")
        self.assertIn("A-MAIS-NOVA", self.saida())

    def test_a_aberta_so_para_um_exit_nao_conta(self):
        self.outra("22222222-boa", 10, "TRABALHO")
        self.sessao([self.dono("<command-name>/exit</command-name>", 50)], sid="44444444-exit")
        self.assertIn("TRABALHO", self.saida())

    def test_a_de_um_claude_p_so_vale_se_nao_houver_outra(self):
        self.sessao([self.dono("DO-SCRIPT", 50, entrypoint="sdk-cli")], sid="44444444-auto")
        self.assertIn("DO-SCRIPT", self.saida())
        self.sessao([self.dono("DO-DONO", 10, entrypoint="cli")], sid="22222222-dono")
        self.assertIn("DO-DONO", self.saida())
        self.assertIn("44444444", self.saida("--lista"))

    def test_acha_pela_raiz_do_repo_e_pelo_clone_principal_do_worktree(self):
        (self.proj / ".git").mkdir()
        (self.proj / "sub").mkdir()
        self.outra("22222222-raiz", 10, "DA-RAIZ")
        self.assertIn("DA-RAIZ", self.saida(cwd=self.proj / "sub"))
        wt = self.home / "wt"
        wt.mkdir()
        (wt / ".git").write_text("gitdir: %s/.git/worktrees/wt\n" % self.proj)
        self.assertIn("DA-RAIZ", self.saida(cwd=wt))
        self.outra("55555555-wt", 20, "DO-WORKTREE", pasta=wt)
        self.assertIn("DO-WORKTREE", self.saida(cwd=wt))

    def test_por_id_em_qualquer_projeto(self):
        self.outra("abc12345-um", 10, "O-UM", pasta=self.home / "outro")
        self.outra("abc99999-dois", 20, "O-DOIS", pasta=self.home / "mais-um")
        self.assertIn("O-UM", self.saida("abc12"))
        self.assertIn("O-DOIS", self.saida("abc99999-dois"))
        ambiguo = self.roda("abc")
        self.assertEqual(ambiguo.returncode, 2)
        self.assertIn("abc99999-dois", ambiguo.stderr)
        self.assertEqual(self.roda("zzz").returncode, 1)

    def test_lista(self):
        for n in range(12):
            self.sessao([{"type": "ai-title", "aiTitle": "Sessão %02d" % n}, self.dono("x", n)], sid="%08d-s" % n)
        linhas = self.saida("--lista").splitlines()
        self.assertEqual(len(linhas), 10)
        self.assertEqual(linhas[0], "2026-12-30 12:11  00000011  Sessão 11  (minha-branch)")
        self.assertNotIn("Sessão 01", "\n".join(linhas))

    def test_sem_sessao_e_uso_errado(self):
        for args, codigo in (((), 1), (("--lista",), 1), (("--max", "0"), 2), (("--max", "x"), 2),
                             (("--lista", "abc"), 2), (("../../etc",), 2), (("*",), 2), (("--nada",), 2)):
            with self.subTest(args=args):
                done = self.roda(*args)
                self.assertEqual(done.returncode, codigo, done.stderr)
                self.assertEqual(done.stdout, "")

    def test_a_ajuda_diz_que_resultado_de_ferramenta_nao_sai(self):
        out = " ".join(self.saida("--help").split())
        self.assertIn("resultado de ferramenta", out)
        self.assertIn("não garante todo segredo", out)
        self.assertIn("Códigos de saída: 0 ok, 1 sem sessão, 2 uso errado.", out)

    def test_nada_e_escrito(self):
        path = self.outra("22222222-x", 1, "x")
        antes = sorted((str(p), p.stat().st_mtime_ns) for p in self.home.rglob("*"))
        self.saida()
        self.saida("--lista")
        self.assertEqual(antes, sorted((str(p), p.stat().st_mtime_ns) for p in self.home.rglob("*")))
        self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
