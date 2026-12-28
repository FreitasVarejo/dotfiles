// Extensão `avisos`: acima do prompt, a hora em que a última resposta terminou e a faixa do que o Stop ainda
// cobra da sessão. A hora some enquanto o agente responde. A faixa sai das travas (`comum/pendentes.ts`), pelo
// id da sessão do pi: só aparece o que as travas anotaram com ele.
//
// A API vem de docs/extensions.md do pi (`ctx.ui.setWidget`, `sessionManager`, os eventos do agente); uma versão
// nova se confere lá.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { wrapTextWithAnsi } from "@earendil-works/pi-tui"
import { faixa, pendentes, SEM_PENDENTES, semPendencia, type Pendentes } from "../../../comum/pendentes.ts"
import { linhaDaResposta, type Mensagem } from "../../../comum/resposta.ts"

// Uma rajada de ferramentas vira uma consulta só.
const ESPERA_MS = 300
// Commit ou carimbo feito por fora não passa por evento desta sessão: enquanto há algo pendente, reconfere.
const PENDENCIAS_A_CADA_MS = 30_000

export default function (pi: ExtensionAPI) {
  let sessao: string | undefined
  let respostas: Mensagem[] = []
  let rodando = false
  let pendente: Pendentes = SEM_PENDENTES
  let redesenha = () => {}
  let timer: ReturnType<typeof setTimeout> | undefined
  let poll: ReturnType<typeof setInterval> | undefined
  let consultando = false
  let denovo = false

  const consultar = async () => {
    if (consultando) {
      denovo = true
      return
    }
    consultando = true
    try {
      const id = sessao
      const agora = id ? await pendentes(id) : SEM_PENDENTES
      // Trocada a sessão no meio, a resposta é da antiga.
      if (id === sessao) {
        pendente = agora
        redesenha()
      }
    } catch {
      // Trava que não se acha (o repo trocou de commit com o pi aberto) é "nada a dizer": uma rejeição solta aqui
      // encerraria o pi.
    } finally {
      consultando = false
      if (denovo) {
        denovo = false
        agendar()
      }
    }
  }
  const agendar = () => {
    if (!sessao) return
    clearTimeout(timer)
    timer = setTimeout(() => void consultar(), ESPERA_MS)
  }
  const para = () => {
    clearTimeout(timer)
    clearInterval(poll)
    sessao = undefined
  }

  /** As respostas do ramo atual, na forma que `comum/resposta.ts` lê: a entrada é gravada quando a resposta acaba. */
  const le = (ctx: ExtensionContext) => {
    respostas = ctx.sessionManager.getBranch()
      .filter((e: any) => e.type === "message" && e.message.role === "assistant")
      .map((e: any) => ({ type: "assistant", time: { completed: Date.parse(e.timestamp) } }))
    redesenha()
  }

  pi.on("session_start", (_event, ctx) => {
    if (ctx.mode !== "tui") return
    para()
    sessao = ctx.sessionManager.getSessionId()
    rodando = false
    pendente = SEM_PENDENTES
    ctx.ui.setWidget("avisos", (tui, tema) => {
      redesenha = () => tui.requestRender()
      return {
        invalidate() {},
        render(largura: number) {
          const hora = linhaDaResposta(respostas, rodando)
          const cobra = faixa(pendente)
          // A faixa é o que o dono precisa agir: quebra em linhas, não se corta.
          return [
            ...(hora ? wrapTextWithAnsi(tema.fg("dim", hora), largura) : []),
            ...(cobra ? wrapTextWithAnsi(tema.fg(rodando ? "muted" : "warning", cobra), largura) : []),
          ]
        },
      }
    }, { placement: "aboveEditor" })
    le(ctx)
    agendar()
    poll = setInterval(() => {
      if (!semPendencia(pendente)) agendar()
    }, PENDENCIAS_A_CADA_MS)
    poll.unref?.()
  })
  pi.on("session_shutdown", () => para())

  pi.on("agent_start", () => {
    rodando = true
    redesenha()
  })
  pi.on("agent_settled", (_event, ctx) => {
    rodando = false
    le(ctx)
    agendar()
  })
  pi.on("turn_end", () => agendar())
  pi.on("tool_execution_end", () => agendar())
  pi.on("session_tree", (_event, ctx) => le(ctx))
  pi.on("session_compact", (_event, ctx) => le(ctx))
}
