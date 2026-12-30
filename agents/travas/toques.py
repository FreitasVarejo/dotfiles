"""O dono dos toques, o que cada sessão mudou (não é uma trava: não entra no travas.json).

Os toques ficam em `$XDG_RUNTIME_DIR/claude-travas/`, e este arquivo é quem lê e grava o formato deles,
para as travas e a skill `fechar` não terem cada uma a sua leitura. Carregam: `verificacao-no-stop` e
`doctor-no-stop`, ao lado dele, e o `pendencias` da `fechar`, que o acha a partir do próprio `realpath`.
Cada um por caminho (SourceFileLoader) e nunca por `import`: o `python3 -I` com que o hook roda tira a
pasta do script do `sys.path`.

Três formatos, todos por sessão (o id passa por `safe`):

- `verif-<sessão>-<hash da raiz>`, uma lista por repo: a raiz na primeira linha, `# toques v2` na
  segunda e depois um caminho relativo à raiz por linha, em ordem. Regravada inteira (tmp + replace),
  sob o `lock-<sessão>`. Quem grava é a `verificacao-no-stop`. Repo que não optou (sem
  `docs/agents/verificacao.md`) fica só com a raiz. Arquivo sem a segunda linha é do formato antigo
  (antes da ADR 0037) e vale como lista vazia.
- `declarados-<sessão>-<hash da raiz>`: uma linha `<time_ns>\t<caminho relativo à raiz>` por Edit ou
  Write em repo que optou, em append. Nunca se apara: "declarou alguma vez" sobrevive ao commit. Quem
  grava é a `verificacao-no-stop`, e é o que separa as sessões no mesmo repo (`declared_by_others`).
- `toques-vault-<sessão>`: uma linha `arquivo <caminho no vault>` ou `task <id>` por coisa escrita no
  vault. Só cresce, em append, e quem lê tira a repetição. Quem grava é a `doctor-no-stop`.

A pasta guarda também o que é de uma trava só (a foto `prebash-` e o marcador `vault-`): desses, daqui
sai apenas o caminho (`runtime_file`).
"""

import fcntl
import hashlib
import os
import re
import subprocess
import tempfile
import time

ADAPTER = os.path.join("docs", "agents", "verificacao.md")
# Segunda linha da lista.
LIST_TAG = "# toques v2"


def runtime_dir():
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return os.path.join(base, "claude-travas")


def safe(value):
    return re.sub(r"[^A-Za-z0-9_-]", "_", value)


def runtime_file(prefix, session_id, *parts):
    """`<prefix>-<sessão>[-<parte>...]` na pasta dos toques."""
    return os.path.join(runtime_dir(), "-".join([prefix] + [safe(v) for v in (session_id, *parts)]))


def session_files(prefix, session_id):
    """Os arquivos `<prefix>-<sessão>-*`, em ordem de nome."""
    start = "%s-%s-" % (prefix, safe(session_id))
    try:
        names = os.listdir(runtime_dir())
    except OSError:
        return []
    return [os.path.join(runtime_dir(), n) for n in sorted(names) if n.startswith(start)]


def git(root, *args):
    return subprocess.run(["git", "-C", root, *args], capture_output=True)


def repo_root(path):
    """Raiz do repo que contém `path` (que pode ainda não existir), ou None."""
    path = os.path.realpath(os.path.expanduser(path))
    while path and not os.path.isdir(path):
        path = os.path.dirname(path)
    if not path:
        return None
    r = git(path, "rev-parse", "--show-toplevel")
    return r.stdout.decode().strip() if r.returncode == 0 else None


def opted_in(root):
    return bool(root) and os.path.isfile(os.path.join(root, ADAPTER))


def status(root, timeout=None):
    """`XY caminho`, em bytes, de cada arquivo que difere do HEAD, rastreado ou não; None se o git falha.

    Com -z o caminho vem cru (sem aspas nem escape octal), e com --untracked-files=all a pasta nova sai
    arquivo por arquivo. `--no-optional-locks` impede o status de regravar o índice e disputar o
    index.lock com o `git add` de outra sessão: a trava o roda duas vezes por Bash. Com `timeout`, o
    `TimeoutExpired` sobe para quem chamou.
    """
    r = subprocess.run(["git", "-C", root, "--no-optional-locks", "status", "--porcelain=v1", "-z",
                        "--no-renames", "--untracked-files=all"], capture_output=True, timeout=timeout)
    if r.returncode != 0:
        return None
    return [e for e in r.stdout.split(b"\0") if len(e) > 3]


def dirty(root):
    """Os caminhos do `status`, relativos à raiz; None se o git falha."""
    entries = status(root)
    return None if entries is None else {os.fsdecode(e[3:]) for e in entries}


def root_key(root):
    return hashlib.sha1(root.encode()).hexdigest()[:16]


def list_path(session_id, root):
    return runtime_file("verif", session_id, root_key(root))


def list_lines(path):
    """As linhas como foram gravadas: aparar o texto comeria o espaço do fim de um nome de arquivo."""
    try:
        # surrogateescape: a lista guarda nome de arquivo, que pode não ser UTF-8.
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            return fh.read().split("\n")
    except OSError:
        return [""]


def read_list(path):
    """`(raiz, caminhos)` de uma lista; arquivo ilegível é `("", set())`."""
    lines = list_lines(path)
    rels = {l for l in lines[2:] if l} if lines[1:2] == [LIST_TAG] else set()
    return lines[0].strip(), rels


def write_list(path, root, rels):
    tmp = os.path.join(os.path.dirname(path), "tmp-" + os.path.basename(path))
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as fh:
        fh.write("\n".join([root, LIST_TAG] + sorted(rels)) + "\n")
    os.replace(tmp, path)


class session_lock:
    """Chamadas paralelas da mesma sessão mexem na mesma lista."""

    def __init__(self, session_id):
        self.path = runtime_file("lock", session_id)

    def __enter__(self):
        os.makedirs(runtime_dir(), exist_ok=True)
        self.fh = open(self.path, "a")
        fcntl.flock(self.fh, fcntl.LOCK_EX)

    def __exit__(self, *exc):
        self.fh.close()


def add(session_id, root, rels):
    """Junta `rels` à lista da sessão no repo `root`."""
    rels = {r for r in rels if r and r not in (".", os.pardir) and not r.startswith(os.pardir + os.sep)}
    if not rels:
        return
    path = list_path(session_id, root)
    with session_lock(session_id):
        tagged = list_lines(path)[:2] == [root, LIST_TAG]
        have = read_list(path)[1] if tagged else set()
        if not tagged or not rels <= have:
            write_list(path, root, have | rels)


def note_root(session_id, root):
    """Repo que não optou: a lista fica só com a raiz, que é o que a `fechar` lê."""
    path = list_path(session_id, root)
    with session_lock(session_id):
        if list_lines(path)[:2] != [root, LIST_TAG]:
            write_list(path, root, set())


def discard(session_id, root, listed, still):
    """Tira da lista o que estava em `listed`, lido antes, e saiu do sujo (`still` é o que ficou). O que
    entrou na lista depois daquela leitura continua."""
    path = list_path(session_id, root)
    with session_lock(session_id):
        write_list(path, root, still | (read_list(path)[1] - listed))


def session_lists(session_id):
    """`(raiz, caminhos)` de cada lista da sessão, lida na hora em que se chega nela."""
    if not session_id:
        return
    for path in session_files("verif", session_id):
        root, rels = read_list(path)
        if root:
            yield root, rels


def touched_files(session_id, root, lists=None):
    """De quem é o arquivo sujo: os caminhos desta sessão em `root`, ou None quando não dá para saber (sem
    id de sessão, ou repo que não optou, cuja lista guarda só a raiz). `lists`: o `dict` de
    `session_lists`, para quem já o leu."""
    if not session_id or not opted_in(root):
        return None
    if lists is None:
        lists = dict(session_lists(session_id))
    return lists.get(root, set())


def declarations_path(session_id, root):
    return runtime_file("declarados", session_id, root_key(root))


def declare(session_id, root, rel):
    """Anota que a sessão disse, por Edit ou Write, que vai escrever `rel`."""
    os.makedirs(runtime_dir(), exist_ok=True)
    # Uma escrita só, em modo append: chamadas paralelas não se misturam.
    with open(declarations_path(session_id, root), "a", encoding="utf-8", errors="surrogateescape") as fh:
        fh.write("%d\t%s\n" % (time.time_ns(), rel))


def read_declarations(path):
    """`(time_ns, caminho)` de cada declaração; arquivo ilegível ou linha torta não declara nada."""
    for line in list_lines(path):
        when, tab, rel = line.partition("\t")
        if tab and when.isdigit():
            yield int(when), rel


def declared_by_others(session_id, root, since):
    """`{caminho: hora da última declaração}` do que, em `root`, um Bash desta sessão começado em `since`
    (time_ns) não leva: o que outra declarou dali em diante e ainda está na lista dela. O que esta declarou
    alguma vez não sai."""
    start, end = "declarados-", "-" + root_key(root)
    try:
        names = os.listdir(runtime_dir())
    except OSError:
        return {}
    theirs = {}
    for name in names:
        if not (name.startswith(start) and name.endswith(end)):
            continue
        other = name[len(start):-len(end)]
        if other == safe(session_id):
            continue
        recent = [(when, rel) for when, rel in read_declarations(os.path.join(runtime_dir(), name)) if when >= since]
        listed = read_list(list_path(other, root))[1] if recent else set()
        for when, rel in recent:
            if rel in listed:
                theirs[rel] = max(when, theirs.get(rel, 0))
    mine = {rel for _, rel in read_declarations(declarations_path(session_id, root))}
    return {rel: when for rel, when in theirs.items() if rel not in mine}


def add_vault_toques(session_id, lines):
    os.makedirs(runtime_dir(), exist_ok=True)
    # Uma escrita só, em modo append: chamadas paralelas não se misturam.
    with open(runtime_file("toques-vault", session_id), "a", encoding="utf-8") as fh:
        fh.write("".join(l + "\n" for l in lines))


def vault_toques(session_id):
    """Linhas `arquivo <rel>` e `task <id>` do que a sessão escreveu, sem repetição; None sem sessão."""
    if not session_id:
        return None
    try:
        with open(runtime_file("toques-vault", session_id), encoding="utf-8") as fh:
            return list(dict.fromkeys(l.strip() for l in fh if l.strip()))
    except OSError:
        return []
