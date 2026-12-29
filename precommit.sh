#!/bin/bash
# shellcheck shell=bash
#
# Portão de pré-commit. A lista de arquivos é DERIVADA do git (versionados +
# novos não ignorados), nunca de glob: glob esquece arquivo em silêncio — foi
# assim que `*/hooks/*.sh` deixou os binários do vault de fora e
# `plugins/**/*.lua` (sem globstar) deixou de fora quase todo o nvim.
#
#   shell  shebang bash/sh ou extensão .sh  -> shellcheck -x -P SCRIPTDIR
#   lua    *.lua                            -> luac -p
#   python *.py ou shebang python            -> ast.parse (só sintaxe, sem __pycache__)
#   segredo todo arquivo da lista            -> gitleaks dir --redact
#   tmux   tmux/*.conf                      -> source-file -n num socket privado
#   nvim   config real                      -> nvim --headless +checkhealth
#
# Ferramenta ausente é aviso, não falha: o portão não depende de quem
# instalou o quê.

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "$DOTFILES_DIR/lib/common.sh"

usage() {
  cat <<EOF
Uso: ./precommit.sh [--list]

  (sem opção)  roda todas as etapas; sai != 0 se alguma falhar
  --list       mostra o que cada etapa cobre e sai 0
EOF
}

LIST_ONLY=false
case "${1:-}" in
  "") ;;
  --list) LIST_ONLY=true ;;
  -h | --help) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac

cd "$DOTFILES_DIR" || exit 1

ALL_FILES=()
SHELL_FILES=()
LUA_FILES=()
PY_FILES=()
TMUX_FILES=()
while IFS= read -r f; do
  [[ -f "$f" ]] || continue
  ALL_FILES+=("$f")
  if [[ "$f" == tmux/*.conf ]]; then
    TMUX_FILES+=("$f")
  elif [[ "$f" == *.lua ]]; then
    LUA_FILES+=("$f")
  elif [[ "$f" == *.sh ]] || head -n1 "$f" 2>/dev/null | grep -qE '^#!.*[/ ](ba)?sh\b'; then
    SHELL_FILES+=("$f")
  elif [[ "$f" == *.py ]] || head -n1 "$f" 2>/dev/null | grep -qE '^#!.*python'; then
    PY_FILES+=("$f")
  fi
done < <(git ls-files --cached --others --exclude-standard | sort -u)

if [[ "$LIST_ONLY" == true ]]; then
  echo "## shell (${#SHELL_FILES[@]})"
  printf '  %s\n' "${SHELL_FILES[@]}"
  echo "## lua (${#LUA_FILES[@]})"
  printf '  %s\n' "${LUA_FILES[@]}"
  echo "## python (${#PY_FILES[@]})"
  printf '  %s\n' "${PY_FILES[@]}"
  echo "## segredo (${#ALL_FILES[@]})"
  echo "  todo arquivo versionado ou novo não ignorado (gitleaks)"
  echo "## tmux (${#TMUX_FILES[@]})"
  printf '  %s\n' "${TMUX_FILES[@]}"
  echo "## nvim"
  echo "  config carregada de ~/.config/nvim (checkhealth)"
  exit 0
fi

# have <cmd> <etapa>: avisa e devolve 1 se a ferramenta faltar.
have() {
  command -v "$1" &>/dev/null && return 0
  log_warn "$1 não encontrado: etapa '$2' pulada. Sugestão: $PM_INSTALL $1"
  return 1
}

if have gitleaks segredo; then
  # O `gitleaks dir` com mais de um caminho varre o diretório corrente, ignorados
  # junto: varre-se uma cópia só com a lista. O cd deixa os caminhos relativos.
  SCAN_DIR=
  trap 'rm -rf "$SCAN_DIR"' EXIT
  if SCAN_DIR=$(mktemp -d) &&
    cp -P --parents -- "${ALL_FILES[@]}" "$SCAN_DIR" &&
    (cd "$SCAN_DIR" && gitleaks dir --redact --verbose --no-banner .); then
    log_success "gitleaks: ${#ALL_FILES[@]} arquivos sem segredo"
  else
    log_error "gitleaks: segredo encontrado, ou a varredura não rodou"
    fail_check
  fi
fi

if have shellcheck shell; then
  if shellcheck -x -P SCRIPTDIR "${SHELL_FILES[@]}"; then
    log_success "shellcheck: ${#SHELL_FILES[@]} arquivos"
  else
    log_error "shellcheck falhou"
    fail_check
  fi
fi

if have luac lua; then
  if luac -p "${LUA_FILES[@]}"; then
    log_success "luac: ${#LUA_FILES[@]} arquivos"
  else
    log_error "luac falhou"
    fail_check
  fi
fi

if ((${#PY_FILES[@]})) && have python3 python; then
  # ast.parse e não py_compile: este não deixa __pycache__ dentro do repo.
  if python3 -I -c 'import ast, sys
for f in sys.argv[1:]:
    ast.parse(open(f, encoding="utf-8").read(), f)' "${PY_FILES[@]}"; then
    log_success "python: ${#PY_FILES[@]} arquivos"
  else
    log_error "python: erro de sintaxe"
    fail_check
  fi
fi

if ((${#TMUX_FILES[@]})) && have tmux tmux; then
  # Socket privado e -n (só parse): não toca no servidor do usuário.
  # Um source-file por arquivo: com -n, o tmux não abre o que o tmux.conf inclui.
  # O tmux imprime o erro de parse e mesmo assim sai 0 — o sinal é a saída.
  TMUX_FALHAS=0
  for i in "${!TMUX_FILES[@]}"; do
    f=${TMUX_FILES[i]}
    TMUX_SOCKET="precommit-$$-$i"
    TMUX_OUT=$(command tmux -L "$TMUX_SOCKET" -f /dev/null start-server \; \
      source-file -n "$f" \; kill-server 2>&1)
    TMUX_RC=$?
    # kill-server não apaga o socket; sem isto, cada rodada deixa um arquivo.
    rm -f "${TMUX_TMPDIR:-/tmp}/tmux-$(id -u)/$TMUX_SOCKET"
    [[ $TMUX_RC -eq 0 && -z "$TMUX_OUT" ]] && continue
    echo "$TMUX_OUT"
    log_error "tmux: $f não parseia"
    fail_check
    TMUX_FALHAS=$((TMUX_FALHAS + 1))
  done
  ((TMUX_FALHAS)) || log_success "tmux: ${#TMUX_FILES[@]} arquivos"
fi

if have nvim nvim; then
  NVIM_OUT=$(nvim --headless "+checkhealth" +qa 2>&1)
  if [[ $? -eq 0 && "$NVIM_OUT" != *"Error"* ]]; then
    log_success "nvim: config carrega"
  else
    echo "$NVIM_OUT"
    log_error "nvim: erro ao carregar a config"
    fail_check
  fi
fi

exit "$CHECK_FAILED"
