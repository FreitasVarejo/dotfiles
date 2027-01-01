#!/bin/bash
# shellcheck shell=bash
#
# Base comum dos hooks do pacote 'agents' (check.sh, setup.sh, build-web-zip.sh):
# onde ficam skills, MCPs, permissões e instruções no repo, e onde cada agente os lê.
#
# O pacote não é stowado. Nada nele espelha $HOME: as skills são linkadas uma a
# uma pelo setup.sh, e MCPs e permissões são mesclados em arquivos que os
# agentes também escrevem (~/.claude.json, ~/.claude/settings.json,
# ~/.cursor/*.json), e que por isso nunca podem ser symlink para o repo.

# `pwd -P`: o caminho FÍSICO. Os links são comparados via `readlink -f` e
# `realpath`, que resolvem symlinks; com o repo atrás de um symlink
# (~/dotfiles -> ~/dev/dotfiles), o caminho lógico nunca bateria.
AGENTS_PKG_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
# shellcheck disable=SC2034  # consumido pelos hooks via source
AGENTS_SKILLS_DIR="$AGENTS_PKG_DIR/skills"
AGENTS_MCP_DIR="$AGENTS_PKG_DIR/mcp"
# shellcheck disable=SC2034  # consumido pelos hooks via source
AGENTS_DENY_FILE="$AGENTS_PKG_DIR/permissions/deny.json"
# Fragmento do settings.json com chaves que só o Claude Code lê (ADR 0028).
# shellcheck disable=SC2034  # consumido pelos hooks via source
AGENTS_CLAUDE_SETTINGS_FILE="$AGENTS_PKG_DIR/settings/claude.json"
# Hooks de trava do Claude Code, um script por trava (ADR 0028).
# shellcheck disable=SC2034  # consumido pelos hooks via source
AGENTS_TRAVAS_FILE="$AGENTS_PKG_DIR/travas/travas.json"
AGENTS_CONFIG_PY="$AGENTS_PKG_DIR/hooks/agent_config.py"

# Diretórios de onde os agentes leem skills de nível usuário. O Cursor CLI lê
# o mesmo ~/.claude/skills (ADR 0003), então uma entrada serve aos dois; agente
# novo que leia de outro lugar entra aqui com uma linha.
# shellcheck disable=SC2034  # consumido pelos hooks via source
AGENT_SKILL_DIRS=("$HOME/.claude/skills")

# Para onde o claude.ai sincroniza as skills que subiram por zip (ADR 0010).
# shellcheck disable=SC2034  # consumido pelos hooks via source
CLAUDE_SYNCED_SKILLS_DIR="$HOME/.claude/skills/synced"

# Onde as skills moravam quando o pacote se chamava 'claude' e era stowado.
# Links para cá ficaram pendurados com a mudança; o setup.sh os refaz.
# shellcheck disable=SC2034  # consumido pelos hooks via source
AGENTS_LEGACY_SKILLS_DIR="$(dirname "$AGENTS_PKG_DIR")/claude/.claude/skills"

# Instruções de nível usuário do Claude Code (ADR 0026). instructions/user.md vira
# ~/.claude/CLAUDE.md, e o arquivo de instructions/machines/ com o nome do host
# vira ~/.claude/rules/maquina.md. Um symlink por arquivo, nunca ~/.claude, que
# tem estado. O hostname vai sem domínio; AGENTS_MACHINE troca o host para testar
# outra máquina sem mexer nesta.
AGENTS_INSTRUCTIONS_DIR="$AGENTS_PKG_DIR/instructions"
CLAUDE_USER_MD="${CLAUDE_USER_MD:-$HOME/.claude/CLAUDE.md}"
# Subagentes de nível usuário do Claude Code: cada subagents/<nome>.md vira
# ~/.claude/agents/<nome>.md, um symlink por arquivo, como as instruções. Um
# subagente com o `name` de um embutido o substitui (sub-agents, na doc).
AGENTS_SUBAGENTS_DIR="$AGENTS_PKG_DIR/subagents"
CLAUDE_AGENTS_DIR="${CLAUDE_AGENTS_DIR:-$HOME/.claude/agents}"
CLAUDE_MACHINE_MD="${CLAUDE_MACHINE_MD:-$HOME/.claude/rules/maquina.md}"
AGENTS_MACHINE="${AGENTS_MACHINE:-${HOSTNAME%%.*}}"

# OpenCode (ADR 0046): só o 2.x, só onde está instalado. Nada aqui espelha o
# $HOME; o setup mescla chaves no opencode.json e GERA agents/ e commands/ no
# diretório de config (o OPENCODE_CONFIG_DIR do próprio OpenCode, ou o do XDG).
# agents/opencode/ guarda o que só ele lê: o fragmento config.json, o instructions.md
# (entra por último em `instructions`) e os comandos
# escritos à mão, linkados um a um, e os plugins locais, de TUI ou de servidor (plugins/<nome>/),
# um symlink por diretório. O mapa de modelos é por máquina e fica fora do repo, no
# diretório de config.
AGENTS_OPENCODE_DIR="$AGENTS_PKG_DIR/opencode"
AGENTS_OPENCODE_COMMANDS_DIR="$AGENTS_OPENCODE_DIR/commands"
AGENTS_OPENCODE_PLUGINS_DIR="$AGENTS_OPENCODE_DIR/plugins"
OPENCODE_CONFIG_DIR="${OPENCODE_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/opencode}"
# shellcheck disable=SC2034  # consumido pelos hooks via source
OPENCODE_MODELS_FILE="$OPENCODE_CONFIG_DIR/modelos.json"

# pi (ADR 0054): só onde está instalado. Nada aqui espelha o $HOME: o setup liga cada
# diretório de pi/extensions/ em <config do pi>/extensions/. A config é o PI_CODING_AGENT_DIR
# do próprio pi, ou ~/.pi/agent; o "~" no começo da variável é expandido como o pi faz.
AGENTS_PI_DIR="$AGENTS_PKG_DIR/pi"
AGENTS_PI_EXTENSIONS_DIR="$AGENTS_PI_DIR/extensions"
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"
PI_AGENT_DIR="${PI_AGENT_DIR/#\~/$HOME}"
# A versão do pi em que o alvo é testado. Outra versão é aviso, nunca bloqueio.
# shellcheck disable=SC2034  # consumido pelos hooks via source
PI_TESTED_VERSION="1.12.0"

# Config de MCP de escopo user de cada agente. A do Claude Code é lida direto,
# e não pela saída de `claude mcp list`, por dois motivos: o `list` imprime nome
# e status, nunca a CONFIGURAÇÃO (respondia "existe?" mas não "está em dia?"), e
# ele health-checka cada servidor, pondo a rede no meio de uma pergunta local.
# shellcheck disable=SC2034  # consumido pelos hooks via source
CLAUDE_MCP_CONFIG="${CLAUDE_MCP_CONFIG:-$HOME/.claude.json}"
# shellcheck disable=SC2034  # consumido pelos hooks via source
CLAUDE_SETTINGS="${CLAUDE_SETTINGS:-$HOME/.claude/settings.json}"
CURSOR_HOME="${CURSOR_HOME:-$HOME/.cursor}"
# shellcheck disable=SC2034  # consumido pelos hooks via source
CURSOR_MCP_CONFIG="$CURSOR_HOME/mcp.json"
# shellcheck disable=SC2034  # consumido pelos hooks via source
CURSOR_CLI_CONFIG="$CURSOR_HOME/cli-config.json"

# load_mcp_servers — preenche MCP_SERVERS[nome] = JSON (compacto), um por
# arquivo em mcp/, nome = basename. Este conjunto É a lista do que faz parte do
# workflow: MCP registrado à mão e ausente daqui é experimento local, sem
# healthcheck nem reprodução (ADR 0011). O porquê de cada servidor está em
# mcp/README.md. Quem lê os arquivos é o agent_config.py (troca ${HOME}, aceita
# qualquer formatação); falha = arquivo do repo inválido, e a mensagem já saiu.
# shellcheck disable=SC2034  # consumido pelo setup.sh via source
declare -A MCP_SERVERS
load_mcp_servers() {
  local name json out
  out=$(agent_config mcp-servers "$AGENTS_MCP_DIR") || return 1
  while IFS=$'\t' read -r name json; do
    # shellcheck disable=SC2034  # consumido pelo setup.sh via source
    [[ -n "$name" ]] && MCP_SERVERS["$name"]="$json"
  done <<<"$out"
}

# agent_config <subcomando> <args...> — ver o docstring de agent_config.py.
# Quem chama SEMPRE confere o status: saída vazia de um script que caiu se
# parece com "nada a fazer", o pior jeito de falhar aqui. Saída 2 = arquivo do
# repo inválido, 3 = arquivo do agente ilegível; a mensagem vai para stderr.
agent_config() {
  python3 "$AGENTS_CONFIG_PY" "$@"
}

# skill_surfaces <skill-dir> -> imprime o valor de metadata.surfaces do SKILL.md
# ("code", "web" ou "code,web"; vazio se não declarado).
skill_surfaces() {
  sed -n '/^---$/,/^---$/p' "$1/SKILL.md" | sed -n 's/^  surfaces: *"\{0,1\}\([a-z,]*\)"\{0,1\}.*/\1/p' | head -n1
}

# package_skills — nome de cada skill do pacote, uma por linha, ordenado.
package_skills() {
  find "$AGENTS_SKILLS_DIR" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort
}

# link_target <symlink> — destino absoluto e normalizado do link, mesmo
# pendurado (`readlink -f` não serve: some com o que não existe).
link_target() {
  local target
  target=$(readlink "$1")
  [[ "$target" == /* ]] || target="$(dirname "$1")/$target"
  realpath -m "$target"
}

# points_into_repo <symlink> — o link aponta (mesmo pendurado) para o diretório
# de skills deste repo ou para algo dentro dele, no caminho atual ou no do
# antigo pacote 'claude'? O próprio diretório conta: é o "dobrado" do stow. Só
# links assim são do setup; qualquer outro é de alguém e não se mexe nele.
points_into_repo() {
  local target base
  target=$(link_target "$1")
  for base in "$AGENTS_SKILLS_DIR" "$AGENTS_LEGACY_SKILLS_DIR"; do
    [[ "$target" == "$base" || "$target" == "$base"/* ]] && return 0
  done
  return 1
}

# points_into_instructions <symlink> — o link aponta (mesmo pendurado) para algo
# dentro de instructions/? Só links assim são do setup; qualquer outro é de
# alguém e não se mexe nele.
points_into_instructions() {
  [[ "$(link_target "$1")" == "$AGENTS_INSTRUCTIONS_DIR"/* ]]
}

# points_into_subagents <symlink> — idem, para subagents/.
points_into_subagents() {
  [[ "$(link_target "$1")" == "$AGENTS_SUBAGENTS_DIR"/* ]]
}

# subagent_links — "<fonte>\t<destino>" para cada subagents/*.md.
subagent_links() {
  local f
  for f in "$AGENTS_SUBAGENTS_DIR"/*.md; do
    [[ -f "$f" ]] && printf '%s\t%s\n' "$f" "$CLAUDE_AGENTS_DIR/$(basename "$f")"
  done
  return 0
}

# instruction_links — "<fonte>\t<destino>" para cada instrução que existe no
# repo para ESTA máquina: user.md sempre, e o arquivo de machines/ com o nome do
# host, se houver. Máquina sem arquivo próprio não tem regra de máquina.
instruction_links() {
  local user="$AGENTS_INSTRUCTIONS_DIR/user.md"
  local machine="$AGENTS_INSTRUCTIONS_DIR/machines/$AGENTS_MACHINE.md"
  [[ -f "$user" ]] && printf '%s\t%s\n' "$user" "$CLAUDE_USER_MD"
  [[ -f "$machine" ]] && printf '%s\t%s\n' "$machine" "$CLAUDE_MACHINE_MD"
  return 0
}

# opencode_version — o X.Y.Z de `opencode --version` (o 1.x imprime "1.19.5"; o 2.x,
# "opencode v2.2.7"); vazio sem OpenCode ou sem X.Y.Z na saída.
opencode_version() {
  command -v opencode &>/dev/null || return 0
  opencode --version 2>/dev/null | head -n1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n1
}

# opencode_active — há OpenCode 2.x? A linha 1.x tem outro schema de config e
# não é alvo: fora do 2.x o alvo se omite e nada é lido nem gravado.
opencode_active() {
  [[ "$(opencode_version)" == 2.* ]]
}

# points_into_opencode_commands <symlink> — idem points_into_instructions, para
# opencode/commands/.
points_into_opencode_commands() {
  [[ "$(link_target "$1")" == "$AGENTS_OPENCODE_COMMANDS_DIR"/* ]]
}

# opencode_command_links — "<fonte>\t<destino>" para cada opencode/commands/*.md.
opencode_command_links() {
  local f
  for f in "$AGENTS_OPENCODE_COMMANDS_DIR"/*.md; do
    [[ -f "$f" ]] && printf '%s\t%s\n' "$f" "$OPENCODE_CONFIG_DIR/commands/$(basename "$f")"
  done
  return 0
}

# points_into_opencode_plugins <symlink> — idem, para opencode/plugins/.
points_into_opencode_plugins() {
  [[ "$(link_target "$1")" == "$AGENTS_OPENCODE_PLUGINS_DIR"/* ]]
}

# opencode_plugin_links — "<fonte>\t<destino>" para cada diretório de opencode/plugins/.
# O OpenCode descobre cada diretório de plugins/ no diretório de config, e o link
# para diretório vale como diretório.
opencode_plugin_links() {
  local d
  for d in "$AGENTS_OPENCODE_PLUGINS_DIR"/*/; do
    [[ -d "$d" ]] && printf '%s\t%s\n' "${d%/}" "$OPENCODE_CONFIG_DIR/plugins/$(basename "$d")"
  done
  return 0
}

# pi_version — o X.Y.Z de `pi --version`; vazio sem pi ou sem X.Y.Z na saída. Na instalação
# gerenciada, toda partida do pi, esta inclusive, pega o lock de update e apaga o que sobrou em
# install/staging: é a faxina dele, e o launcher não deixa desligar.
pi_version() {
  command -v pi &>/dev/null || return 0
  pi --version 2>/dev/null | head -n1 | grep -oE '^[0-9]+\.[0-9]+\.[0-9]+'
}

# points_into_pi_extensions <symlink> — idem points_into_instructions, para pi/extensions/.
points_into_pi_extensions() {
  [[ "$(link_target "$1")" == "$AGENTS_PI_EXTENSIONS_DIR"/* ]]
}

# pi_extension_links — "<fonte>\t<destino>" para cada diretório de pi/extensions/. O pi
# descobre `extensions/<nome>/index.ts`, e o link para diretório vale como diretório.
pi_extension_links() {
  local d
  for d in "$AGENTS_PI_EXTENSIONS_DIR"/*/; do
    [[ -d "$d" ]] && printf '%s\t%s\n' "${d%/}" "$PI_AGENT_DIR/extensions/$(basename "$d")"
  done
  return 0
}

# Antigravity CLI (`agy`): só onde está instalado. Ele lê a config em ~/.gemini; o GEMINI_DIR é
# nosso, para teste (o agy não o lê). As skills não são linkadas: o config/skills.json dele
# aponta para o diretório do repo. Os subagentes são gerados em config/agents/.
AGENTS_AGY_DIR="$AGENTS_PKG_DIR/agy"
GEMINI_DIR="${GEMINI_DIR:-$HOME/.gemini}"
AGY_MACHINE_MD="$GEMINI_DIR/config/AGENTS.md"
# A versão do agy em que o alvo é testado. Outra versão é aviso, nunca bloqueio.
# shellcheck disable=SC2034  # consumido pelos hooks via source
AGY_TESTED_VERSION="1.6.6"

# agy_version — o X.Y.Z de `agy --version`; vazio sem agy ou sem X.Y.Z na saída.
agy_version() {
  command -v agy &>/dev/null || return 0
  agy --version 2>/dev/null | head -n1 | grep -oE '^[0-9]+\.[0-9]+\.[0-9]+'
}

# points_into_agy_sources <symlink> — idem points_into_instructions, para o que o agy_links
# liga: instructions/ e agy/.
points_into_agy_sources() {
  points_into_instructions "$1" || [[ "$(link_target "$1")" == "$AGENTS_AGY_DIR"/* ]]
}

# agy_links — "<fonte>\t<destino>" para cada arquivo de instruções do agy: user.md, o da
# máquina se houver, e o agy/instructions.md, que só ele lê.
agy_links() {
  local user="$AGENTS_INSTRUCTIONS_DIR/user.md"
  local machine="$AGENTS_INSTRUCTIONS_DIR/machines/$AGENTS_MACHINE.md"
  local own="$AGENTS_AGY_DIR/instructions.md"
  [[ -f "$user" ]] && printf '%s\t%s\n' "$user" "$GEMINI_DIR/GEMINI.md"
  [[ -f "$machine" ]] && printf '%s\t%s\n' "$machine" "$AGY_MACHINE_MD"
  [[ -f "$own" ]] && printf '%s\t%s\n' "$own" "$GEMINI_DIR/AGENTS.md"
  return 0
}
