// O que o Stop ainda cobra da sessão, e a faixa que diz isso: comum ao plugin `claude-ui` do OpenCode e à
// extensão `avisos` do pi. Não depende de nenhum deles (só `node:`), e o teste de `agents/tests/` o roda no Node.
// Escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
import { execFile } from "node:child_process"
import { realpathSync } from "node:fs"
import { homedir } from "node:os"
import { fileURLToPath } from "node:url"

/** O que as travas ainda cobrariam da sessão: um item por repo a verificar, e o doctor do vault. */
export type Pendentes = { verificar: { root: string; files: number }[]; doctor: boolean }

export const SEM_PENDENTES: Pendentes = { verificar: [], doctor: false }

/** `agents/travas/`, ao lado desta pasta no repo: o link por onde o harness chega aqui é resolvido antes. */
export function travasDir(here: string = import.meta.url): string {
  const file = realpathSync(fileURLToPath(here))
  return fileURLToPath(new URL("../travas/", "file://" + file))
}

function run(script: string, args: string[], timeoutMs: number): Promise<string> {
  return new Promise((resolve) => {
    try {
      execFile(script, args, { timeout: timeoutMs, encoding: "utf8" }, (error, stdout) => resolve(error ? "" : stdout))
    } catch {
      resolve("")
    }
  })
}

/** Lê o `pendente <sessão>` de `verificacao-no-stop` (uma linha `<n>\t<raiz>` por repo): vazio é nada pendente. */
export function parseVerificar(out: string): Pendentes["verificar"] {
  return out
    .split("\n")
    .filter(Boolean)
    .map((line) => {
      const [files = "0", root = ""] = line.split("\t")
      return { root, files: Number(files) }
    })
    .filter((item) => item.root !== "" && Number.isFinite(item.files))
}

/**
 * Pergunta às travas, o mesmo que o mod `agents/mods/travas-pendentes` do Claude Code. `sessionID` é o da sessão
 * raiz: o toque de uma sessão-filha já vai para o id dela. Falha de uma trava vira "nada pendente".
 */
export async function pendentes(sessionID: string, travas: string = travasDir()): Promise<Pendentes> {
  const [verif, doctor] = await Promise.all([
    run(travas + "verificacao-no-stop", ["pendente", sessionID], 20_000),
    run(travas + "doctor-no-stop", ["pendente", sessionID], 10_000),
  ])
  return { verificar: parseVerificar(verif), doctor: doctor.trim() === "vault" }
}

export function semPendencia(p: Pendentes): boolean {
  return p.verificar.length === 0 && !p.doctor
}

function curto(root: string, home: string): string {
  return home && root.startsWith(home + "/") ? "~" + root.slice(home.length) : root
}

/** A faixa do mod: o que o Stop cobra. Nada quando não há o que cobrar. */
export function faixa(p: Pendentes, home: string = homedir()): string | undefined {
  if (semPendencia(p)) return undefined
  const partes = [
    ...p.verificar.map((v) => `/verificar em ${curto(v.root, home)} (${v.files} ${v.files === 1 ? "arquivo" : "arquivos"})`),
    ...(p.doctor ? ["freitask doctor (vault tocado)"] : []),
  ]
  return "o Stop cobra: " + partes.join(" · ")
}
