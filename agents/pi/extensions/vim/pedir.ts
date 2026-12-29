// Como outra extensão sabe se o Esc que chegou é do editor do vim (sair do INSERT, fechar o menu de completar,
// largar um comando pela metade) antes de o tomar para si. O `index.ts` ao lado publica a resposta num símbolo
// global, que vale entre as cópias dos módulos que cada extensão carrega.
// Não importa o pacote do pi: escreva só sintaxe que o Node apaga e importe com `.ts`.

const CHAVE = Symbol.for("dotfiles:vim:esc")

type Registro = { [CHAVE]?: () => boolean }

export function publica(doEditor: () => boolean): void {
  ;(globalThis as Registro)[CHAVE] = doEditor
}

/** Sem a extensão `vim`, o Esc não é do editor. */
export function escEDoEditor(): boolean {
  return (globalThis as Registro)[CHAVE]?.() ?? false
}
