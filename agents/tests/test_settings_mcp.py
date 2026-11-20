"""`allowedMcpServers` do settings do Claude Code: as entradas dos servidores do `mcp/`
são geradas pelo `agent_config` (stdio vira `serverCommand`, http e sse viram
`serverUrl`), e as do fragmento (conectores da claude.ai) seguem depois delas."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
CONFIG = PKG / "hooks" / "agent_config.py"
CALENDAR = {"serverUrl": "https://calendarmcp.googleapis.com/mcp/v1"}


class AllowedMcpServers(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="allowed-mcp-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        (self.tmp / "mcp").mkdir()
        (self.tmp / "settings").mkdir()
        self.fragment = self.tmp / "settings" / "claude.json"
        self.target = self.tmp / "settings.json"

    def servers(self, **files):
        for name, spec in files.items():
            (self.tmp / "mcp" / (name + ".json")).write_text(json.dumps(spec), encoding="utf-8")

    def declare(self, fragment):
        self.fragment.write_text(json.dumps(fragment), encoding="utf-8")

    def apply(self):
        out = subprocess.run(
            [sys.executable, "-I", str(CONFIG), "settings-apply", "claude", str(self.target), str(self.fragment)],
            capture_output=True,
            text=True,
        )
        return out, (json.loads(self.target.read_text(encoding="utf-8")) if self.target.exists() else None)

    def test_stdio_http_e_sse_viram_uma_entrada_cada(self):
        self.servers(
            a={"type": "stdio", "command": "/usr/bin/npx", "args": ["-y", "pkg@1"]},
            b={"type": "http", "url": "https://b.example/mcp"},
            c={"type": "sse", "url": "https://c.example/sse"},
            d={"command": "/usr/bin/solo"},
        )
        self.declare({"allowedMcpServers": [CALENDAR]})
        out, data = self.apply()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(
            data["allowedMcpServers"],
            [
                {"serverCommand": ["/usr/bin/npx", "-y", "pkg@1"]},
                {"serverUrl": "https://b.example/mcp"},
                {"serverUrl": "https://c.example/sse"},
                {"serverCommand": ["/usr/bin/solo"]},
                CALENDAR,
            ],
        )

    def test_entrada_repetida_no_fragmento_nao_duplica(self):
        self.servers(b={"type": "http", "url": "https://b.example/mcp"})
        self.declare({"allowedMcpServers": [{"serverUrl": "https://b.example/mcp"}, CALENDAR]})
        _, data = self.apply()
        self.assertEqual(data["allowedMcpServers"], [{"serverUrl": "https://b.example/mcp"}, CALENDAR])

    def test_o_que_a_maquina_tem_fica_e_a_segunda_rodada_nao_muda_nada(self):
        self.servers(a={"command": "/usr/bin/x"})
        self.declare({"allowedMcpServers": [CALENDAR]})
        self.target.write_text(json.dumps({"allowedMcpServers": [{"serverUrl": "https://local.example"}]}))
        _, data = self.apply()
        self.assertEqual(
            data["allowedMcpServers"],
            [{"serverUrl": "https://local.example"}, {"serverCommand": ["/usr/bin/x"]}, CALENDAR],
        )
        out, again = self.apply()
        self.assertEqual((out.stdout, again), ("", data))

    def test_sem_allowed_no_fragmento_o_mcp_nao_entra(self):
        self.servers(a={"command": "/usr/bin/x"})
        self.declare({"disableClaudeAiConnectors": True})
        _, data = self.apply()
        self.assertNotIn("allowedMcpServers", data)

    def test_servidor_sem_command_nem_url_e_erro_do_repo(self):
        self.servers(a={"type": "stdio"})
        self.declare({"allowedMcpServers": [CALENDAR]})
        out, _ = self.apply()
        self.assertEqual(out.returncode, 2)
        self.assertIn("a.json", out.stderr)

    def test_fragmento_do_repo_libera_so_calendar_e_easel_alem_do_mcp(self):
        fragment = json.loads((PKG / "settings" / "claude.json").read_text(encoding="utf-8"))
        self.assertIs(fragment["disableClaudeAiConnectors"], False)
        self.assertEqual(fragment["allowedMcpServers"], [CALENDAR, {"serverName": "easel"}])
        ask = fragment["permissions"]["ask"]
        for tool in ("create_event", "update_event", "delete_event", "respond_to_event"):
            self.assertIn("mcp__claude_ai_Google_Calendar__" + tool, ask)


if __name__ == "__main__":
    unittest.main()
