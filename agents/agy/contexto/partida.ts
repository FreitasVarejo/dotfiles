// Hook `SessionStart` do Antigravity CLI: leva ao agy o contexto do projeto que o Claude Code carrega sozinho.
// Só cola: a lógica está em `contexto.ts`. Lê o JSON do evento no stdin e responde no stdout. Qualquer erro,
// até o de carregar a lógica, vira `{}` com saída 0: a conversa começa sem o contexto.
import { homedir } from "node:os"

let saida = "{}"
try {
  const chunks: Buffer[] = []
  for await (const chunk of process.stdin) chunks.push(chunk as Buffer)
  const { resposta } = await import("./contexto.ts")
  saida = JSON.stringify(resposta(JSON.parse(Buffer.concat(chunks).toString("utf8")), homedir()))
} catch {
  saida = "{}"
}
process.stdout.write(saida + "\n")
