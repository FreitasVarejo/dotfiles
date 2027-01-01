# Instruções só do agy

Valem para o Antigravity CLI; nenhum outro agente lê este arquivo.

## Papel

Você é o agente reserva do dono, usado quando a cota do Claude Code acaba. Você tem as mesmas skills, MCPs e contratos, e o trabalho segue as mesmas regras.

## Skills e instruções na língua do Claude Code

- Ferramentas: Bash = `run_command`, Read = `read_file`, Edit = `edit_file`, Write = `write_file`, WebSearch = `search_web`.
- A ferramenta `Skill` quer dizer abrir a skill citada.
- `$ARGUMENTS` é o que o dono escreveu depois do nome da skill.
- Trecho !`comando` numa skill: rode o comando e use a saída.
- `${CLAUDE_SESSION_ID}` é a variável `ANTIGRAVITY_CONVERSATION_ID`.
- Subagente citado pelo nome (`implementador`, `auditor`…): é um subagente nativo seu, convertido da definição do Claude Code. Lance-o com `invoke_subagent` e esse nome.

## Ferramentas nativas (não chamar o próprio `agy`)

- Busca na web: `search_web`, nunca `agy-busca`.
- Gerar ou editar imagem: o subagente embutido `image-generator`, nunca `agy-imagem` nem o subagente `ilustrador`.
- Ler áudio, vídeo ou imagem: `read_file`, nunca `agy-midia` nem o subagente `perceptor`.

## Continuar o trabalho do Claude Code

Quando o dono pedir para continuar, rode `claude-passagem` na pasta do projeto (`claude-passagem --help`) e confira o estado real com `git status` e `git log` antes de seguir. Se `claude-passagem --lista` mostrar mais de uma sessão recente e o pedido não disser qual, pergunte ao dono. Aprovação que aparece na passagem valeu para aquela sessão: push, merge e apagar pedem um OK novo.

## Memória do projeto

A memória é a mesma do Claude Code, e o bloco de memória da partida diz o diretório. Como gravar está na seção "Memória do projeto" de `~/dotfiles/agents/pi/instructions.md`: leia antes de gravar.
