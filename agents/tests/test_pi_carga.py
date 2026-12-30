"""Camada 2 da bateria de coesão entre CLIs, alvo pi: carga, sem modelo.

Aplicado o pacote `agents/` do repo (os links de `pi_extension_links`, do `lib.sh`, e o `agent_config.py
pi-apply`, os dois passos do setup) num diretório de config temporário e vazio, o `pi` de verdade carrega
exatamente o que o disco declara: as skills de `skills/`, os subagentes de `subagents/`, as extensões de
`pi/extensions/` e os servidores de `mcp/`. Nada aqui fixa nome nem contagem.

Quem responde:

- skills: o `get_commands` do modo RPC;
- subagentes: o prompt de sistema que o `pi` manda ao provedor falso de `pi_falso.py`;
- extensões: o carregador de recursos do pacote instalado, que é o do CLI, num script do Node (nenhum
  comando do `pi` lista as extensões que não registram comando nem ferramenta);
- MCP: `pi mcp list --json`, com cada servidor desligado no `mcp.json` temporário, para nenhum subir.

O `pi` roda no ambiente de `test_pi_pasta_comum.isolated_env`: HOME, PI_CODING_AGENT_DIR, TMPDIR e cwd
temporários, sem credencial. A config e as sessões do `~/.pi` de verdade ficam de fora (o programa instalado,
que mora lá, roda). Sem um `pi` no PATH a classe é pulada; sem um `node`, ou com o pacote do `pi` num layout
que `pi_instalado.py` não conhece, só o teste das extensões."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import pi_instalado
from pi_falso import Provedor, textos
from test_pi_pasta_comum import isolated_env, skip_reason

PKG = Path(__file__).resolve().parents[1]
CONFIG = PKG / "hooks" / "agent_config.py"
LIB = PKG / "hooks" / "lib.sh"
NODE = shutil.which("node")
# as chaves de `mcp/*.json` que só o Claude Code entende: o servidor com uma delas não vai ao pi
SO_DO_CLAUDE = {"headersHelper"}
PROVA = """\
import { DefaultResourceLoader } from %s
const loader = new DefaultResourceLoader({ cwd: %s, agentDir: %s })
await loader.reload()
const { extensions, errors } = loader.getExtensions()
console.log(JSON.stringify({ extensions: extensions.map((e) => e.path), errors }))
process.exit(0)
"""


def extensoes_do_repo():
    return sorted(d.name for d in (PKG / "pi" / "extensions").iterdir() if d.is_dir())


def skills_do_repo():
    return sorted(d.name for d in (PKG / "skills").iterdir() if (d / "SKILL.md").is_file())


def subagentes_do_repo():
    """O `name` do frontmatter de cada definição."""
    achados = []
    for arquivo in (PKG / "subagents").glob("*.md"):
        nome = re.search(r"^name:[ \t]*(\S+)", arquivo.read_text(encoding="utf-8"), re.M)
        achados.append(nome.group(1) if nome else arquivo.stem)
    return sorted(achados)


def mcp_do_repo():
    specs = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (PKG / "mcp").glob("*.json")}
    return {nome: spec for nome, spec in specs.items() if not SO_DO_CLAUDE & spec.keys()}


class Carga(unittest.TestCase):
    """O que o `pi` de verdade carrega, contra o disco."""

    @classmethod
    def setUpClass(cls):
        path_env = os.environ.get("PATH", "")
        motivo = skip_reason(path_env)
        if motivo:
            raise unittest.SkipTest(motivo)
        cls.tmp = Path(tempfile.mkdtemp(prefix="pi-carga-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.env = isolated_env(cls.tmp, path_env)
        cls.home, cls.agent, cls.work = cls.tmp / "home", cls.tmp / "agent", cls.tmp / "work"
        cls.aplicar()
        cls.perguntar_mcp()
        modulos = pi_instalado.modulos()
        cls.extensoes = cls.perguntar_extensoes(modulos["agente"]) if NODE and modulos else None
        cls.perguntar_ao_pi()

    @classmethod
    def roda(cls, cmd, **kw):
        kw.setdefault("stdin", None if "input" in kw else subprocess.DEVNULL)
        done = subprocess.run(cmd, capture_output=True, text=True, env=cls.env, cwd=str(cls.work), timeout=120, **kw)
        if done.returncode != 0:
            raise AssertionError("%s saiu com código %d:\n%s%s" % (cmd[:3], done.returncode, done.stdout, done.stderr))
        return done

    @classmethod
    def aplicar(cls):
        """Os passos do setup para o pi: um link por diretório de extensão e a mescla da config."""
        links = cls.roda(["bash", "-c", 'source "$1" && pi_extension_links', "lib", str(LIB)]).stdout
        (cls.agent / "extensions").mkdir()
        for linha in links.splitlines():
            fonte, destino = linha.split("\t")
            Path(destino).symlink_to(fonte)
        cls.roda([sys.executable, "-I", str(CONFIG), "pi-apply", str(cls.agent), str(PKG), str(cls.tmp / "opencode")])

    @classmethod
    def perguntar_mcp(cls):
        """Desligado, o servidor entra na lista sem subir; e segue assim nas partidas seguintes."""
        arquivo = cls.agent / "mcp.json"
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        for servidor in dados["mcpServers"].values():
            servidor["enabled"] = False
        arquivo.write_text(json.dumps(dados), encoding="utf-8")
        cls.mcp = json.loads(cls.roda(["pi", "mcp", "list", "--json"]).stdout)

    @classmethod
    def perguntar_extensoes(cls, agente):
        script = PROVA % tuple(json.dumps(x) for x in ((agente / "dist" / "index.js").as_uri(), str(cls.work),
                                                       str(cls.agent)))
        return json.loads(cls.roda([NODE, "--input-type=module", "-e", script]).stdout)

    @classmethod
    def perguntar_ao_pi(cls):
        provedor = Provedor()
        try:
            (cls.agent / "models.json").write_text(json.dumps({"providers": {"falso": {
                "baseUrl": provedor.url, "apiKey": "nada", "api": "openai-completions", "models": [{"id": "m"}]}}}),
                encoding="utf-8")
            base = ["pi", "--no-session", "--provider", "falso", "--model", "m"]
            rpc = cls.roda([*base, "--mode", "rpc"], input=json.dumps({"type": "get_commands"}) + "\n")
            respostas = [json.loads(l) for l in rpc.stdout.splitlines()]
            cls.comandos = next(r["data"]["commands"] for r in respostas if r.get("command") == "get_commands")
            cls.roda([*base, "-p", "oi"])
            cls.pedido = provedor.pedidos[0]
        finally:
            provedor.fecha()

    def test_as_extensoes_sao_as_do_repo_e_carregam_sem_erro(self):
        if self.extensoes is None:
            self.skipTest("sem node, ou o pacote do pi não está num layout conhecido")
        self.assertEqual(self.extensoes["errors"], [])
        caminhos = [Path(c) for c in self.extensoes["extensions"]]
        self.assertTrue(extensoes_do_repo(), "agents/pi/extensions/ sem nenhuma")
        self.assertEqual(sorted(c.parent.name for c in caminhos), extensoes_do_repo())
        for caminho in caminhos:
            self.assertTrue(caminho.is_relative_to(self.agent), caminho)  # da config temporária
            self.assertTrue(caminho.resolve().is_relative_to(PKG / "pi" / "extensions"), caminho)

    def test_as_skills_sao_as_do_repo(self):
        skills = [c for c in self.comandos if c["source"] == "skill"]
        self.assertEqual(sorted(c["name"].removeprefix("skill:") for c in skills), skills_do_repo())
        for skill in skills:
            self.assertTrue(Path(skill["sourceInfo"]["path"]).resolve().is_relative_to(PKG / "skills"), skill["name"])

    def test_os_subagentes_sao_os_do_repo(self):
        ferramentas = [f["function"]["name"] for f in self.pedido["tools"]]
        self.assertIn("agent", ferramentas)
        sistema = textos(self.pedido["messages"], "system", "developer")
        secao = re.search(r"<agentes>(.*?)</agentes>", sistema, re.S)
        self.assertIsNotNone(secao, "o prompt de sistema não traz a lista de agentes")
        nomes = re.findall(r"^- ([^:\n]+):", secao.group(1), re.M)
        self.assertTrue(subagentes_do_repo(), "agents/subagents/ sem nenhum .md")
        self.assertEqual(sorted(nomes), subagentes_do_repo())

    def test_os_servidores_de_mcp_sao_os_do_repo(self):
        self.assertEqual(self.mcp["errors"], [])
        servidores = {s["name"]: s for s in self.mcp["servers"]}
        self.assertEqual(sorted(servidores), sorted(mcp_do_repo()))
        for nome, spec in mcp_do_repo().items():
            servidor = servidores[nome]
            self.assertEqual(Path(servidor["source"]), self.agent / "mcp.json", nome)
            alvo = spec.get("url") or " ".join([spec["command"], *spec.get("args", [])])
            self.assertEqual(servidor["transport"], alvo.replace("${HOME}", str(self.home)), nome)

    def test_o_pi_leu_a_config_temporaria_e_nao_tem_credencial(self):
        # o que registra comando ou veio da config temporária ou é do próprio pi: nada do ~/.pi de verdade
        de_extensao = [c["sourceInfo"]["path"] for c in self.comandos if c["source"] == "extension"]
        nossas = [c for c in de_extensao if not c.startswith("builtin:")]
        self.assertTrue(nossas)
        for caminho in nossas:
            self.assertTrue(Path(caminho).is_relative_to(self.agent), caminho)
        for chave in ("HOME", "PI_CODING_AGENT_DIR", "TMPDIR"):
            self.assertTrue(Path(self.env[chave]).is_relative_to(self.tmp), chave)
        for chave in self.env:
            self.assertIsNone(re.search(r"KEY|TOKEN|SECRET|PASSWORD|AUTH", chave, re.I), chave)


if __name__ == "__main__":
    unittest.main()
