// O texto de fora que uma ferramenta nossa devolve ao modelo, antes de passar pelo `truncateHead` do pi: ele não
// parte linha, e uma primeira linha maior que o teto dele voltaria vazia. Não importa o pacote do pi: escreva só
// sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.

const LINHA = 2000

export function quebraLinhas(texto: string): string {
  return texto.replace(new RegExp("[^\\n]{" + LINHA + "}(?=[^\\n])", "gu"), "$&\n")
}
