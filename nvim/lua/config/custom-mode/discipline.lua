local M = {}

function M.cowboy()
  local ok = true
  local pairmode = require("config.custom-mode.pairmode")

  for _, key in ipairs({ "h", "j", "k", "l", "+", "-" }) do
    local count = 0
    local timer = assert(vim.uv.new_timer())
    -- Este mapa substitui o do LazyVim: sem contagem, j e k têm de seguir
    -- andando por linha de tela.
    local function motion()
      if (key == "j" or key == "k") and vim.v.count == 0 then
        return "g" .. key
      end
      return key
    end
    vim.keymap.set("n", key, function()
      -- Se pair mode está ativado, não ativa o discipline
      if pairmode.enabled then
        return motion()
      end

      if vim.v.count > 0 then
        count = 0
      end
      if count >= 10 and vim.bo.buftype ~= "nofile" then
        ok = pcall(vim.notify, "Hold it Cowboy!", vim.log.levels.WARN, {
          icon = "🤠",
          id = "cowboy",
          keep = function()
            return count >= 10
          end,
        })
        if not ok then
          return motion()
        end
      else
        count = count + 1
        timer:start(2000, 0, function()
          count = 0
        end)
        return motion()
      end
    end, { expr = true, silent = true })
  end
end

return M
