#!/bin/bash
# shellcheck shell=bash
#
# Orquestrador de deploy. Para cada pacote em STOW_TARGETS: faz backup de
# conflitos, aplica o stow e, se existir, roda <pkg>/hooks/setup.sh (que pode
# mutar estado — registrar MCP servers, configurar git identity, etc.).

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# shellcheck source=lib/common.sh
. "$SCRIPT_DIR/lib/common.sh"

BACKUP_DIR="$HOME/dotfiles_backup_$(date +%Y%m%d_%H%M%S)"
HAS_BACKUP=false
FAILED_PKGS=()

# Mapa pacote -> diretório de destino do stow. Única fonte de verdade dos
# pacotes; os hooks (check/setup) vivem dentro de cada pasta de pacote.
# Destino vazio = pacote só de hook: nada é stowado nem vai para backup, e só o
# <pkg>/hooks/setup.sh roda (o 'agents' é assim: linka skills e mescla JSON).
declare -A STOW_TARGETS
STOW_TARGETS=(
  [bash]="$HOME"
  [tmux]="$HOME/.config/tmux"
  [nvim]="$HOME/.config/nvim"
  [git]="$HOME/.config/git"
  [yazi]="$HOME/.config/yazi"
  [vault]="$HOME"
  [agents]=""
  [ssh]="$HOME"
  [cloudflare]="$HOME"
)

# O es-de só entra onde há a config do romm-es-de: sem ela o lançador não funciona, e
# o setup trocaria (mandando para o backup) um lançador já instalado que funciona.
if [[ -f "$HOME/.config/romm/romm-es-de.json" ]]; then
  STOW_TARGETS[es-de]="$HOME"
fi

# Mapa pacote -> pastas (relativas ao destino do pacote) onde a máquina grava
# estado próprio. Elas têm de existir como diretório real ANTES do stow: se não
# existirem, o stow "dobra" e cria um link só para a pasta inteira do pacote, e
# chave ssh, known_hosts e links de `systemctl enable` caem dentro do repo, que
# é público. Com o diretório real ele linka arquivo a arquivo. O --no-folding
# global não serve: as dobras de ~/.bashrc.d, nvim/lua etc. são desejadas.
declare -A STATE_DIRS
STATE_DIRS=(
  [bash]=".config/systemd/user"
  [ssh]=".ssh"
  [vault]=".config/systemd/user .config/bookorbit"
  [es-de]="ES-DE/custom_systems .local/share/applications .local/bin"
)

if ! command -v stow &>/dev/null; then
  log_error "Stow is not installed."
  exit 1
fi

backup_path() {
  local target="$1"
  local label="${2:-backup}"

  if [[ -e "$target" || -h "$target" ]]; then
    # Resolve o path real independente de o symlink estar no próprio $target
    # ou em algum diretório pai (stow faz "tree folding": quando não há
    # conflito, ele symlinka um diretório inteiro, ex: ~/.config/nvim/lua ->
    # dotfiles/nvim/lua). Checar só "-h \"$target\"" ignora esse segundo caso
    # e trata arquivos que já vivem dentro do repo como conflito, apagando-os
    # do repo ao mover para o backup.
    local resolved
    resolved=$(readlink -f "$target" 2>/dev/null)
    if [[ -n "$resolved" && "$resolved" == "$SCRIPT_DIR"/* ]]; then
      return
    fi

    if [[ "$HAS_BACKUP" == false ]]; then
      mkdir -p "$BACKUP_DIR"
      HAS_BACKUP=true
    fi

    log_warn "Conflict detected at $label. Moving to backup..."
    mkdir -p "$BACKUP_DIR/$(dirname "$target" | sed "s|^$HOME/||")"
    mv "$target" "$BACKUP_DIR/${target#"$HOME"/}"
  fi
}

# Faz backup arquivo a arquivo, nunca do diretório inteiro: um pacote com alvo
# $HOME pode conter .config/, .local/ ou .claude/ — diretórios reais cheios de
# estado que não podem ir para o backup só porque existem. Só o que conflita de
# verdade (um arquivo no lugar onde o stow quer pôr um symlink) é movido.
# Pula hooks/, tests/ e os arquivos que o stow ignora (.stow-local-ignore, README.md).
backup_package_files() {
  local pkg_name="$1"
  local local_target="${STOW_TARGETS[$pkg_name]}"
  local pkg_path="$SCRIPT_DIR/$pkg_name"

  while IFS= read -r -d '' file; do
    local rel_path="${file#"$pkg_path"/}"
    backup_path "$local_target/$rel_path" "$local_target/$rel_path"
  done < <(find "$pkg_path" -type f \
    -not -path "$pkg_path/hooks/*" \
    -not -path "$pkg_path/tests/*" \
    -not -name '.stow-local-ignore' \
    -not -name 'README.md' \
    -print0 2>/dev/null)
}

# Garante como diretório real as pastas de estado do pacote (STATE_DIRS). Quem
# já tem a dobra errada (link para dentro do repo) fica como está: ali dentro
# podem estar chaves, então o desfazer é do dono, avisado aqui.
ensure_state_dirs() {
  local pkg_name="$1"
  local local_target="${STOW_TARGETS[$pkg_name]}"
  local rel dir folded

  for rel in ${STATE_DIRS[$pkg_name]:-}; do
    dir="$local_target/$rel"
    if [[ -e "$dir" || -L "$dir" ]]; then
      [[ "$(readlink -f "$dir" 2>/dev/null)" == "$SCRIPT_DIR"/* ]] || continue
      # O link dobrado pode estar na própria pasta ou num pai dela.
      folded="$dir"
      while [[ ! -L "$folded" && "$folded" != "$local_target" ]]; do
        folded="$(dirname "$folded")"
      done
      log_warn "$folded é link para dentro do repo (o stow dobrou a pasta): o que a máquina grava ali cai no repo."
      echo "    -> Confira se há chaves ou estado próprio dentro dele, mova o conteúdo para fora,"
      echo "       rode 'rm $folded', 'mkdir -p $folded', devolva o conteúdo e rode ./setup.sh de novo."
    elif [[ "$rel" == ".ssh" ]]; then
      # .ssh nasce 700: o ssh recusa a pasta se mais gente a alcança.
      mkdir -p "$dir" && chmod 700 "$dir"
    else
      mkdir -p "$dir"
    fi
  done
}

run_package_setup_hook() {
  local pkg_name="$1"
  local hook="$SCRIPT_DIR/$pkg_name/hooks/setup.sh"

  [[ -f "$hook" ]] || return 0

  echo ""
  log_info "Rodando setup hook do pacote '$pkg_name'..."
  # Não deixa o hook derrubar o setup inteiro (set -e) se ele falhar.
  bash "$hook" || log_warn "Setup hook de '$pkg_name' retornou erro (continuando)."
}

log_info "Starting dotfiles deployment..."

for pkg_name in "${!STOW_TARGETS[@]}"; do
  local_target="${STOW_TARGETS[$pkg_name]}"

  if [[ -z "$local_target" ]]; then
    log_info "Processing package: $pkg_name (só hook, sem stow)"
    run_package_setup_hook "$pkg_name"
    continue
  fi

  log_info "Processing package: $pkg_name -> $local_target"

  backup_package_files "$pkg_name"
  mkdir -p "$local_target"
  ensure_state_dirs "$pkg_name"

  # A saída do stow só aparece se as duas tentativas falharem.
  if stow_output=$(stow -R -t "$local_target" "$pkg_name" 2>&1); then
    log_success "Stowed $pkg_name"
  elif stow_output=$(stow -t "$local_target" "$pkg_name" 2>&1); then
    log_success "Stowed $pkg_name"
  else
    log_error "Failed to stow $pkg_name"
    printf '%s\n' "$stow_output"
    FAILED_PKGS+=("$pkg_name")
  fi

  run_package_setup_hook "$pkg_name"
done

echo ""
if ((${#FAILED_PKGS[@]})); then
  log_error "Deployment failed. Packages not stowed: ${FAILED_PKGS[*]}"
  if [[ "$HAS_BACKUP" == true ]]; then
    echo "Old files moved to: $BACKUP_DIR"
  fi
  exit 1
elif [[ "$HAS_BACKUP" == true ]]; then
  log_success "Deployment complete with backups!"
  echo "Old files moved to: $BACKUP_DIR"
else
  log_success "Deployment complete (no conflicts)."
fi
