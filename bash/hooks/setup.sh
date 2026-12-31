#!/bin/bash
# shellcheck shell=bash
# Setup do pacote 'bash': liga os timers de usuário (compactação de transcritos
# do Claude Code fora do pi01, e faxina diária de worktrees/redes só no notebook).

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=../../lib/common.sh
. "$DOTFILES_DIR/lib/common.sh"

log_info "--- Transcritos do Claude Code ---"
if [[ ${HOSTNAME%%.*} == pi01 ]]; then
  log_optional "claude-transcritos.timer não é ligado no pi01."
else
  enable_timer claude-transcritos.timer "uma vez por dia"
fi

echo ""
log_info "--- Faxina de worktrees e redes ---"
HOST_ATUAL="$(hostname 2>/dev/null || true)"
if [[ ${HOST_ATUAL%%.*} == fedora-41 ]]; then
  enable_timer faxina.timer "uma vez por dia"
else
  log_optional "faxina.timer só é ligado no notebook (fedora-41)."
fi
