"""O modo plano do pi (agents/pi/extensions/plano/): ligado, a sessão só lê.

`leitura.py` julga o shell sem rodar nada dele; `plano.ts` roda no Node. A extensão roda no `pi` de verdade contra o
provedor falso de `pi_falso.py`, em modo RPC (o `/plan`) e na tela cheia (o `shift+tab`): o que se confere são os
arquivos no disco, os diálogos e o que o modelo lê."""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import test_pi_skills as skills
import test_pi_subagentes as subagentes
from pi_falso import PiFalso, Rpc, textos

PKG = Path(__file__).resolve().parents[1]
EXTENSAO = PKG / "pi" / "extensions" / "plano"
NODE = shutil.which("node")
RECUSADO = "Modo plano ligado (só leitura)"
CONTINUAR, EXECUTAR = "Continuar planejando", "Executar o plano"


def carrega_leitura():
    loader = importlib.machinery.SourceFileLoader("leitura_do_plano", str(EXTENSAO / "leitura.py"))
    modulo = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(modulo)
    return modulo


class Leitura(unittest.TestCase):
    """`leitura.py`: a lista é do que passa."""

    @classmethod
    def setUpClass(cls):
        cls.leitura = carrega_leitura()

    def confere(self, comandos, passa):
        for comando in comandos:
            with self.subTest(comando=comando):
                motivo = self.leitura.recusa(comando, "/tmp")
                self.assertEqual(motivo is None, passa, motivo)

    def test_o_que_so_le_passa(self):
        self.confere([
            "ls -la", "cat a.txt | head -5", "wc -l *.py", "du -sh .", "stat a", "pwd; whoami && date",
            "grep -rn 'foo' . 2>/dev/null", "ls 2>&1 >/dev/null", "rg -g '*.{ts,js}' foo", "jq '.a' x.json",
            "find . -name '*.py' -not -path './x/*'", "find . -name '*.py' -exec grep -l foo {} +",
            "find . -type f | xargs grep -n foo", "find . -type f -print0 | xargs -0 wc -l",
            "sed -n '1,20p' a", "sed -n '1,$p' a", "sed -n '/foo/,/bar/p' a", "sed 's/a/b/g' a | sort | uniq -c",
            "awk '{print $1}' a", "awk -F: '$3 > 100' /etc/passwd", "cat <<EOF\noi\nEOF",
            "cd sub && git branch -a", "git status", "git log --oneline -5", "git log --grep 'fix$'",
            "git -C x diff HEAD~1", "git show HEAD:a", "git branch --contains abc", "git tag -l 'v*'",
            "git config --get user.name", "git stash list", "git remote -v", "git log -- \"$f\"",
            "git log --oneline -- \"$f\"", "git log -5 -- \"$f\"", "git diff --text",
            "for f in a b; do cat \"$f\"; done", "if [ -f a ]; then cat a; fi", "n=$(wc -l < a); echo $n",
            "IFS= read -r line < a", "LANG=C sort a", "PAGER=cat git log", "echo \"$(date)\"", "echo ${x:-a}",
            "git tag -v v1", "git branch -v", "ls | xargs --max-args 1 cat", "stdbuf -oL git log",
            "command -v git", "timeout 5 git log", "nice -n 5 du -sh .", "set -euo pipefail; ls", "/usr/bin/ls",
            "gh pr view 3 --json title", "gh api repos/a/b/pulls", "agy-busca 'o que é'", "grep $'\\t' a",
        ], True)

    def test_o_que_escreve_ou_executa_e_recusado(self):
        self.confere([
            "rm a", "mkdir d", "touch a", "cp a b", "mv a b", "chmod +x a", "dd if=a of=b", "tee a", "kill 1",
            "echo x > a", "echo x >> a", "echo x >| a", "echo x &> a", "cat a >a.bak", "cat a 2>err", ": > a",
            "ls > $(echo a)", "echo x >& a", "cat a | tee b", "diff <(ls) <(rm a)", "tee >(cat)",
            "ls; rm a", "ls && touch a", "ls || rm a", "ls\nrm a", "git status & rm a", "{ rm a; }",
            "(cd x && rm a)", "while true; do rm a; done", "if ls; then rm a; fi", "! rm a", "time rm a",
            "echo $(rm a)", "echo `rm a`", "echo \"$(touch a)\"", "(( $(rm a) ))", "cat <<EOF\n$(rm a)\nEOF",
            "f() { rm a; }; f", "ls() { rm -rf x; }; ls", "case a in a) rm x;; esac", "echo ${x:- #}; rm a",
        ], False)

    def test_o_que_roda_outro_programa_e_recusado(self):
        self.confere([
            "xargs rm < a", "ls | xargs -n1 rm", "ls | xargs -I{} sh -c 'rm {}'", "find . -exec rm {} \\;",
            "find . -exec cat {} \\; -delete", "find . -delete", "find . -fprint out", "bash -c 'ls'", "sh x.sh",
            "eval ls", "source x", ". x", "./script", "./ls", "bash <<EOF\nrm a\nEOF", "python3 -c 'print(1)'",
            "node -e 1", "make", "npm test", "curl -o f u", "ssh h ls", "watch ls", "sudo ls", "nohup ls",
            "timeout 5 rm a", "env -S 'rm a'", "rg --pre sh foo", "fd -x rm", "fd -Hx rm", "unknown-program",
            "ls | xargs --arg-file cat rm", "ls | xargs --delimiter cat rm", "ls | xargs --max-args cat rm",
            "stdbuf --output cat rm a",
        ], False)

    def test_a_variavel_que_muda_o_que_os_programas_executam_e_recusada(self):
        self.confere([
            "env X=1 rm a", "PAGER='rm a' git log", "GIT_EXTERNAL_DIFF=x git diff", "PAGER=rm; git log",
            "export PATH=.:$PATH", "for PAGER in rm; do git log; done", "read PATH", "read PAGER",
            "printf -v PAGER rm",
            "read -aPATH", "read -ra PATH",
            "set -a; : ${GIT_EXTERNAL_DIFF:=touch escrito}; git diff", "unset PATH; : ${PATH:=.}; ls",
            "echo ${PAGER=rm}", "x='a[$(rm a)]'; echo $((x))", "time -o f ls",
        ], False)

    def test_o_argumento_que_so_se_sabe_na_execucao_nao_vai_para_quem_escreve(self):
        self.confere([
            "git $sub", "git log $x", "git log $(echo --output=a)", "find . $(echo -delete)",
            "find . {-delete,-print}", "ls | xargs -n $x cat", "env -u $x ls", "stdbuf -o $x ls", "nice -n $x ls",
            "timeout -s $x 5 ls", "rg -e -- $x a", "x=-delete; find . $x", "find . $'\\x2ddelete'", "sed -n \"$p\" a",
            "sed -n 1p \"$f\"", "awk \"$p\" a", "p='/e'; sed \"s/a/b$p\" a", "sort \"$f\"",
        ], False)

    def test_o_comando_que_so_roda_na_avaliacao_e_recusado(self):
        self.confere([
            "[[ 'a[$(touch z)]' -eq 0 ]]", "[ -v 'a[$(touch z)]' ]", "read x <<< '$(touch z)'; echo ${x@P}",
            "read x <<< 'a[`touch z`]'; echo ${!x}",
        ], False)
        self.confere(["[ $(wc -l < a) -gt 3 ]", "echo ${x@Q}"], True)

    def test_o_sed_o_awk_o_sort_e_o_date_que_escrevem_sao_recusados(self):
        self.confere([
            "sed -i s/a/b/ f", "sed -ni 1p f", "sed --in-place s/a/b/ f", "sed -f s.sed a", "sed -n 'w out' a",
            "sed 's/a/b/w out' a", "sed 's/x/y/e' a", "sed '1e touch z' a", "awk 'BEGIN{system(\"rm a\")}'",
            "awk '{print > \"f\"}' a", "awk '{print | \"sh\"}'", "awk -f p.awk", "awk -i inplace 1 a",
            "sort -T -- -o f a", "rg -e -- --pre ./pre.sh a", "fd -E -- -x rm", "git diff -S -- --output=f",
            "sort -o a a", "sort -uoa a", "sort --output=a a", "sort --out a a", "uniq a b", "date -s now",
            "date 0101000026", "xxd -r a b", "tree -o a",
        ], False)

    def test_o_git_e_o_gh_que_escrevem_sao_recusados(self):
        self.confere([
            "git commit -m x", "git push", "git fetch", "git pull", "git add .", "git checkout -b x",
            "git restore a", "git branch x", "git branch -D x", "git tag v1", "git stash", "git stash pop",
            "git reflog expire --all", "git remote add a b", "git branch -v nova", "git branch -vv nova",
            "git branch -a nova", "git branch --merged main nova", "git config user.name x", "git -c core.pager=sh log",
            "git log --output=f", "git diff --out f", "git diff --ext-diff", "git grep -O foo",
            "git worktree add x", "gh pr merge 1", "gh pr create", "gh pr checkout 1", "gh api -X POST x",
            "gh api x -f a=b", "gh repo clone a/b",
        ], False)

    def test_o_que_nao_se_le_e_recusado(self):
        self.confere(["ls 'sem fim", "echo $(ls", "ls \"a"], False)


@unittest.skipUnless(NODE, "node não encontrado")
class Ferramentas(unittest.TestCase):
    def test_so_passa_o_que_esta_na_lista_ou_se_declara_de_leitura(self):
        casos = [["edit", None], ["write", None], ["write", {"readOnlyHint": True}], ["read", None], ["grep", None],
                 ["agent", None], ["codemode", None], ["powershell", None], ["outra_extensao", None],
                 ["mcp__x__ler", {"readOnlyHint": True}], ["mcp__x__criar", {}], ["mcp__x__sem", None],
                 ["mcp__x__apaga", {"readOnlyHint": True, "destructiveHint": True}]]
        script = """
import { recusaDaFerramenta } from "%s"
console.log(JSON.stringify(%s.map(([n, a]) => recusaDaFerramenta(n, a ?? undefined) === undefined)))
""" % ((EXTENSAO / "plano.ts").as_uri(), json.dumps(casos))
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        passam = [nome for (nome, _), passa in zip(casos, json.loads(done.stdout)) if passa]
        self.assertEqual(passam, ["read", "grep", "agent", "codemode", "mcp__x__ler"])


class ComPlano(PiFalso):
    """O `pi` real em modo RPC; o `/plan` liga e desliga, como o `shift+tab` na tela."""

    extensoes = ("contexto", "plano", "travas")

    def setUp(self):
        super().setUp()
        self.env["XDG_RUNTIME_DIR"] = str(self.tmp / "run")
        self.status = []

    def abre(self, *args):
        rpc = Rpc(["pi", "--mode", "rpc", "--provider", "falso", "--model", "m", *(args or ("--no-session",))],
                  self.env, str(self.proj))
        self.addCleanup(rpc.fecha)
        return rpc

    def plan(self, rpc):
        """Manda `/plan` e devolve o texto do status que ficou (`None` quando se apaga)."""
        _, antes = rpc.pede("prompt", message="/plan")
        status = [e.get("statusText") for e in antes if e.get("method") == "setStatus" and e["statusKey"] == "modo-plano"]
        return status[-1] if status else None

    def pede(self, rpc, *roteiro, mensagem="faça", responde=lambda _: {"value": "Yes"}):
        """Um pedido do dono, com as chamadas do modelo falso; devolve o que ele leu de cada uma e os diálogos."""
        self.provedor.respostas = list(roteiro) + ["feito"]
        antes = len(self.provedor.pedidos)
        dialogos = rpc.conversa(mensagem, responde)
        return [textos(p["messages"][-1:], "tool") for p in self.provedor.pedidos[antes + 1:]], dialogos

    def sistema(self, pedido=-1):
        return textos(self.provedor.pedidos[pedido]["messages"], "system", "developer")

    def ferramentas(self, pedido=-1):
        return sorted(t["function"]["name"] for t in self.provedor.pedidos[pedido]["tools"])


def escreve(caminho, conteudo="do modelo\n"):
    return ("write", {"path": caminho, "content": conteudo})


def shell(comando, **args):
    return ("bash", {"command": comando, **args})


class PlanoNoPi(ComPlano):
    def test_ligado_recusa_o_que_escreve_deixa_ler_e_nao_tira_ferramenta_da_lista(self):
        self.grava("proj/a.txt", "um\n")
        rpc = self.abre()
        self.pede(rpc)
        antes = self.ferramentas()
        self.assertNotIn("O modo plano está ligado", self.sistema())
        self.assertIn("modo plano: só leitura", self.plan(rpc))
        lidos, _ = self.pede(rpc, ("edit", {"path": "a.txt", "edits": [{"oldText": "um", "newText": "dois"}]}),
                             escreve("novo.txt"), shell("echo x > pelo-shell"), shell("cat a.txt"))
        for lido in lidos[:3]:
            self.assertIn(RECUSADO, lido)
        self.assertIn("`edit` fica recusado", lidos[0])
        self.assertEqual(lidos[3].strip(), "um")
        self.assertEqual(sorted(p.name for p in self.proj.iterdir()), [".git", "a.txt"])
        self.assertEqual((self.proj / "a.txt").read_text(), "um\n")
        self.assertIn("O modo plano está ligado", self.sistema())
        self.assertEqual(self.ferramentas(), antes)

    def test_desligado_volta_a_escrever(self):
        rpc = self.abre()
        self.plan(rpc)
        self.assertIsNone(self.plan(rpc))
        self.pede(rpc, escreve("a.txt"), shell("echo x > b.txt"))
        self.assertEqual((self.proj / "a.txt").read_text(), "do modelo\n")
        self.assertEqual((self.proj / "b.txt").read_text(), "x\n")

    def test_o_que_o_plano_recusa_nao_pergunta_e_o_deny_json_segue_valendo(self):
        self.grava(".config/gh/hosts.yml", "SEGREDO-DE-MENTIRA\n")
        rpc = self.abre()
        self.plan(rpc)
        lidos, dialogos = self.pede(rpc, shell("git push"), shell("cat ~/.config/gh/hosts.yml"))
        self.assertEqual(dialogos, [])
        self.assertIn(RECUSADO, lidos[0])
        self.assertIn("Barrado pela regra Read(~/.config/gh/hosts.yml) (deny.json)", lidos[1])

    def test_no_fim_pergunta_e_executa(self):
        rpc = self.abre()
        self.plan(rpc)
        lidos, dialogos = self.pede(rpc, ("exit_plan_mode", {"plan": "1. criar a.txt"}), escreve("a.txt"),
                                    responde=lambda _: {"value": EXECUTAR})
        (pergunta,) = dialogos
        self.assertIn("1. criar a.txt", pergunta["title"])
        self.assertEqual(pergunta["options"], [CONTINUAR, EXECUTAR])
        self.assertIn("O dono aprovou o plano", lidos[0])
        self.assertEqual((self.proj / "a.txt").read_text(), "do modelo\n")
        self.pede(rpc, escreve("b.txt"))
        self.assertTrue((self.proj / "b.txt").exists())
        self.assertNotIn("O modo plano está ligado", self.sistema())

    def test_continuar_planejando_ou_esc_mantem_o_modo_e_para_o_turno(self):
        rpc = self.abre()
        self.plan(rpc)
        for resposta in ({"value": CONTINUAR}, {"cancelled": True}):
            chamadas = len(self.provedor.pedidos)
            self.pede(rpc, ("exit_plan_mode", {"plan": "p"}), responde=lambda _: resposta)
            self.assertEqual(len(self.provedor.pedidos), chamadas + 1, "o modelo foi chamado de novo")
        lidos, _ = self.pede(rpc, escreve("a.txt"))
        self.assertIn(RECUSADO, lidos[0])
        self.assertFalse((self.proj / "a.txt").exists())

    def test_fora_do_modo_a_ferramenta_de_sair_nao_pergunta(self):
        rpc = self.abre()
        lidos, dialogos = self.pede(rpc, ("exit_plan_mode", {"plan": "p"}))
        self.assertEqual(dialogos, [])
        self.assertIn("O modo plano não está ligado", lidos[0])

    def test_sem_tela_o_modo_retomado_fica(self):
        rpc = self.abre("--session-id", "minha")
        self.pede(rpc)
        self.plan(rpc)
        rpc.fecha()
        self.provedor.respostas = [("exit_plan_mode", {"plan": "p"}), escreve("a.txt"), "feito"]
        self.pi("-p", "--session-id", "minha", "faça")
        self.assertIn("Sem tela para perguntar", textos(self.provedor.pedidos[-2]["messages"], "tool"))
        self.assertIn(RECUSADO, textos(self.provedor.pedidos[-1]["messages"], "tool"))
        self.assertFalse((self.proj / "a.txt").exists())

    def test_o_modo_volta_ao_retomar_a_sessao_e_fica_no_new(self):
        rpc = self.abre("--session-id", "minha")
        self.pede(rpc)
        self.plan(rpc)
        rpc.fecha()
        de_novo = self.abre("--session-id", "minha")
        lidos, _ = self.pede(de_novo, escreve("a.txt"))
        self.assertIn(RECUSADO, lidos[0])
        de_novo.pede("new_session")
        lidos, _ = self.pede(de_novo, escreve("a.txt"))
        self.assertIn(RECUSADO, lidos[0])
        # A sessão aberta pelo `/new` guarda o modo para quando for retomada.
        nova = de_novo.pede("get_state")[0]["data"]["sessionId"]
        self.assertNotEqual(nova, "minha")
        de_novo.fecha()
        retomada = self.abre("--session-id", nova)
        lidos, _ = self.pede(retomada, escreve("a.txt"))
        self.assertIn(RECUSADO, lidos[0])
        outra = self.abre("--session-id", "outra")
        self.pede(outra, escreve("a.txt"))
        self.assertTrue((self.proj / "a.txt").exists())

    def test_o_mcp_que_escreve_e_o_script_do_codemode_sao_recusados(self):
        falso = str(Path(__file__).resolve().parent / "mcp_falso.py")
        self.grava(self.agent / "mcp.json", json.dumps({"mcpServers": {"falso": {
            "type": "stdio", "command": sys.executable, "args": ["-I", falso]}}}))
        self.grava(self.agent / "settings.json", json.dumps({"defaultTools": ["+codemode"]}))
        rpc = self.abre()
        self.plan(rpc)
        codigo = (
            "const sai = []\n"
            "for (const [nome, args] of [['mcp__falso__outra', {}], ['mcp__falso__ping', {}],\n"
            "                            ['write', {path: 'a.txt', content: 'x'}], ['bash', {command: 'touch b'}]]) {\n"
            "  try { sai.push(JSON.stringify(await tools[nome](args))) } catch (e) { sai.push(String(e.message)) }\n"
            "}\n"
            "return sai.join('\\n#\\n')")
        lidos, _ = self.pede(rpc, ("codemode", {"code": codigo}))
        outra, ping, escrita, toque = lidos[0].split("\n#\n")
        self.assertIn(RECUSADO, outra)
        self.assertNotIn("PONG", outra)
        self.assertIn("PONG-ping", ping)
        self.assertIn(RECUSADO, escrita)
        self.assertIn(RECUSADO, toque)
        self.assertFalse((self.proj / "a.txt").exists() or (self.proj / "b").exists())


class SkillNoPlano(ComPlano):
    extensoes = ("contexto", "plano", "skill", "travas")

    def test_o_script_de_skill_que_escreve_nao_roda_e_o_que_le_roda(self):
        self.grava(self.agent / "settings.json", json.dumps({"skills": [str(self.proj / ".claude" / "skills")]}))
        self.grava(self.agent / "confianca-claude.json", json.dumps({str(self.proj): True}))
        self.grava("proj/a.txt", "CONTEUDO-LIDO\n")
        self.grava("proj/.claude/skills/s/SKILL.md", skills.skill("!`touch escrito`\n!`cat a.txt`\n", nome="s"))
        rpc = self.abre()
        self.plan(rpc)
        lidos, _ = self.pede(rpc, ("skill", {"name": "s"}))
        self.assertIn(RECUSADO, lidos[0])
        self.assertIn("CONTEUDO-LIDO", lidos[0])
        self.assertFalse((self.proj / "escrito").exists())


class SubagenteNoPlano(ComPlano):
    """A sessão principal e o subagente dividem o provedor falso: o pedido do subagente começa por `FILHA`."""

    extensoes = ("contexto", "plano", "subagentes", "travas")

    def setUp(self):
        super().setUp()
        self.principal, self.filha = [], []
        self.provedor.escolhe = lambda pedido: (lambda r: r.pop(0) if r else "ok")(
            self.filha if subagentes.primeiro_pedido(pedido).startswith("FILHA") else self.principal)
        self.addCleanup(subagentes.Central.mata_sobras, self)

    def manda(self, rpc, principal, filha):
        self.principal, self.filha = list(principal), list(filha)
        rpc.conversa("faça", lambda _: {"value": "Yes"})

    def da_filha(self):
        return [p for p in self.provedor.pedidos if subagentes.primeiro_pedido(p).startswith("FILHA")]

    def lidos_pela_filha(self):
        return textos(self.da_filha()[-1]["messages"], "tool")

    LANCA = ("agent", {"subagent_type": "implementador", "description": "d", "prompt": "FILHA faça"})
    ESCREVE = (escreve("a.txt"), shell("touch b"), shell("echo LIDO"), "relatório")

    def nada_escrito(self):
        return not (self.proj / "a.txt").exists() and not (self.proj / "b").exists()

    def test_o_subagente_lancado_no_plano_nao_escreve_nem_depois_que_o_modo_sai(self):
        rpc = self.abre()
        self.plan(rpc)
        self.manda(rpc, [self.LANCA], self.ESCREVE)
        lido = self.lidos_pela_filha()
        self.assertEqual(lido.count(RECUSADO), 2)
        self.assertIn("Relate o que faria e encerre.", lido)
        self.assertIn("LIDO", lido)
        self.assertTrue(self.nada_escrito())
        self.assertIn("está no modo plano: só leia", textos(self.da_filha()[0]["messages"], "system", "developer"))
        self.assertNotIn("exit_plan_mode", [t["function"]["name"] for t in self.da_filha()[0]["tools"]])
        self.plan(rpc)
        self.manda(rpc, [("send_message", {"to": "implementador-1", "message": "agora escreva"})], self.ESCREVE)
        self.assertTrue(self.nada_escrito())

    def test_o_subagente_de_antes_nao_escreve_enquanto_o_modo_esta_ligado(self):
        rpc = self.abre()
        self.manda(rpc, [self.LANCA], ["pronto"])
        self.plan(rpc)
        envia = ("send_message", {"to": "implementador-1", "message": "escreva"})
        self.manda(rpc, [envia], self.ESCREVE)
        self.assertEqual(self.lidos_pela_filha().count(RECUSADO), 2)
        self.assertTrue(self.nada_escrito())
        self.plan(rpc)
        self.manda(rpc, [envia], [escreve("a.txt"), "relatório"])
        self.assertEqual((self.proj / "a.txt").read_text(), "do modelo\n")


class TelaNoPlano(PiFalso):
    """O `shift+tab` na tela cheia, com o vim e o menu de completar, e o `keybindings.json` do repo, que o setup
    mescla."""

    extensoes = ("plano", "travas", "vim")

    def espera(self, tela, pronto, o_que):
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if pronto(tela.texto()):
                return
            time.sleep(0.05)
        self.fail("não apareceu: %s\n%s" % (o_que, tela.texto()[-2000:]))

    def test_shift_tab_liga_e_desliga_em_qualquer_modo_do_vim_e_com_o_menu_aberto(self):
        self.env["XDG_RUNTIME_DIR"] = str(self.tmp / "run")
        shutil.copy(PKG / "pi" / "keybindings.json", self.agent / "keybindings.json")
        tela = skills.Tela(["pi", "--provider", "falso", "--model", "m", "--no-session"], self.env, str(self.proj))
        self.addCleanup(tela.fecha)
        self.espera(tela, lambda t: "INSERT" in t, "o editor do vim")
        def aperta(teclas, aparece, o_que):
            """Manda as teclas e espera `aparece` no que a tela escrever depois delas."""
            antes = len(tela.texto())
            os.write(tela.mestre, teclas)
            self.espera(tela, lambda t: aparece in t[antes:], o_que)

        shift_tab = b"\x1b[Z"
        aperta(shift_tab, "Modo plano ligado", "o modo ligado no INSERT")
        self.espera(tela, lambda t: "modo plano: só leitura" in t, "o status")
        aperta(shift_tab, "Modo plano desligado", "o modo desligado no INSERT")
        aperta(b"\x1b", "NORMAL", "o NORMAL")
        aperta(shift_tab, "Modo plano ligado", "o modo ligado no NORMAL")
        aperta(b"i/pla", "Liga e desliga o modo plano", "o menu de completar")
        aperta(shift_tab, "Modo plano desligado", "o modo desligado com o menu aberto")


if __name__ == "__main__":
    unittest.main()
