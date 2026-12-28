// Lógica do nível de pensamento do plugin `claude-ui`: o que `shift+↑` e `shift+↓` fazem com a variant do modelo.
// Não importa o pacote do OpenCode, para o teste de `agents/tests/` rodá-la no Node.
// Escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.

/** `definir` só existe quando há o que mudar; `nivel: undefined` é o padrão do modelo. */
export type Passo = { definir?: { nivel: string | undefined }; aviso: string }

/**
 * Um passo na sequência padrão → níveis do modelo, na ordem em que ele os lista: `1` sobe, `-1` desce, e nas pontas
 * para, sem dar a volta. `none` desliga o pensamento: quando o modelo o lista, fica abaixo do padrão, para que subir
 * do padrão nunca desligue. `default` não é nível: o OpenCode o trata como "sem variant" e o tira do ciclo nativo.
 * Nível atual fora da sequência conta como padrão.
 */
export function passoDoNivel(lista: readonly string[], atual: string | undefined, sentido: 1 | -1): Passo {
  const niveis = lista.filter((nivel) => nivel !== "default")
  if (niveis.length === 0) return { aviso: "este modelo não tem níveis de pensamento" }
  const abaixo = niveis.filter((nivel) => nivel === "none")
  const sequencia = [...abaixo, undefined, ...niveis.filter((nivel) => nivel !== "none")]
  const achado = sequencia.indexOf(atual)
  const de = achado < 0 ? abaixo.length : achado
  const para = Math.min(Math.max(de + sentido, 0), sequencia.length - 1)
  const nivel = sequencia[para]
  const aviso = `nível: ${nivel ?? "padrão do modelo"}`
  return para === de ? { aviso } : { definir: { nivel }, aviso }
}
