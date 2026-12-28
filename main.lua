if arg[1] == 'preview' or arg[1] == 'check' then
  io.stdout:setvbuf('no')
  local tool = require(arg[1])
  function lovr.load()
    -- There's no window to show an error screen in, so report problems and leave
    local ok, result = xpcall(tool, debug.traceback, arg)
    if not ok then print(result) end
    lovr.event.quit(ok and (result or 0) == 0 and 0 or 1)
  end
  return
end

local app = require 'src.app'
lovr.load, lovr.update, lovr.draw = app.load, app.update, app.draw
