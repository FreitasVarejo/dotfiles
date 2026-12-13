#!/bin/bash
# shellcheck shell=bash
#
# Teste manual (não é portão): instala os dotfiles do zero num container Fedora
# limpo, como usuário comum e com HOME vazio, e confere o que só uma máquina
# nova mostra. O notebook e o pi01 já têm ~/.ssh e ~/.config/systemd antes do
# primeiro stow; numa máquina limpa o stow dobraria essas pastas para dentro do
# repo (público) e chave ssh e known_hosts apareceriam no git status.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
IMAGE="registry.fedoraproject.org/fedora:44"
TAG="dotfiles-instalacao-do-zero"
PACKAGES="git stow python3 jq curl findutils which procps-ng openssh-clients"
TIMEOUT_SECS=1800

usage() {
  cat <<EOF
Uso: ./tests/instalacao-do-zero.sh [--ref REV] [--keep]

Sobe um Fedora limpo (podman ou docker), roda ./setup.sh numa CÓPIA do repo e
afirma o resultado. Sai 0 se tudo vale, 1 com a lista do que falhou, 127 sem
podman nem docker.

  (sem opção)  copia o estado atual da árvore de trabalho (versionados e novos
               não ignorados, mesmo sem commit)
  --ref REV    testa o commit REV em vez da árvore de trabalho
  --keep       não apaga a cópia temporária no fim
  -h, --help   esta ajuda

O repo vivo nunca é montado: o container só vê um clone local num diretório
temporário.
EOF
}

REF=""
KEEP=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    -h | --help) usage; exit 0 ;;
    --ref)
      [[ $# -ge 2 ]] || { usage >&2; exit 2; }
      REF="$2"
      shift 2
      ;;
    --keep) KEEP=true; shift ;;
    *) usage >&2; exit 2 ;;
  esac
done

if command -v podman &>/dev/null; then
  ENGINE=podman
elif command -v docker &>/dev/null; then
  ENGINE=docker
else
  echo "Nem podman nem docker no PATH: não há onde subir o container." >&2
  exit 127
fi

TMP_DIR="$(mktemp -d)"
# shellcheck disable=SC2329  # chamada pelo trap EXIT
cleanup() {
  [[ "$KEEP" == true ]] && { echo "Cópia mantida em $TMP_DIR"; return; }
  # O clone é do usuário do container (mesmo uid), então o rm basta.
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

CLONE="$TMP_DIR/dotfiles"
mkdir -p "$TMP_DIR/ctx"

# --- A cópia do repo ---------------------------------------------------------
git clone -q --local --no-hardlinks "$REPO_DIR" "$CLONE" || { echo "git clone falhou" >&2; exit 1; }
if [[ -n "$REF" ]]; then
  git -C "$CLONE" checkout -q "$REF" || { echo "ref '$REF' não existe" >&2; exit 1; }
else
  # Sobrepõe a árvore de trabalho (inclui o que ainda não foi commitado) e
  # commita na cópia, para o git status dela partir limpo.
  (cd "$REPO_DIR" && git ls-files -z --cached --others --exclude-standard --deduplicate |
    tar --null -T - -cf - --ignore-failed-read 2>/dev/null) | tar -xf - -C "$CLONE"
  git -C "$CLONE" add -A
  git -C "$CLONE" -c user.name=teste -c user.email=teste@example.invalid commit -q --allow-empty -m "árvore de trabalho"
fi

# --- O que roda dentro do container -----------------------------------------
cat > "$TMP_DIR/dentro.sh" <<'INNER'
#!/bin/bash
cd "$HOME/dotfiles" || exit 2
FAILS=()
ok() { echo "  ok: $1"; }
falha() { echo "  FALHOU: $1"; FAILS+=("$1"); }

echo "== primeira instalação =="
./setup.sh > "$HOME/setup1.log" 2>&1
echo "  ./setup.sh saiu com $? (log em /home/dev/setup1.log, descartado com o container)"
tail -n 5 "$HOME/setup1.log"
ls -d "$HOME"/dotfiles_backup_* 2>/dev/null | sort > "$HOME/backups1.txt"
echo "  backups da primeira rodada (esperado: só o que veio do /etc/skel):"
find "$HOME"/dotfiles_backup_* -type f 2>/dev/null | sed 's/^/    /'

echo "== afirmações =="
if [[ -d "$HOME/.ssh" && ! -L "$HOME/.ssh" ]]; then
  ok "~/.ssh é diretório real"
else
  falha "~/.ssh não é diretório real ($(readlink "$HOME/.ssh" 2>/dev/null || echo ausente))"
fi
mode=$(stat -c '%a' "$HOME/.ssh" 2>/dev/null)
[[ "$mode" == "700" ]] && ok "~/.ssh tem modo 700" || falha "~/.ssh tem modo '$mode' (esperado 700)"

if [[ -d "$HOME/.config/systemd/user" && ! -L "$HOME/.config/systemd/user" && ! -L "$HOME/.config/systemd" ]]; then
  ok "~/.config/systemd/user é diretório real"
else
  falha "~/.config/systemd/user não é diretório real (ou o pai é link)"
fi

want="$HOME/dotfiles/ssh/.ssh/config"
if [[ -L "$HOME/.ssh/config" && "$(readlink -f "$HOME/.ssh/config")" == "$want" ]]; then
  ok "~/.ssh/config é link para o arquivo do repo"
else
  falha "~/.ssh/config não é link para $want"
fi

ssh-keygen -q -t ed25519 -N '' -f "$HOME/.ssh/id_ed25519"
echo "gh.example.invalid ssh-ed25519 AAAA" >> "$HOME/.ssh/known_hosts"
suja=$(git status --porcelain | grep 'ssh/' || true)
if [[ -z "$suja" ]]; then
  ok "git status do clone não cita ssh/ depois do ssh-keygen"
else
  falha "git status do clone cita ssh/ depois do ssh-keygen: $(tr '\n' ';' <<<"$suja")"
fi

faltam=()
for f in agents/skills/*/SKILL.md; do
  nome=$(basename "$(dirname "$f")")
  [[ -L "$HOME/.claude/skills/$nome" ]] || faltam+=("$nome")
done
if [[ ${#faltam[@]} -eq 0 ]]; then
  ok "toda skill de agents/skills tem link em ~/.claude/skills"
else
  falha "skills sem link em ~/.claude/skills: ${faltam[*]}"
fi

echo "== segunda instalação =="
./setup.sh > "$HOME/setup2.log" 2>&1
echo "  ./setup.sh saiu com $?"
ls -d "$HOME"/dotfiles_backup_* 2>/dev/null | sort > "$HOME/backups2.txt"
if [[ "$(<"$HOME/backups1.txt")" == "$(<"$HOME/backups2.txt")" ]]; then
  ok "rodar ./setup.sh de novo não criou ~/dotfiles_backup_*"
else
  falha "a segunda rodada criou backup: $(comm -13 "$HOME/backups1.txt" "$HOME/backups2.txt" | tr '\n' ' ')"
fi

echo
if [[ ${#FAILS[@]} -eq 0 ]]; then
  echo "TUDO VALE"
  exit 0
fi
echo "FALHARAM ${#FAILS[@]}:"
printf '  - %s\n' "${FAILS[@]}"
exit 1
INNER
chmod 755 "$TMP_DIR/dentro.sh"

# --- A imagem ----------------------------------------------------------------
cat > "$TMP_DIR/Containerfile" <<EOF
FROM $IMAGE
ARG UID=1000
ARG GID=1000
RUN dnf -y install $PACKAGES && dnf clean all
RUN groupadd -g \$GID dev && useradd -m -u \$UID -g \$GID dev
USER dev
ENV HOME=/home/dev
WORKDIR /home/dev
EOF

echo "Construindo a imagem ($ENGINE)..."
"$ENGINE" build -q -t "$TAG" --build-arg "UID=$(id -u)" --build-arg "GID=$(id -g)" \
  -f "$TMP_DIR/Containerfile" "$TMP_DIR/ctx" >/dev/null || { echo "build da imagem falhou" >&2; exit 1; }

RUN_ARGS=(run --rm)
if [[ "$ENGINE" == podman ]]; then
  RUN_ARGS+=("--userns=keep-id:uid=$(id -u),gid=$(id -g)" -v "$CLONE:/home/dev/dotfiles:Z" -v "$TMP_DIR/dentro.sh:/dentro.sh:ro,Z")
else
  RUN_ARGS+=(-u "$(id -u):$(id -g)" -v "$CLONE:/home/dev/dotfiles" -v "$TMP_DIR/dentro.sh:/dentro.sh:ro")
fi

echo "Rodando no container..."
timeout "$TIMEOUT_SECS" "$ENGINE" "${RUN_ARGS[@]}" "$TAG" bash /dentro.sh
rc=$?
if [[ $rc -eq 0 ]]; then
  exit 0
fi
[[ $rc -eq 124 ]] && echo "Estourou o tempo (${TIMEOUT_SECS}s)." >&2
exit 1
