"""Testes de aceite da trava `agents/travas/padrao-sem-fable` (spec `padrao-salvo-sem-fable`).

UserPromptSubmit: se o settings vivo tem `model` Fable (salvo pelo seletor do `/model`), a
chave volta ao valor do fragmento do repo; o resto do arquivo fica como estava, e a trava
nunca bloqueia. Cada teste cita o critério da spec (G1…G12) no docstring.

O script não tem `.py`; roda de verdade, com o JSON do evento no stdin, como o Claude Code o
chama. `CLAUDE_SETTINGS`, `CLAUDE_SETTINGS_FRAGMENT` e `HOME` apontam para um diretório
temporário: nenhum teste lê nem escreve `~/.claude`. As fixtures são genéricas."""

import ast
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from collections import OrderedDict
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
SCRIPT = PKG / "travas" / "padrao-sem-fable"
TRAVAS_JSON = PKG / "travas" / "travas.json"
REPO_FRAGMENT = PKG / "settings" / "claude.json"
COMMAND = "'${TRAVAS_DIR}/padrao-sem-fable'"

EVENT = {
    "session_id": "sessao-teste",
    "transcript_path": "/tmp/nao-existe/transcript.jsonl",
    "cwd": "/tmp",
    "prompt_id": "prompt-teste",
    "permission_mode": "default",
    "hook_event_name": "UserPromptSubmit",
    "prompt": "oi",
}

# Chaves fora da ordem alfabética, `model` no meio, valor aninhado, lista, acento, número,
# booleano e null. Valores inventados.
LIVE = OrderedDict([
    ("zeta", "primeira chave, fora da ordem alfabética"),
    ("permissions", OrderedDict([
        ("deny", ["Bash(rm -rf:*)"]),
        ("allow", ["Bash(ls:*)", "Read(~/notas/**)"]),
        ("defaultMode", "default"),
    ])),
    ("env", OrderedDict([("SAUDACAO", "olá, coração, ação"), ("EDITOR", "nvim")])),
    ("model", "claude-fable-5-2"),
    ("statusLine", OrderedDict([("type", "command"), ("command", "~/.local/bin/linha-de-status"), ("padding", 0)])),
    ("alwaysThinkingEnabled", True),
    ("cleanupPeriodDays", 30),
    ("descrição", "configuração de exemplo — não é de ninguém"),
    ("vazio", None),
    ("alfa", []),
])

FRAGMENT = OrderedDict([("tema", "escuro"), ("model", "opus"), ("outra", OrderedDict([("a", 1)]))])

FABLE_VALUES = ["fable", "claude-fable-5-2", "Fable[1m]", "FABLE"]
OLD_NS = 1_000_000_000 * 1_000_000_000  # 2001-09-09: qualquer escrita muda o mtime


def ordered(text):
    return json.loads(text, object_pairs_hook=OrderedDict)


def with_model(data, value):
    out = OrderedDict(data)
    out["model"] = value
    return out


def dumps_original(data):
    # Formato que NÃO é o do G8 (4 espaços, acento escapado, sem quebra no fim), para o
    # teste de formato não passar por o arquivo já estar no formato certo.
    return json.dumps(data, indent=4, ensure_ascii=True)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        self.live_dir = self.tmp / "vivo"
        self.repo_dir = self.tmp / "repo"
        for d in (self.home, self.live_dir, self.repo_dir):
            d.mkdir()
        self.settings = self.live_dir / "settings.json"
        self.fragment = self.repo_dir / "claude.json"

    # --- montagem ---------------------------------------------------------------------

    def write(self, path, content):
        """`content`: texto cru, ou um objeto que vira JSON no formato do `dumps_original`."""
        path.parent.mkdir(parents=True, exist_ok=True)
        text = content if isinstance(content, str) else dumps_original(content)
        path.write_text(text, encoding="utf-8")
        os.utime(path, ns=(OLD_NS, OLD_NS))

    def env(self, **overrides):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_SETTINGS", "CLAUDE_SETTINGS_FRAGMENT")}
        env["HOME"] = str(self.home)
        env["CLAUDE_SETTINGS"] = str(self.settings)
        env["CLAUDE_SETTINGS_FRAGMENT"] = str(self.fragment)
        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        return env

    def run_trava(self, stdin=None, script=SCRIPT, **env):
        self.assertTrue(SCRIPT.is_file(), f"o script não existe: {SCRIPT}")
        stdin = json.dumps(EVENT) if stdin is None else stdin
        done = subprocess.run([sys.executable, "-I", str(script)], input=stdin, capture_output=True,
                              text=True, env=self.env(**env), timeout=10)
        self.assert_nao_bloqueia(done)
        return done

    # --- conferências -----------------------------------------------------------------

    def assert_nao_bloqueia(self, done):
        """G7: saída 0; stdout vazio ou JSON sem `decision` e sem `hookSpecificOutput`."""
        self.assertEqual(done.returncode, 0, done.stderr)
        if done.stdout.strip():
            out = json.loads(done.stdout)
            self.assertIsInstance(out, dict, done.stdout)
            self.assertNotIn("decision", out)
            self.assertNotIn("hookSpecificOutput", out)

    def snapshot(self, path):
        st = os.stat(path)
        return path.read_bytes(), st.st_mtime_ns

    def listing(self, d):
        return sorted(os.listdir(d))

    def assert_intocado(self, label="", **env):
        """Roda a trava e confere: settings igual em bytes e mtime, nada criado, stdout vazio."""
        before = self.snapshot(self.settings)
        dirs = {d: self.listing(d) for d in (self.live_dir, self.repo_dir, self.home)}
        done = self.run_trava(**env)
        self.assertEqual(done.stdout, "", label)
        self.assertEqual(self.snapshot(self.settings), before, label)
        for d, names in dirs.items():
            self.assertEqual(self.listing(d), names, (label, d))

    def system_message(self, done):
        self.assertTrue(done.stdout.strip(), "esperava um JSON com systemMessage no stdout")
        out = json.loads(done.stdout)
        self.assertIsInstance(out, dict)
        self.assertIsInstance(out.get("systemMessage"), str, done.stdout)
        return out["systemMessage"]


class Devolve(Base):
    def test_g1_model_fable_volta_ao_valor_do_fragmento_e_o_resto_fica_igual(self):
        """G1: `model` Fable vira o valor do fragmento; as outras chaves ficam idênticas, na mesma
        ordem (também dentro dos valores aninhados); stdout tem `systemMessage`; saída 0."""
        self.write(self.settings, LIVE)
        self.write(self.fragment, FRAGMENT)
        done = self.run_trava()
        self.system_message(done)
        after = ordered(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(list(after), list(LIVE), "ordem das chaves mudou")
        self.assertEqual(after, with_model(LIVE, "opus"))  # OrderedDict: compara a ordem, inclusive aninhada
        self.assertEqual(list(after["permissions"]), ["deny", "allow", "defaultMode"])
        self.assertEqual(after["env"]["SAUDACAO"], "olá, coração, ação")

    def test_g1_toda_grafia_de_fable_conta(self):
        """G1 e definição de "é Fable": contém `fable`, sem diferenciar maiúscula."""
        self.write(self.fragment, FRAGMENT)
        for value in FABLE_VALUES:
            with self.subTest(model=value):
                self.write(self.settings, with_model(LIVE, value))
                done = self.run_trava()
                self.system_message(done)
                self.assertEqual(ordered(self.settings.read_text(encoding="utf-8")), with_model(LIVE, "opus"))

    def test_g1_o_valor_vem_do_fragmento_e_nao_de_um_padrao_fixo(self):
        """G1: o valor devolvido é o do fragmento, qualquer que seja (aqui `sonnet`)."""
        self.write(self.settings, LIVE)
        self.write(self.fragment, with_model(FRAGMENT, "sonnet"))
        self.run_trava()
        self.assertEqual(ordered(self.settings.read_text(encoding="utf-8")), with_model(LIVE, "sonnet"))


class Mensagem(Base):
    def check_message(self, value):
        self.write(self.settings, LIVE)
        self.write(self.fragment, with_model(FRAGMENT, value))
        message = self.system_message(self.run_trava())
        self.assertIn(value, message)
        self.assertIn("Fable", message)
        self.assertIn("/model", message)
        self.assertIn("claude --model fable", message)
        self.assertRegex(message, r"(?<!\w)s(?!\w)", "a mensagem não cita a tecla `s` do seletor")

    def test_g2_mensagem_cita_o_valor_fable_a_tecla_s_e_o_claude_model_fable(self):
        """G2: a mensagem cita o valor devolvido (`opus`), `Fable`, a tecla `s` do `/model` e
        `claude --model fable`."""
        self.check_message("opus")

    def test_g2_o_valor_citado_e_o_devolvido(self):
        """G2: com o fragmento em `sonnet`, a mensagem cita `sonnet`."""
        self.check_message("sonnet")


class NaoEFable(Base):
    def test_g3_model_que_nao_e_fable_nao_escreve_nada(self):
        """G3: `model` que não é Fable (diferente ou igual ao fragmento): conteúdo em bytes e
        mtime iguais, stdout vazio, saída 0."""
        self.write(self.fragment, FRAGMENT)
        for value in ("sonnet", "opus", "opus[1m]", "haiku"):
            with self.subTest(model=value):
                self.write(self.settings, with_model(LIVE, value))
                self.assert_intocado(value)

    def test_g3_model_que_nao_e_string_nao_e_fable(self):
        """G3 e definição de "é Fable" (o valor é string): lista, objeto, número e null com
        `fable` dentro ou não ficam intocados."""
        self.write(self.fragment, FRAGMENT)
        for value in (["fable"], {"nome": "fable"}, 5, None, True):
            with self.subTest(model=value):
                self.write(self.settings, with_model(LIVE, value))
                self.assert_intocado(repr(value))

    def test_g4_settings_sem_model_nao_escreve_nada(self):
        """G4: settings vivo sem a chave `model`: nada escrito, stdout vazio, saída 0."""
        data = OrderedDict((k, v) for k, v in LIVE.items() if k != "model")
        self.write(self.settings, data)
        self.write(self.fragment, FRAGMENT)
        self.assert_intocado()


class FragmentoSemValor(Base):
    def test_g5_fragmento_sem_valor_para_devolver(self):
        """G5: fragmento sem `model`, com `model` Fable, ou JSON inválido: nada escrito, stdout
        vazio, saída 0."""
        cases = {
            "sem model": OrderedDict([("tema", "escuro")]),
            "model fable": with_model(FRAGMENT, "fable"),
            "model claude-fable-5-2": with_model(FRAGMENT, "claude-fable-5-2"),
            "model Fable[1m]": with_model(FRAGMENT, "Fable[1m]"),
            "JSON inválido": "{ nao é json",
            "vazio": "",
        }
        for label, content in cases.items():
            with self.subTest(fragmento=label):
                self.write(self.settings, LIVE)
                self.write(self.fragment, content)
                self.assert_intocado(label)

    def test_g5_fragmento_ausente(self):
        """G5: fragmento ausente: nada escrito, stdout vazio, saída 0."""
        self.write(self.settings, LIVE)
        self.assertFalse(self.fragment.exists())
        self.assert_intocado()
        self.assertFalse(self.fragment.exists())


class SettingsTorto(Base):
    def test_g6_settings_ausente_nao_e_criado(self):
        """G6: settings vivo ausente: nada criado, stdout vazio, saída 0."""
        self.write(self.fragment, FRAGMENT)
        done = self.run_trava()
        self.assertEqual(done.stdout, "")
        self.assertFalse(self.settings.exists())
        self.assertEqual(self.listing(self.live_dir), [])
        self.assertEqual(self.listing(self.home), [])

    def test_g6_settings_ausente_no_home_nao_e_criado(self):
        """G6 e entrada: sem `CLAUDE_SETTINGS`, o caminho é `$HOME/.claude/settings.json`; se não
        existe, nada é criado no HOME."""
        self.write(self.fragment, FRAGMENT)
        done = self.run_trava(CLAUDE_SETTINGS=None)
        self.assertEqual(done.stdout, "")
        self.assertEqual(self.listing(self.home), [])

    def test_g6_settings_vazio_invalido_ou_que_nao_e_objeto(self):
        """G6: settings vivo vazio, JSON inválido ou que não é objeto: nada escrito, stdout
        vazio, saída 0."""
        self.write(self.fragment, FRAGMENT)
        for content in ("", "{ \"model\": \"fable\"", "[]", '["model", "fable"]', "null", '"fable"', "42"):
            with self.subTest(settings=content):
                self.write(self.settings, content)
                self.assert_intocado(content)


class NuncaBloqueia(Base):
    def test_g7_stdin_vazio_ou_lixo(self):
        """G7: com stdin vazio ou lixo, saída 0 e stdout vazio ou JSON sem `decision` e sem
        `hookSpecificOutput` (conferido em `run_trava`); o settings não se corrompe."""
        self.write(self.fragment, FRAGMENT)
        for stdin in ("", "lixo", "{ nao", "[1]", "null", '{"prompt": 5}', "\x00\x01"):
            with self.subTest(stdin=stdin):
                self.write(self.settings, LIVE)
                self.run_trava(stdin=stdin)
                after = ordered(self.settings.read_text(encoding="utf-8"))
                self.assertIn(after["model"], ("claude-fable-5-2", "opus"))
                self.assertEqual(after, with_model(LIVE, after["model"]))

    def test_g7_a_saida_do_g1_nao_e_decisao(self):
        """G7: no caso que corrige, o JSON do stdout não traz `decision` nem `hookSpecificOutput`."""
        self.write(self.settings, LIVE)
        self.write(self.fragment, FRAGMENT)
        out = json.loads(self.run_trava().stdout)
        self.assertNotIn("decision", out)
        self.assertNotIn("hookSpecificOutput", out)


class Formato(Base):
    def test_g8_indentacao_de_2_acento_sem_escape_e_uma_quebra_no_fim(self):
        """G8: o arquivo regravado tem indentação de 2 espaços, acento literal e uma só quebra
        de linha no fim (o original estava em 4 espaços, com acento escapado e sem quebra)."""
        self.write(self.settings, LIVE)
        self.write(self.fragment, FRAGMENT)
        self.run_trava()
        text = self.settings.read_text(encoding="utf-8")
        self.assertIn("olá, coração, ação", text)
        self.assertIn('"descrição"', text)
        self.assertNotIn("\\u", text)
        self.assertTrue(text.endswith("}\n"), repr(text[-5:]))
        self.assertFalse(text.endswith("\n\n"), repr(text[-5:]))
        self.assertTrue(text.splitlines()[1].startswith('  "zeta"'), text.splitlines()[1])
        self.assertEqual(text, json.dumps(with_model(LIVE, "opus"), indent=2, ensure_ascii=False) + "\n")

    def test_g8_modo_do_arquivo_se_mantem(self):
        """G8: o modo do arquivo regravado se mantém (0600 e 0640)."""
        self.write(self.fragment, FRAGMENT)
        for mode in (0o600, 0o640):
            with self.subTest(mode=oct(mode)):
                self.write(self.settings, LIVE)
                os.chmod(self.settings, mode)
                self.run_trava()
                self.assertEqual(ordered(self.settings.read_text(encoding="utf-8"))["model"], "opus")
                self.assertEqual(stat.S_IMODE(os.stat(self.settings).st_mode), mode)


class Symlink(Base):
    def test_g9_symlink_regrava_o_alvo_e_continua_link(self):
        """G9: settings vivo que é symlink: o alvo é regravado e o link continua link para o
        mesmo alvo; nenhum temporário sobra em nenhum dos dois diretórios (G10)."""
        target_dir = self.tmp / "alvo"
        target = target_dir / "settings.json"
        self.write(target, LIVE)
        self.write(self.fragment, FRAGMENT)
        link_text = os.path.join("..", "alvo", "settings.json")
        os.symlink(link_text, self.settings)
        self.run_trava()
        self.assertTrue(os.path.islink(self.settings), "o link virou arquivo")
        self.assertEqual(os.readlink(self.settings), link_text)
        self.assertEqual(ordered(target.read_text(encoding="utf-8")), with_model(LIVE, "opus"))
        self.assertEqual(self.listing(self.live_dir), ["settings.json"])
        self.assertEqual(self.listing(target_dir), ["settings.json"])


class Atomica(Base):
    def test_g10_nao_sobra_temporario_no_diretorio_do_settings(self):
        """G10: depois do G1, o diretório do settings só tem o settings."""
        self.write(self.settings, LIVE)
        self.write(self.fragment, FRAGMENT)
        self.run_trava()
        self.assertEqual(ordered(self.settings.read_text(encoding="utf-8"))["model"], "opus")
        self.assertEqual(self.listing(self.live_dir), ["settings.json"])
        self.assertEqual(self.listing(self.repo_dir), ["claude.json"])


class Idempotente(Base):
    def test_g11_segunda_rodada_nao_escreve_nem_imprime(self):
        """G11: rodar de novo logo depois do G1 não escreve nada (bytes e mtime) e não imprime."""
        self.write(self.settings, LIVE)
        self.write(self.fragment, FRAGMENT)
        self.system_message(self.run_trava())
        self.assertEqual(ordered(self.settings.read_text(encoding="utf-8"))["model"], "opus")
        os.utime(self.settings, ns=(OLD_NS, OLD_NS))
        self.assert_intocado("segunda rodada")


class Entrada(Base):
    def test_sem_claude_settings_usa_o_do_home(self):
        """Entrada: sem `CLAUDE_SETTINGS`, ou com ela vazia, o settings é
        `$HOME/.claude/settings.json`."""
        self.write(self.fragment, FRAGMENT)
        home_settings = self.home / ".claude" / "settings.json"
        for value in (None, ""):
            with self.subTest(CLAUDE_SETTINGS=value):
                self.write(home_settings, LIVE)
                self.system_message(self.run_trava(CLAUDE_SETTINGS=value))
                self.assertEqual(ordered(home_settings.read_text(encoding="utf-8")), with_model(LIVE, "opus"))

    def test_claude_settings_vale_acima_do_home(self):
        """Entrada: com `CLAUDE_SETTINGS`, o do HOME não é tocado."""
        self.write(self.fragment, FRAGMENT)
        home_settings = self.home / ".claude" / "settings.json"
        self.write(home_settings, LIVE)
        before = self.snapshot(home_settings)
        self.write(self.settings, LIVE)
        self.run_trava()
        self.assertEqual(ordered(self.settings.read_text(encoding="utf-8"))["model"], "opus")
        self.assertEqual(self.snapshot(home_settings), before)

    def repo_model(self):
        model = json.loads(REPO_FRAGMENT.read_text(encoding="utf-8")).get("model")
        self.assertIsInstance(model, str, "o fragmento do repo não declara `model`")
        self.assertNotIn("fable", model.lower(), "o fragmento do repo declara Fable")
        return model

    def test_sem_fragmento_na_env_usa_o_do_repo(self):
        """Entrada: sem `CLAUDE_SETTINGS_FRAGMENT`, ou com ela vazia, o fragmento é
        `../settings/claude.json` relativo ao script."""
        model = self.repo_model()
        self.write(self.fragment, with_model(FRAGMENT, "nao-usar-este"))
        for value in (None, ""):
            with self.subTest(CLAUDE_SETTINGS_FRAGMENT=value):
                self.write(self.settings, LIVE)
                self.run_trava(CLAUDE_SETTINGS_FRAGMENT=value)
                self.assertEqual(ordered(self.settings.read_text(encoding="utf-8")), with_model(LIVE, model))

    def test_fragmento_padrao_resolve_symlink_do_script(self):
        """Entrada: chamado por um symlink em outro diretório, o fragmento padrão ainda é o do
        repo (resolvendo o symlink do script)."""
        model = self.repo_model()
        self.assertTrue(SCRIPT.is_file(), f"o script não existe: {SCRIPT}")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (self.tmp / "settings").mkdir()  # um ../settings/claude.json falso ao lado do link
        self.write(self.tmp / "settings" / "claude.json", with_model(FRAGMENT, "nao-usar-este"))
        link = bin_dir / "padrao-sem-fable"
        os.symlink(SCRIPT, link)
        self.write(self.settings, LIVE)
        self.run_trava(script=link, CLAUDE_SETTINGS_FRAGMENT=None)
        self.assertEqual(ordered(self.settings.read_text(encoding="utf-8")), with_model(LIVE, model))


class Registro(unittest.TestCase):
    def hooks(self):
        spec = json.loads(TRAVAS_JSON.read_text(encoding="utf-8"))  # G12: continua JSON válido
        self.assertIn("UserPromptSubmit", spec, "travas.json não tem o evento UserPromptSubmit")
        return [(g, h) for g in spec["UserPromptSubmit"] for h in g.get("hooks", [])]

    def test_g12_travas_json_registra_no_user_prompt_submit(self):
        """G12: `UserPromptSubmit` tem um hook `command` cujo comando termina em
        `/padrao-sem-fable'`, com o `${TRAVAS_DIR}`."""
        found = [h for _, h in self.hooks()
                 if h.get("type") == "command" and h.get("command", "").endswith("/padrao-sem-fable'")]
        self.assertTrue(found, "nenhum hook do UserPromptSubmit chama padrao-sem-fable")
        self.assertTrue(all("${TRAVAS_DIR}" in h["command"] for h in found))

    def test_registro_sem_matcher_com_timeout_10(self):
        """O que é: o registro não tem `matcher`, o comando é `'${TRAVAS_DIR}/padrao-sem-fable'`
        e o `timeout` é 10."""
        found = [(g, h) for g, h in self.hooks() if "padrao-sem-fable" in h.get("command", "")]
        self.assertEqual(len(found), 1, found)
        group, hook = found[0]
        self.assertNotIn("matcher", group)
        self.assertEqual(hook, {"type": "command", "command": COMMAND, "timeout": 10})

    def test_script_executavel_sem_py_com_shebang_docstring_e_so_stdlib(self):
        """O que é: executável, sem `.py`, shebang `#!/usr/bin/env python3`, docstring no topo
        que cita o evento, e só biblioteca padrão."""
        self.assertTrue(SCRIPT.is_file(), f"o script não existe: {SCRIPT}")
        self.assertFalse((SCRIPT.parent / "padrao-sem-fable.py").exists())
        self.assertTrue(SCRIPT.stat().st_mode & 0o111, "o script não é executável")
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(source.splitlines()[0], "#!/usr/bin/env python3")
        tree = ast.parse(source)
        doc = ast.get_docstring(tree)
        self.assertTrue(doc, "sem docstring no topo")
        self.assertIn("UserPromptSubmit", doc)
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules.add(node.module.split(".")[0])
        self.assertEqual(sorted(m for m in modules if m not in sys.stdlib_module_names), [])


if __name__ == "__main__":
    unittest.main()
