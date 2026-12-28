-- Evaluates an MMD skeleton: animated pose -> append bones -> IK -> world transforms, in the order the model asks for.
--
-- "Append" (付与) bones copy a fraction of another bone's motion; most of these models skin their legs to append bones
-- (足D etc.) that copy the IK-driven ones.  IK bones are goals: animating 左足ＩＫ moves the foot and the knee follows.

local sqrt, abs, sin, cos, acos, atan2, min, max, pi =
  math.sqrt, math.abs, math.sin, math.cos, math.acos, math.atan2 or math.atan, math.min, math.max, math.pi

local Skeleton = {}
Skeleton.__index = Skeleton

---------------------------------------------------------------------------------------------------- quaternion helpers

local function mul(ax, ay, az, aw, bx, by, bz, bw)
  return
    aw * bx + ax * bw + ay * bz - az * by,
    aw * by + ay * bw + az * bx - ax * bz,
    aw * bz + az * bw + ax * by - ay * bx,
    aw * bw - ax * bx - ay * by - az * bz
end

local function rotate(qx, qy, qz, qw, x, y, z)
  local tx, ty, tz = 2 * (qy * z - qz * y), 2 * (qz * x - qx * z), 2 * (qx * y - qy * x)
  return x + qw * tx + qy * tz - qz * ty, y + qw * ty + qz * tx - qx * tz, z + qw * tz + qx * ty - qy * tx
end

local function slerp(ax, ay, az, aw, bx, by, bz, bw, t)
  local d = ax * bx + ay * by + az * bz + aw * bw
  local s = 1
  if d < 0 then d, s = -d, -1 end
  local wa, wb = 1 - t, t
  if d < .9995 then
    local angle = acos(d)
    local inv = 1 / sin(angle)
    wa, wb = sin(wa * angle) * inv, sin(t * angle) * inv
  end
  wb = wb * s
  local x, y, z, w = ax * wa + bx * wb, ay * wa + by * wb, az * wa + bz * wb, aw * wa + bw * wb
  local n = 1 / sqrt(x * x + y * y + z * z + w * w)
  return x * n, y * n, z * n, w * n
end

-- The shortest rotation taking direction a to direction b
local function between(ax, ay, az, bx, by, bz)
  local la, lb = sqrt(ax * ax + ay * ay + az * az), sqrt(bx * bx + by * by + bz * bz)
  if la < 1e-9 or lb < 1e-9 then return 0, 0, 0, 1 end
  local k = 1 / (la * lb)
  local d = (ax * bx + ay * by + az * bz) * k
  if d < -.99999 then
    -- Opposite directions: half a turn about anything perpendicular
    local x, y, z = 0, az, -ay
    if abs(ax) > .9 * la then x, y, z = -az, 0, ax end
    local n = 1 / sqrt(x * x + y * y + z * z)
    return x * n, y * n, z * n, 0
  end
  local x, y, z, w = (ay * bz - az * by) * k, (az * bx - ax * bz) * k, (ax * by - ay * bx) * k, 1 + d
  local n = 1 / sqrt(x * x + y * y + z * z + w * w)
  return x * n, y * n, z * n, w * n
end

-- Scales the angle of a rotation; negative scales turn the other way
local function power(x, y, z, w, scale)
  if w < 0 then x, y, z, w = -x, -y, -z, -w end
  local s = sqrt(x * x + y * y + z * z)
  if s < 1e-9 then return 0, 0, 0, 1 end
  local half = atan2(s, w) * scale
  local k = sin(half) / s
  return x * k, y * k, z * k, cos(half)
end

Skeleton.mul, Skeleton.rotate, Skeleton.slerp, Skeleton.between, Skeleton.power = mul, rotate, slerp, between, power

-------------------------------------------------------------------------------------------------------------- set up

local function column(n, value)
  local t = {}
  for i = 1, n do t[i] = value end
  return t
end

function Skeleton.new(rig)
  local bones = rig.bones
  local n = #bones
  local self = setmetatable({
    n = n, order = rig.order, bones = bones, byKey = {}, byName = {}, parent = {}, append = {}, ik = {},
    ox = {}, oy = {}, oz = {},                                                              -- rest offset from parent
    lx = {}, ly = {}, lz = {}, lqx = column(n, 0), lqy = column(n, 0), lqz = column(n, 0), lqw = column(n, 1), -- local
    wx = {}, wy = {}, wz = {}, wqx = column(n, 0), wqy = column(n, 0), wqz = column(n, 0), wqw = column(n, 1), -- world
    base = { x = 0, y = 0, z = 0, qx = 0, qy = 0, qz = 0, qw = 1 }                          -- where the character is
  }, Skeleton)

  local rank = {}
  for at, i in ipairs(rig.order) do rank[i] = at end

  for i, bone in ipairs(bones) do
    self.byKey[bone.key] = self.byKey[bone.key] or i
    self.byName[bone.name] = self.byName[bone.name] or i
    self.parent[i] = bone.parent or 0
    self.append[i] = bone.append or false
    local p = bone.parent and bones[bone.parent].pos or { 0, 0, 0 }
    self.ox[i], self.oy[i], self.oz[i] = bone.pos[1] - p[1], bone.pos[2] - p[2], bone.pos[3] - p[3]
    self.lx[i], self.ly[i], self.lz[i] = self.ox[i], self.oy[i], self.oz[i]
    self.wx[i], self.wy[i], self.wz[i] = bone.pos[1], bone.pos[2], bone.pos[3]
    self.ik[i] = false
  end

  for i, bone in ipairs(bones) do
    if bone.ik and #bone.ik.links > 0 then
      local ik = { bone = i, target = bone.ik.target, loops = bone.ik.loops, step = bone.ik.step, links = bone.ik.links, below = {} }
      local moves = {}
      for _, link in ipairs(ik.links) do moves[link.bone] = true end
      for _, j in ipairs(rig.order) do
        if moves[j] or moves[self.parent[j]] then
          moves[j] = true
          if rank[j] <= rank[i] or j == ik.target then ik.below[#ik.below + 1] = j end
        end
      end
      -- A knee that only bends about X between a hip and a foot can be solved exactly instead of iterating
      local knee, hip = ik.links[1], ik.links[2]
      ik.leg = #ik.links == 2 and knee.min and not hip.min and knee.min[2] == 0 and knee.max[2] == 0 and
        knee.min[3] == 0 and knee.max[3] == 0 and self.parent[knee.bone] == hip.bone and self.parent[ik.target] == knee.bone
      self.ik[i] = ik
    end
  end

  return self
end

function Skeleton:newPose()
  local n = self.n
  return {
    x = column(n, 0), y = column(n, 0), z = column(n, 0),
    qx = column(n, 0), qy = column(n, 0), qz = column(n, 0), qw = column(n, 1),
    morphs = {}, ikOff = {}
  }
end

function Skeleton:resetPose(pose)
  for i = 1, self.n do
    pose.x[i], pose.y[i], pose.z[i], pose.qx[i], pose.qy[i], pose.qz[i], pose.qw[i] = 0, 0, 0, 0, 0, 0, 1
  end
  for k in pairs(pose.morphs) do pose.morphs[k] = nil end
  for k in pairs(pose.ikOff) do pose.ikOff[k] = nil end
end

---------------------------------------------------------------------------------------------------------- evaluation

-- World transform of a bone from its local one and its parent
function Skeleton:propagate(i)
  local p = self.parent[i]
  local px, py, pz, qx, qy, qz, qw
  if p == 0 then
    local b = self.base
    px, py, pz, qx, qy, qz, qw = b.x, b.y, b.z, b.qx, b.qy, b.qz, b.qw
  else
    px, py, pz, qx, qy, qz, qw = self.wx[p], self.wy[p], self.wz[p], self.wqx[p], self.wqy[p], self.wqz[p], self.wqw[p]
  end
  local x, y, z = rotate(qx, qy, qz, qw, self.lx[i], self.ly[i], self.lz[i])
  self.wx[i], self.wy[i], self.wz[i] = px + x, py + y, pz + z
  self.wqx[i], self.wqy[i], self.wqz[i], self.wqw[i] = mul(qx, qy, qz, qw, self.lqx[i], self.lqy[i], self.lqz[i], self.lqw[i])
end

-- Turns a bone in world space, keeping its position
function Skeleton:turn(i, qx, qy, qz, qw)
  local p = self.parent[i]
  local x, y, z, w = mul(qx, qy, qz, qw, self.wqx[i], self.wqy[i], self.wqz[i], self.wqw[i])
  local px, py, pz, pw = self.base.qx, self.base.qy, self.base.qz, self.base.qw
  if p ~= 0 then px, py, pz, pw = self.wqx[p], self.wqy[p], self.wqz[p], self.wqw[p] end
  x, y, z, w = mul(-px, -py, -pz, pw, x, y, z, w)
  local n = 1 / sqrt(x * x + y * y + z * z + w * w)
  self.lqx[i], self.lqy[i], self.lqz[i], self.lqw[i] = x * n, y * n, z * n, w * n
end

function Skeleton:refresh(list)
  for k = 1, #list do self:propagate(list[k]) end
end

function Skeleton:solveLeg(ik)
  local knee, hip, foot = ik.links[1].bone, ik.links[2].bone, ik.target
  local gx, gy, gz = self.wx[ik.bone] - self.wx[hip], self.wy[ik.bone] - self.wy[hip], self.wz[ik.bone] - self.wz[hip]
  local ax, ay, az = self.lx[knee], self.ly[knee], self.lz[knee]   -- hip to knee
  local bx, by, bz = self.lx[foot], self.ly[foot], self.lz[foot]   -- knee to ankle

  -- |a + Rx(angle) b| = distance to the goal; everything but one cosine is known
  local k = ax * bx
  local p, q = ay * by + az * bz, az * by - ay * bz
  local m = sqrt(p * p + q * q)
  local d2 = gx * gx + gy * gy + gz * gz
  local c = ((d2 - (ax * ax + ay * ay + az * az) - (bx * bx + by * by + bz * bz)) / 2 - k) / m
  local limits = ik.links[1]
  local lo, hi = limits.min[1], limits.max[1]
  local swing = acos(max(-1, min(1, c)))
  local angle = atan2(q, p) + (hi > -lo and swing or -swing)
  angle = max(lo, min(hi, angle))

  self.lqx[knee], self.lqy[knee], self.lqz[knee], self.lqw[knee] = sin(angle / 2), 0, 0, cos(angle / 2)
  local x, y, z = rotate(self.lqx[knee], 0, 0, self.lqw[knee], bx, by, bz)
  x, y, z = rotate(self.wqx[hip], self.wqy[hip], self.wqz[hip], self.wqw[hip], ax + x, ay + y, az + z)
  self:turn(hip, between(x, y, z, gx, gy, gz))
  self:refresh(ik.below)
end

local function clampEuler(x, y, z, w, link)
  -- Decompose as Y * X * Z, clamp each angle, and recompose
  local sx = max(-1, min(1, 2 * (w * x - y * z)))
  local ex = math.asin(sx)
  local ey = atan2(2 * (w * y + x * z), 1 - 2 * (x * x + y * y))
  local ez = atan2(2 * (w * z + x * y), 1 - 2 * (x * x + z * z))
  ex = max(link.min[1], min(link.max[1], ex)) / 2
  ey = max(link.min[2], min(link.max[2], ey)) / 2
  ez = max(link.min[3], min(link.max[3], ez)) / 2
  local ax, ay, az, aw = mul(0, sin(ey), 0, cos(ey), sin(ex), 0, 0, cos(ex))
  return mul(ax, ay, az, aw, 0, 0, sin(ez), cos(ez))
end

-- Cyclic coordinate descent: aim each joint in turn at the goal
function Skeleton:solveChain(ik)
  local goal, foot = ik.bone, ik.target
  local tolerance = 1e-10
  for _ = 1, ik.loops do
    for l = 1, #ik.links do
      local link = ik.links[l]
      local i = link.bone
      local x, y, z = self.wx[i], self.wy[i], self.wz[i]
      local qx, qy, qz, qw = between(
        self.wx[foot] - x, self.wy[foot] - y, self.wz[foot] - z,
        self.wx[goal] - x, self.wy[goal] - y, self.wz[goal] - z)
      local angle = 2 * atan2(sqrt(qx * qx + qy * qy + qz * qz), abs(qw))
      if angle > 1e-6 then
        if angle > ik.step then qx, qy, qz, qw = power(qx, qy, qz, qw, ik.step / angle) end
        self:turn(i, qx, qy, qz, qw)
        if link.min then
          self.lqx[i], self.lqy[i], self.lqz[i], self.lqw[i] =
            clampEuler(self.lqx[i], self.lqy[i], self.lqz[i], self.lqw[i], link)
        end
        self:refresh(ik.below)
      end
    end
    local dx, dy, dz = self.wx[foot] - self.wx[goal], self.wy[foot] - self.wy[goal], self.wz[foot] - self.wz[goal]
    if dx * dx + dy * dy + dz * dz < tolerance then break end
  end
end

function Skeleton:evaluate(pose)
  local order, append, iks = self.order, self.append, self.ik
  local lqx, lqy, lqz, lqw = self.lqx, self.lqy, self.lqz, self.lqw
  for k = 1, #order do
    local i = order[k]
    local x, y, z = pose.x[i], pose.y[i], pose.z[i]
    local qx, qy, qz, qw = pose.qx[i], pose.qy[i], pose.qz[i], pose.qw[i]
    local a = append[i]
    if a then
      local s = a.bone
      if a.rotate then
        local ax, ay, az, aw = power(lqx[s], lqy[s], lqz[s], lqw[s], a.weight)
        qx, qy, qz, qw = mul(qx, qy, qz, qw, ax, ay, az, aw)
      end
      if a.move then
        x = x + (self.lx[s] - self.ox[s]) * a.weight
        y = y + (self.ly[s] - self.oy[s]) * a.weight
        z = z + (self.lz[s] - self.oz[s]) * a.weight
      end
    end
    self.lx[i], self.ly[i], self.lz[i] = self.ox[i] + x, self.oy[i] + y, self.oz[i] + z
    lqx[i], lqy[i], lqz[i], lqw[i] = qx, qy, qz, qw
    self:propagate(i)

    local ik = iks[i]
    if ik and not pose.ikOff[i] then
      self:propagate(ik.target)
      if ik.leg then self:solveLeg(ik) else self:solveChain(ik) end
    end
  end
end

return Skeleton
