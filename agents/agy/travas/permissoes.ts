// O que o `deny.json` barra e o `permissions.ask` pergunta numa chamada do Antigravity CLI, pelas regras do pi
// (`pi/extensions/travas/regras.ts`, sem o arquivo da confiança, que só o pi tem). O `adaptador.py` manda as
// chamadas no stdin, com o comando de shell já lido, e a resposta sai no stdout:
//
//   pedido:   {"calls": [{"tool": "bash|read|edit|write|agent", "input": {...}, "cwd": <pasta>, "commands"?}]}
//   resposta: {"deny"?: "<regra (origem)>", "ask": ["<regra (origem)>", ...]}
//
// Qualquer erro, até o de carregar as regras, sai com código 1 e {"erro": <texto>}: sem o veredito nada passa.
import { homedir } from "node:os"

try {
  const chunks: Buffer[] = []
  for await (const chunk of process.stdin) chunks.push(chunk as Buffer)
  const { calls } = JSON.parse(Buffer.concat(chunks).toString("utf8"))
  const { askRules, denyRules, evaluate } = await import("../../pi/extensions/travas/regras.ts")
  const sets = [denyRules(), askRules()]
  const answer: { deny?: string; ask: string[] } = { ask: [] }
  for (const call of calls) {
    // O `evaluate` não julga `Agent(...)`: a comparação é a do `barrado` dos subagentes do pi.
    const barred = (rule: string) => rule === "Agent(" + call.input.name + ")" || rule === "Agent(*)"
    const found = call.tool === "agent" ? sets[0].deny.find(barred) : undefined
    const verdict =
      call.tool === "agent"
        ? { deny: found && found + " (" + sets[0].origin + ")", ask: [] }
        : evaluate(call, sets, homedir())
    if (verdict.deny) {
      answer.deny = verdict.deny
      break
    }
    answer.ask.push(...verdict.ask)
  }
  process.stdout.write(JSON.stringify(answer))
} catch (error) {
  process.stdout.write(JSON.stringify({ erro: error instanceof Error ? error.message : String(error) }))
  process.exitCode = 1
}
