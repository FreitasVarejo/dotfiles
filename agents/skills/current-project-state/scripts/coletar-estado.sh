#!/bin/bash
# coletar-estado.sh — junta o estado de uma frente de trabalho num digest só.
#
# Lê seis fontes: o backlog do freitask, as notas do projeto no vault, o
# histórico do vaultgit, o git dos repos que carregam contrato apontando para o
# projeto, a esteira do GitHub e o host vinculado.
#
# A task em homologação cuja PR já foi mergeada vem marcada "pode arquivar": a
# regra é do `vault-arquivaveis` (`vault-arquivaveis --help`), que o coletor só
# chama. Marcar não arquiva nada.
#
# Escreve em exatamente um lugar, e só com --gravar: o registro da própria
# rodada, em projects/<projeto>/estado-<host>.md. Nunca toca em tasks/.
#
# Nada aqui é lista fixa. Que projetos existem, que repos e que host se
# vinculam a cada um e qual nota de hosts/ é esta máquina, o coletor pergunta ao
# vault-vinculos, que deriva tudo do disco; as regras estão no
# `vault-vinculos --help`.
#
# Uso:
#   coletar-estado.sh <projeto> [opções]
#   coletar-estado.sh --listar            # projetos que existem, com apelidos
#
#   --janela <dias>   janela de "o que mudou" (padrão: desde a última coleta
#                     registrada; sem registro, 14 dias)
#   --gravar          grava o registro desta rodada: num registro que existe,
#                     só `data`, `host` e `coletado-em` do frontmatter e a
#                     seção da fila mudam, e o resto volta byte a byte; sem
#                     registro, cria o modelo
#   --registro        imprime só o JSON do registro, igual ao `.registro` do
#                     --json, sem consultar as outras fontes; com --gravar,
#                     sai 2
#   --json            despeja o documento canônico
#   --sem-rede        pula GitHub e host (offline, ou quando pressa importa)
#   --host <alias>    força o alias de SSH em vez do vinculado pela tag
#
# Fonte que falha nunca derruba o coletor: ela vira uma linha em `## fontes`
# dizendo que não foi lida. "Não vi" e "não há" são respostas diferentes.
#
# Saída: 0 = coletou, 2 = erro de uso ou de ambiente.

set -euo pipefail

# Fixo, como no config.lua do freitask: trocar de vault é trocar $HOME.
VAULT="$HOME/ObsidianVault"
JANELA=14
FORMATO=texto
REDE=1
HOST_FORCADO=""
PEDIDO=""
LISTAR=0
GRAVAR=0
SO_REGISTRO=0
JANELA_EXPLICITA=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --listar) LISTAR=1 ;;
    --json) FORMATO=json ;;
    --sem-rede) REDE=0 ;;
    --gravar) GRAVAR=1 ;;
    --registro) SO_REGISTRO=1 ;;
    --janela)
      shift
      [[ ${1:-} =~ ^[0-9]+$ ]] || { echo "coletar-estado: --janela quer um número de dias" >&2; exit 2; }
      JANELA=$1
      JANELA_EXPLICITA=1
      ;;
    --host)
      shift
      HOST_FORCADO=${1:-}
      [[ -n "$HOST_FORCADO" ]] || { echo "coletar-estado: --host quer um alias" >&2; exit 2; }
      ;;
    -h | --help)
      sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    -*)
      echo "coletar-estado: opção desconhecida: $1" >&2
      exit 2
      ;;
    *)
      [[ -z "$PEDIDO" ]] || { echo "coletar-estado: só um projeto por vez" >&2; exit 2; }
      PEDIDO=$1
      ;;
  esac
  shift
done

if [[ $SO_REGISTRO -eq 1 && $GRAVAR -eq 1 ]]; then
  echo "coletar-estado: --registro só lê; não vai junto com --gravar" >&2
  exit 2
fi

command -v jq >/dev/null || { echo "coletar-estado: precisa do jq" >&2; exit 2; }
command -v vault-vinculos >/dev/null ||
  { echo "coletar-estado: precisa do vault-vinculos (o ~/dotfiles/setup.sh o põe no PATH)" >&2; exit 2; }
[[ -d "$VAULT/projects" ]] || { echo "coletar-estado: vault sem projects/ em $VAULT" >&2; exit 2; }

# --- Fontes: o que foi lido e o que não foi --------------------------------
# Num arquivo, e não num array: quase toda coleta roda dentro de `$(...)`, e
# array preenchido em subshell não volta.
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
FONTES_FILE="$TMP/fontes"
: >"$FONTES_FILE"
fonte() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >>"$FONTES_FILE"; }

# --- Projetos ---------------------------------------------------------------
# Perguntados uma vez por rodada: o resolver percorre a lista várias vezes.
PROJETOS_DO_VAULT=$(vault-vinculos projetos)
HOSTS_DO_VAULT=$(vault-vinculos hosts)
projetos() { [[ -z "$PROJETOS_DO_VAULT" ]] || printf '%s\n' "$PROJETOS_DO_VAULT"; }

# Apelidos declarados: o `aliases:` do frontmatter do MOC do projeto, que é
# onde o Obsidian já guarda apelido. Ausente na maioria — daí o fallback.
apelidos() {
  local p=$1 moc="$VAULT/projects/$1/$1.md"
  [[ -f "$moc" ]] || return 0
  awk '
    NR == 1 && $0 == "---" { fm = 1; next }
    fm && $0 == "---" { exit }
    fm && /^aliases:/ {
      sub(/^aliases:[[:space:]]*/, "")
      gsub(/[][",]/, " ")
      print
    }
  ' "$moc" | tr ' ' '\n' | grep -v '^$' || true
}

# O host do projeto: a primeira nota de hosts/ que o vault-vinculos vincula a
# ele. Sai `<nome>\t<nota>\t<ssh>`, com o ssh por último porque pode vir vazio.
host_do_projeto() {
  [[ -n "$HOSTS_DO_VAULT" ]] || return 0
  awk -F'\t' -v p="$1" '
    !achou {
      n = split($4, ps, " ")
      for (i = 1; i <= n; i++) if (ps[i] == p) achou = 1
      if (achou) print $1 "\t" $5 "\t" $3
    }
  ' <<<"$HOSTS_DO_VAULT"
}

# Prefixo comum entre duas palavras, em caracteres.
prefixo_comum() {
  local a=$1 b=$2 i=0
  while [[ $i -lt ${#a} && $i -lt ${#b} && "${a:$i:1}" == "${b:$i:1}" ]]; do i=$((i + 1)); done
  echo "$i"
}

# Resolve o que o usuário disse para o nome de pasta do vault. Cinco degraus,
# do mais literal ao mais frouxo; qualquer um que devolva mais de um candidato
# não decide — quem decide aí é quem leu a conversa.
resolver() {
  local pedido=$1 p candidatos=() t1 t2 n
  pedido=$(printf '%s' "$pedido" | tr '[:upper:]' '[:lower:]')

  # 1. nome exato da pasta
  while read -r p; do [[ "$p" == "$pedido" ]] && { echo "$p"; return 0; }; done < <(projetos)

  # 2. apelido declarado no `aliases:` do MOC
  while read -r p; do
    if apelidos "$p" | grep -qixF "$pedido"; then echo "$p"; return 0; fi
  done < <(projetos)

  # 3. nome (ou tag) de um host vinculado: "pi01" é o homelab
  while read -r p; do
    while IFS=$'\t' read -r h _; do
      [[ -n "$h" && "$h" == "$pedido" ]] && { echo "$p"; return 0; }
    done < <(host_do_projeto "$p")
  done < <(projetos)

  # 4. um token inteiro em comum: "bjju-vision" e "bjj-vision" compartilham
  #    "vision"; "ai-workflow" e "workflow-ia" compartilham "workflow"
  while read -r p; do
    for t1 in ${p//-/ }; do
      for t2 in ${pedido//-/ }; do
        [[ ${#t1} -ge 3 && "$t1" == "$t2" ]] && { candidatos+=("$p"); break 2; }
      done
    done
  done < <(projetos)
  if [[ ${#candidatos[@]} -eq 1 ]]; then echo "${candidatos[0]}"; return 0; fi

  # 5. prefixo comum de 4+ caracteres, vencedor único: "homeserver" -> "homelab"
  candidatos=()
  while read -r p; do
    n=$(prefixo_comum "$p" "$pedido")
    [[ $n -ge 4 ]] && candidatos+=("$p")
  done < <(projetos)
  if [[ ${#candidatos[@]} -eq 1 ]]; then echo "${candidatos[0]}"; return 0; fi

  return 1
}

if [[ $LISTAR -eq 1 ]]; then
  while read -r p; do
    printf '%-16s %s\n' "$p" "$(apelidos "$p" | paste -sd' ' -)"
  done < <(projetos)
  exit 0
fi

[[ -n "$PEDIDO" ]] || { echo "coletar-estado: falta o projeto (veja --listar)" >&2; exit 2; }

if ! PROJETO=$(resolver "$PEDIDO"); then
  {
    echo "coletar-estado: não sei qual projeto é \"$PEDIDO\". Os que existem:"
    projetos | sed 's/^/  /'
  } >&2
  exit 2
fi

PDIR="$VAULT/projects/$PROJETO"

# O nome desta máquina no vault nomeia o registro. O que importa é ser único
# por máquina, porque é isso que torna o conflito de Syncthing impossível.
HOST_LOCAL=$(vault-vinculos esta-maquina)
REGISTRO="$PDIR/estado-$HOST_LOCAL.md"

# --- Registro da rodada anterior --------------------------------------------
# Guarda só o que este coletor não recalcula: quando foi a última coleta, desde
# quando cada pendência está na fila, e o que a conversa decidiu. Lista de task,
# commit e ADR não entram — para isso o coletor é mais rápido e nunca erra.
secao_do_registro() {
  [[ -f "$REGISTRO" ]] || return 0
  awk -v titulo="## $1" '
    { nua = $0; sub(/[[:space:]]+$/, "", nua) }
    nua == titulo { dentro = 1; next }
    dentro && /^## / { exit }
    dentro { print }
  ' "$REGISTRO"
}

COLETADO_EM=""
if [[ -f "$REGISTRO" ]]; then
  COLETADO_EM=$(awk '
    NR == 1 && $0 == "---" { fm = 1; next }
    fm && $0 == "---" { exit }
    fm && /^coletado-em:/ { sub(/^coletado-em:[[:space:]]*/, ""); print; exit }
  ' "$REGISTRO")
fi

# O objeto do registro, montado só aqui: é o `.registro` do --json e a saída
# inteira do --registro.
registro_json() {
  jq -n \
    --argjson existe "$([[ -f "$REGISTRO" ]] && echo true || echo false)" \
    --arg caminho "${REGISTRO#"$VAULT"/}" \
    --arg coletado "$COLETADO_EM" \
    --argjson fila "$(
      secao_do_registro "Na sua fila desde" |
        sed -n 's/^- \(.*\) — visto desde \([0-9-]\{10\}\) · \([0-9]*\).*$/\1\t\2\t\3/p' |
        jq -R -s 'split("\n")|map(select(length>0))|map(split("\t"))|map({chave:.[0],desde:.[1],rodadas:(.[2]|tonumber? // 1)})'
    )" \
    --arg decidido "$(secao_do_registro "Decidido na conversa")" \
    --arg adiado "$(secao_do_registro "Adiado de propósito")" \
    --arg leitura "$(secao_do_registro "Leitura da última rodada")" \
    '{existe:$existe, caminho:$caminho, coletado_em:$coletado, fila:$fila,
      decidido:$decidido, adiado:$adiado, leitura:$leitura}'
}

if [[ $SO_REGISTRO -eq 1 ]]; then
  registro_json
  exit 0
fi

# DESDE leva a hora: data sozinha no --since o git completa com a hora atual,
# e a janela encolhe quanto mais tarde a coleta roda.
if [[ $JANELA_EXPLICITA -eq 1 ]]; then
  DESDE=$(date -d "-$JANELA days" +%Y-%m-%dT00:00:00%:z)
  JANELA_ORIGEM="--janela $JANELA dias"
elif [[ -n "$COLETADO_EM" ]]; then
  DESDE=$COLETADO_EM
  # Quanto tempo faz, em palavra: "desde 2026-09-23" sozinho parece defeito
  # quando a coleta foi hoje de manhã.
  _seg=$(( $(date +%s) - $(date -d "$COLETADO_EM" +%s 2>/dev/null || date +%s) ))
  if [[ $_seg -lt 5400 ]]; then _faz="há $(( _seg / 60 )) min"
  elif [[ $_seg -lt 172800 ]]; then _faz="há $(( _seg / 3600 ))h"
  else _faz="há $(( _seg / 86400 )) dias"; fi
  JANELA_ORIGEM="desde a última coleta, $_faz (${COLETADO_EM:0:16})"
else
  DESDE=$(date -d "-$JANELA days" +%Y-%m-%dT00:00:00%:z)
  JANELA_ORIGEM="$JANELA dias (não há registro anterior)"
fi

# --- Tasks ------------------------------------------------------------------
# O freitask é a autoridade do que existe, em que fase está e como se chama
# (`callout`, `title`, `desc`, `status_num`, `hidden` do `list --json`). O
# arquivo só é lido para o que ele não devolve: as notas (linha 4+ do bloco, o
# motivo do bloqueio) e a data do último item de `## Histórico`. O mtime do
# arquivo entra no laço abaixo: é a idade das tasks de "Algum dia", que não têm
# data no bloco.
parse_task() {
  awk '
    function limpar(s) { gsub(/^[[:space:]]+|[[:space:]]+$/, "", s); return s }
    NR == 1 && $0 == "---" { fm = 1; next }
    fm {
      if ($0 == "---") fm = 0
      next
    }
    !visto && /^> \[!/ { visto = 1; bloco = 1; next }
    bloco && /^>/ {
      corpo = limpar(substr($0, 2))
      if (corpo ~ /^\[\[/) next                       # o wikilink da linha 2
      if (!estado && !notas && corpo ~ /^_.*_$/) {    # o itálico antes das notas é o estado; o texto vem do JSON
        estado = 1
        next
      }
      if (corpo != "") notas = notas (notas ? " " : "") corpo
      next
    }
    bloco && !/^>/ { bloco = 0 }
    /^## Hist/ { hist = 1; next }
    hist && /^- [0-9]{4}-[0-9]{2}-[0-9]{2}/ { data = substr($0, 3, 10) }
    END {
      printf "%s\t%s\n", notas, data
    }
  ' "$1"
}

FASES_JSON=$(cat "$VAULT/.freitask/status.json" 2>/dev/null || echo '{}')
# Os callouts das fases que o freitask esconde por padrão ("Algum dia"). A regra
# é dele; o coletor só pergunta, para não repeti-la aqui.
OCULTAS_JSON=$(freitask statuses --json 2>/dev/null | jq -c '[.[] | select(.hidden) | .callout]' 2>/dev/null)
[[ -n "$OCULTAS_JSON" ]] || OCULTAS_JSON='[]'

tasks_json() {
  local id path
  if ! command -v freitask >/dev/null; then
    fonte freitask ausente "freitask não está no PATH — backlog não lido"
    echo '[]'
    return 0
  fi
  local bruto
  if ! bruto=$(freitask list --json --archived 2>/dev/null); then
    fonte freitask erro "freitask list --json falhou — backlog não lido"
    echo '[]'
    return 0
  fi
  fonte freitask ok "freitask list --json --archived"

  while IFS=$'\t' read -r id path; do
    [[ -n "$id" ]] || continue
    [[ -f "$path" ]] || continue
    printf '%s\t%s\t%s\n' "$id" "$(parse_task "$path")" "$(stat -c %Y "$path")"
  done < <(
    printf '%s' "$bruto" | jq -r --arg p "$PROJETO" '
      .[] | select(.project == $p) | [.id, .path] | @tsv'
  ) | jq -R -s --slurpfile lista <(printf '%s' "$bruto") --arg p "$PROJETO" '
      ($lista[0] | map(select(.project == $p)) | INDEX(.id)) as $porid
      | split("\n") | map(select(length > 0)) | map(split("\t")) | map(
          $porid[.[0]] as $t | {
            id: .[0], arquivada: ($t.archived // ""), fase: $t.status,
            callout: $t.callout, titulo: $t.title, estado: $t.desc,
            escondida: $t.hidden, notas: .[1], data: .[2], mtime: (.[3] | tonumber),
            ordem: $t.status_num
          })
    '
}

# --- Mudanças no vault ------------------------------------------------------
# O vaultgit é um log de undo local: checkpoint a cada 15 min. Serve como
# timeline do refinamento — ADR que nasceu, spec que mudou, task arquivada.
vault_json() {
  if ! command -v vaultgit >/dev/null; then
    fonte vaultgit ausente "vaultgit não está no PATH — timeline do vault não lida"
    echo '[]'
    return 0
  fi
  local bruto
  if ! bruto=$(vaultgit log --since="$DESDE" --name-status --date=short \
        --pretty=format:'C%x09%h%x09%ad' -- "projects/$PROJETO" 2>/dev/null); then
    fonte vaultgit erro "vaultgit log falhou — timeline do vault não lida"
    echo '[]'
    return 0
  fi
  fonte vaultgit ok "checkpoints desde $DESDE"
  printf '%s\n' "$bruto" | awk -F'\t' '
    $1 == "C" { sha = $2; data = $3; next }
    NF >= 2 && $1 ~ /^[AMDR]/ {
      arquivo = $NF
      genero = "outro"
      # O registro que esta própria skill escreve sai da timeline: senão toda
      # rodada reporta como novidade o arquivo que ela acabou de gravar.
      if (arquivo ~ /\/estado-[^\/]+\.md$/)   next
      if (arquivo ~ /\/decisoes\//)        genero = "adr"
      else if (arquivo ~ /\/tasks\//)      genero = "task"
      else if (arquivo ~ /\/reviews\//)    genero = "review"
      else if (arquivo ~ /\.md$/)          genero = "spec"
      printf "%s\t%s\t%s\t%s\t%s\n", data, genero, substr($1, 1, 1), arquivo, sha
    }
  ' | sort -t$'\t' -k4,4 -k1,1r | awk -F'\t' '!visto[$4]++' | sort -t$'\t' -k1,1r | jq -R -s '
      split("\n") | map(select(length > 0)) | map(split("\t")) | map({
        data: .[0], genero: .[1], acao: .[2], arquivo: .[3], commit: .[4]
      })'
}

# --- Repos ------------------------------------------------------------------
# Os clones que o vault-vinculos vincula ao projeto, com os worktrees de cada
# um juntos. Perguntados uma vez: quatro seções percorrem a lista.
REPOS_DO_PROJETO=$(vault-vinculos repos "$PROJETO" | cut -f2 | sort -u)
repos_do_projeto() { [[ -z "$REPOS_DO_PROJETO" ]] || printf '%s\n' "$REPOS_DO_PROJETO"; }

slug_github() {
  git -C "$1" remote get-url origin 2>/dev/null |
    sed -nE 's#^(git@github\.com:|https://github\.com/)##; s#\.git$##; /^[^/]+\/[^/]+$/p'
}

repos_json() {
  # A contagem sai ANTES do pipe: `n` incrementado dentro de um `while` que é
  # o começo de um pipeline morre com o subshell.
  local raiz n
  n=$(repos_do_projeto | grep -c . || true)
  if [[ $n -eq 0 ]]; then
    fonte repos vazio "nenhum repo com contrato apontando para projects/$PROJETO"
  else
    fonte repos ok "$n repo(s) — worktrees deduplicados pelo git-common-dir"
  fi
  while read -r raiz; do
    [[ -n "$raiz" ]] || continue
    local branch sujo upstream ahead behind slug
    branch=$(git -C "$raiz" rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')
    sujo=$(git -C "$raiz" status --porcelain 2>/dev/null | wc -l)
    slug=$(slug_github "$raiz")
    ahead=0; behind=0
    if upstream=$(git -C "$raiz" rev-parse --abbrev-ref '@{upstream}' 2>/dev/null); then
      read -r behind ahead < <(git -C "$raiz" rev-list --left-right --count "$upstream...HEAD" 2>/dev/null || echo "0 0")
    else
      upstream=""
    fi
    jq -n \
      --arg path "$raiz" --arg branch "$branch" --arg slug "$slug" \
      --arg upstream "$upstream" --argjson sujo "$sujo" \
      --argjson ahead "${ahead:-0}" --argjson behind "${behind:-0}" \
      --argjson worktrees "$(
        git -C "$raiz" worktree list --porcelain 2>/dev/null |
          awk '/^worktree /{p=substr($0,10)} /^branch /{b=substr($0,8); sub(/^refs\/heads\//,"",b); print p "\t" b} /^detached/{print p "\t(detached)"}' |
          jq -R -s 'split("\n")|map(select(length>0))|map(split("\t"))|map({path:.[0],branch:.[1]})'
      )" \
      --argjson sem_upstream "$(
        git -C "$raiz" for-each-ref --format='%(refname:short) %(upstream)' refs/heads 2>/dev/null |
          awk 'NF==1{print $1}' | jq -R -s 'split("\n")|map(select(length>0))'
      )" \
      --argjson commits "$(
        git -C "$raiz" log --all --no-merges --since="$DESDE" --date=short \
          --pretty=format:'%h%x09%cd%x09%an%x09%s' 2>/dev/null | awk 'NR <= 30' |
          jq -R -s 'split("\n")|map(select(length>0))|map(split("\t"))|map({sha:.[0],data:.[1],autor:.[2],assunto:.[3]})'
      )" \
      '{path:$path, branch:$branch, github:$slug, upstream:$upstream, sujo:$sujo,
        ahead:$ahead, behind:$behind, worktrees:$worktrees,
        sem_upstream:$sem_upstream, commits:$commits}'
  done < <(repos_do_projeto) | jq -s '.'
}

# --- Planos de sessão -------------------------------------------------------
# Ponteiro, não fonte: o que sobreviveu virou task, ADR ou commit. Serve para
# lembrar o que foi pensado e ainda não virou nada disso.
planos_json() {
  local dir="$HOME/.claude/plans" f
  if [[ ! -d "$dir" ]]; then
    fonte planos ausente "$dir não existe"
    echo '[]'
    return 0
  fi
  fonte planos ok "3 mais recentes que citam o projeto"
  local termos="$PROJETO"
  while read -r r; do [[ -n "$r" ]] && termos="$termos|$(basename "$r")"; done < <(repos_do_projeto)
  while IFS= read -r f; do
    grep -qiE "$termos" "$f" 2>/dev/null || continue
    printf '%s\t%s\t%s\n' \
      "$f" "$(date -r "$f" +%Y-%m-%d)" \
      "$(grep -m1 '^# ' "$f" 2>/dev/null | sed 's/^# //')"
  done < <(find "$dir" -maxdepth 1 -name '*.md' -type f -printf '%T@ %p\n' 2>/dev/null |
           sort -rn | cut -d' ' -f2-) | awk 'NR <= 3' |
    jq -R -s 'split("\n")|map(select(length>0))|map(split("\t"))|map({arquivo:.[0],data:.[1],titulo:.[2]})'
}

# --- Esperando você ---------------------------------------------------------
# A seção que responde "o que depende de mim". Quatro procedências: a esteira
# do GitHub, as notas avulsas do painel, as pendências declaradas nas specs e
# (montadas na renderização) as tasks em homologação.
gh_json() {
  local o='{"prs":[]}'
  if [[ $REDE -eq 0 ]]; then
    fonte github pulado "--sem-rede"
    echo "$o"; return 0
  fi
  if ! command -v gh >/dev/null; then
    fonte github ausente "gh não está no PATH"
    echo "$o"; return 0
  fi
  local slug prs='[]' algum=0
  while read -r raiz; do
    [[ -n "$raiz" ]] || continue
    slug=$(slug_github "$raiz") || true
    [[ -n "$slug" ]] || continue
    algum=1
    local p
    p=$(timeout 25 gh pr list --repo "$slug" --state open --limit 30 \
          --json number,title,headRefName,updatedAt,isDraft,reviewDecision,author 2>/dev/null) || p='[]'
    # Só o lote novo ganha o slug: marcar o acumulado relabelaria os PRs dos
    # repos anteriores com o do último.
    prs=$(jq -s 'add // []' <(echo "$prs") <(echo "$p" | jq --arg r "$slug" 'map(. + {repo:$r})'))
  done < <(repos_do_projeto)
  if [[ $algum -eq 0 ]]; then
    fonte github vazio "nenhum repo do projeto tem remote no GitHub"
  else
    fonte github ok "PRs abertos"
  fi
  jq -n --argjson prs "$prs" '{prs:$prs}'
}

# As tasks em homologação cuja PR da branch <id> foi mergeada: quem responde é o
# vault-arquivaveis. Sem ele, sem rede ou com falha, a lista vem vazia e a razão
# vai para `## fontes` e para `consultou`: "não vi" não é "não há".
arquivaveis_json() {
  local o bruto args=()
  o='{"consultou":false,"motivo":"","tasks":[]}'
  if ! command -v vault-arquivaveis >/dev/null; then
    fonte arquivaveis ausente "vault-arquivaveis não está no PATH (o ~/dotfiles/setup.sh o põe)"
    echo "$o" | jq -c '.motivo = "o vault-arquivaveis não está no PATH"'
    return 0
  fi
  [[ $REDE -eq 0 ]] && args+=(--sem-rede)
  if ! bruto=$(timeout 90 vault-arquivaveis "${args[@]}" "$PROJETO" 2>/dev/null) ||
    ! printf '%s' "$bruto" | jq -e '.tasks' >/dev/null 2>&1; then
    fonte arquivaveis erro "vault-arquivaveis falhou — não sei que task já pode arquivar"
    echo "$o" | jq -c '.motivo = "o vault-arquivaveis falhou"'
    return 0
  fi
  if [[ $(printf '%s' "$bruto" | jq -r '.consultou') == true ]]; then
    fonte arquivaveis ok "PRs mergeadas das tasks em homologação"
  else
    fonte arquivaveis pulado "$(printf '%s' "$bruto" | jq -r '.motivo')"
  fi
  printf '%s' "$bruto" | jq -c .
}

notas_avulsas_json() {
  local painel="$VAULT/CURRENT.md"
  if [[ ! -f "$painel" ]]; then
    fonte painel ausente "$painel não existe"
    echo '[]'; return 0
  fi
  fonte painel ok "## Notas Avulsas do CURRENT.md"
  local termos="$PROJETO"
  while read -r r; do [[ -n "$r" ]] && termos="$termos|$(basename "$r")"; done < <(repos_do_projeto)
  awk '
    /^## Notas Avulsas/ { dentro = 1; next }
    dentro && /^## / { exit }
    dentro {
      if (/^- /) { if (b != "") print b; b = substr($0, 3) }
      else if (b != "" && /^[[:space:]]+[^[:space:]]/) { sub(/^[[:space:]]+/, " "); b = b $0 }
      else if (b != "" && /^$/) { print b; b = "" }
    }
    END { if (b != "") print b }
  ' "$painel" | { grep -iE "$termos" || true; } |
    jq -R -s 'split("\n")|map(select(length>0))'
}

pendencias_json() {
  [[ -d "$PDIR" ]] || { echo '[]'; return 0; }
  { grep -rlE '^## Pend' "$PDIR" --include='*.md' 2>/dev/null || true; } |
    { grep -v '/tasks/' || true; } | sed "s|^$VAULT/||" | sort |
    jq -R -s 'split("\n")|map(select(length>0))'
}

# --- Host --------------------------------------------------------------------
# Para frente cuja realidade não está em repo nenhum: o que está no ar é o
# estado. Read-only (docker ps), BatchMode (nunca pede senha) e timeout curto.
# Os aliases de ssh são os do vault-vinculos, na ordem dele; com --host, só o
# alias dado.
host_json() {
  local nome="" nota="" ssh=""
  if [[ -n "$HOST_FORCADO" ]]; then
    nome=$HOST_FORCADO
    ssh=$HOST_FORCADO
  else
    IFS=$'\t' read -r nome nota ssh < <(host_do_projeto "$PROJETO") || true
  fi
  if [[ -z "$nome" ]]; then
    echo 'null'; return 0
  fi
  local candidatos=()
  read -ra candidatos <<<"$ssh"
  local alias=${candidatos[0]:-}
  if [[ $REDE -eq 0 ]]; then
    fonte host pulado "--sem-rede (vínculo: $nome)"
    jq -n --arg a "$alias" --arg n "$nota" '{alias:$a, nota:$n, estado:"não consultado", containers:[]}'
    return 0
  fi
  local saida="" usado=""
  local tentativa
  for tentativa in ${candidatos+"${candidatos[@]}"}; do
    if saida=$(timeout 25 ssh -o BatchMode=yes -o ConnectTimeout=5 \
        -o StrictHostKeyChecking=accept-new "$tentativa" \
        'docker ps -a --format "{{.Names}}\t{{.Status}}"' 2>/dev/null); then
      usado=$tentativa
      break
    fi
    saida=""
  done
  if [[ -z "$usado" ]]; then
    if [[ -z "$alias" ]]; then
      fonte host inacessivel "a nota de $nome não tem H1, e é dele que sai o alias de ssh"
    elif [[ ${#candidatos[@]} -eq 1 ]]; then
      fonte host inacessivel "$alias não respondeu"
    else
      fonte host inacessivel "${ssh// / e } não responderam"
    fi
    jq -n --arg a "$alias" --arg n "$nota" '{alias:$a, nota:$n, estado:"inacessível", containers:[]}'
    return 0
  fi
  fonte host ok "docker ps -a via $usado"
  jq -n --arg a "$usado" --arg n "$nota" --argjson c "$(
    printf '%s\n' "$saida" | jq -R -s 'split("\n")|map(select(length>0))|map(split("\t"))|map({nome:.[0],status:.[1]})'
  )" '{alias:$a, nota:$n, estado:"ok", containers:$c}'
}

# --- Avisos ------------------------------------------------------------------
# Resumo dos dois vigias. Nunca fatais aqui: vault-lint já é aviso por decisão
# (ADR 0009) e o doctor tem dono próprio — este coletor só repassa.
avisos_json() {
  local doctor="-" lint="-"
  if command -v freitask >/dev/null; then
    timeout 30 freitask doctor --quiet >/dev/null 2>&1 && doctor="limpo" || doctor="tem achado (rode: freitask doctor)"
  fi
  if command -v vault-lint >/dev/null; then
    timeout 30 vault-lint --quiet >/dev/null 2>&1 && lint="limpo" || lint="tem achado (rode: vault-lint)"
  fi
  jq -n --arg d "$doctor" --arg l "$lint" '{doctor:$d, vault_lint:$l}'
}

# --- Montagem ---------------------------------------------------------------
TASKS=$(tasks_json)
VAULTLOG=$(vault_json)
REPOS=$(repos_json)
PLANOS=$(planos_json)
GH=$(gh_json)
ARQUIVAVEIS=$(arquivaveis_json)
NOTAS=$(notas_avulsas_json)
PENDENCIAS=$(pendencias_json)
HOST=$(host_json)
AVISOS=$(avisos_json)

if [[ -f "$REGISTRO" ]]; then
  fonte registro ok "${REGISTRO#"$VAULT"/}"
else
  fonte registro vazio "primeira rodada nesta máquina — ${REGISTRO#"$VAULT"/} ainda não existe"
fi
REGISTRO_JSON=$(registro_json)

MOC="-"
[[ -f "$PDIR/$PROJETO.md" ]] && MOC="projects/$PROJETO/$PROJETO.md"
# find sai 1 quando decisoes/ não existe (projeto sem ADR nenhuma): com
# pipefail isso derrubaria a montagem inteira.
ADRS=$({ find "$PDIR/decisoes" -maxdepth 1 -name '*.md' -type f 2>/dev/null || true; } | wc -l)
fonte vault ok "$PDIR"

# Os blocos JSON entram por arquivo (--slurpfile), não por argv: o Linux limita
# um argumento a 128 KiB (MAX_ARG_STRLEN), e o backlog de um projeto grande
# passa disso. O slurp embrulha em array, daí o [0].
DOC=$(jq -n \
  --arg projeto "$PROJETO" --arg pedido "$PEDIDO" \
  --arg gerado "$(date '+%Y-%m-%d %H:%M')" --arg desde "$DESDE" \
  --argjson janela "$JANELA" --arg moc "$MOC" --argjson adrs "$ADRS" \
  --slurpfile fontes <(jq -R -s 'split("\n")|map(select(length>0))|map(split("\t"))|map({fonte:.[0],estado:.[1],detalhe:.[2]})' <"$FONTES_FILE") \
  --slurpfile tasks <(printf '%s' "$TASKS") --slurpfile vault <(printf '%s' "$VAULTLOG") \
  --slurpfile repos <(printf '%s' "$REPOS") --slurpfile planos <(printf '%s' "$PLANOS") \
  --slurpfile gh <(printf '%s' "$GH") --slurpfile notas <(printf '%s' "$NOTAS") \
  --slurpfile pendencias <(printf '%s' "$PENDENCIAS") --slurpfile host <(printf '%s' "$HOST") \
  --slurpfile avisos <(printf '%s' "$AVISOS") --slurpfile registro <(printf '%s' "$REGISTRO_JSON") \
  --slurpfile arquivaveis <(printf '%s' "$ARQUIVAVEIS") \
  --arg janela_origem "$JANELA_ORIGEM" \
  '$fontes[0] as $fontes | $tasks[0] as $tasks | $vault[0] as $vault
  | $repos[0] as $repos | $planos[0] as $planos | $gh[0] as $gh
  | $notas[0] as $notas | $pendencias[0] as $pendencias | $host[0] as $host
  | $avisos[0] as $avisos | $registro[0] as $registro | $arquivaveis[0] as $arquivaveis
  | {projeto:$projeto, pedido:$pedido, gerado_em:$gerado, janela_dias:$janela,
    desde:$desde, moc:$moc, adrs:$adrs, fontes:$fontes, tasks:$tasks,
    mudancas_vault:$vault, repos:$repos, planos:$planos,
    esperando: ($gh + {notas_avulsas:$notas, pendencias:$pendencias, arquivaveis:$arquivaveis}),
    host:$host, avisos:$avisos, registro:$registro,
    janela_origem:$janela_origem}')

# --- Gravação do registro ---------------------------------------------------
# O frontmatter que o coletor escreve num arquivo que não tem um.
frontmatter_do_modelo() {
  printf -- '---\ntipo: registro\nstatus: vigente\n'
  printf 'data: %s\nhost: %s\ncoletado-em: %s\n' "$1" "$HOST_LOCAL" "$2"
  printf 'origem: "skill current-project-state"\n---\n'
}

# O registro que já existe, com a parte da máquina trocada, na saída padrão. A
# parte da máquina é `data`, `host` e `coletado-em` de primeiro nível no
# frontmatter e o corpo da seção da fila, até o próximo `## ` ou o fim; o resto
# sai byte a byte, por isso LC_ALL=C e o fim de arquivo conferido à parte.
registro_reescrito() {
  local quebra=1
  [[ -z $(tail -c1 "$REGISTRO") ]] || quebra=0
  LC_ALL=C HOJE=$1 AGORA=$2 ESTA_MAQUINA=$HOST_LOCAL CORPO=$3 MODELO_FM=$(frontmatter_do_modelo "$1" "$2") \
    awk -v titulo="## Na sua fila desde" -v quebra="$quebra" '
    function sai(l) { if (saiu) printf "\n"; printf "%s", l; saiu = 1 }
    function fila_nova() { sai(titulo); sai(ENVIRON["CORPO"]) }
    { linha[NR] = $0; sub(/[[:space:]]+$/, ""); nua[NR] = $0 }
    END {
      n = split("data host coletado-em", chave, " ")
      valor["data"] = ENVIRON["HOJE"]
      valor["host"] = ENVIRON["ESTA_MAQUINA"]
      valor["coletado-em"] = ENVIRON["AGORA"]

      # Sem o `---` que fecha, o `---` da primeira linha não é frontmatter.
      if (nua[1] == "---")
        for (i = 2; i <= NR && !fm; i++) if (nua[i] == "---") fm = i
      for (i = fm + 1; i <= NR; i++) {
        if (!fila && nua[i] == titulo) fila = i
        if (!secao && linha[i] ~ /^## /) secao = i
      }

      if (!fm) { sai(ENVIRON["MODELO_FM"]); sai("") }
      for (i = 1; i <= NR; i++) {
        if (i < fm) {
          for (k = 1; k <= n; k++)
            if (index(linha[i], chave[k] ":") == 1) {
              linha[i] = chave[k] ": " valor[chave[k]]
              tem[chave[k]] = 1
            }
        } else if (i == fm) {
          for (k = 1; k <= n; k++) if (!tem[chave[k]]) sai(chave[k] ": " valor[chave[k]])
        }
        # Registro sem a fila a ganha antes da primeira seção, como no modelo.
        if (!fila && i == secao) { fila_nova(); sai("") }
        sai(linha[i])
        if (i == fila) {
          sai(ENVIRON["CORPO"])
          while (i < NR && linha[i + 1] !~ /^## /) i++
          # As linhas em branco do fim separam a seção da seguinte: ficam.
          for (b = i; b > fila && nua[b] == ""; b--);
          while (b < i) sai(linha[++b])
        }
      }
      if (!fila && !secao) { sai(""); fila_nova() }
      if (quebra) printf "\n"
    }
  ' "$REGISTRO"
}

# O único caminho de escrita deste script. Num registro que existe, muda só a
# parte da máquina (ver `registro_reescrito`): o que alguém escreveu, em seção
# conhecida ou não, volta como estava. Sem registro, cria o modelo.
gravar_registro() {
  local hoje agora fila corpo tmp
  hoje=$(date +%Y-%m-%d)
  agora=$(date --iso-8601=seconds)

  # Item que já estava mantém a data de entrada e ganha uma rodada; item novo
  # entra com hoje. Item que saiu da pendência some — MAS só se a fonte dele
  # foi lida de verdade: com --sem-rede, PR fica como estava, senão
  # a primeira rodada offline apagaria o histórico inteiro.
  fila=$(printf '%s' "$DOC" | jq -r --arg hoje "$hoje" '
    . as $r
    | ( [ $r.esperando.prs[]    | "PR #\(.number)" ]
      + [ $r.tasks[] | select(.arquivada == "" and .callout == "question") | "task `\(.id)`" ]
      ) as $agora
    | ( $r.registro.fila | map({key: .chave, value: .}) | from_entries ) as $antes
    | ( [ $r.fontes[] | select(.fonte == "github"   and .estado == "ok") ] | length > 0 ) as $gh_ok
    | ( [ $r.fontes[] | select(.fonte == "freitask" and .estado == "ok") ] | length > 0 ) as $ft_ok
    | ( $agora | map( . as $k | {
          chave: $k,
          desde: ($antes[$k].desde // $hoje),
          rodadas: (($antes[$k].rodadas // 0) + 1)
        }) ) as $novos
    | ( $r.registro.fila
        | map(select([.chave] | inside($agora) | not))
        | map(select(if (.chave | startswith("task")) then ($ft_ok | not) else ($gh_ok | not) end))
      ) as $preservados
    | ($novos + $preservados) | sort_by(.desde)
    | .[] | "- \(.chave) — visto desde \(.desde) · \(.rodadas) rodada\(if .rodadas == 1 then "" else "s" end)"')

  corpo=$(
    cat <<'TXT'
<!-- gerado pelo coletor: não edite à mão. A data é quando ESTE registro
     passou a ver o item, não quando ele nasceu; a idade real do item vem
     da linha atualizado que o coletor traz viva. -->
TXT
    printf '%s\n' "${fila:-- nada esperando você}"
  )

  # Temporário na MESMA pasta: `mv` só é atômico dentro do mesmo sistema de
  # arquivos, e escrita pela metade num vault sincronizado é o que não pode.
  tmp=$(mktemp "$PDIR/.estado-XXXXXX")
  if [[ -f "$REGISTRO" ]]; then
    registro_reescrito "$hoje" "$agora" "$corpo" >"$tmp"
  else
    {
      frontmatter_do_modelo "$hoje" "$agora"
      printf '\n# Estado de %s — registro da skill\n\n' "$PROJETO"
      cat <<'TXT'
**Isto não é spec, e não é cópia do backlog.** Task, commit, ADR e PR vivem no
coletor, que os recalcula em segundos; aqui fica só o que ele não sabe derivar.
Quando este registro divergir do coletor, quem está errado é ele.

Task é citada entre crases, nunca como wikilink: ao arquivar, o `freitask`
reescreve os wikilinks de task do vault inteiro, inclusive no `estado-` da outra
máquina, e este arquivo é só desta (ADR 0032 do workflow-ia).
TXT
      printf '\n## Na sua fila desde\n%s\n' "$corpo"
      printf '\n## Decidido na conversa\n'
      printf '\n## Adiado de propósito\n'
      printf '\n## Leitura da última rodada\n'
    } >"$tmp"
  fi
  mv -f "$tmp" "$REGISTRO"
  echo "coletar-estado: registro gravado em ${REGISTRO#"$VAULT"/}" >&2
}

[[ $GRAVAR -eq 1 ]] && gravar_registro

if [[ $FORMATO == json ]]; then
  printf '%s\n' "$DOC"
  exit 0
fi

# --- Renderização -----------------------------------------------------------
# Fases da mais adiantada para a menos: o que está pronto e o que trava vêm
# antes do que nem começou. Seção vazia imprime "—" em vez de sumir: o agente
# precisa distinguir "olhei e não tem" de "não olhei".
printf '%s' "$DOC" | jq -r --argjson fases "$FASES_JSON" --argjson ocultas "$OCULTAS_JSON" '
  def col(n): (. + "                                        ")[0:n];
  def bloco(l): if (l | length) == 0 then "  —" else (l | join("\n")) end;
  # prosa do registro vem verbatim do arquivo: indenta para não quebrar a
  # leitura do relatório, e some quando só tem espaço em branco.
  def prosa: if (gsub("\\s"; "")) == "" then "    —"
             else (split("\n") | map(select(length > 0)) | map("    " + .) | join("\n")) end;
  def bloco(l; aviso): if (l | length) == 0 then "  — \(aviso)" else (l | join("\n")) end;
  def linha_task:
    "  - \(.id)  ·  \(.titulo)"
    + (if .estado  != "" then "\n      estado: \(.estado)" else "" end)
    + (if .notas   != "" then "\n      notas: \(.notas[0:280])" else "" end);

  . as $r |

  "# estado: \($r.projeto)" + (if $r.pedido != $r.projeto then "   (pedido: \"\($r.pedido)\")" else "" end),
  "gerado em \($r.gerado_em) · janela: \($r.janela_origem) — mudanças desde \($r.desde[0:16] | sub("T"; " "))",
  "vault: projects/\($r.projeto)/ · MOC: \($r.moc) · \($r.adrs) ADR(s) em decisoes/",
  "",

  "## fontes",
  bloco([ $r.fontes[] | "  \(.estado|col(14))\(.fonte|col(12))\(.detalhe)" ]),
  "",

  "## registro da rodada anterior",
  ( if $r.registro.existe | not then "  — primeira rodada nesta máquina; nada gravado ainda (\($r.registro.caminho))"
    else
      "  \($r.registro.caminho) · coletado em \($r.registro.coletado_em)"
      + "\n\n  na sua fila desde:\n"
      + bloco([ $r.registro.fila[] | "    \(.chave|col(26))desde \(.desde) · \(.rodadas) rodada\(if .rodadas == 1 then "" else "s" end)" ])
      + "\n\n  decidido na conversa:\n" + ($r.registro.decidido | prosa)
      + "\n\n  adiado de propósito:\n"  + ($r.registro.adiado   | prosa)
      + "\n\n  leitura da última rodada:\n" + ($r.registro.leitura | prosa)
    end ),
  "",

  "## tasks por fase",
  ( [ $r.tasks[] | select(.arquivada == "") ] ) as $ativas |
  ( ( $fases | to_entries
      | map(select(.value.callout != "done" and (.value.callout | IN($ocultas[]) | not)))
      | sort_by(.key|tonumber) | reverse )[]
    | .value.title as $titulo | .value.callout as $callout
    | ( [ $ativas[] | select(.callout == $callout) ] ) as $g
    | "### \($titulo) (\($callout)) — \($g|length)"
      + (if $callout == "question" then "   <- é isto que espera homologação sua" else "" end)
      + "\n" + bloco([ $g[] | linha_task ])
  ),
  # As fases que o freitask esconde ("Algum dia") não entram na lista corrida:
  # só a contagem e as mais antigas, pela última edição do arquivo, para a
  # prateleira não virar destino padrão da captura e ainda assim ser lembrada.
  ( ( $fases | to_entries
      | map(select(.value.callout | IN($ocultas[])))
      | sort_by(.key|tonumber) )[]
    | .value.title as $titulo | .value.callout as $callout
    | ( [ $ativas[] | select(.callout == $callout) ] | sort_by(.mtime) ) as $g
    | "### \($titulo) (\($callout)) — \($g|length)"
      + (if ($g|length) > 5 then "   (as 5 mais antigas, pela última edição)" else "" end)
      + "\n" + bloco([ $g[0:5][]
          | "  - \(.id)  ·  \(.titulo)  ·  mexida pela última vez em \(.mtime | strflocaltime("%d/%m/%Y"))" ])
  ),
  "",
  ( [ $r.tasks[] | select(.arquivada != "" and .data >= $r.desde[0:10]) ]
    | sort_by(.data) | reverse ) as $arq |
  "### Arquivadas na janela — \($arq|length)",
  bloco([ $arq[] | "  - \(.data)  \(.arquivada|col(9))\(.id)  ·  \(.titulo)"
                   + (if .estado != "" then "\n      estado: \(.estado)" else "" end) ]),
  "",

  "## mudanças na janela",
  "### vault (checkpoints do vaultgit)",
  ( $r.mudancas_vault | group_by(.genero) | map("\(.[0].genero): \(length)") | join("   ") | "  " + . ),
  bloco([ $r.mudancas_vault[0:40][] | "  \(.data)  \(.genero|col(8))\(.acao)  \(.arquivo|sub("^projects/[^/]+/";""))" ]),
  ( if ($r.mudancas_vault|length) > 40 then "  … mais \(($r.mudancas_vault|length) - 40) arquivo(s) — use --janela menor para afunilar" else empty end),
  "",
  "### repos",
  bloco([ $r.repos[] |
    "  \(.path)"
    + (if .github != "" then "  ·  \(.github)" else "" end)
    + "\n      branch: \(.branch)"
    + (if .upstream != "" then " (upstream \(.upstream): \(.ahead) à frente, \(.behind) atrás)" else " (sem upstream — trabalho não publicado)" end)
    + (if .sujo > 0 then "\n      árvore suja: \(.sujo) caminho(s)" else "" end)
    + (if (.sem_upstream|length) > 0 then "\n      branches locais sem upstream: \(.sem_upstream | join(", "))" else "" end)
    + (if (.worktrees|length) > 1 then "\n      worktrees (\(.worktrees|length)): " + ([.worktrees[] | "\(.branch)"] | join(", ")) else "" end)
    + "\n      commits na janela: \(.commits|length)"
    + (if (.commits|length) >= 30 then " (teto de 30 — pode haver mais)" else "" end)
    + (if (.commits|length) > 0 then "\n" + ([ .commits[] | "        \(.sha)  \(.data)  \(.assunto)" ] | join("\n")) else "" end)
  ]),
  "",
  "### planos de sessão (ponteiro, não fonte)",
  bloco([ $r.planos[] | "  \(.data)  \(.arquivo)\n      \(.titulo)" ]),
  "",

  "## esperando você",
  ( [ $r.fontes[] | select(.fonte == "github") | select(.estado != "ok") | "(github \(.estado): \(.detalhe))" ] | .[0] // "" ) as $semgh |
  "### PRs abertos",
  bloco([ $r.esperando.prs[] |
    "  #\(.number)  \(.repo)  \(.headRefName)"
    + (if .isDraft then "  [rascunho]" else "" end)
    + (if (.reviewDecision // "") != "" then "  [\(.reviewDecision)]" else "  [sem review]" end)
    + "\n      \(.title)"
    + "\n      atualizado \(.updatedAt[0:10]) por \(.author.login // "?")" ]; $semgh),
  "### tasks em homologação",
  ( $r.esperando.arquivaveis as $arq
    | ( [ $ativas[] | select(.callout == "question") ] ) as $homologando
    | ( if $arq.consultou | not then
          (if ($homologando|length) > 0 then ["  (arquivar: não consultei — \($arq.motivo))"] else [] end)
        else [] end ) as $aviso
    | $aviso + [ $homologando[] | . as $t
        | ( [ $arq.tasks[] | select(.id == $t.id) ] | .[0] ) as $a
        | "  - \($t.id)  ·  \($t.titulo)"
          + ( if $a.estado == "pode-arquivar" then
                "\n      pode arquivar: " + ( [ $a.prs[] | "#\(.numero)" ] as $n
                  | if ($n|length) == 1 then "PR \($n[0]) mergeada" else "PRs \($n | join(", ")) mergeadas" end )
              elif $a.estado == "gh-falhou" then "\n      não consultei a PR (gh falhou em \($a.repos | join(", ")))"
              else "" end ) ]
    | bloco(.) ),
  "### notas avulsas do painel que citam o projeto",
  bloco([ $r.esperando.notas_avulsas[] | "  - \(.[0:400])" ]),
  "### notas de spec com seção de pendências",
  bloco([ $r.esperando.pendencias[0:15][] | "  \(.)" ]),
  ( if ($r.esperando.pendencias|length) > 15 then "  … e mais \(($r.esperando.pendencias|length) - 15)" else empty end),
  "",

  "## host",
  ( if $r.host == null then "  — nenhum host vinculado (nenhuma nota em hosts/ tem a tag \($r.projeto))"
    else
      "  \($r.host.alias)  ·  \($r.host.estado)" + (if $r.host.nota != "" then "  ·  \($r.host.nota | sub("^.*/ObsidianVault/";""))" else "" end)
      + (if ($r.host.containers|length) > 0 then
          "\n      no ar: \([$r.host.containers[]|select(.status|test("^Up"))]|length)"
          + "   fora: \([$r.host.containers[]|select(.status|test("^Up")|not)]|length)"
          + "\n      fora do ar:\n"
          + (bloco([ $r.host.containers[] | select(.status|test("^Up")|not) | "        \(.nome|col(30))\(.status)" ]))
        else "" end)
    end ),
  "",

  "## avisos",
  "  freitask doctor: \($r.avisos.doctor)",
  "  vault-lint:      \($r.avisos.vault_lint)"
'
