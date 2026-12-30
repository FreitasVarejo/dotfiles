// Extensão `segundo-plano`: o `run_in_background` do Bash do Claude Code. O `bash` do pi ganha a opção, com o mesmo
// nome, e o `kill_shell` para o que ela deixou rodando. Os processos estão em `comandos.ts`; aqui a cola.
//
// - Sem a opção, o `bash` é o do pi: o mesmo código, com o `shellPath` e o `shellCommandPrefix` dos settings.
// - Sendo o mesmo `bash`, o comando em segundo plano passa pelo `deny.json`, pelas perguntas, pelas travas, pelos
//   hooks e pelo modo plano como qualquer outro. O `bash` que as travas rodam para uma skill não tem a opção.
// - A saída vai para um arquivo fora do repo; no fim, o modelo recebe o código de saída e o caminho.
// - Ao fechar a sessão (sair, `/new`, `/resume`, `/fork`, `/reload`), tudo o que ainda roda é encerrado. Num
//   subagente, o fim é a entrega do relatório. Morto o pi sem aviso, o `vigia.py` encerra.
// - Fora da tela e do RPC (`pi -p`) não há segundo plano: a sessão fecharia junto com o turno.
// - As travas fotografam o repo antes do comando, e só assentam a foto quando ele acaba
//   (`travas/pedir.ts`).
//
// A API vem de docs/extensions.md do pi (`registerTool` com o nome de uma ferramenta embutida, `getSettings`,
// `createBashToolDefinition`, `getShellConfig`, `sendMessage`, `agent_settled`, `session_shutdown`,
// `ctx.ui.setStatus`); uma versão nova se confere lá.
import { createBashToolDefinition, getShellConfig } from "@earendil-works/pi-coding-agent"
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { homedir } from "node:os"
import { join } from "node:path"
import { Type } from "typebox"
import { subagente } from "../../subagente.ts"
import { assentarSegundoPlano } from "../travas/pedir.ts"
import { SegundoPlano } from "./comandos.ts"
import type { Comando } from "./comandos.ts"

/** O nome das mensagens na conversa, do status na tela e a chave do que um `/reload` encerrou. */
const NOME = "segundo-plano"
const PARADOS = Symbol.for("dotfiles:segundo-plano:parados")
/** O pedaço do comando que o aviso repete. */
const TRECHO = 500

export default function (pi: ExtensionAPI) {
  const filho = Boolean(subagente())
  const comandos = new SegundoPlano()
  let tela: ExtensionContext | undefined

  const mostra = () => {
    if (!tela?.hasUI) return
    const ids = comandos.rodando().map((comando) => comando.id)
    const texto = ids.length ? "em segundo plano: " + ids.join(", ") : undefined
    try {
      tela.ui.setStatus(NOME, texto)
    } catch {
      // A sessão já foi trocada: o status foi junto.
    }
  }

  const avisa = (content: string, acorda: boolean) =>
    pi.sendMessage(
      { customType: NOME, content, display: true },
      acorda ? { deliverAs: "followUp", triggerTurn: true } : undefined,
    )

  const acabou = (comando: Comando) => {
    const como =
      comando.porque === "prazo"
        ? "estourou o timeout de " + comando.prazo + " s e foi parado"
        : "terminou com o código " + comando.codigo
    const trecho = comando.comando.length > TRECHO ? comando.comando.slice(0, TRECHO) + "…" : comando.comando
    return "O comando em segundo plano `" + comando.id + "` " + como + ".\nComando: " + trecho +
      "\nSaída: " + comando.arquivo
  }

  /** O `shellPath` e o prefixo dos settings, que o pi passa ao `bash` dele. */
  const opcoes = () => {
    const { shellPath, shellCommandPrefix } = pi.getSettings()
    const path = shellPath?.startsWith("~/") ? join(homedir(), shellPath.slice(2)) : shellPath
    return { commandPrefix: shellCommandPrefix, shellPath: path }
  }

  const base = createBashToolDefinition(process.cwd())
  pi.registerTool({
    ...base,
    description:
      base.description +
      " Com run_in_background, o comando segue rodando e a chamada volta na hora: para servidor, build ou teste " +
      "demorado. Não use `&` para isso.",
    parameters: Type.Object({
      ...base.parameters.properties,
      run_in_background: Type.Optional(
        Type.Boolean({ description: "Roda em segundo plano: a saída vai para um arquivo e você é avisado no fim" }),
      ),
    }),
    async execute(chamada, params, signal, onUpdate, ctx) {
      const { commandPrefix, shellPath } = opcoes()
      if (!params.run_in_background) {
        const bash = createBashToolDefinition(ctx.cwd, { commandPrefix, shellPath })
        return bash.execute(chamada, params, signal, onUpdate, ctx)
      }
      if (ctx.mode !== "tui" && ctx.mode !== "rpc") {
        throw new Error("Não há segundo plano no `pi -p`: a sessão fecha com o turno. Rode sem run_in_background.")
      }
      if (signal?.aborted) throw new Error("Command aborted")
      const shell = getShellConfig(shellPath)
      if (shell.commandTransport && shell.commandTransport !== "argv") {
        throw new Error("o shell " + shell.shell + " não recebe o comando por argumento: sem segundo plano com ele")
      }

      // O `bash` do pi monta o comando e o ambiente da sessão; no lugar de rodá-lo, quem lança é o `comandos.ts`.
      let lancado: Comando | undefined
      const bash = createBashToolDefinition(ctx.cwd, {
        commandPrefix,
        operations: {
          exec: async (comando, cwd, { env }) => {
            lancado = comandos.lancar({
              comando: params.command,
              argv: [shell.shell, ...shell.args, comando],
              cwd,
              env: env ?? process.env,
              timeout: params.timeout,
              aoSair: async (saiu) => {
                mostra()
                await assentarSegundoPlano(pi, chamada)
                if (saiu.porque !== "pedido" && saiu.porque !== "fim") avisa(acabou(saiu), true)
              },
            })
            return { exitCode: 0 }
          },
        },
      })
      await bash.execute(chamada, params, signal, undefined, ctx)
      mostra()
      const texto =
        "Rodando em segundo plano com o id " + lancado!.id + ". A saída (stdout e stderr) vai para " +
        lancado!.arquivo + ".\nVocê será avisado quando terminar; para parar antes, chame `kill_shell` com o id." +
        (filho ? "\nVocê é um subagente: o que ainda rodar quando você entregar o relatório é parado." : "")
      return {
        content: [{ type: "text" as const, text: texto }],
        details: undefined,
        structuredContent: { output: texto, truncated: false, exit_code: 0, wall_time_seconds: 0 },
      }
    },
  })

  pi.registerTool({
    name: "kill_shell",
    label: "Parar comando",
    description:
      "Para um comando que o `bash` deixou em segundo plano (run_in_background), e o que ele abriu, pelo id. A saída " +
      "até ali fica no arquivo.",
    promptSnippet: "Para um comando em segundo plano",
    parameters: Type.Object({ shell_id: Type.String({ description: "O id que o `bash` devolveu" }) }),
    async execute(_chamada, params) {
      const comando = comandos.get(params.shell_id)
      if (!comando) {
        const ids = comandos.lista().map((outro) => outro.id).join(", ") || "nenhum"
        throw new Error("não há comando " + params.shell_id + " nesta sessão (há: " + ids + ")")
      }
      const ja = comando.codigo !== undefined
      await comandos.encerrar(comando.id, "pedido")
      const texto = ja
        ? "O " + comando.id + " já tinha acabado, com o código " + comando.codigo + "."
        : "O " + comando.id + " foi parado."
      return { content: [{ type: "text" as const, text: texto + " Saída: " + comando.arquivo }], details: {} }
    },
  })

  pi.on("session_start", (event, ctx) => {
    tela = ctx
    const guardados = globalThis as { [PARADOS]?: string[] }
    const parados = guardados[PARADOS]
    delete guardados[PARADOS]
    // Na mesma conversa, o modelo ainda acha que estão rodando.
    if (event.reason === "reload" && parados?.length) {
      avisa("O /reload encerrou o que rodava em segundo plano: " + parados.join(", ") + ".", false)
    }
  })

  // O subagente acaba ao entregar o relatório: o pi dele segue de pé, para outra mensagem, mas sem o que deixou.
  if (filho) pi.on("agent_settled", () => comandos.encerrarTodos())

  pi.on("session_shutdown", async (event) => {
    const ids = comandos.rodando().map((comando) => comando.id)
    if (event.reason === "reload") (globalThis as { [PARADOS]?: string[] })[PARADOS] = ids
    await comandos.fechar()
    mostra()
    tela = undefined
  })
}
