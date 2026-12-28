-- The floating panel: who is on stage, and every movement as a button.  Point and pull the trigger.

local Menu = {}
Menu.__index = Menu

local COLUMNS, WIDTH, ROW, GAP = 5, 1.15, .052, .008
local COLORS = {
  panel = 0x20242c, button = 0x353c48, hover = 0x4f86c6, active = 0x2f6fb0, stage = 0x3d7a5a, text = 0xf2f4f8, heading = 0x9fb0c8
}

function Menu.new(motions, characters)
  local self = setmetatable({ items = {}, headings = {} }, Menu)
  local y = 0

  local function section(title, entries, columns)
    self.headings[#self.headings + 1] = { text = title, y = y - ROW * .55 }
    y = y - ROW * .95
    local w = (WIDTH - .06 - GAP * (columns - 1)) / columns
    for i, entry in ipairs(entries) do
      local column = (i - 1) % columns
      entry.x = -WIDTH / 2 + .03 + w / 2 + column * (w + GAP)
      entry.y = y - ROW / 2
      entry.w, entry.h = w, ROW
      self.items[#self.items + 1] = entry
      if column == columns - 1 or i == #entries then y = y - ROW - GAP end
    end
    y = y - .008
  end

  local people = {}
  for _, id in ipairs(characters) do
    local label = id:gsub('^sour_', ''):gsub('_%d+', ''):gsub('_', ' ')
    people[#people + 1] = { kind = 'character', id = id, label = label:sub(1, 1):upper() .. label:sub(2) }
  end
  people[#people + 1] = { kind = 'everyone', label = 'Everyone together' }
  section('Characters', people, 5)

  local order, groups = {}, {}
  for _, motion in ipairs(motions) do
    if not groups[motion.category] then groups[motion.category] = {} order[#order + 1] = motion.category end
    table.insert(groups[motion.category], { kind = 'motion', id = motion.id, label = motion.label })
  end
  for _, category in ipairs(order) do section(category, groups[category], COLUMNS) end

  self.height = -y + .03
  self:place(-1.5, 1.25, -.45)
  return self
end

-- Puts the middle of the panel at a point, facing the player
function Menu:place(x, y, z)
  self.x, self.y, self.z = x, y, z
  self.angle = math.atan2(-x, -z)
end

-- Where a ray meets the panel: distance and the item there, if any
function Menu:raycast(ox, oy, oz, dx, dy, dz)
  local s, c = math.sin(self.angle), math.cos(self.angle)
  local along = dx * s + dz * c                  -- the panel faces (s, 0, c)
  if along > -1e-4 then return end
  local t = ((self.x - ox) * s + (self.z - oz) * c) / along
  if t < 0 then return end
  local px, py, pz = ox + dx * t - self.x, oy + dy * t - self.y, oz + dz * t - self.z
  local u, v = px * c - pz * s, py - self.height / 2
  if math.abs(u) > WIDTH / 2 or v > 0 or v < -self.height then return end
  v = v + .015
  for _, item in ipairs(self.items) do
    if math.abs(u - item.x) < item.w / 2 and math.abs(v - item.y) < item.h / 2 then return t, item end
  end
  return t
end

function Menu:draw(pass, isActive)
  pass:push('state')
  pass:push()
  pass:translate(self.x, self.y, self.z)
  pass:rotate(self.angle, 0, 1, 0)
  pass:setShader()
  pass:setColor(COLORS.panel, .94)
  pass:plane(0, 0, -.004, WIDTH, self.height)
  pass:translate(0, self.height / 2 - .015, 0)
  for _, item in ipairs(self.items) do
    local active = isActive(item)
    pass:setColor(item == self.hover and COLORS.hover or active == 'selected' and COLORS.active or active and COLORS.stage or COLORS.button)
    pass:plane(item.x, item.y, 0, item.w, item.h)
  end
  pass:setColor(COLORS.text)
  for _, item in ipairs(self.items) do
    -- Shrink long labels rather than letting them spill over
    local size = math.min(.021, item.w * .92 / (#item.label * .5))
    pass:text(item.label, item.x, item.y, .003, size)
  end
  pass:setColor(COLORS.heading)
  for _, heading in ipairs(self.headings) do
    pass:text(heading.text, -WIDTH / 2 + .03, heading.y, .003, .02, 0, 0, 1, 0, 0, 'left')
  end
  pass:pop()
  pass:pop('state')
end

return Menu
