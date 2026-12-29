// O painel dos subagentes: uma linha por subagente que ainda trabalha ou espera vaga, gerada pelo mesmo
// `claude-subagent-statusline` do painel do Claude Code, que recebe o JSON com que o Claude Code o chamaria. A cor,
// o ícone e o formato são os de lá; o que o pi sabe a mais vai no `status`, que o script escreve no fim da linha.
// Não importa o pacote do pi, para o teste de `agents/tests/` carregar este arquivo no Node: escreva só sintaxe que
// o Node apaga (sem enum nem parameter property) e importe com `.ts`.
import { execFile } from "node:child_process"
import { realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import type { Agente } from "./lancador.ts"

// Do caminho real deste arquivo: a extensão entra na config do pi por symlink.
const SCRIPT = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "..", "statusline",
  "claude-subagent-statusline")
/** O tempo decorrido anda sozinho. */
const PASSO_MS = 1000
/** O fim de linha que a largura não pode levar: diz que o subagente espera. */
const ESPERAS = [" · pede aprovação", " · na fila"]

/** A linha na largura do terminal. O corte come o meio, e o que diz que ele espera fica. */
export function corta(linha: string, largura: number, truncar: (texto: string, largura: number) => string): string {
  const inteira = truncar(linha, largura)
  if (inteira === linha) return linha
  const semCor = linha.replace(/\x1b\[0m$/, "")
  const fim = ESPERAS.find((espera) => semCor.endsWith(espera))
  if (!fim) return inteira
  const corpo = truncar(semCor.slice(0, -fim.length), Math.max(0, largura - fim.length))
  // Mais estreito que o aviso, ele também se corta: o pi cai com uma linha maior que o terminal.
  return truncar(corpo + "\x1b[2m" + fim + "\x1b[0m", largura)
}

export function visiveis(agentes: Agente[]): Agente[] {
  return agentes.filter((agente) => agente.estado !== "pronto")
}

export function entrada(agentes: Agente[], cwd: string): string {
  const tasks = agentes.map((agente) => ({
    id: agente.id,
    agentType: agente.tipo,
    description: agente.descricao,
    model: agente.modelo ?? "",
    tokenCount: agente.tokens,
    startTime: agente.inicio,
    status: agente.perguntando > 0 ? "pede aprovação" : agente.estado === "na fila" ? "na fila" : "running",
    cwd: agente.cwd,
  }))
  return JSON.stringify({ cwd, tasks })
}

/** As linhas na ordem dos agentes; sem a do script (falta o `jq`, por exemplo), o nome e a tarefa. */
export function linhas(saida: string, agentes: Agente[]): string[] {
  const prontas = new Map<string, string>()
  for (const linha of saida.split("\n")) {
    try {
      const { id, content } = JSON.parse(linha)
      if (typeof id === "string" && typeof content === "string") prontas.set(id, content)
    } catch {
      // linha vazia
    }
  }
  return agentes.map((agente) => {
    const espera = agente.perguntando > 0 ? " · pede aprovação" : agente.estado === "na fila" ? " · na fila" : ""
    const simples = agente.tipo + " · " + agente.descricao + espera
    return prontas.get(agente.id) ?? simples.replace(/\s+/g, " ")
  })
}

function roda(json: string): Promise<string> {
  return new Promise((resolve) => {
    const filho = execFile("bash", [SCRIPT], { timeout: 5000 }, (erro, saida) => resolve(erro ? "" : saida))
    filho.stdin?.on("error", () => {})
    filho.stdin?.end(json)
  })
}

export class Painel {
  private fonte: () => { agentes: Agente[]; cwd: string }
  private mostra: (linhas: string[] | undefined) => void
  private relogio?: ReturnType<typeof setInterval>
  private rodando = false
  private outra = false
  private vazio = true
  private parado = false

  constructor(fonte: () => { agentes: Agente[]; cwd: string }, mostra: (linhas: string[] | undefined) => void) {
    this.fonte = fonte
    this.mostra = mostra
  }

  /** Redesenha; um pedido que chega com o script rodando vale por mais uma volta. */
  async atualiza(): Promise<void> {
    if (this.parado) return
    if (this.rodando) {
      this.outra = true
      return
    }
    this.rodando = true
    try {
      do {
        this.outra = false
        const { agentes, cwd } = this.fonte()
        const vivos = visiveis(agentes)
        const saida = vivos.length > 0 ? await roda(entrada(vivos, cwd)) : ""
        if (this.parado) return
        this.relogia(vivos.length > 0)
        // Sem subagente, e sem nada na tela, não há o que dizer.
        if (vivos.length === 0 && this.vazio) continue
        this.vazio = vivos.length === 0
        this.mostra(this.vazio ? undefined : linhas(saida, vivos))
      } while (this.outra)
    } finally {
      this.rodando = false
    }
  }

  private relogia(liga: boolean): void {
    if (!liga) {
      clearInterval(this.relogio)
      this.relogio = undefined
    } else if (!this.relogio) {
      this.relogio = setInterval(() => void this.atualiza(), PASSO_MS)
      this.relogio.unref?.()
    }
  }

  para(): void {
    this.parado = true
    this.relogia(false)
  }
}
