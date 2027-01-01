#!/bin/bash
# shellcheck shell=bash
# Checks READ-ONLY do pacote 'agents': medem a MÁQUINA, não o diff. O que é do repo
# (skill que cita skill inexistente, JSON inválido em mcp/, permissions/, settings/ e
# travas/) é teste em agents/tests/test_repo.py e não se repete aqui.
# Skills visíveis para os agentes (Claude Code e Cursor CLI leem o mesmo
# ~/.claude/skills), espelho das skills `web` no claude.ai, MCP servers de mcp/, o deny de
# permissions/deny.json em cada agente presente, o settings/claude.json, as
# travas de travas/, as instruções de usuário de instructions/ e os subagentes
# de subagents/ no Claude Code, o `excalidraw` no PATH (aviso), o alvo opencode
# (opencode.json, arquivos gerados, comandos e plugins linkados) onde há OpenCode 2.x, o
# alvo pi (extensões linkadas, settings.json, mcp.json e a versão testada) onde há pi, e o
# alvo agy (instruções linkadas, settings.json, skills.json, mcp_config.json, hooks.json, os
# subagentes gerados e a versão testada) onde há agy.

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=../../lib/common.sh
. "$DOTFILES_DIR/lib/common.sh"
# shellcheck source=./lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

log_info "--- Agentes ---"
if command -v claude &>/dev/null; then
  CC_VER=$(claude --version 2>&1 | head -n1)
  log_success "Claude Code encontrado: $CC_VER ($(command -v claude))"
else
  log_optional "Claude Code não encontrado (no WSL do trabalho o agente é o Cursor CLI)."
fi
if [[ -d "$CURSOR_HOME" ]]; then
  log_success "Cursor encontrado (${CURSOR_HOME/#$HOME/\~})"
else
  log_optional "Cursor não encontrado (${CURSOR_HOME/#$HOME/\~} não existe)."
fi
OC_VER=$(opencode_version)
if opencode_active; then
  log_success "OpenCode 2.x encontrado: $OC_VER ($(command -v opencode))"
elif [[ -n "$OC_VER" ]]; then
  log_optional "OpenCode $OC_VER não é 2.x: o alvo opencode se omite (outro schema de config)."
else
  log_optional "OpenCode não encontrado: o alvo opencode se omite."
fi
PI_VER=$(pi_version)
if [[ -n "$PI_VER" ]]; then
  log_success "pi encontrado: $PI_VER ($(command -v pi))"
else
  log_optional "pi não encontrado: o alvo pi se omite."
fi
AGY_VER=$(agy_version)
if [[ -n "$AGY_VER" ]]; then
  log_success "agy encontrado: $AGY_VER ($(command -v agy))"
else
  log_optional "agy não encontrado: o alvo agy se omite."
fi

# report_link <fonte> <destino> — o symlink que o setup.sh cria para um agente: faltar é
# vermelho, arquivo real no lugar é aviso.
report_link() {
  local src="$1" dest="$2"
  if [[ -L "$dest" && "$(readlink -f "$dest")" == "$src" ]]; then
    log_success "${dest/#$HOME/\~} -> ${src/#$HOME/\~}"
  elif [[ -e "$dest" && ! -L "$dest" ]]; then
    log_warn "${dest/#$HOME/\~} é arquivo real; ${src/#$HOME/\~} não chega ao agente"
    echo "    -> Juntar o conteúdo ao arquivo do repo, apagar o real e rodar ./setup.sh"
  else
    log_missing "${dest/#$HOME/\~} não aponta para ${src/#$HOME/\~}"
    echo "    -> Rodar: ./setup.sh"
    fail_check
  fi
}

# 1. Skills linkadas ----------------------------------------------------------
# Verde aqui significa "toda skill do pacote está visível em cada diretório de
# skills dos agentes". Só a skill é symlink, nunca o diretório inteiro: o
# Claude Code escreve synced/ lá dentro, e um diretório-symlink a poria no repo.
mapfile -t PKG_SKILLS < <(package_skills)
for dir in "${AGENT_SKILL_DIRS[@]}"; do
  echo ""
  log_info "--- Skills globais (${dir/#$HOME/\~}) ---"
  if [[ -L "$dir" ]]; then
    log_warn "${dir/#$HOME/\~} é um symlink: synced/ do claude.ai cairia fora do lugar."
    echo "    -> Corrigir: ./setup.sh (o hook do pacote 'agents' o troca por diretório real)."
  fi
  for skill in "${PKG_SKILLS[@]}"; do
    link="$dir/$skill"
    if [[ -f "$link/SKILL.md" && "$(readlink -f "$link")" == "$AGENTS_SKILLS_DIR/$skill" ]]; then
      log_success "skill '$skill' visível"
    else
      log_missing "skill '$skill' não está em ${dir/#$HOME/\~}"
      echo "    -> Rodar: ./setup.sh"
      fail_check
    fi
  done

  # Skill linkada de fora do repo (de um clone, por exemplo): o setup não a toca
  # ("não mexo"), e a regra é cópia vendorada com metadata.upstream. Aviso, nunca
  # falha: a skill alheia não quebra o pacote. synced/ é do claude.ai e o que
  # começa com ponto (.trash/) é do próprio Claude Code. Diretório real fica de fora.
  for entry in "$dir"/*; do
    [[ -L "$entry" && "$(basename "$entry")" != synced ]] || continue
    points_into_repo "$entry" && continue
    alvo=$(link_target "$entry")
    log_warn "skill '$(basename "$entry")' em ${dir/#$HOME/\~} é symlink para fora do repo: ${alvo/#$HOME/\~}"
    echo "    -> Vendorar em agents/skills/ com metadata.upstream (regra em .claude/rules/agents.md) ou tirar o link."
  done
done

# 3. Espelho das skills `web` no claude.ai ------------------------------------
# O que se sobe para o claude.ai sincroniza de volta para
# ~/.claude/skills/synced/<bucket>/<skill>/. Essa cópia é o espelho do canal
# (ADR 0010): divergiu ou não existe = re-subir o zip. Aviso, nunca falha — o
# healthcheck não consegue corrigir um canal de upload manual.
echo ""
log_info "--- Espelho das skills 'web' no claude.ai ---"
WEB_ANY=false
for skill in "${PKG_SKILLS[@]}"; do
  surfaces=$(skill_surfaces "$AGENTS_SKILLS_DIR/$skill")
  [[ ",$surfaces," == *,web,* ]] || continue
  WEB_ANY=true
  mirror=$(find "$CLAUDE_SYNCED_SKILLS_DIR" -mindepth 2 -maxdepth 2 -type d -name "$skill" 2>/dev/null | head -n1)
  if [[ -z "$mirror" ]]; then
    log_warn "skill 'web' '$skill' sem espelho em ~/.claude/skills/synced — ainda não subiu para o claude.ai"
    echo "    -> Gerar o zip: agents/hooks/build-web-zip.sh; subir em claude.ai > Skills"
  elif diff -rq "$AGENTS_SKILLS_DIR/$skill" "$mirror" &>/dev/null; then
    log_success "skill 'web' '$skill' igual ao espelho do claude.ai"
  else
    log_warn "skill 'web' '$skill' diverge do espelho do claude.ai — re-subir o zip"
    echo "    -> Ver: diff -rq $AGENTS_SKILLS_DIR/$skill $mirror"
  fi
done
[[ "$WEB_ANY" == true ]] || log_optional "Nenhuma skill marcada 'web'."

# 4. MCP servers ---------------------------------------------------------------
# config_failed <o-que> — agent_config caiu: o motivo já foi para stderr. É aviso,
# porque o conserto é à mão: arquivo do agente ilegível, ou arquivo do repo
# inválido, que o teste do repo (agents/tests/test_repo.py) é quem reprova.
config_failed() {
  log_warn "$1: não deu para comparar (erro acima)"
}

# report_mcp <agente> <arquivo> — compara o arquivo do agente com agents/mcp/.
report_mcp() {
  local agent="$1" file="$2" name verdict out
  out=$(agent_config mcp-plan "$agent" "$file" "$AGENTS_MCP_DIR") ||
    { config_failed "$agent: MCP"; return; }
  while IFS=$'\t' read -r name verdict; do
    [[ -n "$name" ]] || continue
    case "$verdict" in
      ok) log_success "$agent: MCP '$name' registrado e em dia" ;;
      add) log_warn "$agent: MCP '$name' não registrado. Execute ./setup.sh para registrar." ;;
      update)
        log_warn "$agent: MCP '$name' registrado com configuração DIFERENTE do repo."
        echo "    -> Reaplicar: ./setup.sh"
        ;;
      skip) log_optional "$agent: MCP '$name' não se aplica (ver agents/mcp/README.md)" ;;
    esac
  done <<<"$out"
}

echo ""
log_info "--- MCP servers (agents/mcp/) ---"
if ! command -v python3 &>/dev/null; then
  log_optional "Sem python3: configuração dos MCP servers não comparada com o repo."
else
  if command -v claude &>/dev/null; then
    report_mcp claude "$CLAUDE_MCP_CONFIG"
  else
    log_optional "Sem Claude Code: registro de MCP nele não verificado."
  fi
  if [[ -d "$CURSOR_HOME" ]]; then
    report_mcp cursor "$CURSOR_MCP_CONFIG"
  else
    log_optional "Sem Cursor: registro de MCP nele não verificado."
  fi
fi
# MCPs que saíram do workflow. O setup só acrescenta e nunca remove (ADR 0024),
# então o resto que ficou numa máquina é limpo à mão; aqui ele só é apontado.
# nome -> ADR que o tirou.
declare -A RETIRED_MCP=(
  [obsidian]="0008"
  [git]="0025" [github]="0025" [ssh]="0025" [docker]="0025"
)

# report_retired <agente> <arquivo> <como-remover> — lido do arquivo, e não de
# `claude mcp list`, que health-checka cada servidor pela rede para responder
# uma pergunta local.
report_retired() {
  local agent="$1" file="$2" how="$3" name
  while IFS= read -r name; do
    [[ -n "${RETIRED_MCP[$name]:-}" ]] || continue
    log_warn "$agent: MCP '$name' ainda registrado; saiu do workflow (ADR ${RETIRED_MCP[$name]})."
    echo "    -> Remover: ${how//<nome>/$name}"
  done < <(agent_config mcp-registered "$file" 2>/dev/null)
}

if command -v python3 &>/dev/null; then
  command -v claude &>/dev/null &&
    report_retired claude "$CLAUDE_MCP_CONFIG" "claude mcp remove <nome> --scope user"
  [[ -f "$CURSOR_MCP_CONFIG" ]] &&
    report_retired cursor "$CURSOR_MCP_CONFIG" "apagar '<nome>' de ${CURSOR_MCP_CONFIG/#$HOME/\~}"
fi

# Duas perguntas DIFERENTES, e confundi-las dá falso negativo: o `gh` prefere
# $GITHUB_TOKEN à credencial que ele mesmo guardou, então uma variável morta no
# ambiente faz `gh auth status` reprovar uma máquina perfeitamente autenticada.
# Neutralizar a variável isola a primeira pergunta ("existe credencial
# própria?") da segunda ("tem segredo solto no ambiente?"). `env -u` a REMOVE,
# em vez de defini-la vazia: "vazia" e "ausente" não são a mesma coisa para
# todo programa, e aqui a pergunta é sobre ausência.
if ! command -v gh &>/dev/null; then
  log_optional "Sem gh: credencial do GitHub não verificada."
elif env -u GITHUB_TOKEN gh auth status &>/dev/null; then
  log_success "gh tem credencial própria (é por ela que os agentes falam com o GitHub)"
else
  log_warn "gh sem credencial própria. Rode 'gh auth login --skip-ssh-key'."
  echo "    -> os agentes falam com o GitHub pelo 'gh'; sem credencial, cada chamada falha."
fi

if [[ -n "${GITHUB_TOKEN:-}" ]]; then
  log_warn "GITHUB_TOKEN está no ambiente e SOMBREIA a credencial do gh."
  echo "    -> Segredo exportado é herdado por todo processo filho, inclusive agentes."
  echo "    -> Remova o export de ~/.bashrc.local e abra um terminal novo."
fi

# 4b. CLI do Excalidraw ----------------------------------------------------------
# A skill diagrama-de-arquitetura renderiza e confere as cenas com o `excalidraw`
# (pacote @excalidraw/cli, medido na 1.3.0). Faltar é aviso: só essa skill o usa.
# Instalado pelo npm do nvm, ele só entra no PATH quando o lazy-load de
# bash/.bashrc.d/node-toolchain.sh roda; este script não lê o bashrc, então
# procura também no node padrão do nvm.
echo ""
log_info "--- CLI do Excalidraw (skill diagrama-de-arquitetura) ---"
excalidraw_bin=$(command -v excalidraw 2>/dev/null || true)
if [[ -z "$excalidraw_bin" ]]; then
  for candidato in "${NVM_DIR:-$HOME/.nvm}"/versions/node/*/bin/excalidraw; do
    [[ -x "$candidato" ]] && excalidraw_bin="$candidato"
  done
fi
if [[ -n "$excalidraw_bin" ]]; then
  log_success "excalidraw encontrado: $excalidraw_bin"
else
  log_warn "excalidraw não encontrado: a skill diagrama-de-arquitetura não renderiza nem confere cenas."
  echo "    -> Instalar: npm install --global @excalidraw/cli (com o node do nvm)"
fi

# 5. Deny de permissões ---------------------------------------------------------
# O deny guarda o que nenhum agente deve ler ou rodar (os segredos que a regra
# do GITHUB_TOKEN tira do ambiente). Faltar é aviso: o setup.sh mescla.
# report_deny <agente> <arquivo>
report_deny() {
  local agent="$1" file="$2" missing
  missing=$(agent_config deny-plan "$agent" "$file" "$AGENTS_DENY_FILE") ||
    { config_failed "$agent: deny"; return; }
  if [[ -z "$missing" ]]; then
    log_success "$agent: deny em dia (${file/#$HOME/\~})"
  else
    log_warn "$agent: faltam $(wc -l <<<"$missing") regra(s) de deny em ${file/#$HOME/\~}"
    while IFS= read -r rule; do echo "    -> $rule"; done <<<"$missing"
    echo "    -> Aplicar: ./setup.sh"
  fi
}

echo ""
log_info "--- Deny de permissões (agents/permissions/deny.json) ---"
if ! command -v python3 &>/dev/null; then
  log_optional "Sem python3: deny não comparado com o repo."
else
  if command -v claude &>/dev/null; then
    report_deny claude "$CLAUDE_SETTINGS"
  else
    log_optional "Sem Claude Code: deny dele não verificado."
  fi
  if [[ -d "$CURSOR_HOME" ]]; then
    report_deny cursor "$CURSOR_CLI_CONFIG"
  else
    log_optional "Sem Cursor: deny dele não verificado."
  fi
fi

# 5b. Settings do Claude Code ---------------------------------------------------
# settings/claude.json declara chaves que só o Claude Code lê (ADR 0028). Faltar
# é aviso, como no deny: o setup.sh mescla.
echo ""
log_info "--- Settings do Claude Code (agents/settings/claude.json) ---"
if ! command -v python3 &>/dev/null; then
  log_optional "Sem python3: settings não comparado com o repo."
elif ! command -v claude &>/dev/null; then
  log_optional "Sem Claude Code: settings dele não verificado."
elif ! diff=$(agent_config settings-plan claude "$CLAUDE_SETTINGS" "$AGENTS_CLAUDE_SETTINGS_FILE"); then
  config_failed "claude: settings"
elif [[ -z "$diff" ]]; then
  log_success "claude: settings em dia (${CLAUDE_SETTINGS/#$HOME/\~})"
else
  log_warn "claude: settings fora do repo em $(wc -l <<<"$diff") chave(s)"
  while IFS=$'\t' read -r key verdict; do echo "    -> $key ($verdict)"; done <<<"$diff"
  echo "    -> Aplicar: ./setup.sh"
fi

# 5c. Travas ---------------------------------------------------------------------
# Hook de travas/ é garantia, não preferência (ADR 0028): faltar é vermelho, e o
# conserto é o setup.sh.
echo ""
log_info "--- Travas do Claude Code (agents/travas/) ---"
if ! command -v python3 &>/dev/null; then
  log_optional "Sem python3: travas não verificadas (e elas mesmas não rodam)."
elif ! command -v claude &>/dev/null; then
  log_optional "Sem Claude Code: travas não verificadas."
elif ! diff=$(agent_config hooks-plan claude "$CLAUDE_SETTINGS" "$AGENTS_TRAVAS_FILE"); then
  config_failed "claude: travas"
elif [[ -z "$diff" ]]; then
  log_success "claude: travas registradas (${CLAUDE_SETTINGS/#$HOME/\~})"
else
  log_missing "claude: travas fora do repo em $(wc -l <<<"$diff") evento(s)"
  while IFS=$'\t' read -r event verdict; do echo "    -> $event ($verdict)"; done <<<"$diff"
  echo "    -> Aplicar: ./setup.sh"
  fail_check
fi

# 6. Instruções de usuário -------------------------------------------------------
# instructions/user.md vira ~/.claude/CLAUDE.md e, na máquina com arquivo em
# machines/, o <host>.md vira ~/.claude/rules/maquina.md (ADR 0026). O pacote é
# o dono dos links, como nas skills: faltar é vermelho e o conserto é o
# setup.sh. Arquivo real no lugar do link é aviso: alguém o escreveu, e o
# setup.sh não o sobrescreve.
echo ""
log_info "--- Instruções de usuário (agents/instructions/) ---"
if ! command -v claude &>/dev/null; then
  log_optional "Sem Claude Code: instruções de usuário não verificadas."
else
  mapfile -t INSTRUCTIONS < <(instruction_links)
  for pair in "${INSTRUCTIONS[@]}"; do
    IFS=$'\t' read -r src dest <<<"$pair"
    if [[ -L "$dest" && "$(readlink -f "$dest")" == "$src" ]]; then
      log_success "${dest/#$HOME/\~} -> ${src/#$HOME/\~}"
    elif [[ -e "$dest" && ! -L "$dest" ]]; then
      log_warn "${dest/#$HOME/\~} é arquivo real; ${src/#$HOME/\~} não chega ao agente"
      echo "    -> Juntar o conteúdo ao arquivo do repo, apagar o real e rodar ./setup.sh"
    else
      log_missing "${dest/#$HOME/\~} não aponta para ${src/#$HOME/\~}"
      echo "    -> Rodar: ./setup.sh"
      fail_check
    fi
  done
  if [[ ! -f "$AGENTS_INSTRUCTIONS_DIR/machines/$AGENTS_MACHINE.md" ]]; then
    log_optional "Sem machines/$AGENTS_MACHINE.md: nenhuma regra específica desta máquina."
    if [[ -L "$CLAUDE_MACHINE_MD" ]] && points_into_instructions "$CLAUDE_MACHINE_MD"; then
      log_warn "${CLAUDE_MACHINE_MD/#$HOME/\~} sobrou de outra época"
      echo "    -> Rodar: ./setup.sh"
    fi
  fi
fi

# 7. Subagentes ------------------------------------------------------------------
# Cada subagents/<nome>.md vira ~/.claude/agents/<nome>.md. Mesma regra das
# instruções: faltar é vermelho, arquivo real no lugar é aviso.
echo ""
log_info "--- Subagentes (agents/subagents/) ---"
if ! command -v claude &>/dev/null; then
  log_optional "Sem Claude Code: subagentes não verificados."
else
  mapfile -t SUBAGENTS < <(subagent_links)
  for pair in "${SUBAGENTS[@]}"; do
    IFS=$'\t' read -r src dest <<<"$pair"
    if [[ -L "$dest" && "$(readlink -f "$dest")" == "$src" ]]; then
      log_success "${dest/#$HOME/\~} -> ${src/#$HOME/\~}"
    elif [[ -e "$dest" && ! -L "$dest" ]]; then
      log_warn "${dest/#$HOME/\~} é arquivo real; ${src/#$HOME/\~} não chega ao agente"
      echo "    -> Juntar o conteúdo ao arquivo do repo, apagar o real e rodar ./setup.sh"
    else
      log_missing "${dest/#$HOME/\~} não aponta para ${src/#$HOME/\~}"
      echo "    -> Rodar: ./setup.sh"
      fail_check
    fi
  done
fi

# 8. OpenCode ---------------------------------------------------------------------
# Só onde há OpenCode 2.x (ADR 0046). O declarado que falta ou está atrás é
# vermelho, como as travas: o OpenCode não tem o fluxo sem eles. Arquivo seu no
# lugar de um gerado é aviso, e o conserto é o setup.sh.
echo ""
log_info "--- OpenCode (agents/opencode/, deny, instruções, subagentes, skills) ---"
if ! opencode_active; then
  log_optional "Sem OpenCode 2.x: alvo opencode não verificado."
elif ! command -v python3 &>/dev/null; then
  log_optional "Sem python3: alvo opencode não comparado com o repo."
else
  OC_DIR_SHOWN="${OPENCODE_CONFIG_DIR/#$HOME/\~}"
  # `$?` lido logo após a substituição: depois de um `if !` ele seria 0.
  diff=$(agent_config opencode-plan "$OPENCODE_CONFIG_DIR" "$AGENTS_PKG_DIR" "$AGENTS_MACHINE")
  plan_status=$?
  if ((plan_status != 0)); then
    config_failed "opencode"
  elif [[ -z "$diff" ]]; then
    log_success "opencode: opencode.json e arquivos gerados em dia ($OC_DIR_SHOWN)"
  else
    while IFS=$'\t' read -r key verdict; do
      case "$verdict" in
        blocked)
          log_missing "opencode: só há opencode.jsonc em $OC_DIR_SHOWN; nada vai para o opencode.json"
          echo "    -> Converter o .jsonc em opencode.json e rodar ./setup.sh"
          fail_check
          ;;
        skip)
          log_warn "opencode: $OC_DIR_SHOWN/$key é arquivo seu, sem o marcador de gerado; o do repo não chega ao agente"
          echo "    -> Apagar ou mover o arquivo e rodar ./setup.sh"
          ;;
        *)
          log_missing "opencode: $key fora do repo ($verdict)"
          echo "    -> Aplicar: ./setup.sh"
          fail_check
          ;;
      esac
    done <<<"$diff"
  fi
  mapfile -t OC_LINKS < <(opencode_command_links; opencode_plugin_links)
  for pair in "${OC_LINKS[@]}"; do
    IFS=$'\t' read -r src dest <<<"$pair"
    report_link "$src" "$dest"
  done
  if [[ -e "$OPENCODE_MODELS_FILE" ]]; then
    log_success "opencode: mapa de modelos presente (${OPENCODE_MODELS_FILE/#$HOME/\~})"
  else
    log_warn "opencode: sem ${OPENCODE_MODELS_FILE/#$HOME/\~}; os subagentes herdam o modelo da sessão"
    echo "    -> {\"opus\": \"github-copilot/<id>\", \"sonnet\": \"...\", \"haiku\": \"...\"}; ids em: opencode models"
  fi
fi

# 9. pi ----------------------------------------------------------------------------
# Só onde há pi (ADR 0054). Versão diferente da testada é aviso, para não travar a
# atualização; extensão ou skills que faltam são vermelhas. Modelo fora do mapa é aviso: o
# padrão que o dono salva no pi vai para o mesmo settings.json. MCP também é aviso, como o dos
# outros agentes.
echo ""
log_info "--- pi (agents/pi/) ---"
if [[ -z "$PI_VER" ]]; then
  log_optional "Sem pi: alvo pi não verificado."
else
  if [[ "$PI_VER" != "$PI_TESTED_VERSION" ]]; then
    log_warn "pi $PI_VER: o alvo pi foi testado na $PI_TESTED_VERSION; confira o que as extensões fazem"
  fi
  mapfile -t PI_LINKS < <(pi_extension_links)
  for pair in "${PI_LINKS[@]}"; do
    [[ -n "$pair" ]] || continue
    IFS=$'\t' read -r src dest <<<"$pair"
    report_link "$src" "$dest"
  done
  if ! command -v python3 &>/dev/null; then
    log_optional "Sem python3: config do pi não comparada com o repo."
  else
    diff=$(agent_config pi-plan "$PI_AGENT_DIR" "$AGENTS_PKG_DIR" "$OPENCODE_CONFIG_DIR")
    plan_status=$?
    if ((plan_status != 0)); then
      config_failed "pi"
    elif [[ -z "$diff" ]]; then
      log_success "pi: config em dia (${PI_AGENT_DIR/#$HOME/\~})"
    else
      while IFS=$'\t' read -r key verdict; do
        case "$key" in
          settings.json:default* | settings.json:enabledModels)
            log_warn "pi: $key diferente do mapa de modelos ($verdict)"
            echo "    -> Aplicar: ./setup.sh"
            ;;
          mcp.json:*)
            log_warn "pi: MCP '${key##*.}' fora do repo ($verdict). Execute ./setup.sh para registrar."
            ;;
          *)
            log_missing "pi: $key fora do repo ($verdict)"
            echo "    -> Aplicar: ./setup.sh"
            fail_check
            ;;
        esac
      done <<<"$diff"
    fi
    if [[ ! -e "$OPENCODE_MODELS_FILE" ]]; then
      log_warn "pi: sem ${OPENCODE_MODELS_FILE/#$HOME/\~}; o modelo da sessão fica o que o pi tiver"
    fi
  fi
fi

# 10. Antigravity CLI ---------------------------------------------------------------
# Só onde há agy. Versão diferente da testada é aviso. Instrução, skills, deny, ask, hooks e
# subagentes gerados que faltam são vermelhos; arquivo seu no lugar de um gerado é aviso. MCP é aviso, como o dos outros agentes, e o resto do settings.json
# também: é o arquivo em que o agy salva o que o dono muda na tela.
echo ""
log_info "--- Antigravity CLI (agents/agy/) ---"
if [[ -z "$AGY_VER" ]]; then
  log_optional "Sem agy: alvo agy não verificado."
else
  if [[ "$AGY_VER" != "$AGY_TESTED_VERSION" ]]; then
    log_warn "agy $AGY_VER: o alvo agy foi testado na $AGY_TESTED_VERSION; confira o que o deny e os hooks fazem"
  fi
  mapfile -t AGY_LINKS < <(agy_links)
  for pair in "${AGY_LINKS[@]}"; do
    [[ -n "$pair" ]] || continue
    IFS=$'\t' read -r src dest <<<"$pair"
    report_link "$src" "$dest"
  done
  if [[ ! -f "$AGENTS_INSTRUCTIONS_DIR/machines/$AGENTS_MACHINE.md" ]] &&
    [[ -L "$AGY_MACHINE_MD" ]] && points_into_instructions "$AGY_MACHINE_MD"; then
    log_warn "${AGY_MACHINE_MD/#$HOME/\~} sobrou de outra época"
    echo "    -> Rodar: ./setup.sh"
  fi
  if ! command -v python3 &>/dev/null; then
    log_optional "Sem python3: config do agy não comparada com o repo."
  else
    diff=$(agent_config agy-plan "$GEMINI_DIR" "$AGENTS_PKG_DIR")
    plan_status=$?
    if ((plan_status != 0)); then
      config_failed "agy"
    elif [[ -z "$diff" ]]; then
      log_success "agy: config em dia (${GEMINI_DIR/#$HOME/\~})"
    else
      while IFS=$'\t' read -r key verdict; do
        if [[ "$verdict" == skip ]]; then
          log_warn "agy: ${GEMINI_DIR/#$HOME/\~}/config/$key é arquivo seu, sem o marcador de gerado; o do repo não chega ao agente"
          echo "    -> Apagar ou mover o arquivo e rodar ./setup.sh"
          continue
        fi
        case "$key" in
          mcp_config.json:*)
            log_warn "agy: MCP '${key##*.}' fora do repo ($verdict). Execute ./setup.sh para registrar."
            ;;
          settings.json:permissions*)
            log_missing "agy: $key fora do repo ($verdict)"
            echo "    -> Aplicar: ./setup.sh"
            fail_check
            ;;
          settings.json:*)
            log_warn "agy: $key diferente do repo ($verdict)"
            echo "    -> Aplicar: ./setup.sh"
            ;;
          *)
            log_missing "agy: $key fora do repo ($verdict)"
            echo "    -> Aplicar: ./setup.sh"
            fail_check
            ;;
        esac
      done <<<"$diff"
    fi
  fi
fi

exit "$CHECK_FAILED"
