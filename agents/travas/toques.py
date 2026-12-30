"""O dono dos toques, o que cada sessão mudou (não é uma trava: não entra no travas.json).

Os toques ficam em `$XDG_RUNTIME_DIR/claude-travas/`, e este arquivo é quem lê e grava o formato deles,
para as travas e a skill `fechar` não terem cada uma a sua leitura. Carregam: `verificacao-no-stop` e
`doctor-no-stop`, ao lado dele, e o `pendencias` da `fechar`, que o acha a partir do próprio `realpath`.
Cada um por caminho (SourceFileLoader) e nunca por `import`: o `python3 -I` com que o hook roda tira a
pasta do script do `sys.path`.

Os formatos, todos por sessão (o id passa por `safe`):

- `verif-<sessão>-<hash da raiz>`, uma lista por repo: a raiz na primeira linha, `# toques v2` na
  segunda e depois um caminho relativo à raiz por linha, em ordem. Regravada inteira (tmp + replace),
  sob o `lock-<sessão>`. Quem grava é a `verificacao-no-stop`. Repo que não optou (sem
  `docs/agents/verificacao.md`) fica só com a raiz. Arquivo sem a segunda linha é do formato antigo
  (antes da ADR 0037) e vale como lista vazia.
- `declarados-<sessão>-<hash da raiz>`: uma linha `<time_ns>\t<caminho relativo à raiz>` por Edit ou
  Write em repo que optou, em append. Nunca se apara: "declarou alguma vez" sobrevive ao commit. Quem
  grava é a `verificacao-no-stop`, e é o que separa as sessões no mesmo repo (`declared_by_others`).
- `cedidos-<sessão>-<hash da raiz>`: no formato da lista, o que um Bash desta sujou e outra declarou. Fica
  com a outra enquanto ela ainda terá um Stop, o que se lê de novo a cada vez (`unanswered`), de dois
  arquivos dela: `processo-<sessão>`, com `<pid> <início>` do processo que declarou por último, e
  `encerrou-<sessão>`, com o time_ns do último Stop que a deixou parar. Na dúvida, o arquivo é das duas.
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
SHELLS = {"sh", "bash", "dash", "zsh", "fish"}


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
    return lists.get(root, set()) | unanswered(session_id, root)


def declarations_path(session_id, root):
    return runtime_file("declarados", session_id, root_key(root))


def declare(session_id, root, rel):
    """Anota que a sessão disse, por Edit ou Write, que vai escrever `rel`."""
    os.makedirs(runtime_dir(), exist_ok=True)
    # Uma escrita só, em modo append: chamadas paralelas não se misturam.
    with open(declarations_path(session_id, root), "a", encoding="utf-8", errors="surrogateescape") as fh:
        fh.write("%d\t%s\n" % (time.time_ns(), rel))
    process, path = owner_process(), runtime_file("processo", session_id)
    if list_lines(path)[0] != process:
        put(path, process)


def read_declarations(path):
    """`(time_ns, caminho)` de cada declaração; arquivo ilegível ou linha torta não declara nada."""
    for line in list_lines(path):
        when, tab, rel = line.partition("\t")
        if tab and when.isdigit():
            yield int(when), rel


def owner_process():
    """`<pid> <início>` do processo da conversa que chamou o hook: o primeiro acima deste que não é shell nem o
    `adaptador.py` do OpenCode e do pi, que acabam com a chamada. O início separa o processo de outro que herde o
    pid. "" sem `/proc`."""
    pid = os.getppid()
    while pid > 1:
        name, parent, started = process_stat(pid)
        if not started:
            return ""
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as fh:
                adapter = any(os.path.basename(word) == b"adaptador.py" for word in fh.read().split(b"\0"))
        except OSError:
            return ""
        if name not in SHELLS and not adapter:
            return "%d %s" % (pid, started)
        pid = parent
    return ""


def process_stat(pid):
    """`(nome, pid do pai, início)` de um processo; o início é "" quando ele não existe ou já acabou (zumbi)."""
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return "", 0, ""
    # O nome vem entre parênteses e pode ter espaço e parêntese.
    fields = text[text.rindex(")") + 2:].split()
    return text[text.index("(") + 1:text.rindex(")")], int(fields[1]), "" if fields[0] in "ZX" else fields[19]


def put(path, text):
    """Grava inteiro: quem lê ao mesmo tempo vê o antigo ou o novo."""
    tmp = os.path.join(os.path.dirname(path), "tmp-%d-%s" % (os.getpid(), os.path.basename(path)))
    with open(tmp, "w") as fh:
        fh.write(text)
    os.replace(tmp, path)


def ended(session_id):
    """Anota que a conversa encerrou o turno: pelo que declarou até aqui, ela não terá outro Stop."""
    if session_files("declarados", session_id):
        put(runtime_file("encerrou", session_id), str(time.time_ns()))


def will_stop_since(session_id):
    """A hora (time_ns) a partir da qual o que a conversa declarou ainda terá um Stop dela: a do último turno
    encerrado, ou 0. None se o processo dela morreu, ou se não dá para saber."""
    pid, _, started = list_lines(runtime_file("processo", session_id))[0].partition(" ")
    if not pid.isdigit() or not started or process_stat(int(pid))[2] != started:
        return None
    when = list_lines(runtime_file("encerrou", session_id))[0]
    return int(when) if when.isdigit() else 0


def others_declared(session_id, root):
    """`(sessão, {caminho: hora da última declaração})` de cada outra conversa, só com o que ainda está na lista
    dela em `root`."""
    start, end = "declarados-", "-" + root_key(root)
    try:
        names = os.listdir(runtime_dir())
    except OSError:
        return
    for name in names:
        other = name[len(start):-len(end)]
        if not (name.startswith(start) and name.endswith(end)) or other == safe(session_id):
            continue
        listed = read_list(list_path(other, root))[1]
        last = {}
        for when, rel in read_declarations(os.path.join(runtime_dir(), name)):
            if rel in listed:
                last[rel] = max(when, last.get(rel, 0))
        yield other, last


def declared_by_others(session_id, root, since):
    """Os caminhos de `root` que outra conversa declarou de `since` (time_ns) em diante e que ainda estão na lista
    dela. O que esta declarou alguma vez não entra."""
    theirs = {rel for _, last in others_declared(session_id, root) for rel, when in last.items() if when >= since}
    return theirs - {rel for _, rel in read_declarations(declarations_path(session_id, root))}


def ceded_path(session_id, root):
    return runtime_file("cedidos", session_id, root_key(root))


def cede(session_id, root, rels):
    """Deixa com a outra conversa o que um Bash desta sujou e ela declarou, enquanto ela responder por ele."""
    if rels:
        path = ceded_path(session_id, root)
        with session_lock(session_id):
            write_list(path, root, read_list(path)[1] | rels)


def trim_ceded(session_id, root, still):
    """Tira dos cedidos o que saiu do sujo (`still` é o que ficou)."""
    path = ceded_path(session_id, root)
    with session_lock(session_id):
        rels = read_list(path)[1]
        if rels - still:
            write_list(path, root, rels & still)


def ceded_roots(session_id):
    return [root for root, rels in map(read_list, session_files("cedidos", session_id)) if root and rels]


def unanswered(session_id, root):
    """O que esta cedeu em `root` e nenhuma outra conversa ainda vai cobrar: volta a ser desta."""
    rels = read_list(ceded_path(session_id, root))[1]
    if not rels:
        return rels
    for other, last in others_declared(session_id, root):
        since = will_stop_since(other)
        if since is not None:
            rels -= {rel for rel, when in last.items() if when > since}
    return rels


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
