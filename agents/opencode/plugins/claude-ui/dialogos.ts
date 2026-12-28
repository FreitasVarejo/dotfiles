// Lógica do diálogo de aprovações salvas do plugin `claude-ui`. A lista da busca no histórico é de
// `agents/comum/historico.ts`, que o pi também usa.
// Não importa o pacote do OpenCode, para o teste de `agents/tests/` rodá-la no Node.
// Escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
import type { Opcao } from "../../../comum/historico.ts"

/** Uma aprovação "sempre" do projeto (`PermissionSavedInfo` do OpenCode). */
export type Salva = { id: string; projectID?: string; action: string; resource: string; time: { created: number; updated: number } }

function dia(ms: number): string {
  const d = new Date(ms)
  const dois = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${dois(d.getMonth() + 1)}-${dois(d.getDate())}`
}

/** As opções do diálogo: por ação e depois por recurso; o valor é o id que a rota de remoção pede. */
export function opcoesDasSalvas(salvas: readonly Salva[]): Opcao<string>[] {
  return [...salvas]
    .sort((a, b) => a.action.localeCompare(b.action) || a.resource.localeCompare(b.resource))
    .map((salva) => ({
      title: `${salva.action}  ${salva.resource}`,
      value: salva.id,
      description: "salva em " + dia(salva.time.created),
    }))
}

/** O texto da confirmação antes de remover. */
export function confirmacaoDeRemocao(salva: Salva): string {
  return `Remover "${salva.action} ${salva.resource}"? O OpenCode volta a perguntar antes de ${salva.action} nisso.`
}
