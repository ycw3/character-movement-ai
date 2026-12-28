-- The scene: characters standing in an arc around the player, with a menu to direct them.

local Character = require 'src.character'
local Menu = require 'src.menu'
local config = require 'config'

local app = { stage = {}, everyone = false }

local HANDS = { 'hand/left', 'hand/right' }
local WALK, RUN = 1.05, 2.9

-- Spread whoever is on stage along an arc in front of the player
local function arrange()
  local n = #app.stage
  local radius = math.max(2, n * .42)
  for i, character in ipairs(app.stage) do
    if not character.moved then
      local angle = (i - (n + 1) / 2) * math.min(.95 / radius, .5) + .15
      character.x, character.z = math.sin(angle) * radius, -math.cos(angle) * radius
      character.heading = math.atan2(-character.x, -character.z)
      character.springs:reset()
    end
  end
end

function app.find(id)
  for i, character in ipairs(app.stage) do
    if character.id == id then return character, i end
  end
end

function app.add(id)
  local character = Character.new(id)
  character.outlines = config.outlines
  character:play('idle', { time = math.random() * 3 })
  table.insert(app.stage, character)
  arrange()
  return character
end

function app.play(id)
  for _, character in ipairs(app.everyone and app.stage or { app.selected }) do character:play(id) end
end

local function press(item)
  if item.kind == 'motion' then
    app.play(item.id)
  elseif item.kind == 'everyone' then
    app.everyone = not app.everyone
  elseif item.kind == 'character' then
    local character, index = app.find(item.id)
    if not character then
      app.selected = app.add(item.id)
    elseif character == app.selected and #app.stage > 1 then
      table.remove(app.stage, index)
      app.selected = app.stage[1]
      arrange()
    else
      app.selected = character
    end
  end
end

function app.load()
  lovr.graphics.setBackgroundColor(.10, .12, .15)
  local ids = Character.list()
  app.empty = #ids == 0
  if app.empty then return end

  local chosen = config.stage
  if not chosen then
    -- Prefer one of each before showing the same character in a second outfit
    chosen = {}
    local seen, rest = {}, {}
    for _, id in ipairs(ids) do
      local who = id:gsub('_black$', ''):gsub('_white$', '')
      table.insert(seen[who] and rest or chosen, id)
      seen[who] = true
    end
    for _, id in ipairs(rest) do chosen[#chosen + 1] = id end
    while #chosen > config.automatic do table.remove(chosen) end
  end
  for _, id in ipairs(chosen) do app.add(id) end
  app.selected = app.stage[1]
  app.menu = Menu.new(Character.motions, ids)
end

-- Which character a ray hits, treating each as an upright capsule
local function pick(ox, oy, oz, dx, dy, dz)
  local best, found = math.huge, nil
  for _, character in ipairs(app.stage) do
    local x, y, z = character:getBone('上半身')
    x, y, z = x or character.x, y or 1, z or character.z
    local t = (x - ox) * dx + (y - oy) * dy + (z - oz) * dz
    local px, py, pz = ox + dx * t - x, oy + dy * t - y, oz + dz * t - z
    if t > 0 and t < best and px * px + pz * pz < .28 ^ 2 and math.abs(py) < .85 then best, found = t, character end
  end
  return found, best
end

local function updatePointer(hand)
  local pointer = { hand = hand }
  local x, y, z = lovr.headset.getPosition(hand .. '/point')
  local dx, dy, dz = lovr.headset.getDirection(hand .. '/point')
  pointer.x, pointer.y, pointer.z, pointer.dx, pointer.dy, pointer.dz = x, y, z, dx, dy, dz
  local t, item = app.menu:raycast(x, y, z, dx, dy, dz)
  if t then
    pointer.length = t
    if item then app.menu.hover = item end
  else
    pointer.character, pointer.length = pick(x, y, z, dx, dy, dz)
  end
  if lovr.headset.wasPressed(hand, 'trigger') then
    if item then
      press(item)
      lovr.headset.vibrate(hand, .4, .04)
    elseif pointer.character then
      app.selected = pointer.character
    end
  end
  return pointer
end

function app.update(dt)
  if app.empty then return end
  dt = math.min(dt, .1)

  app.menu.hover, app.pointers = nil, {}
  for _, hand in ipairs(HANDS) do
    if lovr.headset.isTracked(hand) then app.pointers[#app.pointers + 1] = updatePointer(hand) end
  end

  -- The right stick walks the selected character around, relative to where the player is looking
  local x, y = 0, 0
  if lovr.headset.isTracked('hand/right') then x, y = lovr.headset.getAxis('hand/right', 'thumbstick') end
  x, y = x or 0, y or 0
  if lovr.system.isKeyDown('j') then x = -1 elseif lovr.system.isKeyDown('l') then x = 1 end
  if lovr.system.isKeyDown('k') then y = -1 elseif lovr.system.isKeyDown('i') then y = 1 end
  local push = math.min(1, math.sqrt(x * x + y * y))
  local dx, _, dz = lovr.headset.getDirection('head')
  local flat = math.max(1e-3, math.sqrt(dx * dx + dz * dz))
  dx, dz = dx / flat, dz / flat
  local speed = push < .2 and 0 or push < .85 and WALK or RUN
  if lovr.system.isKeyDown('lshift') and push > 0 then speed = WALK end
  local character = app.selected
  if speed > 0 then
    character.moved = true
    character:steer((dx * y - dz * x) / push * speed, (dz * y + dx * x) / push * speed, dt)
  else
    character:steer(0, 0, dt)
  end

  local hx, hy, hz = lovr.headset.getPosition('head')
  for _, c in ipairs(app.stage) do
    c:lookAt(hx, hy, hz)
    c:update(dt)
  end
end

function app.draw(pass)
  if app.empty then
    pass:text('No characters yet.\n\nImport your MMD models first:\npython3 tools/import_pmx.py model.zip', 0, 1.6, -2, .09)
    return
  end

  pass:setColor(.15, .17, .21)
  pass:circle(0, -.002, 0, 8, -math.pi / 2, 1, 0, 0)
  pass:setColor(.25, .28, .34)
  for r = 1, 8 do pass:circle(0, 0, 0, r, -math.pi / 2, 1, 0, 0, 'line', 0, 2 * math.pi, 96) end

  for _, character in ipairs(app.stage) do
    local x, z = character.x, character.z
    pass:setColor(.06, .07, .09)
    pass:circle(x, .002, z, .24, -math.pi / 2, 1, 0, 0)
    if character == app.selected or app.everyone then
      pass:setColor(.31, .53, .78)
      pass:circle(x, .003, z, .33, -math.pi / 2, 1, 0, 0, 'line')
    end
    character:drawProp(pass)
    pass:setColor(1, 1, 1)
    character:draw(pass)
  end

  pass:setColor(1, 1, 1)
  app.menu:draw(pass, function(item)
    if item.kind == 'everyone' then return app.everyone and 'selected' end
    if item.kind == 'motion' then return app.selected.motion.id == item.id and 'selected' end
    local character = app.find(item.id)
    return character and (character == app.selected and 'selected' or 'stage')
  end)

  for _, p in ipairs(app.pointers or {}) do
    local length = math.min(p.length or 3, 3)
    pass:setColor(1, 1, 1, .6)
    pass:line(p.x, p.y, p.z, p.x + p.dx * length, p.y + p.dy * length, p.z + p.dz * length)
    pass:setColor(1, 1, 1)
    if p.length and p.length < 3.5 then pass:sphere(p.x + p.dx * p.length, p.y + p.dy * p.length, p.z + p.dz * p.length, .006) end
    pass:sphere(p.x, p.y, p.z, .012)
  end
end

return app
