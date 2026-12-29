"""Os hooks dos settings do `.claude/` de um projeto confiado, no protocolo de hooks do Claude Code. O mesmo comando
declarado mais de uma vez para um evento roda uma vez, como lá, com o maior dos tempos dele.

O `adaptador.py` carrega este módulo quando o pedido traz `"projeto": {"raiz", "hooks"}`. Cada hook `command`
recebe no stdin o mesmo JSON das travas, com `CLAUDE_PROJECT_DIR` no ambiente, e responde como no Claude Code:

- código 2: recusa (`PreToolUse`, `UserPromptSubmit`), pede mais um passo (`Stop`) ou devolve ao modelo o que
  veio no stderr (`PostToolUse`, `PostToolUseFailure`);
- código 0 com JSON: `permissionDecision`, `decision: block`, `additionalContext` e `systemMessage`;
- código 0 com texto, no `UserPromptSubmit` e no `SessionStart`: o texto vira contexto;
- outro código, comando que não roda ou tempo estourado: nada (a trava que falha não barra).

A resposta usa as formas do miolo (`barra`, `pergunta`, `bloqueia`, `aviso`), mais `contexto`, o texto a
entregar ao modelo. Hooks `prompt`, `agent` e `http` não rodam.
"""

import json
import os
import re
import shlex
import subprocess

EXACT = re.compile(r"^[A-Za-z0-9_ ,|-]*$")
NO_MATCHER = ("Stop", "UserPromptSubmit")
MAX_OUTPUT = 10_000
REASON = "recusado por um hook do projeto"


def matches(matcher, subject):
    """O matcher do Claude Code: nome ou lista de nomes casa inteiro; o resto é expressão regular solta."""
    if matcher in (None, "", "*"):
        return True
    if not isinstance(matcher, str):
        return False
    if EXACT.match(matcher):
        return subject in [part.strip() for part in re.split(r"[|,]", matcher)]
    try:
        return re.search(matcher, subject or "") is not None
    except re.error:
        return False


def commands(spec, event, subject):
    """(comando, timeout) de cada hook de `event` que casa com `subject`, na ordem do arquivo."""
    groups = spec.get(event)
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict):
            continue
        if event not in NO_MATCHER and not matches(group.get("matcher"), subject):
            continue
        hooks = group.get("hooks")
        for hook in hooks if isinstance(hooks, list) else []:
            if not isinstance(hook, dict) or hook.get("type") != "command" or not isinstance(hook.get("command"), str):
                continue
            command, args = hook["command"], hook.get("args")
            if isinstance(args, list):
                command = shlex.join([command] + [str(arg) for arg in args])
            timeout = hook.get("timeout")
            if not isinstance(timeout, (int, float)) or timeout <= 0:
                timeout = 30 if event == "UserPromptSubmit" else 600
            yield command, timeout


def dispatch(miolo, event, session, calls, spec, root, extra):
    """Roda os hooks de `event` para cada (tool_name, tool_input, cwd) de `calls` e junta as respostas."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=root)
    questions, blocks, context, notices = [], [], [], []

    def answer(body):
        if notices:
            body["aviso"] = "\n\n".join(dict.fromkeys(notices))
        if context:
            body["contexto"] = "\n\n".join(dict.fromkeys(context))[:MAX_OUTPUT]
        return body

    for tool_name, tool_input, cwd in calls:
        payload = {"session_id": session, "hook_event_name": event, "cwd": cwd, "permission_mode": "default"}
        payload.update(extra)
        if tool_name:
            payload.update(tool_name=tool_name, tool_input=tool_input)
        unique = {}
        for command, timeout in commands(spec, event, tool_name or extra.get("source") or ""):
            unique[command] = max(timeout, unique.get(command, 0))
        for command, timeout in unique.items():
            try:
                code, out, err = miolo.execute(command, timeout, payload, env)
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
            if code == 2:
                reason = err.strip()[:MAX_OUTPUT] or REASON
                if event in ("PreToolUse", "UserPromptSubmit"):
                    return answer({"barra": reason})
                {"Stop": blocks, "SessionStart": notices}.get(event, context).append(reason)
                continue
            if code != 0 or not out.strip():
                continue
            try:
                data = json.loads(out)
            except ValueError:
                data = None
            if not isinstance(data, dict):
                if event in ("UserPromptSubmit", "SessionStart"):
                    context.append(out.strip())
                continue
            if data.get("systemMessage"):
                notices.append(str(data["systemMessage"]))
            specific = data.get("hookSpecificOutput")
            specific = specific if isinstance(specific, dict) else {}
            if event == "PreToolUse":
                decision = specific.get("permissionDecision")
                reason = str(specific.get("permissionDecisionReason") or data.get("reason") or REASON)
                if decision == "deny" or data.get("decision") == "block":
                    return answer({"barra": reason})
                if decision == "ask":
                    questions.append(reason)
            elif data.get("decision") == "block":
                reason = str(data.get("reason") or REASON)
                if event == "UserPromptSubmit":
                    return answer({"barra": reason})
                (blocks if event == "Stop" else context).append(reason)
            if specific.get("additionalContext"):
                context.append(str(specific["additionalContext"]))
    body = {}
    if questions:
        body["pergunta"] = "\n\n".join(dict.fromkeys(questions))
    if blocks:
        body["bloqueia"] = "\n\n".join(blocks)
    return answer(body)
