#!/bin/bash
# shellcheck shell=bash
# Checks READ-ONLY do pacote 'vault': repositório de checkpoints, timer, clone
# do freitask e o binário, e integridade dos dados (via `freitask doctor`).

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=../../lib/common.sh
. "$DOTFILES_DIR/lib/common.sh"

VAULT_GIT_DIR="$HOME/.local/state/obsidian-vault.git"
VAULT_WORK_TREE="$HOME/ObsidianVault"

log_info "--- Vault do Obsidian ---"

# ~/.config/systemd (ou a pasta user) dobrado pelo stow: os links que o
# `systemctl --user enable` grava cairiam dentro do repo, que é PÚBLICO.
for systemd_dir in "$HOME/.config/systemd" "$HOME/.config/systemd/user"; do
  if [[ -L "$systemd_dir" && "$(readlink -f "$systemd_dir" 2>/dev/null)" == "$DOTFILES_DIR"/* ]]; then
    log_error "$systemd_dir é link para dentro do repo (o stow dobrou a pasta)."
    echo "    -> Mova o conteúdo para fora, rode 'rm $systemd_dir' e 'mkdir -p $systemd_dir',"
    echo "       devolva o conteúdo e rode ./setup.sh de novo."
    fail_check
  fi
done

# O vault principal é obrigatório: sem ele o check falha. 1-3 e 5-6 seguem
# puladas, porque não há o que checar e o `freitask doctor` CRIARIA o vault (um
# esqueleto que o Syncthing trataria como conflito ao chegar). Os binários no
# PATH e os vaults extras (7) continuam valendo, então uma máquina só com o
# enter-hackathon falha aqui, mas ainda é checada.
HAS_VAULT=true
if [[ ! -d "$VAULT_WORK_TREE" ]]; then
  HAS_VAULT=false
  log_missing "Vault principal não encontrado em $VAULT_WORK_TREE"
  echo "    -> Máquina pessoal: ele chega pelo Syncthing (aceite a pasta do vault)"
  echo "    -> Trabalho: crie a pasta com mkdir ~/ObsidianVault"
  fail_check
fi

# 1. Repo de checkpoints -----------------------------------------------------
if [[ "$HAS_VAULT" == false ]]; then
  :
elif [[ -d "$VAULT_GIT_DIR" ]]; then
  n=$(git --git-dir="$VAULT_GIT_DIR" rev-list --count HEAD 2>/dev/null || echo 0)
  log_success "Repo de checkpoints: $n commit(s)"

  # Um repo que parou de receber checkpoints é pior que não ter repo: dá
  # sensação de rede de proteção sem existir.
  last=$(git --git-dir="$VAULT_GIT_DIR" log -1 --format=%ct 2>/dev/null || echo 0)
  if [[ "$last" != "0" ]]; then
    age=$((($(date +%s) - last) / 3600))
    if ((age > 48)); then
      log_warn "Último checkpoint há ${age}h — o timer está rodando?"
    else
      log_success "Último checkpoint há ${age}h"
    fi
  fi
else
  log_missing "Repo de checkpoints ausente ($VAULT_GIT_DIR)"
  echo "    -> Criar: ~/dotfiles/setup.sh"
  fail_check
fi

# 2. Timer -------------------------------------------------------------------
if [[ "$HAS_VAULT" == false ]]; then
  :
elif command -v systemctl &>/dev/null && systemctl --user show-environment &>/dev/null; then
  if systemctl --user is-enabled vault-checkpoint.timer &>/dev/null; then
    log_success "vault-checkpoint.timer habilitado"
  else
    log_missing "vault-checkpoint.timer não habilitado"
    echo "    -> Ativar: systemctl --user enable --now vault-checkpoint.timer"
    fail_check
  fi
else
  log_optional "systemd de usuário indisponível; timer não verificado."
fi

# 3. Versionamento do Syncthing ----------------------------------------------
# Não é obrigatório (o repo de checkpoints já cobre undo), mas vale saber que
# não existe: sem os dois, um arquivo sobrescrito pelo celular some sem rastro
# até o próximo checkpoint.
ST_CONFIG="$HOME/.local/state/syncthing/config.xml"
[[ -f "$ST_CONFIG" ]] || ST_CONFIG="$HOME/.config/syncthing/config.xml"
if [[ "$HAS_VAULT" == true && -f "$ST_CONFIG" ]] && ! grep -q '<versioning>[^<]*<type>' "$ST_CONFIG" 2>/dev/null; then
  log_optional "Syncthing sem versionamento na pasta do vault (undo depende só dos checkpoints)."
fi

# 4. Clone do freitask e a TUI ---------------------------------------------
# O clone é o motor da CLI: sem ele `freitask` não roda, então é falha. A TUI
# (`freitask` sem argumentos) é conveniência, e a falta dela é só aviso.
FREITASK_REPO="${FREITASK_REPO:-$HOME/dev/freitask.nvim}"
# freitask_vs_origin — compara o clone com o origin por `ls-remote`, e não por
# `fetch`: o check é somente leitura e o fetch grava em .git. Imprime uma
# palavra: em-dia | atras | sem-upstream | sem-rede. Nunca é motivo de falha.
freitask_vs_origin() {
  local branch remote ref remote_sha
  branch=$(git -C "$FREITASK_REPO" symbolic-ref --short -q HEAD) || { echo sem-upstream; return; }
  remote=$(git -C "$FREITASK_REPO" config "branch.$branch.remote") || { echo sem-upstream; return; }
  ref=$(git -C "$FREITASK_REPO" config "branch.$branch.merge") || { echo sem-upstream; return; }
  remote_sha=$(GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=5" \
    timeout 10 git -C "$FREITASK_REPO" ls-remote "$remote" "$ref" 2>/dev/null | cut -f1)
  [[ -n "$remote_sha" ]] || { echo sem-rede; return; }
  # À frente do origin (o SHA dele é ancestral do HEAD) também é "em dia".
  if git -C "$FREITASK_REPO" merge-base --is-ancestor "$remote_sha" HEAD 2>/dev/null; then
    echo em-dia
  else
    echo atras
  fi
}

if [[ -f "$FREITASK_REPO/Cargo.toml" ]]; then
  log_success "freitask encontrado: $FREITASK_REPO"
  if command -v git &>/dev/null && git -C "$FREITASK_REPO" rev-parse --git-dir &>/dev/null; then
    case "$(freitask_vs_origin)" in
      em-dia) log_success "freitask em dia com o origin" ;;
      atras)
        log_warn "freitask atrás do origin"
        echo "    -> ~/dotfiles/setup.sh puxa o clone"
        ;;
      sem-upstream) log_optional "freitask: clone sem upstream (atualização não conferida)." ;;
      sem-rede) log_optional "freitask: origin inalcançável (atualização não conferida)." ;;
    esac
  fi
else
  log_missing "freitask não encontrado em $FREITASK_REPO"
  echo "    -> setup.sh clona de git@github.com:FreitasVarejo/freitask.nvim.git"
  echo "    -> Clone noutro lugar? Exporte FREITASK_REPO em ~/.bashrc.local"
  fail_check
fi
FREITASK_BIN="${CARGO_HOME:-$HOME/.cargo}/bin/freitask"
if [[ -x "$FREITASK_BIN" ]]; then
  log_success "freitask (binário Rust) instalado: $FREITASK_BIN"
else
  log_missing "freitask: binário não instalado em $FREITASK_BIN"
  echo "    -> ~/dotfiles/setup.sh"
  fail_check
fi
FREITASK_RUST_NEED=$(sed -n 's/^rust-version *= *"\([^"]*\)".*/\1/p' "$FREITASK_REPO/Cargo.toml" 2>/dev/null | head -n1)
if [[ -n "$FREITASK_RUST_NEED" ]] && command -v cargo &>/dev/null; then
  FREITASK_CARGO_HAVE=$(cargo --version 2>/dev/null | awk '{print $2}')
  if [[ -n "$FREITASK_CARGO_HAVE" && "$(printf '%s\n%s\n' "$FREITASK_RUST_NEED" "$FREITASK_CARGO_HAVE" | sort -V | head -n1)" != "$FREITASK_RUST_NEED" ]]; then
    log_warn "cargo $FREITASK_CARGO_HAVE do PATH é mais velho que o rust-version $FREITASK_RUST_NEED do freitask"
    echo "    -> ~/dotfiles/setup.sh instala o rustup e atualiza a toolchain"
  fi
fi

# 5. Integridade dos dados do freitask ---------------------------------------
# O doctor FALHA, ao contrário do vault-lint (ADR 0009): achado `error`
# pendente é fail_check, `warn` é aviso. O nível vem do --json; achado já
# reparado (`fixed`) não conta para nenhum dos dois.
if command -v freitask &>/dev/null && [[ "$HAS_VAULT" == false ]]; then
  log_success "freitask encontrado: $(command -v freitask) (doctor pulado: sem vault principal)"
elif command -v freitask &>/dev/null && [[ ! -d "$VAULT_WORK_TREE/.freitask" ]]; then
  # Vault que não é do freitask (o do trabalho): o `doctor` o criaria, com
  # .freitask/ e projects/. `list --json` prova a CLI sem escrever nada.
  if freitask list --json >/dev/null 2>&1; then
    log_success "freitask funciona (doctor pulado: $VAULT_WORK_TREE não tem .freitask/)"
  else
    log_error "freitask list --json falhou"
    echo "    -> Detalhes: freitask list --json"
    fail_check
  fi
elif command -v freitask &>/dev/null; then
  if ! command -v jq &>/dev/null; then
    # Sem jq não dá para separar erro de aviso: degrada para aviso, como antes.
    if freitask doctor --quiet; then
      log_success "freitask doctor: vault consistente"
    else
      log_warn "freitask doctor encontrou inconsistências (sem jq, erro e aviso não se distinguem)"
      echo "    -> Detalhes: freitask doctor"
      echo "    -> Para o healthcheck distinguir: $PM_INSTALL jq"
    fi
  else
    doctor_json=$(freitask doctor --json 2>/dev/null)
    n_err=$(jq '[.findings[] | select(.level == "error" and (.fixed | not))] | length' <<<"$doctor_json" 2>/dev/null)
    n_warn=$(jq '[.findings[] | select(.level != "error" and (.fixed | not))] | length' <<<"$doctor_json" 2>/dev/null)
    if [[ -z "$n_err" || -z "$n_warn" ]]; then
      log_error "freitask doctor não devolveu JSON legível"
      echo "    -> Detalhes: freitask doctor"
      fail_check
    elif ((n_err > 0)); then
      log_error "freitask doctor: $n_err erro(s) e $n_warn aviso(s)"
      jq -r '.findings[] | select(.level == "error" and (.fixed | not)) | "    -> \(.kind): \(.path)"' <<<"$doctor_json"
      echo "    -> Erro não é reparado pelo --fix: resolva à mão (freitask doctor mostra o motivo)"
      fail_check
    elif ((n_warn > 0)); then
      log_warn "freitask doctor: $n_warn aviso(s)"
      echo "    -> Detalhes: freitask doctor"
      echo "    -> Reparar o que for automático: freitask doctor --fix"
    else
      log_success "freitask doctor: vault consistente"
    fi
  fi
else
  log_missing "CLI 'freitask' não encontrada no PATH"
  echo "    -> Aplicar os dotfiles: ~/dotfiles/setup.sh"
  echo "    -> A CLI também precisa do clone do freitask (ver acima)."
  fail_check
fi

# 6. Contrato do vault (vault-lint) ------------------------------------------
# Sempre AVISO, nunca fail_check: ponteiro morto e ADR desatualizado não
# impedem ninguém de trabalhar, e um healthcheck vermelho por isso ensina a
# ignorar o vermelho. A decisão é a ADR 0009 em
# projects/workflow-ia/decisoes/supersedidas/.
if command -v vault-lint &>/dev/null && [[ "$HAS_VAULT" == false ]]; then
  log_success "vault-lint encontrado: $(command -v vault-lint) (lint pulado: sem vault principal)"
elif command -v vault-lint &>/dev/null; then
  vault-lint --quiet 2>/dev/null
  case $? in
    0) log_success "vault-lint: contrato em dia" ;;
    1)
      log_warn "vault-lint encontrou contrato desatualizado"
      echo "    -> Detalhes: vault-lint"
      ;;
    *)
      log_warn "vault-lint não rodou"
      echo "    -> O porquê: vault-lint"
      ;;
  esac
else
  log_optional "vault-lint não encontrado no PATH (rode ~/dotfiles/setup.sh)."
fi

# 5b. bookorbit-organize -------------------------------------------------------
# Ferramenta manual (roda depois de um lote de livros), então tudo aqui é aviso:
# sem ela ou sem uma dependência, só o organizador de gênero/série fica de fora.
if command -v bookorbit-organize &>/dev/null; then
  log_success "bookorbit-organize encontrado: $(command -v bookorbit-organize)"
  check_cmd jq "$PM_INSTALL jq" optional
  check_cmd curl "$PM_INSTALL curl" optional
  check_cmd ssh "$PM_INSTALL openssh-clients" optional
else
  log_optional "bookorbit-organize não encontrado no PATH (rode ~/dotfiles/setup.sh)."
fi

# 5b'. livros-enviar -----------------------------------------------------------
# Manual também (manda uma pasta de livros para a Book Dock): sem rsync ou ssh,
# só o envio fica de fora, então é aviso.
if command -v livros-enviar &>/dev/null; then
  log_success "livros-enviar encontrado: $(command -v livros-enviar)"
  check_cmd rsync "$PM_INSTALL rsync" optional
  check_cmd ssh "$PM_INSTALL openssh-clients" optional
else
  log_optional "livros-enviar não encontrado no PATH (rode ~/dotfiles/setup.sh)."
fi

# 5c. livro-para-md ------------------------------------------------------------
# Também manual (converte um livro de study/ uma vez): sem pandoc, só a
# conversão fica de fora, então é aviso.
if command -v livro-para-md &>/dev/null; then
  log_success "livro-para-md encontrado: $(command -v livro-para-md)"
  check_cmd pandoc "$PM_INSTALL pandoc" optional
else
  log_optional "livro-para-md não encontrado no PATH (rode ~/dotfiles/setup.sh)."
fi

# 5d. bookorbit-regularizar ----------------------------------------------------
# Roda no pi01, sozinha, por timer que o dono liga à mão: tudo aqui é aviso, só
# a padronização dos metadados fica de fora. Sem pdftotext o PDF segue só pelo
# nome do arquivo.
if command -v bookorbit-regularizar &>/dev/null; then
  log_success "bookorbit-regularizar encontrado: $(command -v bookorbit-regularizar)"
  check_cmd claude "instale o Claude Code (npm i -g @anthropic-ai/claude-code)" optional
  check_cmd python3 "$PM_INSTALL python3" optional
  check_cmd jq "$PM_INSTALL jq" optional
  check_cmd pdftotext "$PM_INSTALL poppler-utils" optional
  BOOKORBIT_KEY="${BOOKORBIT_API_KEY_FILE:-$HOME/.config/bookorbit/api-key}"
  if [[ -f "$BOOKORBIT_KEY" ]]; then
    key_mode=$(stat -c '%a' "$BOOKORBIT_KEY" 2>/dev/null || echo "")
    if [[ "$key_mode" == "600" || "$key_mode" == "400" ]]; then
      log_success "Chave de API do BookOrbit com permissão $key_mode"
    else
      log_optional "Chave de API do BookOrbit com permissão ${key_mode:-?} (use: chmod 600 $BOOKORBIT_KEY)"
    fi
  else
    log_optional "Chave de API do BookOrbit ausente ($BOOKORBIT_KEY): sem ela o --apply recusa; o dry-run roda."
  fi
  if [[ -L "$HOME/.config/bookorbit" ]]; then
    log_optional "$HOME/.config/bookorbit é link para o repo (stow dobrou o diretório): a chave de API cairia dentro dele (o .gitignore cobre; ou aponte BOOKORBIT_API_KEY_FILE para fora)."
  fi
else
  log_optional "bookorbit-regularizar não encontrado no PATH (rode ~/dotfiles/setup.sh)."
fi

# 5e. bookorbit-para-vault -----------------------------------------------------
# Roda no pi01, por timer que o dono liga à mão (depois de aprovar a tabela de
# ligação): tudo aqui é aviso, só o espelho dos livros em study/ fica de fora. A
# chave é a de LEITURA, gravada pelo plugin bookorbit-leitura do `chaves`; sem
# ela o dry-run roda e o --apply recusa.
if command -v bookorbit-para-vault &>/dev/null; then
  log_success "bookorbit-para-vault encontrado: $(command -v bookorbit-para-vault)"
  check_cmd python3 "$PM_INSTALL python3" optional
  check_cmd pandoc "$PM_INSTALL pandoc" optional
  check_cmd pdftotext "$PM_INSTALL poppler-utils" optional
  check_cmd livro-para-md "rode ~/dotfiles/setup.sh" optional
  BOOKORBIT_READ_KEY="${BOOKORBIT_LEITURA_KEY_FILE:-$HOME/.config/claude/bookorbit-leitura-api-key}"
  if [[ -f "$BOOKORBIT_READ_KEY" ]]; then
    read_key_mode=$(stat -c '%a' "$BOOKORBIT_READ_KEY" 2>/dev/null || echo "")
    if [[ "$read_key_mode" == "600" || "$read_key_mode" == "400" ]]; then
      log_success "Chave de leitura do BookOrbit com permissão $read_key_mode"
    else
      log_optional "Chave de leitura do BookOrbit com permissão ${read_key_mode:-?} (use: chmod 600 $BOOKORBIT_READ_KEY)"
    fi
  else
    log_optional "Chave de leitura do BookOrbit ausente ($BOOKORBIT_READ_KEY): sem ela o --apply recusa; o dry-run roda (pi01: chaves bookorbit-leitura)."
  fi
else
  log_optional "bookorbit-para-vault não encontrado no PATH (rode ~/dotfiles/setup.sh)."
fi

# 7. Vaults extras -----------------------------------------------------------
for env_file in "$HOME"/.config/vault-checkpoint/*.env; do
  [[ -f "$env_file" ]] || continue
  name=$(basename "$env_file" .env)
  VAULT_GIT_DIR="" VAULT_WORK_TREE=""
  # shellcheck disable=SC1090
  . "$env_file"
  [[ -n "$VAULT_WORK_TREE" && -d "$VAULT_WORK_TREE" ]] || continue
  if [[ -d "$VAULT_GIT_DIR" ]]; then
    log_success "Vault '$name': repo com $(git --git-dir="$VAULT_GIT_DIR" rev-list --count HEAD 2>/dev/null || echo 0) checkpoint(s)"
  else
    log_missing "Vault '$name': repo de checkpoints ausente ($VAULT_GIT_DIR)"
    fail_check
  fi
  if systemctl --user is-enabled "vault-checkpoint@$name.timer" &>/dev/null; then
    log_success "vault-checkpoint@$name.timer habilitado"
  else
    log_missing "vault-checkpoint@$name.timer não habilitado"
    fail_check
  fi
done

# 8. Segredos e configuração do obsidian-mcp --------------------------------
# Só na máquina que roda a stack: sem o .env dela o verificador sai 3, e aqui
# fica em silêncio (ADR 0002). Achado é fail_check, ao contrário do vault-lint
# (6): lá é ponteiro morto, aqui é exposição real da vault.
# Uma rodada por stack: a do dono e as de convidados, cada uma na sua pasta
# obsidian-mcp*/ (o nome da pasta é o nome do container).
for MCP_ENV in "$HOME"/docker/personal/obsidian-mcp*/.env; do
  [[ -f "$MCP_ENV" ]] || continue
  MCP_STACK=$(basename "$(dirname "$MCP_ENV")")
  MCP_RC=0
  MCP_OUT=$(OBSIDIAN_MCP_ENV="$MCP_ENV" "$DOTFILES_DIR/vault/.local/bin/vault-mcp-check" 2>&1) || MCP_RC=$?
  case "$MCP_RC" in
    0) log_success "vault-mcp-check: segredos e configuração do $MCP_STACK em dia" ;;
    3) ;;
    *)
      log_error "vault-mcp-check: a stack do $MCP_STACK tem achado"
      sed -n 's/^  /    -> /p' <<<"$MCP_OUT"
      echo "    -> Detalhes: OBSIDIAN_MCP_ENV=$MCP_ENV vault-mcp-check"
      fail_check
      ;;
  esac
done

exit "${CHECK_FAILED:-0}"
