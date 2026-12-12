-- Progresso dos servidores de LSP (`$/progress`) para a lualine
-- (plugins/ui.lua). Quem o mostrava era o noice, que está desligado.
--
-- vim.lsp.status() não serve para a barra: ele consome a fila de avisos a cada
-- chamada, e a lualine, que se redesenha sozinha, a veria vazia entre um aviso
-- e outro. O estado fica aqui, por cliente e token, do `begin` até o `end`. Os
-- autocmds que o alimentam estão em config/autocmds.lua.
local M = {}

-- Comprimento máximo do texto na barra, em caracteres.
local max_width = 60

---@class lsp_progress.Entry
---@field title? string
---@field message? string
---@field percentage? integer
---@field seq integer ordem de chegada, para mostrar o aviso mais recente

---@type table<integer, table<integer|string, lsp_progress.Entry>>
local active = {}
local seq = 0

local function refresh()
  if package.loaded["lualine"] then
    require("lualine").refresh({ place = { "statusline" } })
  end
end

---@param id integer
---@param token integer|string
---@param value {title?: string, message?: string, percentage?: integer}
local function set(id, token, value)
  active[id] = active[id] or {}
  local prev = active[id][token] or {}
  seq = seq + 1
  active[id][token] = {
    title = value.title or prev.title,
    message = value.message or prev.message,
    percentage = value.percentage or prev.percentage,
    seq = seq,
  }
  refresh()
end

---@param id integer
---@param token integer|string
local function clear(id, token)
  if active[id] then
    active[id][token] = nil
    if next(active[id]) == nil then
      active[id] = nil
    end
  end
  refresh()
end

--- Callback do autocmd LspProgress. O Neovim já copia o `title` do `begin`
--- para o `report` e o `end` (vim/lsp/handlers.lua); a mensagem e a
--- porcentagem que um `report` omite ficam as do aviso anterior.
---@param ev {data: {client_id: integer, params: lsp.ProgressParams}}
function M.on_progress(ev)
  local id, params = ev.data.client_id, ev.data.params
  local value = params.value
  if type(value) ~= "table" or not value.kind then
    return
  end
  if value.kind == "end" then
    clear(id, params.token)
  else
    set(id, params.token, value)
  end
end

--- Para o servidor que sinaliza o carregamento por outro aviso, e não por
--- `$/progress` (o Roslyn: plugins/lang/dotnet.lua). O token é do chamador e
--- não colide com os do servidor.
---@param id integer
---@param token string
---@param title string
function M.begin(id, token, title)
  set(id, token, { title = title })
end

---@param id integer
---@param token string
function M.finish(id, token)
  clear(id, token)
end

--- Texto para a barra: por servidor, o aviso mais recente. Vazio quando nenhum
--- está carregando. Um servidor que caiu sem mandar o `end` sai daqui.
---@return string
function M.status()
  local parts = {}
  for id, tokens in pairs(active) do
    local client = vim.lsp.get_client_by_id(id)
    if not client or client:is_stopped() then
      active[id] = nil
    else
      local latest
      for _, entry in pairs(tokens) do
        if not latest or entry.seq > latest.seq then
          latest = entry
        end
      end
      local text = client.name .. ": " .. (latest.title or "")
      if latest.message and latest.message ~= "" then
        text = text .. " " .. latest.message
      end
      if latest.percentage then
        text = text .. string.format(" (%d%%)", latest.percentage)
      end
      parts[#parts + 1] = text
    end
  end
  table.sort(parts)
  local text = table.concat(parts, " | ")
  if vim.fn.strchars(text) > max_width then
    text = vim.fn.strcharpart(text, 0, max_width - 1) .. "…"
  end
  return text
end

return M
