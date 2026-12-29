-- Hair, skirts, ribbons and tails.  MMD simulates these with full rigid body physics; this is the lighter "spring bone"
-- approach used by VRM avatars: each bone's tip is a particle that is pulled toward its rest direction, keeps its
-- distance from the joint, and is pushed out of capsules around the body.

local Skeleton = require 'src.skeleton'
local mul, rotate, between, power = Skeleton.mul, Skeleton.rotate, Skeleton.between, Skeleton.power
local sqrt, max, min, acos = math.sqrt, math.max, math.min, math.acos

local Springs = {}
Springs.__index = Springs

local STEP = 1 / 60
local FREQUENCY = 13    -- how briskly things return to their rest shape, radians per second
local DAMPING = .85     -- 1 is critical.  Waves grow along a chain if this is much lower
-- Share of the joint's own movement that simply carries the tip along; only the rest is felt as momentum
local HAIR_FOLLOW, CLOTH_FOLLOW, CLOTH_LIFT = .7, .85, .96
local HAIR_DROOP, CLOTH_DROOP = .16, .10 -- bend per joint under gravity, in radians.  Mild: the rest shape already hangs
local HAIR_BEND, CLOTH_BEND = math.rad(70), math.rad(38) -- limit per joint; cloth stays modest when jumping

local PULL = (FREQUENCY * STEP) ^ 2
local DRAG = 2 * DAMPING * FREQUENCY * STEP

function Springs.new(rig, skeleton)
  local self = setmetatable({ skeleton = skeleton, springs = {}, follow = {}, colliders = {}, time = 0 }, Springs)

  for i, c in ipairs(rig.colliders) do
    local pos = rig.bones[c.bone].pos
    self.colliders[i] = {
      bone = c.bone, radius = c.radius,
      ax = c.a[1] - pos[1], ay = c.a[2] - pos[2], az = c.a[3] - pos[3],
      bx = c.b[1] - pos[1], by = c.b[2] - pos[2], bz = c.b[3] - pos[3]
    }
  end

  local springs = {}
  for _, s in ipairs(rig.springs) do
    local pos = rig.bones[s.bone].pos
    local x, y, z = s.tail[1] - pos[1], s.tail[2] - pos[2], s.tail[3] - pos[3]
    springs[s.bone] = {
      bone = s.bone, rx = x, ry = y, rz = z, length = sqrt(x * x + y * y + z * z),
      radius = s.radius, colliders = s.colliders,
      follow = s.hair and HAIR_FOLLOW or CLOTH_FOLLOW, lift = s.hair and HAIR_FOLLOW or CLOTH_LIFT,
      limit = s.hair and HAIR_BEND or CLOTH_BEND, droop = s.hair and HAIR_DROOP or CLOTH_DROOP
    }
  end

  -- Everything attached below a spring has to follow it.  Build one list, parents first.
  local moves = {}
  for _, i in ipairs(rig.order) do
    if springs[i] then
      moves[i] = true
      self.springs[#self.springs + 1] = springs[i]
      self.follow[#self.follow + 1] = springs[i]
    elseif moves[skeleton.parent[i]] then
      moves[i] = true
      self.follow[#self.follow + 1] = { bone = i }
    end
  end
  return self
end

-- Puts every tip at its rest position, for when the character appears or teleports
function Springs:reset()
  self.fresh = true
end

local function collide(s, c, x, y, z)
  local dx, dy, dz = c.x2 - c.x1, c.y2 - c.y1, c.z2 - c.z1
  local len2 = dx * dx + dy * dy + dz * dz
  local t = 0
  if len2 > 1e-9 then t = max(0, min(1, ((x - c.x1) * dx + (y - c.y1) * dy + (z - c.z1) * dz) / len2)) end
  local ox, oy, oz = x - (c.x1 + dx * t), y - (c.y1 + dy * t), z - (c.z1 + dz * t)
  local r = s.radius + c.radius
  -- Models often start with cloth slightly inside its collider: never push further out than it began
  if s.slack and s.slack[c] then r = min(r, s.slack[c]) end
  local d2 = ox * ox + oy * oy + oz * oz
  if d2 < r * r and d2 > 1e-12 then
    local push = r / sqrt(d2)
    return c.x1 + dx * t + ox * push, c.y1 + dy * t + oy * push, c.z1 + dz * t + oz * push
  end
  return x, y, z
end

function Springs:placeColliders()
  local sk = self.skeleton
  for i = 1, #self.colliders do
    local c = self.colliders[i]
    local b = c.bone
    local px, py, pz, qx, qy, qz, qw = sk.wx[b], sk.wy[b], sk.wz[b], sk.wqx[b], sk.wqy[b], sk.wqz[b], sk.wqw[b]
    local x, y, z = rotate(qx, qy, qz, qw, c.ax, c.ay, c.az)
    c.x1, c.y1, c.z1 = px + x, py + y, pz + z
    x, y, z = rotate(qx, qy, qz, qw, c.bx, c.by, c.bz)
    c.x2, c.y2, c.z2 = px + x, py + y, pz + z
  end
end

-- Call once with the skeleton in its rest pose to learn how close cloth sits to the body
function Springs:measure()
  self:placeColliders()
  local sk = self.skeleton
  for _, s in ipairs(self.springs) do
    s.slack = {}
    local i = s.bone
    local x, y, z = rotate(sk.wqx[i], sk.wqy[i], sk.wqz[i], sk.wqw[i], s.rx, s.ry, s.rz)
    x, y, z = sk.wx[i] + x, sk.wy[i] + y, sk.wz[i] + z
    for _, k in ipairs(s.colliders) do
      local c = self.colliders[k]
      local dx, dy, dz = c.x2 - c.x1, c.y2 - c.y1, c.z2 - c.z1
      local len2 = dx * dx + dy * dy + dz * dz
      local t = 0
      if len2 > 1e-9 then t = max(0, min(1, ((x - c.x1) * dx + (y - c.y1) * dy + (z - c.z1) * dz) / len2)) end
      local ox, oy, oz = x - (c.x1 + dx * t), y - (c.y1 + dy * t), z - (c.z1 + dz * t)
      s.slack[c] = sqrt(ox * ox + oy * oy + oz * oz)
    end
  end
end

function Springs:update(dt)
  local sk = self.skeleton
  local floor = sk.base.y
  if #self.springs == 0 then return end
  self:placeColliders()

  self.time = min(self.time + dt, 4 * STEP)
  local steps = math.floor(self.time / STEP)
  self.time = self.time - steps * STEP
  if self.fresh then steps = 1 end

  -- With no step due this frame the tips stay where they are, but the bones still have to be aimed at them
  for step = 1, max(1, steps) do
    local simulate = step <= steps
    for k = 1, #self.follow do
      local s = self.follow[k]
      local i = s.bone
      sk:propagate(i)
      if s.length then
        local hx, hy, hz = sk.wx[i], sk.wy[i], sk.wz[i]
        local rx, ry, rz = rotate(sk.wqx[i], sk.wqy[i], sk.wqz[i], sk.wqw[i], s.rx, s.ry, s.rz)
        if self.fresh then
          s.x, s.y, s.z = hx + rx, hy + ry, hz + rz
          s.px, s.py, s.pz = s.x, s.y, s.z
          s.hx, s.hy, s.hz, s.cx, s.cy, s.cz = hx, hy, hz, 0, 0, 0
        end
        local x, y, z = s.x, s.y, s.z
        if simulate then
          local cx, cy, cz = (hx - s.hx) * s.follow, (hy - s.hy) * s.lift, (hz - s.hz) * s.follow
          x = x + cx + (x - s.px - s.cx) * (1 - DRAG) + (hx + rx - x) * PULL
          y = y + cy + (y - s.py - s.cy) * (1 - DRAG) + (hy + ry - y) * PULL - s.droop * s.length * PULL
          z = z + cz + (z - s.pz - s.cz) * (1 - DRAG) + (hz + rz - z) * PULL
          s.hx, s.hy, s.hz, s.cx, s.cy, s.cz = hx, hy, hz, cx, cy, cz
        end
        local dx, dy, dz = x - hx, y - hy, z - hz
        local fit = s.length / max(1e-6, sqrt(dx * dx + dy * dy + dz * dz))
        x, y, z = hx + dx * fit, hy + dy * fit, hz + dz * fit
        for c = 1, #s.colliders do
          x, y, z = collide(s, self.colliders[s.colliders[c]], x, y, z)
        end
        y = max(y, min(floor + s.radius * .5, hy))        -- lie on the floor instead of sinking through it
        dx, dy, dz = x - hx, y - hy, z - hz
        fit = s.length / max(1e-6, sqrt(dx * dx + dy * dy + dz * dz))
        x, y, z = hx + dx * fit, hy + dy * fit, hz + dz * fit
        if simulate then s.px, s.py, s.pz = s.x, s.y, s.z end
        s.x, s.y, s.z = x, y, z

        -- Aim the bone at its tip.  The local rotation keeps the animated part for the next step.
        local qx, qy, qz, qw = between(rx, ry, rz, x - hx, y - hy, z - hz)
        local bend = 2 * acos(min(1, qw))
        if bend > s.limit then
          qx, qy, qz, qw = power(qx, qy, qz, qw, s.limit / bend)
          x, y, z = rotate(qx, qy, qz, qw, rx, ry, rz)
          s.x, s.y, s.z = hx + x, hy + y, hz + z
        end
        sk.wqx[i], sk.wqy[i], sk.wqz[i], sk.wqw[i] = mul(qx, qy, qz, qw, sk.wqx[i], sk.wqy[i], sk.wqz[i], sk.wqw[i])
      end
    end
    self.fresh = false
  end

  -- Write the result back as local rotations, which is what the model is posed with
  local base = sk.base
  for k = 1, #self.springs do
    local i = self.springs[k].bone
    local p = sk.parent[i]
    local px, py, pz, pw = base.qx, base.qy, base.qz, base.qw
    if p ~= 0 then px, py, pz, pw = sk.wqx[p], sk.wqy[p], sk.wqz[p], sk.wqw[p] end
    sk.lqx[i], sk.lqy[i], sk.lqz[i], sk.lqw[i] = mul(-px, -py, -pz, pw, sk.wqx[i], sk.wqy[i], sk.wqz[i], sk.wqw[i])
  end
end

return Springs
