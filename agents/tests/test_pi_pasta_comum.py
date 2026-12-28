"""O pi importa TypeScript de fora da pasta da extensão: é o que deixa a lógica comum aos harnesses
num lugar só, sem cópia gerada para ele.

O caso é o que o pacote usa: a extensão mora no repo, entra por symlink em `<config do pi>/extensions/` e
importa por caminho relativo uma pasta vizinha, que só existe a partir do caminho real dela. A CLI `pi` de
verdade sobe em modo RPC e responde `get_commands`; a extensão de prova registra um comando cuja descrição
vem do módulo importado. Nenhum modelo é chamado.

O `pi` roda com HOME, `PI_CODING_AGENT_DIR`, TMPDIR e cwd temporários, `PI_OFFLINE` e sem credencial:
config, credencial e sessões de verdade ficam de fora. O launcher da instalação gerenciada é o real (ele lê
a versão em `~/.pi/agent/install`), e um preload tira o `PI_MANAGED_INSTALL_ROOT` que ele exporta: com ele o
`pi` trava e limpa essa instalação a cada partida. Sem um `pi` no PATH que responda a versão os testes da CLI
são pulados, não falham."""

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
PKG = Path(__file__).resolve().parents[1]

COMANDO = "prova-comum"
EXTENSAO = """\
import { marca } from "../../../comum/marca.ts"
export default function (pi: any) {
  pi.registerCommand("%s", { description: marca("pi"), handler: async () => {} })
}
""" % COMANDO
EXTENSAO_REAL = """\
import { claudeMdEntries, projectSlug } from "../../../comum/contexto.ts"
import { proprioPath } from "../../../comum/historico.ts"
export default function (pi: any) {
  const saida = [projectSlug("/h/p"), typeof claudeMdEntries, proprioPath({ XDG_STATE_HOME: "/s" }, "/h")].join(" ")
  pi.registerCommand("%s", { description: saida, handler: async () => {} })
}
""" % COMANDO
SEM_INSTALACAO = "delete process.env.PI_MANAGED_INSTALL_ROOT\n"


def isolated_env(tmp, path_env):
    """Ambiente mínimo do `pi`: tudo o que ele lê ou grava fica em `tmp`, e nada é herdado além do PATH."""
    for name in ("home", "agent", "tmp", "work"):
        (tmp / name).mkdir(exist_ok=True)
    preload = tmp / "sem-instalacao.cjs"
    preload.write_text(SEM_INSTALACAO)
    return {"PATH": path_env, "HOME": str(tmp / "home"), "PI_CODING_AGENT_DIR": str(tmp / "agent"),
            "TMPDIR": str(tmp / "tmp"), "PI_OFFLINE": "1", "NODE_OPTIONS": '--require "%s"' % preload}


def skip_reason(path_env):
    """Por que pular os testes da CLI neste PATH (None = há um `pi` que responde a versão)."""
    exe = shutil.which("pi", path=path_env)
    if exe is None:
        return "pi não encontrado no PATH"
    with tempfile.TemporaryDirectory(prefix="pi-versao-") as tmp:
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60,
                                 env=isolated_env(Path(tmp), path_env))
        except (OSError, subprocess.TimeoutExpired):
            return "pi --version não respondeu"
    if out.returncode != 0 or not re.match(r"\d+\.\d+\.\d+", out.stdout.strip()):
        return "pi --version não disse uma versão"
    return None


class Extensao(unittest.TestCase):
    """Uma árvore `repo/agents/` temporária e a extensão de prova ligada por symlink na config do pi."""

    def setUp(self):
        path_env = os.environ.get("PATH", "")
        reason = skip_reason(path_env)
        if reason:
            self.skipTest(reason)
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-comum-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = isolated_env(self.tmp, path_env)
        self.agents = self.tmp / "repo" / "agents"
        self.source = self.agents / "pi" / "extensions" / "prova"
        self.source.mkdir(parents=True)
        self.link = self.tmp / "agent" / "extensions" / "prova"
        self.link.parent.mkdir()
        self.link.symlink_to(self.source)

    def description(self):
        """A descrição do comando de prova, pelo `get_commands` do modo RPC."""
        done = subprocess.run(
            ["pi", "--mode", "rpc", "--no-session"], input=json.dumps({"type": "get_commands"}) + "\n",
            capture_output=True, text=True, env=self.env, cwd=str(self.tmp / "work"), timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        commands = {}
        for line in done.stdout.splitlines():
            answer = json.loads(line)
            if answer.get("command") == "get_commands":
                commands = {c["name"]: c.get("description") for c in answer["data"]["commands"]}
        self.assertIn(COMANDO, commands, "o pi não carregou a extensão:\n" + done.stderr)
        return commands[COMANDO]

    def test_o_pi_importa_de_fora_da_pasta_a_partir_do_caminho_real_do_symlink(self):
        comum = self.agents / "comum"
        comum.mkdir()
        (comum / "marca.ts").write_text('export const marca = (quem: string): string => "da-pasta-comum:" + quem\n')
        (self.source / "index.ts").write_text(EXTENSAO)
        # pelo caminho do link o import não existe: só resolve quem o segue até o repo
        self.assertFalse((self.link.parents[2] / "comum").exists())
        self.assertEqual(self.description(), "da-pasta-comum:pi")

    def test_o_pi_carrega_os_modulos_da_pasta_comum_do_pacote(self):
        shutil.copytree(PKG / "comum", self.agents / "comum", ignore=shutil.ignore_patterns("__pycache__"))
        (self.source / "index.ts").write_text(EXTENSAO_REAL)
        self.assertEqual(self.description(), "-h-p function /s/opencode/claude-ui-history.jsonl")


class Pulo(unittest.TestCase):
    def test_sem_pi_no_path_os_testes_da_cli_sao_pulados(self):
        with tempfile.TemporaryDirectory(prefix="pi-pulo-") as tmp:
            self.assertEqual(skip_reason(tmp), "pi não encontrado no PATH")


if __name__ == "__main__":
    unittest.main()
