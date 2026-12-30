#!/bin/bash
# shellcheck shell=bash
# Checks READ-ONLY do pacote 'es-de': a config e o token do romm-es-de, o que ele e o
# jogo-tela-cheia chamam e o AppImage que o atalho do menu abre. Só cobra onde existe
# a config: máquina sem ela não usa o lançador, o setup.sh não o instala, e o check sai
# sem cobrar nada. Com a config, falta o que impede o lançador de funcionar; token
# ausente é aviso (jogo já baixado abre sem ele), e o que só tira janela ou tela cheia
# é opcional.

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=../../lib/common.sh
. "$DOTFILES_DIR/lib/common.sh"

CONFIG="$HOME/.config/romm/romm-es-de.json"
TOKEN="$HOME/.config/romm/token"
APPIMAGE="$HOME/Applications/ES-DE_x64.AppImage"

log_info "--- ES-DE (romm-es-de) ---"

if [[ ! -e "$CONFIG" ]]; then
  log_optional "${CONFIG/#$HOME/\~} ausente: esta máquina não usa o lançador de jogos"
  echo "    -> Para usar: install -D -m 600 ~/dotfiles/es-de/hooks/romm-es-de.exemplo.json ${CONFIG/#$HOME/\~}   (e edite)"
  echo "       install -D -m 600 /dev/stdin ${TOKEN/#$HOME/\~}   (cole o token, Ctrl-D), depois ~/dotfiles/setup.sh"
  exit 0
fi

# 1. Python e config -------------------------------------------------------------
# Quem valida a config é o próprio lançador: "abre" num arquivo que não é jogo não usa
# rede nem grava nada, e só fala quando a config não serve.
if check_cmd python3 "$PM_INSTALL python3"; then
  ERRO=$("$DOTFILES_DIR/es-de/.local/bin/romm-es-de" abre true /dev/null 2>&1)
  if [[ -z "$ERRO" ]]; then
    log_success "${CONFIG/#$HOME/\~} presente e válido"
  else
    ERRO=${ERRO#romm-es-de: }
    log_error "${ERRO% Abro sem sincronizar o save.}"
    fail_check
  fi
fi

# 2. Token do RomM ---------------------------------------------------------------
if [[ ! -s "$TOKEN" ]]; then
  log_warn "${TOKEN/#$HOME/\~} ausente (sem ele não lista nem baixa jogo, e o save não sincroniza)"
  echo "    -> install -D -m 600 /dev/stdin ${TOKEN/#$HOME/\~}   (cole o token, Ctrl-D)"
elif [[ "$(stat -c %a "$TOKEN")" != "600" ]]; then
  log_warn "${TOKEN/#$HOME/\~} com modo $(stat -c %a "$TOKEN"), esperado 600"
  echo "    -> chmod 600 ${TOKEN/#$HOME/\~}"
else
  log_success "${TOKEN/#$HOME/\~} presente (600)"
fi

# 3. Janela de andamento e tela cheia --------------------------------------------
check_cmd zenity "$PM_INSTALL zenity   (sem ele: download sem janela e conflito de save sem pergunta)" optional
check_cmd xprop "$PM_INSTALL xprop   (sem ele o jogo não vai para tela cheia)" optional
check_cmd xrandr "$PM_INSTALL xrandr   (sem ele o jogo não vai para tela cheia)" optional

# 4. ES-DE -----------------------------------------------------------------------
if [[ -x "$APPIMAGE" ]]; then
  log_success "ES-DE em ${APPIMAGE/#$HOME/\~}"
else
  log_missing "ES-DE não está em ${APPIMAGE/#$HOME/\~} (ou não é executável)"
  echo "    -> Baixe o AppImage em https://es-de.org, grave nesse caminho e rode chmod +x"
  fail_check
fi

exit "${CHECK_FAILED:-0}"
