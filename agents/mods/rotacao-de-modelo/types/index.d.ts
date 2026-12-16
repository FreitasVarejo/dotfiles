declare module 'claude-code' {
  interface PluginState {
    /** `posicao`: índice na rotação (0 = o modelo da sessão, sem reescrita). */
    'rotacao-de-modelo': { posicao: number }
  }
}
