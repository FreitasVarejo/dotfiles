// Extensão `skill`: entrega o texto pronto de uma skill, com os argumentos, o id da sessão, a pasta dela e a saída
// dos scripts, como o Claude Code. A lógica está em `skills.ts`; aqui só a cola.
//
// O modelo a carrega pela ferramenta `skill`, e a seção de skills do prompt manda usá-la. Ela recusa a skill com
// `disable-model-invocation`.
//
// O `/nome` digitado chega por `pedir.ts`, que a extensão `travas` chama no gancho `input` depois do
// `UserPromptSubmit`: os hooks e o histórico veem o comando digitado, e não o texto da skill, e prompt recusado não
// roda script. O script roda por `agents/pi/extensions/travas/pedir.ts`, o mesmo caminho de um `bash` do modelo.
//
// A API vem de docs/extensions.md do pi (`registerTool`, `before_agent_start`, `getCommands`, `ctx.sessionManager`) e
// dos exports do pacote dele (`parseFrontmatter`); uma versão nova se confere lá.
import { parseFrontmatter } from "@earendil-works/pi-coding-agent"
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { homedir } from "node:os"
import { Type } from "typebox"
import { subagente } from "../../subagente.ts"
import { rodarPelasTravas } from "../travas/pedir.ts"
import { EVENTO, type Envelope, type Expansao } from "./pedir.ts"
import { comandoDeSkill, ler, nomeDaSkill, rodaScript, secaoDeSkills, textoPronto } from "./skills.ts"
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

  pi.registerTool({
    name: "skill",
    label: "Skill",
    description:
      "Carrega uma skill pelo nome e devolve as instruções dela prontas, com os argumentos. Siga o que ela devolver.",
    promptSnippet: "Carrega uma skill pelo nome",
    parameters: Type.Object({
      name: Type.String({ description: "A skill, uma das listadas no prompt de sistema" }),
      args: Type.Optional(Type.String({ description: "Os argumentos, como o que se digita depois de /nome" })),
    }),
    // As regras e os hooks (`Skill(nome)`) veem o nome já sem a barra.
    prepareArguments: (args) => {
      const dados = args as { name: string; args?: string }
      return typeof dados?.name === "string" ? { ...dados, name: nomeDaSkill(dados.name) } : dados
    },
    // Um script pode perguntar na tela: duas chamadas juntas abririam dois diálogos.
    executionMode: "sequential",
    async execute(_id, params, signal, _onUpdate, ctx) {
      const nome = params.name
      const todas = achadas()
      const achada = todas.find((skill) => skill.nome === nome)
      if (!achada) throw new Error("não há skill " + nome + " (há: " + todas.map((s) => s.nome).join(", ") + ")")
      const skill = ler(achada, home, parseFrontmatter as Parse)
      if (skill.soDoDono) {
        throw new Error("A skill " + nome + " só o dono abre, digitando /" + nome + ". Não a abra por outro caminho.")
      }
      const texto = await pronto(ctx, skill, params.args?.trim() ?? "", signal)
      return { content: [{ type: "text" as const, text: texto }], details: { skill: nome } }
    },
  })

  pi.on("before_agent_start", (event) => {
    const options = event.systemPromptOptions
    // Sem a ferramenta (um subagente que não a tem), fica a seção do pi.
    if (!options.selectedTools?.includes("skill")) return
    const secao = secaoDeSkills(options.skills ?? [])
    if (secao) options.sections.skills = secao
  })

  pi.events.on(EVENTO, (dados) => {
    const { ctx, digitado, responde } = dados as Envelope<ExtensionContext>
    responde(expandir(ctx, digitado))
  })
}
