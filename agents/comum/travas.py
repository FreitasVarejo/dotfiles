"""O miolo das travas fora do Claude Code: despacha chamadas, já no formato de hook dele, pelo
`agents/travas/travas.json` e junta o que as travas respondem.

Comum aos harnesses: cada um traduz o evento dele e decide o que fazer com a resposta (o do OpenCode é
`agents/opencode/plugins/travas/adaptador.py`). Carregue por caminho (SourceFileLoader) e nunca por `import`:
o `python3 -I` tira a pasta do script do `sys.path`.

`dispatch` devolve uma destas respostas:

  {"barra": "<motivo>"}     (`PreToolUse`: uma trava recusou a ferramenta)
  {"pergunta": "<motivo>"}  (`PreToolUse`: nenhuma recusou e uma pede a aprovação do dono)
  {"bloqueia": "<motivo>"}  (`Stop`: uma trava pede mais um turno)
  {}                        (nada a dizer)

E junta a qualquer uma delas, quando um hook diz `systemMessage`, a chave "aviso": é para o dono, não para o
modelo.

O que cada evento dispara sai do `travas.json`, o mesmo arquivo que o setup registra no Claude Code. O hook
recebe o JSON que o Claude Code lhe daria (`session_id`, `tool_name`, `tool_input`, `cwd`, `tool_use_id`,
`stop_hook_active`) e o que o harness passar em `extra` (o `prompt` do `UserPromptSubmit`); nenhuma trava lê o
resto.

Falha de uma trava (timeout, saída que não é JSON, comando que sumiu) nunca vira recusa, pergunta nem
bloqueio: a trava de que ninguém sente falta é a que não segurou (ADR 0027).
"""

import json
import os
import re
import signal
import subprocess

TRAVAS_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "travas"))
DEFAULT_TIMEOUT = 30


def load_spec(travas_dir=TRAVAS_DIR):
    """O `travas.json`, com ${TRAVAS_DIR} no caminho da pasta; {} quando falta ou não é JSON."""
    try:
        with open(os.path.join(travas_dir, "travas.json"), encoding="utf-8") as fh:
            spec = json.loads(fh.read().replace("${TRAVAS_DIR}", travas_dir))
    except (OSError, ValueError):
        return {}
    return spec if isinstance(spec, dict) else {}


def hooks_for(spec, event, tool_name, travas_dir):
    """(comando, timeout) de cada hook de `event` cujo matcher casa com `tool_name`, na ordem do arquivo."""
    found = []
    groups = spec.get(event)
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict):
            continue
        matcher = group.get("matcher") or ""
        try:
            if matcher not in ("", "*") and not re.fullmatch(matcher, tool_name or ""):
                continue
        except (re.error, TypeError):  # o grupo torto não derruba os outros
            continue
        hooks = group.get("hooks")
        for hook in hooks if isinstance(hooks, list) else []:
            if isinstance(hook, dict) and hook.get("type") == "command" and hook.get("command"):
                found.append((hook["command"], hook.get("timeout") or DEFAULT_TIMEOUT))
    return found


def execute(command, timeout, payload, env):
    """(código de saída, stdout, stderr) do comando de um hook. Estourado o tempo, o grupo de processos dele é
    morto: matar só o shell deixaria um filho segurando o pipe, e a leitura esperaria por ele."""
    cwd = payload.get("cwd")
    with subprocess.Popen(command, shell=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, env=env, cwd=cwd if cwd and os.path.isdir(cwd) else None,
                          start_new_session=True) as proc:
        try:
            out, err = proc.communicate(json.dumps(payload), timeout=timeout)
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            raise
        return proc.returncode, out, err


def run_hook(command, payload, env):
    """A saída JSON do hook; None se ele falhou, estourou o tempo ou não disse JSON."""
    try:
        code, stdout, _ = execute(command[0], command[1], payload, env)
        out = json.loads(stdout) if code == 0 and stdout.strip() else None
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None
    return out if isinstance(out, dict) else None


def dispatch(event, session, calls, spec=None, travas_dir=TRAVAS_DIR, call_id="", stop_active=False, extra=None):
    """Roda os hooks de `event` para cada (tool_name, tool_input, cwd) de `calls` e junta as respostas.

    `event` é o nome do evento do Claude Code. No `Stop`, que não tem ferramenta, `tool_name` é None.
    Uma recusa encerra na hora, mesmo com pergunta antes dela; motivos repetidos entram uma vez.
    """
    spec = load_spec(travas_dir) if spec is None else spec
    env = dict(os.environ)
    reasons, questions, notices = [], [], []

    def answer(body):
        return dict(body, aviso="\n\n".join(dict.fromkeys(notices))) if notices else body

    for tool_name, tool_input, cwd in calls:
        payload = {"session_id": session, "hook_event_name": event, "cwd": cwd}
        if tool_name:
            payload.update(tool_name=tool_name, tool_input=tool_input, tool_use_id=call_id)
        else:
            payload["stop_hook_active"] = stop_active
        payload.update(extra or {})
        for command in hooks_for(spec, event, tool_name, travas_dir):
            out = run_hook(command, payload, env)
            if not out:
                continue
            if out.get("systemMessage"):
                notices.append(str(out["systemMessage"]))
            if event == "PreToolUse":
                decision = out.get("hookSpecificOutput")
                decision = decision if isinstance(decision, dict) else {}
                if decision.get("permissionDecision") == "deny":
                    return answer({"barra": str(decision.get("permissionDecisionReason") or "recusado por uma trava")})
                if decision.get("permissionDecision") == "ask":
                    questions.append(str(decision.get("permissionDecisionReason") or "uma trava pede a aprovação do dono"))
            elif event == "Stop" and out.get("decision") == "block":
                reasons.append(str(out.get("reason") or "uma trava pede mais um passo antes de encerrar"))
    if questions:
        return answer({"pergunta": "\n\n".join(dict.fromkeys(questions))})
    return answer({"bloqueia": "\n\n".join(reasons)} if reasons else {})
