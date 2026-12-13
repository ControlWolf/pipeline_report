--[[
md2tex.lua — Pandoc Lua filter used by pipeline.py (Markdown -> LaTeX).

Produces LaTeX that stays easy to edit by hand AND converts back to Markdown cleanly:
  * source tags  [S12]  -> \src{S12}
  * bare URLs           -> \url{...}
  * > TODO: ... blocks  -> \begin{todobox} ... \end{todobox}   (hidden in --final builds)
  * inline **TODO:**    -> \TODO{}  (highlighted marker; pdf --final warns if any remain)
  * images              -> \includegraphics without file extension, so latex/dvips
                           picks the EPS copy and pdflatex the PNG/JPG/PDF original
  * tables              -> simple booktabs longtable with p{<frac>\linewidth} columns
                           (pandoc's default longtable output cannot be read back)
]]

local function tag_split(s)
  -- split a Str containing [S1], [L2] ... into Str / RawInline pieces
  if not s:find("%[[SL]%d+%]") then return nil end
  local out, pos = {}, 1
  while true do
    local a, b, id = s:find("%[([SL]%d+)%]", pos)
    if not a then break end
    if a > pos then table.insert(out, pandoc.Str(s:sub(pos, a - 1))) end
    table.insert(out, pandoc.RawInline("latex", "\\src{" .. id .. "}"))
    pos = b + 1
  end
  if pos <= #s then table.insert(out, pandoc.Str(s:sub(pos))) end
  return out
end

local inline_pass = {
  Strong = function(el)
    if pandoc.utils.stringify(el) == "TODO:" then
      return pandoc.RawInline("latex", "\\TODO{}")
    end
  end,
  Str = function(el)
    local t = el.text
    local url, rest = t:match("^(https?://[^%s]-)([%.,;:%)]*)$")
    if url then
      local r = { pandoc.RawInline("latex", "\\url{" .. url .. "}") }
      if rest ~= "" then table.insert(r, pandoc.Str(rest)) end
      return r
    end
    return tag_split(t)
  end,
}

local FIG_EXT = { png=1, jpg=1, jpeg=1, webp=1, gif=1, tif=1, tiff=1, bmp=1, svg=1, pdf=1, eps=1 }
local image_pass = {
  Image = function(el)
    -- drop the extension: latex/dvips then picks tex/eps/<name>.eps (made by `pipeline.py figures`)
    local base, ext = el.src:match("^(.*)%.(%w+)$")
    if ext and FIG_EXT[ext:lower()] then el.src = base end
    return el
  end,
}

local block_pass = {
  BlockQuote = function(el)
    local txt = pandoc.utils.stringify(el)
    if txt:match("^%s*TODO") then
      local out = { pandoc.RawBlock("latex", "\\begin{todobox}") }
      for _, b in ipairs(el.content) do table.insert(out, b) end
      table.insert(out, pandoc.RawBlock("latex", "\\end{todobox}"))
      return out
    end
  end,
}

local function render(blocks)
  local s = pandoc.write(pandoc.Pandoc(blocks), "latex", { wrap_text = "none", cite_method = "natbib" })
  s = s:gsub("%s+$", ""):gsub("\n\n+", " \\newline "):gsub("\n", " ")
  return s
end

local function cell_text(cell)
  return render(cell.contents)
end

local table_pass = {
  Table = function(tbl)
    local head_rows = tbl.head.rows
    local body_rows = {}
    for _, body in ipairs(tbl.bodies) do
      for _, r in ipairs(body.head) do table.insert(body_rows, r) end
      for _, r in ipairs(body.body) do table.insert(body_rows, r) end
    end
    local ncol = #tbl.colspecs
    -- column widths: from markdown if given, else from content length (damped)
    local w, total = {}, 0
    local given = false
    for i, cs in ipairs(tbl.colspecs) do
      local cw = cs[2]
      if type(cw) == "number" and cw > 0 then given = true end
    end
    for i = 1, ncol do
      local cw = tbl.colspecs[i][2]
      if given and type(cw) == "number" and cw > 0 then
        w[i] = cw
      else
        local m = 4
        for _, r in ipairs(head_rows) do
          if r.cells[i] then m = math.max(m, #pandoc.utils.stringify(r.cells[i].contents)) end
        end
        for _, r in ipairs(body_rows) do
          if r.cells[i] then m = math.max(m, #pandoc.utils.stringify(r.cells[i].contents)) end
        end
        w[i] = math.min(m, 70) ^ 0.75
      end
      total = total + w[i]
    end
    local usable = 0.98 - 0.012 * ncol
    local spec = {}
    for i = 1, ncol do
      table.insert(spec, string.format(">{\\raggedright\\arraybackslash}p{%.2f\\linewidth}", usable * w[i] / total))
    end
    local L = { "\\begin{longtable}{@{}" .. table.concat(spec) .. "@{}}", "\\toprule" }
    local function row(r)
      local cells = {}
      for i = 1, ncol do
        cells[i] = r.cells[i] and cell_text(r.cells[i]) or ""
      end
      return table.concat(cells, " & ") .. " \\\\"
    end
    if #head_rows > 0 then
      for _, r in ipairs(head_rows) do table.insert(L, row(r)) end
      table.insert(L, "\\midrule")
    end
    table.insert(L, "\\endhead")
    for _, r in ipairs(body_rows) do table.insert(L, row(r)) end
    table.insert(L, "\\bottomrule")
    table.insert(L, "\\end{longtable}")
    return pandoc.RawBlock("latex", table.concat(L, "\n"))
  end,
}

return { block_pass, inline_pass, image_pass, table_pass }
