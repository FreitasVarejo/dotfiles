// Os comandos em segundo plano de um `pi`: cada um sob o `vigia.py` dos subagentes, com a saída (stdout e stderr)
// num arquivo que só o dono lê, numa pasta temporária que some quando o pi sai. Sem importar o pacote do pi, para o
// teste de `agents/tests/` carregar este arquivo no Node: escreva só sintaxe que o Node apaga (sem enum nem
// parameter property) e importe com `.ts`.
//
// O vigia é quem garante que nada sobra: a linha de vida dele é um descritor que o kernel fecha quando o pi morre, do
// jeito que for, e ele é o `subreaper` do que o comando abrir.
import { spawn } from "node:child_process"
import type { ChildProcess } from "node:child_process"
import { closeSync, existsSync, mkdtempSync, openSync, rmSync } from "node:fs"
import { constants, tmpdir } from "node:os"
import { join } from "node:path"
import { VIGIA } from "../subagentes/lancador.ts"

/** Quanto um comando mandado parar tem para sair por bem, em segundos. */
const PRAZO = 3
/** O maior `timeout`, em segundos, que o `setTimeout` do Node aguenta. */
const TETO = 2_147_483

export type Comando = {
  id: string
  comando: string
  arquivo: string
  /** Só depois de ele acabar. */
  codigo?: number
  /** Quem o encerrou antes da hora: o `kill_shell`, o `timeout` ou o fim de quem o lançou. */
  porque?: "pedido" | "prazo" | "fim"
  /** Os segundos do `timeout`, quando há um. */
  prazo?: number
  /** Cumprida depois de ele acabar e de o `aoSair` terminar. */
  fim: Promise<void>
}

export type Lancamento = {
  /** Como o dono e o modelo o conhecem. */
  comando: string
  /** O shell e os argumentos dele, com o comando no fim. */
  argv: string[]
  cwd: string
  env: NodeJS.ProcessEnv
  timeout?: number
  aoSair?: (comando: Comando) => unknown
}

export class SegundoPlano {
  private comandos = new Map<string, Comando>()
  private processos = new Map<string, ChildProcess>()
  private pasta?: string
  private contagem = 0
  private fechado = false

  lancar(lancamento: Lancamento): Comando {
    if (this.fechado) throw new Error("a sessão está fechando: nenhum comando novo")
    const { timeout, cwd } = lancamento
    if (timeout !== undefined && !(timeout > 0 && timeout <= TETO)) {
      throw new Error("Invalid timeout: must be a finite number of seconds, at most " + TETO)
    }
    if (!existsSync(cwd)) throw new Error("Working directory does not exist: " + cwd)

    if (!this.pasta) {
      // O `mkdtemp` já a cria só para o dono.
      const pasta = mkdtempSync(join(tmpdir(), "pi-bash-"))
      process.once("exit", () => rmSync(pasta, { recursive: true, force: true }))
      this.pasta = pasta
    }
    const id = "bash-" + ++this.contagem
    const arquivo = join(this.pasta, id + ".log")
    // Em modo de acréscimo: o stdout e o stderr escrevem no mesmo arquivo sem um passar por cima do outro.
    const saida = openSync(arquivo, "ax", 0o600)
    let processo: ChildProcess
    try {
      processo = spawn("python3", ["-I", VIGIA, String(PRAZO), this.pasta, "--", ...lancamento.argv], {
        cwd,
        env: lancamento.env,
        // O quarto é a linha de vida do vigia. Em grupo próprio, para o que matar a sessão não o levar junto.
        stdio: ["ignore", saida, saida, "pipe"],
        detached: true,
      })
    } finally {
      closeSync(saida)
    }
    processo.stdio[3]?.on("error", () => {})

    const comando: Comando = { id, comando: lancamento.comando, arquivo, prazo: timeout, fim: Promise.resolve() }
    const relogio = timeout === undefined ? undefined : setTimeout(() => void this.encerrar(id, "prazo"), timeout * 1000)
    comando.fim = new Promise<void>((resolve) => {
      const saiu = (codigo: number) => {
        if (!this.processos.delete(id)) return
        clearTimeout(relogio)
        comando.codigo = codigo
        // Falhando quem ouve, o comando acabou do mesmo jeito.
        new Promise((feito) => feito(lancamento.aoSair?.(comando))).then(() => resolve(), () => resolve())
      }
      processo.once("exit", (codigo, sinal) => saiu(codigo ?? 128 + (sinal ? constants.signals[sinal] : 0)))
      processo.once("error", () => saiu(127))
    })
    this.comandos.set(id, comando)
    this.processos.set(id, processo)
    return comando
  }

  get(id: string): Comando | undefined {
    return this.comandos.get(id)
  }

  lista(): Comando[] {
    return [...this.comandos.values()]
  }

  rodando(): Comando[] {
    return this.lista().filter((comando) => this.processos.has(comando.id))
  }

  /** Para o comando e tudo o que ele abriu, e espera acabar. O que já acabou fica como está. */
  async encerrar(id: string, porque: NonNullable<Comando["porque"]>): Promise<Comando | undefined> {
    const comando = this.comandos.get(id)
    const processo = this.processos.get(id)
    if (comando && processo) {
      comando.porque ??= porque
      processo.kill("SIGTERM")
      // Último recurso: o vigia que não sai é morto, e a linha de vida dele já não segura nada.
      const limite = setTimeout(() => processo.kill("SIGKILL"), (PRAZO + 3) * 1000)
      await comando.fim
      clearTimeout(limite)
    }
    return comando
  }

  async encerrarTodos(): Promise<void> {
    await Promise.all(this.rodando().map((comando) => this.encerrar(comando.id, "fim")))
  }

  /** Encerra tudo e não aceita mais nenhum. */
  async fechar(): Promise<void> {
    this.fechado = true
    await this.encerrarTodos()
  }
}
