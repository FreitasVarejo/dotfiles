# Instruções só do pi

Valem para as ferramentas do pi; nenhum outro agente lê este arquivo.

## Memória do projeto

A memória é a mesma do Claude Code: os dois leem e gravam em `~/.claude/projects/<slug>/memory/`. O bloco `<memoria>` do prompt de sistema diz o diretório do projeto e traz o índice `MEMORY.md`; grave nesse diretório e em nenhum outro. Os arquivos de memória citados no índice se leem com `read`, só quando o assunto pede.

- Grave o que vale em outra conversa deste projeto: uma preferência ou correção do dono (`feedback`), quem ele é e como trabalha (`user`), um fato do projeto que o código e o git não mostram (`project`), ou onde achar algo fora do repo (`reference`). Não grave o que se lê no código, o histórico do git, o estado da tarefa em curso nem segredo.
- Dono pedindo para lembrar: grave. Pedindo para esquecer: apague o arquivo e a linha do índice. Memória que você percebeu errada ou velha: corrija ou apague.
- Um fato por arquivo, `<nome-em-kebab>.md`. Antes de criar, veja no índice se já há um sobre o assunto e atualize esse.
- O arquivo começa pelo frontmatter, e o corpo diz o fato. Em `feedback` e `project`, acrescente uma linha `**Why:**` (o motivo) e uma `**How to apply:**` (quando vale):

  ```markdown
  ---
  name: nome-em-kebab
  description: "uma linha: quando esta memória serve"
  metadata:
    type: feedback
  ---

  O fato.

  **Why:** o motivo.

  **How to apply:** quando vale.
  ```

- `MEMORY.md` é só o índice, sem frontmatter: uma linha por arquivo, `- [Título](arquivo.md) — gancho de uma linha`, com até 150 caracteres. Só as primeiras 200 linhas entram na sessão: enxugue antes de passar disso. Ao criar, apagar ou renomear um arquivo de memória, atualize a linha no mesmo passo.
- Gravar é `write` ou `edit` nesses arquivos.
