#!/bin/bash
# shellcheck shell=bash
# Setup do pacote 'bash': liga o timer que compacta os transcritos do Claude Code
# antes de ele os apagar. No pi01 não liga: lá nada se compacta.

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=../../lib/common.sh
. "$DOTFILES_DIR/lib/common.sh"

log_info "--- Transcritos do Claude Code ---"
if [[ ${HOSTNAME%%.*} == pi01 ]]; then
  log_optional "claude-transcritos.timer não é ligado no pi01."
else
  enable_timer claude-transcritos.timer "uma vez por dia"
fi
