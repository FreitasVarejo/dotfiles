// Extensão `skill`: entrega o texto pronto de uma skill, com os argumentos, o id da sessão, a pasta dela e a saída
// dos scripts, como o Claude Code. A lógica está em `skills.ts`; aqui só a cola.
//
// O `/nome` digitado chega por `pedir.ts`, que a extensão `travas` chama no gancho `input` depois do
// `UserPromptSubmit`: os hooks e o histórico veem o comando digitado, e não o texto da skill, e prompt recusado não
// roda script. O script roda por `agents/pi/extensions/travas/pedir.ts`, o mesmo caminho de um `bash` do modelo.
//
// A API vem de docs/extensions.md do pi (`getCommands`, `parseFrontmatter`, `ctx.sessionManager`); uma versão nova
// se confere lá.
import { parseFrontmatter } from "@earendil-works/pi-coding-agent"
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { homedir } from "node:os"
import { subagente } from "../../subagente.ts"
import { rodarPelasTravas } from "../travas/pedir.ts"
import { EVENTO, type Envelope, type Expansao } from "./pedir.ts"
import { comandoDeSkill, ler, rodaScript, textoPronto } from "./skills.ts"
import type { Achada, Parse, Rodar, Skill } from "./skills.ts"

export default function (pi: ExtensionAPI) {
  const home = homedir()
  // Num subagente, o id é o da sessão principal, com que as travas anotam.
  const filho = subagente()

  const achadas = (): Achada[] =>
    pi
      .getCommands()
      .filter((command) => command.source === "skill")
      .map((command) => ({ nome: command.name.slice("skill:".length), arquivo: command.sourceInfo.path }))

  const pronto = (ctx: ExtensionContext, skill: Skill, args: string, sinal?: AbortSignal): Promise<string> => {
    const rodar: Rodar = async (comando, env) => {
      try {
        const quem = "Script da skill " + skill.nome
        const saida = await rodarPelasTravas(pi, { ctx, comando, env, quem, sinal })
        return saida.erro ? "[o script falhou]\n" + saida.texto : saida.texto
      } catch (error) {
        return "[script não rodou: " + (error as Error).message + "]"
      }
    }
    return textoPronto(skill, {
      args,
      sessao: filho?.pai ?? ctx.sessionManager.getSessionId(),
      rodar: rodaScript(skill.arquivo, ctx.cwd, home) ? rodar : undefined,
    })
  }

  /** O que entra no lugar do `/skill:nome` digitado. */
  const expandir = async (ctx: ExtensionContext, digitado: string): Promise<Expansao | undefined> => {
    const pedido = comandoDeSkill(digitado)
    const achada = pedido && achadas().find((skill) => skill.nome === pedido.nome)
    if (!achada) return undefined
    try {
      return { texto: await pronto(ctx, ler(achada, home, parseFrontmatter as Parse), pedido.args) }
    } catch (error) {
      // Devolver nada deixaria o pi expandir o arquivo cru, com o que o `deny.json` barra.
      return { texto: "[a skill " + achada.nome + " não abriu: " + (error as Error).message + "]" }
    }
  }

  pi.events.on(EVENTO, (dados) => {
    const { ctx, digitado, responde } = dados as Envelope<ExtensionContext>
    responde(expandir(ctx, digitado))
  })
}
