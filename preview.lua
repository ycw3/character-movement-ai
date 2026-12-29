-- Renders movements to PNG strips without a headset, for checking them quickly:
--
--   lovr . preview <character> <movement>[,<movement>...] [columns] [front|side|three|back|upper|close|face]
--
-- Each strip shows the movement at evenly spaced times ('rest' shows the model unposed, 'all' does every
-- movement).  Files are written to LÖVR's save directory.

local Character = require 'src.character'

local W, H = 300, 440
local views = {
  front = { 0, .84, 2.95, 0 }, back = { math.pi, .84, 2.95, 0 }, side = { -math.pi / 2, .84, 2.95, 0 },
  three = { math.rad(35), 1.0, 2.95, -.06 },
  close = { 0, 1.2, 1.05, 0 }, upper = { math.rad(18), 1.13, 1.8, 0 }, face = { math.rad(12), 1.4, .62, 0 }
}

return function(args)
  local id, list, columns, view = args[2], args[3] or 'idle', tonumber(args[4]) or 8, views[args[5] or 'three']
  local character = Character.new(id)
  local cell = lovr.graphics.newTexture(W, H, { usage = { 'render', 'transfer', 'sample' }, mipmaps = false })
  local one = lovr.graphics.newPass({ cell, samples = 4 })
  local ids = {}
  if list == 'all' then for _, m in ipairs(Character.motions) do ids[#ids + 1] = m.id end
  else for m in list:gmatch('[^,]+') do ids[#ids + 1] = m end end

  for _, name in ipairs(ids) do
    character.heading, character.x, character.z = 0, 0, 0
    character.motion, character.clip = nil, nil
    if name ~= 'rest' then
      local motion = assert(Character.motionById[name], 'no movement called ' .. name)
      character:play(motion, { cut = true })
    end
    character.springs:reset()
    local duration = character.clip and character.clip.duration or 1
    local image = lovr.data.newImage(W * columns, H)
    local now = 0
    local looping = character.motion and character.motion.loop
    if looping then for _ = 1, 40 do character:update(1 / 60) end end   -- let hair settle into the loop
    for c = 1, columns do
      local goal = duration * (c - 1) / (looping and columns or math.max(1, columns - 1))
      goal = math.min(goal, duration - 1e-3)
      while now < goal - 1e-6 do
        local dt = math.min(1 / 60, goal - now)
        character:update(dt)
        now = now + dt
      end
      if c == 1 then character:update(0) end
      one:reset()
      one:setClear(.32, .36, .42)
      one:setProjection(1, 'perspective', math.rad(39), W / H, .05, 0)
      local d = view[3]
      one:setViewPose(1, { d * math.sin(view[1]), view[2] + d * .06, d * math.cos(view[1]) }, quaternion(view[1], 0, 1, 0) * quaternion(view[4], 1, 0, 0))
      one:setColor(.24, .27, .32)
      one:plane(0, 0, 0, 6, 6, -math.pi / 2, 1, 0, 0)
      one:setColor(.4, .45, .52)
      one:plane(0, .001, 0, 6, 6, -math.pi / 2, 1, 0, 0, 'line', 12, 12)
      one:setColor(1, 1, 1)
      character:draw(one)
      lovr.graphics.submit(one)
      image:paste(cell:getPixels(), (c - 1) * W, 0)
    end
    local file = ('%s-%s%s.png'):format(id, name:gsub('[/.]', '_'), args[5] and '-' .. args[5] or '')
    lovr.filesystem.write(file, image:encode())
    print(lovr.filesystem.getSaveDirectory() .. '/' .. file)
  end
end
