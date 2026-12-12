-- Habilita corretor para Inglês e Português
vim.opt.spelllang = { "en", "pt_br" }

-- Desativa o corretor ortográfico globalmente
vim.opt.spell = false

-- Mapeia blocos de código ```shell para usar o parser de bash
vim.treesitter.language.register("bash", "shell")

-- Sem animações do snacks (rolagem, indent, dim): o LazyVim as liga em
-- lazyvim/config/options.lua, e cada quadro passa pelo tmux e pelo terminal,
-- o que parece travamento quando a máquina está sob pressão.
vim.g.snacks_animate = false

vim.opt.timeoutlen = 300
vim.opt.ttimeoutlen = 100

-- Sob SSH o LazyVim deixa 'clipboard' vazio para nao atrapalhar o OSC 52
-- (lazyvim/config/options.lua). Fixamos o provider explicitamente: copiar via
-- OSC 52, colar lendo o registrador do proprio nvim -- o query OSC 52 de
-- *leitura* e recusado pela maioria dos terminais e faria cada "+p travar.
if vim.env.SSH_TTY or vim.env.SSH_CONNECTION then
  local osc52 = require("vim.ui.clipboard.osc52")
  local function paste_local()
    return vim.split(vim.fn.getreg('"'), "\n")
  end
  vim.g.clipboard = {
    name = "OSC 52",
    copy = { ["+"] = osc52.copy("+"), ["*"] = osc52.copy("*") },
    paste = { ["+"] = paste_local, ["*"] = paste_local },
  }
end

-- ESLint só diagnostica; quem formata é o Prettier. O extra linting.eslint lê
-- este global quando carrega, e options.lua roda antes do lazy.
vim.g.lazyvim_eslint_auto_format = false
