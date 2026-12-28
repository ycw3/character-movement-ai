function lovr.conf(t)
  t.version = '0.19.1'
  t.identity = 'character-movement'
  t.window.title = 'Characters'
  t.window.width, t.window.height = 1280, 800
  t.modules.physics = false
  t.modules.audio = false

  -- Tools that run without a headset or window: `lovr . preview ...` (preview.lua) and `lovr . check` (check.lua)
  local tool = arg and arg[1]
  if tool == 'preview' or tool == 'check' then
    t.window = nil
    t.modules.headset = false
    t.modules.graphics = tool == 'preview'
  end
end
