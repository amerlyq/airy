local autocmd = vim.api.nvim_create_autocmd

-- In diff windows, fold unchanged context and leave changed hunks visible.
-- `diff` foldmethod is window-local, so this applies independently to each
-- side of `nvim -d` and to windows where :diffthis is enabled later.
autocmd({ 'OptionSet', 'WinEnter' }, {
  desc = "(Diff) fold unchanged context around changed hunks",
  callback = function()
    if vim.wo.diff then
      vim.wo.foldmethod = 'diff'
      vim.wo.foldlevel = 0
      vim.wo.foldenable = true
    end
  end,
})


autocmd('FileType', {
  desc = "(Aux) .lua filetype settings",
  pattern = 'lua',
  command = 'setlocal shiftwidth=2 tabstop=2 softtabstop=2 expandtab'
})

-- WHY: remove unnecessary modelines
autocmd('FileType', {
  desc = "(Aux) .dosini filetype settings",
  pattern = 'dosini',
  command = 'setlocal commentstring=#\\ %s'
})


-- Highlight on yank
autocmd('TextYankPost', {
  callback = function() vim.hl.hl_op { higroup = "TextYank", timeout = 130 } end,
  group = vim.api.nvim_create_augroup('YankHighlight', { clear = true }),
})


--FIXME: don't jump after moving between buffers
--FIXME:FAIL:(once=true): only restore position on first opening
--ALT: https://github.com/vladdoster/remember.nvim
--WARN: ShaDa should be loaded on startup for this to work
autocmd('BufReadPost', {
  desc = "(State) restore cursor position",
  command = 'silent! normal! g`"zvzz'
})


--SRC: https://github.com/cappyzawa/trim.nvim
--BET:(only modified lines): https://github.com/axelf4/vim-strip-trailing-whitespace
--   https://www.reddit.com/r/neovim/comments/em9ta9/vimstriptrailingwhitespace_now_supports_neovim/
--ALSO: https://github.com/ntpeters/vim-better-whitespace
--HACK:USAGE: save w/o formatting ":noa w" or ":set eventignore=BufWritePre | w | set eventignore="
--ALSO:
--   %s/\s\+$//e           -- remove unwanted spaces
--   %s/\($\n\s*\)\+\%$//  -- trim last line (OR: s/\\v%($\\_s*)+%$//) FAIL: uses RAM > maxmempattern
--   %s/\%^\n\+//          -- trim first line
--   %s/\(\n\n\)\n\+/\1/   -- replace multiple blank lines with a single line
autocmd("BufWritePre", {
  desc = "(Save) Strip trailing whitespace and normalize EOF newlines",
  callback = function()
    local buf = vim.api.nvim_get_current_buf()
    local view = vim.fn.winsaveview()

    -- TEMP: remove shit from MSTeams copy-paste
    -- @me OLD vim.api.nvim_exec('keepjumps keeppatterns silent g/[\\r\\u200b]/s/[\\r\\u200b]//e', false)
    -- OR: vim.api.nvim_buf_set_text(0, 0, 0, -1, -1, {vim.fn.substitute(table.concat(lines, "\n"), "\\%u200b", "", "g")})

    -- 1. Strip trailing whitespace from all lines
    -- Uses internal API to avoid regex overhead
    -- @me OLD vim.api.nvim_exec('keepjumps keeppatterns silent g/\\s\\+$/s/\\s\\+$//e', false)
    --   BAD:(keeppatterns): prevents us using shortcut :g/xxx/s///e
    vim.api.nvim_exec2([[%s/\s\+$//e]], {})

    -- 2. Strip excessive trailing newlines
    -- Reads lines and removes empty strings from the end of the list
    -- Only update if changes are needed to prevent cursor flicker
    -- @me OLD: vim.api.nvim_exec('keepjumps keeppatterns silent! /\\v^%(\\_s*\\S)@!/,$d_', false)
    --   ALSO: let &fixeol=g:strip_lines
    local lines = vim.api.nvim_buf_get_lines(buf, 0, -1, false)
    local last = #lines
    while last > 1 and lines[last] == "" do -- and lines[last - 1] == "" do
      last = last - 1
    end
    if last < #lines then
      vim.api.nvim_buf_set_lines(buf, last, -1, false, {})
    end

    vim.fn.winrestview(view)
  end,
})


-- autocmd('CursorMoved', {
autocmd('CursorHold', {
  desc = "(Nou) cvt ts -> date",
  callback = function()
    local word = vim.fn.expand('<cword>')
    local vim_echo = function(x) vim.api.nvim_echo({ { x .. ": " .. word, 'None' } }, false, {}) end
    if string.match(word, "^1%d%d%d%d%d%d%d%d%d$") then
      local ts = tonumber(word)
      vim_echo(os.date("%Y%m%d_%H%M%S", ts))
    elseif vim.fn.match(word, '^\\v[\\u2800-\\u28FF]{1,4}$') == 0 then
      -- http://lua-users.org/wiki/LuaUnicode
      -- val = bit32.bor(bit32.lshift(val, 6), bit32.band(c, 0x3F))
      local vxfm = '\\=printf("%02x",and(char2nr(submatch(0)),0xff))'
      local hexnum = vim.fn.substitute(word, '.', vxfm, 'g')
      local xtslen = hexnum:len() / 2
      local intnum = tonumber(hexnum, 16)
      if xtslen == 1 then
        local eng = " A1B'K2L@CIF/MSP\"E3H9O6R^DJG>NTQ,*5<-U8V.%[$+X!&;:4\\0Z7(_?W]#Y)="
        local brl = "⠀⠁⠂⠃⠄⠅⠆⠇⠈⠉⠊⠋⠌⠍⠎⠏⠐⠑⠒⠓⠔⠕⠖⠗⠘⠙⠚⠛⠜⠝⠞⠟⠠⠡⠢⠣⠤⠥⠦⠧⠨⠩⠪⠫⠬⠭⠮⠯⠰⠱⠲⠳⠴⠵⠶⠷⠸⠹⠺⠻⠼⠽⠾⠿"
        local idx = 1 + vim.fn.index(vim.fn.split(brl, "\\zs"), word)
        local chr = idx > 0 and eng:sub(idx, idx) or "𑑛"
        vim_echo(string.format("(0x%x %d) %s", intnum, intnum, chr))
      elseif xtslen == 2 then
        -- python: UNIX_EPOCH + TT(days=int.from_bytes(bytes(ord(c) - ord("\u2800") for c in xts), "big"))
        local unixts = os.time({ year = 1970, month = 1, day = 1 + intnum, hour = 0, min = 0, sec = 1 })
        vim_echo(os.date("%Y-%m-%d/%a", unixts))
      elseif xtslen == 4 then
        vim_echo(os.date("%Y%m%d_%H%M%S", intnum))
      else
        local errmsg = string.format("Unsupported(xts%d): %s", xtslen, word)
        vim.api.nvim_echo({ { errmsg, 'Error' } }, false, {})
      end
    elseif vim.fn.match(word, '^\\v\\C[a-t][1-9abc][1-9a-v][MTWRFSU]?$') == 0 then
      -- ALT:(foreach): https://stackoverflow.com/questions/829063/how-to-iterate-individual-characters-in-lua-string
      local fcvt = function(v) if v <= 57 then return v - 48 else return v - 87 end end
      local y = fcvt(string.byte(word:sub(1, 1))) + 2010
      local m = fcvt(string.byte(word:sub(2, 2)))
      local d = fcvt(string.byte(word:sub(3, 3)))
      -- TEMP: only decode 'ymd', FUT: also decode 'ymdhms'
      vim_echo(os.date("%Y-%m-%d/%a", os.time({ year = y, month = m, day = d, hour = 0, min = 0, sec = 1 })))
    else
      local word = vim.fn.expand('<cWORD>')
      if vim.fn.match(word, '^\\v(%(19|20)\\d\\d)-(0\\d|1[012])-([012]\\d|3[01])>') == 0 then
        local _base31 = function(i)
          if i <= 9 then
            return string.char(string.byte("0") + i)
          else
            return string.char(string.byte("a") + (i - 10))
          end
        end
        local y = tonumber(word:sub(1, 4))
        local m = tonumber(word:sub(6, 7))
        local d = tonumber(word:sub(9, 10))
        local w = os.date("%u", os.time({ year = y, month = m, day = d, hour = 0, min = 0, sec = 1 }))
        vim_echo(_base31((y - 2011) % 30 + 1) .. _base31(m) .. _base31(d) .. "/" .. string.sub("MTWRFSU", w, w))
      else
        vim.api.nvim_echo({ { "", 'None' } }, false, {})
      end
    end
  end
  -- command = "if expand('<cword>')=~'^1[0-9]{9}$'| "
  -- group = vim.api.nvim_create_augroup('YankHighlight', { clear = true }),
})


--DISABLED: use "which-key" which overrules this
--  XXX: which-key was fixed and doesn't overrule it anymore
--    bug: Conflict Between which-key Operator Preset and Custom Mappings · Issue #904 · folke/which-key.nvim ⌇⡧⢏⡃⠜
--      https://github.com/folke/which-key.nvim/issues/904
--HACK: Infinite wait on mappings, but timeout on keycodes (like <\e..>)
--WARN: you must eliminate clushing keymaps like ',x' and ',xy'
-- local K = require'keys.bind'.K
-- local o, g = vim.opt, vim.g
-- o.timeout = false
-- o.timeoutlen = 1000
-- o.ttimeout = true
-- o.ttimeoutlen = 32
-- -- Leave insert mode quickly
-- local FastEscape = vim.api.nvim_create_augroup('FastEscape', { clear = true })
-- autocmd('InsertEnter', {
--   callback = function() o.timeoutlen = 0; o.ttimeoutlen = 0; end,
--   group = FastEscape,
-- })
-- autocmd('InsertLeave', {
--   callback = function() o.timeoutlen = 1000; o.ttimeoutlen = 32; end,
--   group = FastEscape,
-- })


-- SRC: https://github.com/wfxr/minimap.vim/issues
-- local g = vim.g
-- g.minimap_width = 8
-- g.minimap_auto_start = 1
-- g.minimap_auto_start_win_enter = 0
-- autocmd('WinEnter', {
--   -- SRC:https://github.com/wfxr/minimap.vim/issues/146
--   desc = "(HACK) don't ever enter minimap window/buffer",
--   callback = function()
--     local mmwinnr = vim.fn.bufwinnr("-MINIMAP-")
--     if mmwinnr == -1 then return end
--     if vim.fn.winnr() == mmwinnr then
--       -- Go to the other window.
--       vim.api.nvim_command("wincmd t")
--     end
--   end
-- })
