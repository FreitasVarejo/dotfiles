# Technical writing rules

One section per rule, with the rule's name as its heading. The rule is the owner's
sentence, written after reading the lesson; whoever edits this file leaves that
sentence as it is and fills in only the other fields.

Each section's format:

```markdown
## <rule-name>

- **Rule:** <the owner's sentence>
- **Applies to:** en, pt
- **Lesson:** `~/ObsidianVault/study/computacao/google-tech-writing/<file>.md`
- **In Portuguese:** <how the rule applies in Portuguese, or "does not apply">
- **Before:** <a real passage from one of the owner's repos, quoted in its own language>
- **After:** <the same passage rewritten>
```

## acronyms

- **Rule:** The first time, write the full name and, right after it, put the acronym in parentheses; from then on you are free to use the acronym. Avoid using the acronym in the text before that declaration. Use an acronym when it appears a considerable number of times in the text.
- **Applies to:** en, pt
- **Lesson:** `~/ObsidianVault/study/computacao/google-tech-writing/1-03-one-words.md`
- **In Portuguese:** the same. An English acronym established in the field stays in English and is spelled out in English: **Terminal User Interface** (**TUI**).
- **Before:** "É um binário Rust, `freitask`, que é a CLI e a TUI, sobre o vault"
- **After:** "É um binário Rust, `freitask`, que é a **Command-Line Interface** (**CLI**) e a **Terminal User Interface** (**TUI**), sobre o vault"

## active-voice

- **Rule:** Prefer the active voice in technical documentation, because it makes clearer who the subject is, the verb and the target of the verb, demands less mental load from the reader and avoids an implicit or hidden subject.
- **Applies to:** en, pt
- **Lesson:** `~/ObsidianVault/study/computacao/google-tech-writing/1-04-one-active-voice.md`
- **In Portuguese:** the same.
- **Before:** "`CURRENT.md` é o painel diário, gerado automaticamente — não edite as seções de projeto à mão (só a seção `## Notas Avulsas` é preservada)."
- **After:** "O freitask gera o `CURRENT.md`, o painel diário, e reescreve as seções de projeto: edite à mão só a seção `## Notas Avulsas`, a única que ele preserva."

## strong-verbs

- **Rule:** Use strong verbs instead of "to be", "occur", "happen".
- **Applies to:** en, pt
- **Lesson:** `~/ObsidianVault/study/computacao/google-tech-writing/1-05-one-clear-sentences.md`
- **In Portuguese:** the weak verbs are "ser", "estar", "ocorrer" and "acontecer".
- **Before:** "a migração do `archived: true` legado não acontece hoje por comando nenhum."
- **After:** "nenhum comando migra hoje o `archived: true` legado."
