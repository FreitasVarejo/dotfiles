// A central dos subagentes: um `pi` em modo RPC por subagente, no máximo quatro processos ao mesmo tempo, cada um
// sob o `vigia.py` ao lado. Sem importar o pacote do pi, para o teste de `agents/tests/` carregar este arquivo no
// Node com um `pi` falso: escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
//
// Quem não acha vaga espera na fila. O que já respondeu continua de pé, para receber outra mensagem na hora, e só é
// fechado quando a vaga dele faz falta: a conversa dele está em disco (`--session-dir` numa pasta temporária, com o
// `--session-id` dele), e a mensagem seguinte a retoma. A pasta some quando a sessão principal fecha.
//
// O protocolo é o de docs/rpc.md, docs/rpc-commands.md e docs/rpc-extension-ui.md do pi; uma versão nova se confere
// lá.
import { spawn } from "node:child_process"
import type { ChildProcess } from "node:child_process"
import { mkdtempSync, realpathSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join } from "node:path"
import { StringDecoder } from "node:string_decoder"
import { fileURLToPath } from "node:url"
import { ENV_ID } from "../../subagente.ts"

export const LIMITE = 4
/** Quanto o `pi` de um subagente tem para sair por bem, em segundos. */
const PRAZO = 3
const STDERR = 2000

// Do caminho real deste arquivo: a extensão entra na config do pi por symlink.
export const VIGIA = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "vigia.py")

export type Estado = "na fila" | "rodando" | "pronto"
export type Resultado = { texto: string; erro?: string }

/** Um diálogo que o subagente abriu, como o pi o manda (`extension_ui_request`). */
export type Dialogo = {
  method: "confirm" | "select" | "input" | "editor"
  title: string
  message?: string
  options?: string[]
  placeholder?: string
  prefill?: string
}
export type Resposta = { confirmed: boolean } | { value: string } | { cancelled: true }

export type Uso = { provider: string; model: string; usage: unknown }

export type Ganchos = {
  /** O diálogo de um subagente, para a tela principal responder. `sinal` avisa que ele não espera mais. */
  dialogo: (agente: Agente, pedido: Dialogo, sinal: AbortSignal) => Promise<Resposta>
  /** Algo que a tela mostra mudou. */
  muda?: () => void
  aviso?: (agente: Agente, texto: string, tipo: "warning" | "error") => void
  uso?: (agente: Agente, uso: Uso) => void
}

export type Lancamento = {
  /** O nome do agente; vai na frente do id. */
  tipo: string
  descricao: string
  tarefa: string
  cwd: string
  /** Os argumentos do `pi` além dos do protocolo e da sessão. */
  args: string[]
  env: Record<string, string>
  /** Só para a tela. */
  modelo?: string
  /** O que fazer com o resultado antes de entregá-lo. */
  revisa?: Revisa
}

/** Uma chamada de ferramenta que o subagente fez. */
export type Chamada = { ferramenta: string; args: Record<string, unknown>; erro: boolean }
/** `rodada` são as chamadas desta rodada; `antes`, as das anteriores. */
export type Revisa = (resultado: Resultado, rodada: Chamada[], antes: Chamada[]) => Resultado

export type Agente = {
  id: string
  tipo: string
  descricao: string
  modelo?: string
  cwd: string
  estado: Estado
  /** Quantos diálogos dele estão abertos na tela. */
  perguntando: number
  /** Começo da rodada atual, em milissegundos. */
  inicio: number
  tokens?: number
  /** O fim da rodada atual, ou da última. */
  fim: Promise<Resultado>
}

type Interno = Agente & {
  lancamento: Lancamento
  fila: string[]
  proc?: ChildProcess
  fechando: boolean
  /** Os `prompt` mandados e ainda sem resposta. */
  semResposta: Set<string>
  andando: boolean
  texto: string
  erro?: string
  feitas: Chamada[]
  /** Onde a rodada atual começa em `feitas`. */
  desde: number
  chamadas: Map<string, Record<string, unknown>>
  dialogos: Set<AbortController>
  stderr: string
  usado: number
  resolve?: (resultado: Resultado) => void
}

type Opcoes = {
  /** O comando do `pi`, sem argumentos. */
  pi: string[]
  ganchos: Ganchos
  limite?: number
  prazo?: number
  vigia?: string
}

const texto = (content: unknown): string =>
  Array.isArray(content)
    ? content
        .filter((part) => part?.type === "text")
        .map((part) => part.text)
        .join("\n")
    : typeof content === "string"
      ? content
      : ""

export class Central {
  private opcoes: Opcoes
  private agentes = new Map<string, Interno>()
  private fila: Interno[] = []
  private vivos = new Set<Interno>()
  private contagem = 0
  private pedidos = 0
  private pasta?: string
  private fechada = false

  constructor(opcoes: Opcoes) {
    this.opcoes = opcoes
  }

  lista(): Agente[] {
    return [...this.agentes.values()]
  }

  get(id: string): Agente | undefined {
    return this.agentes.get(id)
  }

  lancar(lancamento: Lancamento): Agente {
    if (this.fechada) throw new Error("a sessão está fechando: nenhum subagente novo")
    const id = lancamento.tipo.replace(/[^A-Za-z0-9_-]/g, "-").replace(/^[-_]+|[-_]+$/g, "") + "-" + ++this.contagem
    const agente: Interno = {
      id: id.replace(/^-/, "subagente-"),
      tipo: lancamento.tipo,
      descricao: lancamento.descricao,
      modelo: lancamento.modelo,
      cwd: lancamento.cwd,
      estado: "na fila",
      perguntando: 0,
      inicio: Date.now(),
      fim: Promise.resolve({ texto: "" }),
      lancamento,
      fila: [],
      fechando: false,
      semResposta: new Set(),
      andando: false,
      texto: "",
      feitas: [],
      desde: 0,
      chamadas: new Map(),
      dialogos: new Set(),
      stderr: "",
      usado: 0,
    }
    this.agentes.set(agente.id, agente)
    this.rodada(agente, lancamento.tarefa)
    return agente
  }

  /** Outra mensagem para um subagente: entra no trabalho em curso ou começa uma rodada, na mesma conversa. */
  enviar(id: string, mensagem: string): Agente {
    const agente = this.agentes.get(id)
    if (!agente || this.fechada) {
      const conhecidos = [...this.agentes.keys()].join(", ") || "nenhum"
      throw new Error("não há subagente " + id + " nesta sessão (há: " + conhecidos + ")")
    }
    if (agente.estado === "pronto") this.rodada(agente, mensagem)
    else if (agente.estado === "rodando" && agente.proc && !agente.fechando) this.prompt(agente, mensagem)
    else agente.fila.push(mensagem)
    return agente
  }

  /** Para a rodada de um subagente e fecha o processo dele; a conversa fica. */
  interromper(id: string): void {
    const agente = this.agentes.get(id)
    if (!agente || agente.estado === "pronto") return
    this.fila = this.fila.filter((outro) => outro !== agente)
    agente.fila = []
    this.fecharProcesso(agente)
    this.terminar(agente, { texto: agente.texto, erro: "interrompido" })
  }

  /** Fecha todos os subagentes e apaga as conversas deles. */
  async fechar(): Promise<void> {
    this.fechada = true
    this.fila = []
    const saindo = [...this.vivos].map((agente) => {
      const proc = agente.proc!
      const saiu = new Promise<void>((resolve) => proc.once("close", () => resolve()))
      this.fecharProcesso(agente)
      // Último recurso: o vigia que não sai é morto, e a linha de vida dele já fechou.
      const limite = setTimeout(() => proc.kill("SIGKILL"), ((this.opcoes.prazo ?? PRAZO) + 3) * 1000)
      return saiu.finally(() => clearTimeout(limite))
    })
    for (const agente of this.agentes.values()) {
      if (agente.estado !== "pronto") this.terminar(agente, { texto: agente.texto, erro: "a sessão fechou" })
    }
    await Promise.all(saindo)
    if (this.pasta) rmSync(this.pasta, { recursive: true, force: true })
    this.pasta = undefined
  }

  private muda(): void {
    this.opcoes.ganchos.muda?.()
  }

  private rodada(agente: Interno, mensagem: string): void {
    agente.fim = new Promise((resolve) => (agente.resolve = resolve))
    agente.fila = [mensagem]
    agente.inicio = Date.now()
    agente.texto = ""
    agente.erro = undefined
    agente.stderr = ""
    agente.desde = agente.feitas.length
    agente.estado = "na fila"
    if (agente.proc && !agente.fechando) this.entregar(agente)
    else this.fila.push(agente)
    this.andar()
    this.muda()
  }

  /** Dá as vagas a quem espera; sem vaga, fecha o que está parado há mais tempo. */
  private andar(): void {
    const limite = this.opcoes.limite ?? LIMITE
    while (!this.fechada && this.vivos.size < limite) {
      // Quem ainda está saindo espera o processo antigo sair.
      const proximo = this.fila.find((agente) => !agente.proc)
      if (!proximo) break
      this.fila = this.fila.filter((agente) => agente !== proximo)
      this.iniciar(proximo)
    }
    // Uma vaga de cada vez: enquanto um processo sai, nenhum outro é fechado.
    const falta = this.vivos.size >= limite && this.fila.some((agente) => !agente.proc)
    if (!falta || [...this.vivos].some((agente) => agente.fechando)) return
    const parado = [...this.vivos].filter((agente) => agente.estado === "pronto").sort((a, b) => a.usado - b.usado)[0]
    if (parado) this.fecharProcesso(parado)
  }

  private iniciar(agente: Interno): void {
    const { lancamento } = agente
    this.pasta ??= mkdtempSync(join(tmpdir(), "pi-subagentes-"))
    const pi = [...this.opcoes.pi, "--mode", "rpc", "--session-dir", this.pasta, "--session-id", agente.id]
    const proc = spawn(
      "python3",
      ["-I", this.opcoes.vigia ?? VIGIA, String(this.opcoes.prazo ?? PRAZO), this.pasta, "--", ...pi, ...lancamento.args],
      {
        cwd: agente.cwd,
        env: { ...process.env, ...lancamento.env, [ENV_ID]: agente.id },
        // O quarto é a linha de vida do vigia. Em grupo próprio, para o que matar a sessão não o levar junto.
        stdio: ["pipe", "pipe", "pipe", "pipe"],
        detached: true,
      },
    )
    agente.proc = proc
    agente.fechando = false
    agente.andando = false
    agente.semResposta.clear()
    this.vivos.add(agente)

    const decoder = new StringDecoder("utf8")
    let resto = ""
    proc.stdout!.on("data", (pedaco: Buffer) => {
      // Só o LF separa os registros (docs/rpc.md): o `readline` partiria também em U+2028.
      const linhas = (resto + decoder.write(pedaco)).split("\n")
      resto = linhas.pop()!
      for (const linha of linhas) {
        if (agente.proc === proc && !agente.fechando) this.receber(agente, linha)
      }
    })
    proc.stderr!.setEncoding("utf8")
    proc.stderr!.on("data", (pedaco: string) => (agente.stderr = (agente.stderr + pedaco).slice(-STDERR)))
    proc.stdin!.on("error", () => {})
    proc.stdio[3]?.on("error", () => {})

    const saiu = (porque: string) => {
      if (agente.proc !== proc) return
      agente.proc = undefined
      this.vivos.delete(agente)
      for (const dialogo of agente.dialogos) dialogo.abort()
      if (!agente.fechando && agente.estado === "rodando") {
        const stderr = agente.stderr.trim()
        const erro = "o processo do subagente " + porque + (stderr ? ": " + stderr : "")
        this.terminar(agente, { texto: agente.texto, erro })
      }
      agente.fechando = false
      this.andar()
      this.muda()
    }
    proc.on("error", (erro) => saiu("não rodou (" + erro.message + ")"))
    proc.on("close", (codigo) => saiu("saiu antes de responder (código " + codigo + ")"))

    this.entregar(agente)
  }

  private fecharProcesso(agente: Interno): void {
    if (!agente.proc || agente.fechando) return
    agente.fechando = true
    for (const dialogo of agente.dialogos) dialogo.abort()
    agente.proc.kill("SIGTERM")
  }

  private entregar(agente: Interno): void {
    agente.estado = "rodando"
    for (const mensagem of agente.fila.splice(0)) this.prompt(agente, mensagem)
  }

  private prompt(agente: Interno, mensagem: string): void {
    const id = "p" + ++this.pedidos
    agente.semResposta.add(id)
    // `steer` só vale quando ele está no meio de uma rodada; parado, é um prompt comum.
    this.manda(agente, { id, type: "prompt", message: mensagem, streamingBehavior: "steer" })
  }

  private manda(agente: Interno, registro: Record<string, unknown>): void {
    agente.proc?.stdin?.write(JSON.stringify(registro) + "\n")
  }

  private receber(agente: Interno, linha: string): void {
    let data: any
    try {
      data = JSON.parse(linha)
    } catch {
      return
    }
    if (typeof data !== "object" || data === null) return
    switch (data.type) {
      case "response": {
        if (!agente.semResposta.delete(data.id)) return
        if (!data.success) agente.erro = String(data.error ?? "o subagente recusou a mensagem")
        // `started` espera o `agent_settled`; o resto não abre rodada nova.
        if (data.data?.disposition !== "started" && !agente.andando) this.assentar(agente)
        return
      }
      case "agent_start":
        agente.andando = true
        return
      case "agent_settled":
        agente.andando = false
        if (data.aborted) agente.erro ??= "interrompido"
        return this.assentar(agente)
      case "message_end": {
        const message = data.message
        if (message?.role !== "assistant") return
        const dito = texto(message.content).trim()
        if (dito) agente.texto = dito
        agente.erro = message.stopReason === "error" ? String(message.errorMessage ?? "o modelo falhou") : undefined
        const usage = message.usage
        if (usage) {
          const soma = (usage.input ?? 0) + (usage.output ?? 0) + (usage.cacheRead ?? 0) + (usage.cacheWrite ?? 0)
          agente.tokens = usage.totalTokens || soma
          this.opcoes.ganchos.uso?.(agente, { provider: message.provider, model: message.model, usage })
          this.muda()
        }
        return
      }
      case "tool_execution_start":
        agente.chamadas.set(data.toolCallId, data.args ?? {})
        return
      case "tool_execution_end": {
        const args = agente.chamadas.get(data.toolCallId) ?? {}
        agente.chamadas.delete(data.toolCallId)
        agente.feitas.push({ ferramenta: data.toolName, args, erro: Boolean(data.isError) })
        return
      }
      case "extension_ui_request":
        if (["confirm", "select", "input", "editor"].includes(data.method)) void this.dialogar(agente, data)
        else if (data.method === "notify" && data.notifyType !== "info" && data.notifyType !== undefined) {
          this.opcoes.ganchos.aviso?.(agente, String(data.message), data.notifyType)
        }
    }
  }

  private async dialogar(agente: Interno, pedido: Dialogo & { id: string }): Promise<void> {
    const proc = agente.proc
    const corte = new AbortController()
    agente.dialogos.add(corte)
    agente.perguntando++
    this.muda()
    let resposta: Resposta
    try {
      resposta = await this.opcoes.ganchos.dialogo(agente, pedido, corte.signal)
    } catch {
      resposta = { cancelled: true }
    }
    agente.dialogos.delete(corte)
    agente.perguntando--
    if (agente.proc === proc && !agente.fechando) {
      this.manda(agente, { type: "extension_ui_response", id: pedido.id, ...resposta })
    }
    this.muda()
  }

  private assentar(agente: Interno): void {
    if (agente.estado !== "rodando" || agente.semResposta.size > 0) return
    this.terminar(agente, { texto: agente.texto, erro: agente.erro })
    this.andar()
  }

  private terminar(agente: Interno, resultado: Resultado): void {
    agente.estado = "pronto"
    agente.usado = ++this.pedidos
    const revisa = agente.lancamento.revisa
    const { feitas, desde } = agente
    agente.resolve?.(revisa ? revisa(resultado, feitas.slice(desde), feitas.slice(0, desde)) : resultado)
    agente.resolve = undefined
    this.muda()
  }
}
