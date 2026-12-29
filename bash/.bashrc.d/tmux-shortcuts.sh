#!/bin/bash
# Tmux shortcuts and utilities
# Usage: t [command] [args...]
# Examples:
#   t                    - list sessions
#   t ls / t l           - list sessions (alias)
#   t a session-name     - attach to session
#   t n [session-name]   - create new session (default: name of the current directory)
#   t k session-name     - kill session
#   t kall               - kill all sessions (and the next t restores nothing)
#   t ssh session host [path] - new session, ssh into host (from ~/.ssh/config
#                                  or a file it Includes), optional cd
#   t rename old new     - rename session
#   t send cmd           - send command to active pane
#   t sp                 - split window horizontally
#   t vs                 - split window vertically
#   t sn window-name     - new window
#   t c                  - detach from session
#   t p                  - switch to previous session
#   t j                  - switch to next session

# Servidor tmux ausente: o primeiro `t` restaura o snapshot (a menos que o
# último fechamento tenha sido deliberado: `t kall`). Ver tmux/scripts/snapshot.
_t_restore_if_down() {
  local snap="$HOME/.config/tmux/scripts/snapshot"
  [[ -x "$snap" ]] || return 0
  tmux -u list-sessions &>/dev/null && return 0
  "$snap" restore
}

# Hosts do ~/.ssh/config e dos arquivos que ele traz por Include, um por linha,
# curingas inclusive. Como no ssh, Include relativo parte do ~/.ssh e aceita
# glob. Um nível só: Include dentro de arquivo incluído não é seguido. O
# completar (tmux-completion.sh) usa a mesma função.
_t_ssh_hosts() {
  local config="$HOME/.ssh/config" pattern file
  local -a files=("$config")

  while IFS= read -r pattern; do
    [[ "$pattern" == \~/* ]] && pattern="$HOME/${pattern#??}"
    [[ "$pattern" == /* ]] || pattern="$HOME/.ssh/$pattern"
    while IFS= read -r file; do
      [[ -f "$file" && -r "$file" ]] && files+=("$file")
    done < <(compgen -G "$pattern")
  done < <(awk 'tolower($1) == "include" { for (i = 2; i <= NF; i++) print $i }' "$config" 2>/dev/null)

  awk 'tolower($1) == "host" { for (i = 2; i <= NF; i++) print $i }' "${files[@]}" 2>/dev/null
}

t() {
  local cmd="${1:-}"

  case "$cmd" in
    kall|kill-all|h|help|--help|-h|k|kill|c|detach) ;;
    *) _t_restore_if_down ;;
  esac

  # No arguments: list sessions
  if [[ -z "$cmd" ]]; then
    tmux -u list-sessions 2>/dev/null || echo "No tmux sessions running"
    return $?
  fi
  
  case "$cmd" in
    # Attach to session
    a|attach)
      local session="${2:-}"
      if [[ -z "$session" ]]; then
        echo "Usage: t a <session-name>"
        return 1
      fi
      tmux -u attach-session -t "$session"
      ;;
    
    # New session
    n|new)
      local session="${2:-}"
      if [[ -z "$session" ]]; then
        # Sem nome: a sessão leva o nome do diretório atual. tmux não aceita
        # '.' nem ':' em nome de sessão, então viram '_' (ex.: .config -> _config).
        # Se já existe uma com esse nome, -A anexa a ela em vez de falhar.
        session="${PWD##*/}"
        session="${session:-root}"
        session="${session//[.:]/_}"
        tmux -u new-session -A -s "$session"
        return $?
      fi
      tmux -u new-session -s "$session"
      ;;
    
    # Kill session
    k|kill)
      local session="${2:-}"
      if [[ -z "$session" ]]; then
        echo "Usage: t k <session-name>"
        return 1
      fi
      tmux -u kill-session -t "$session" && echo "Session '$session' killed"
      ;;
    
    # New session that SSHes into a host and optionally cds into a path
    ssh)
      local session="${2:-}"
      local host="${3:-}"
      local path="${4:-}"
      if [[ -z "$session" || -z "$host" ]]; then
        echo "Usage: t ssh <session-name> <host> [path]"
        return 1
      fi
      if ! _t_ssh_hosts | grep -xF -- "$host" >/dev/null; then
        echo "Warning: host '$host' not found in ~/.ssh/config or its Includes" >&2
      fi
      if [[ -n "$path" ]]; then
        tmux -u new-session -s "$session" ssh -t "$host" "cd '$path' && exec \$SHELL -il"
      else
        tmux -u new-session -s "$session" ssh -t "$host"
      fi
      ;;

    # Kill all sessions
    kall|kill-all)
      [[ -x "$HOME/.config/tmux/scripts/snapshot" ]] && "$HOME/.config/tmux/scripts/snapshot" mark-closed
      tmux -u kill-server
      echo "All tmux sessions killed"
      ;;
    
    # List sessions (alias for default behavior)
    ls|l|list)
      tmux -u list-sessions 2>/dev/null || echo "No tmux sessions running"
      ;;
    
    # List windows in session
    lw|list-windows)
      local session="${2:--}"
      tmux -u list-windows -t "$session"
      ;;
    
    # Rename session
    rename|mv)
      local old_name="${2:-}"
      local new_name="${3:-}"
      if [[ -z "$old_name" || -z "$new_name" ]]; then
        echo "Usage: t rename <old-name> <new-name>"
        return 1
      fi
      tmux -u rename-session -t "$old_name" "$new_name" && echo "Session renamed: $old_name → $new_name"
      ;;
    
    # Split window horizontally
    sp|split)
      tmux -u split-window -h
      ;;
    
    # Split window vertically
    vs|vsplit)
      tmux -u split-window -v
      ;;
    
    # New window in current session
    sn|new-window)
      local window_name="${2:-}"
      if [[ -n "$window_name" ]]; then
        tmux -u new-window -n "$window_name"
      else
        tmux -u new-window
      fi
      ;;
    
    # Detach from session
    c|detach)
      tmux -u detach-client
      echo "Detached from session"
      ;;
    
    # Previous session
    p|prev)
      tmux -u switch-client -p
      ;;
    
    # Next session
    j|next)
      tmux -u switch-client -n
      ;;
    
    # Send command to active pane
    send)
      shift  # Remove 'send'
      tmux -u send-keys -t "$(tmux -u display-message -p '#{session_name}')" "$@" Enter
      ;;
    
    # Show help
    h|help|--help|-h)
      cat << 'EOF'
Tmux shortcuts - Quick reference

Usage: t [command] [args...]

SESSÕES:
  (no args)         List all sessions
  ls / l            List all sessions
  a <session>       Attach to session
  n [session]       Create new session (default: current directory's name)
  k <session>       Kill session
  kall              Kill all sessions
  ssh <session> <host> [path]  New session, SSH into host, cd into path
  rename <old> <new> Rename session
  p                 Switch to previous session
  j                 Switch to next session
  c                 Detach from current session

JANELAS:
  lw [session]      List windows in session
  sn [name]         Create new window (with optional name)
  sp                Split window horizontally
  vs                Split window vertically

OUTROS:
  send <cmd>        Send command to active pane
  h, help           Show this help

EXEMPLOS:
  t                       # List sessions
  t ls / t l              # List sessions
  t a dev                 # Attach to 'dev' session
  t n my-project          # Create new session 'my-project'
  t n                     # In ~/dev/foo: create (or attach to) session 'foo'
  t k old-session         # Kill 'old-session'
  t ssh pi01-work pi01 ~/projects/foo  # New session 'pi01-work', ssh pi01, cd to ~/projects/foo
  t rename dev development # Rename 'dev' to 'development'
  t sp                    # Split window horizontally
  t vs                    # Split window vertically
  t sn work               # Create new window named 'work'
  t p                     # Go to previous session
  t j                     # Go to next session
  t c                     # Detach from current session
EOF
      ;;
    
    # Fallback: pass through to tmux
    *)
      tmux -u "$@"
      ;;
  esac
}

export -f t _t_ssh_hosts
