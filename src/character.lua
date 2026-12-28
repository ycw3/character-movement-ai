-- A character on stage: model, skeleton, springs, face, and the motion it is playing.

local Skeleton = require 'src.skeleton'
local Springs = require 'src.springs'
local toon = require 'src.toon'
local vmd = require 'src.vmd'

local mul = Skeleton.mul

local Character = {}
Character.__index = Character

local FADE = .3          -- seconds to blend from one movement into the next
local LOOK_YAW, LOOK_PITCH = math.rad(65), math.rad(30)

local motions, byId = {}, {}
if lovr.filesystem.isFile('motions/index.lua') then motions = require 'motions.index' end
for _, motion in ipairs(motions) do byId[motion.id] = motion end
Character.motions, Character.motionById = motions, byId

-- Any VMD files dropped into motions/custom/ join the list
if lovr.filesystem.isDirectory('motions/custom') then
  for _, name in ipairs(lovr.filesystem.getDirectoryItems('motions/custom')) do
    local id = name:match('^(.+)%.[vV][mM][dD]$')
    if id then
      local motion = { id = id, label = id, category = 'Custom', loop = true, look = 0, file = 'motions/custom/' .. name }
      motions[#motions + 1], byId[id] = motion, motion
    end
  end
end

local clips = {}
local function getClip(character, motion)
  -- Prefer a version fitted to this character's proportions (see tools/make_motions.py)
  local file = motion.file or ('motions/' .. motion.id .. '.vmd')
  local fitted = character.folder .. '/' .. file
  if lovr.filesystem.isFile(fitted) then file = fitted end
  if not clips[file] then clips[file] = vmd.load(file, character.rig.scale) end
  return clips[file]
end

-- Folder names of every imported character
function Character.list()
  local found = {}
  if lovr.filesystem.isDirectory('characters') then
    for _, name in ipairs(lovr.filesystem.getDirectoryItems('characters')) do
      if lovr.filesystem.isFile('characters/' .. name .. '/rig.lua') then found[#found + 1] = name end
    end
  end
  table.sort(found)
  return found
end

function Character.new(id)
  local folder = 'characters/' .. id
  assert(lovr.filesystem.isFile(folder .. '/rig.lua'), 'no character called ' .. id .. '; import it with tools/import_pmx.py')
  toon.load()
  local rig = lovr.filesystem.load(folder .. '/rig.lua')()
  local self = setmetatable({
    id = id, folder = folder, rig = rig,
    x = 0, y = 0, z = 0, heading = 0,       -- heading 0 faces +Z, toward a player at the origin looking down -Z
    model = lovr.graphics.newModel(folder .. '/model.glb'),
    skeleton = Skeleton.new(rig),
    time = 0, fade = 1, speed = 1,
    look = { yaw = 0, pitch = 0, amount = 0 },
    blink = { next = 1 + math.random() * 3, time = -1 },
    morphIndex = {}, weights = {}, shapeWeights = {}, opacity = {}, outlines = true,
    morphOverride = {}                      -- weights set by game code, e.g. lip sync; added to the motion's
  }, Character)

  self.pose, self.from = self.skeleton:newPose(), self.skeleton:newPose()
  self.springs = Springs.new(rig, self.skeleton)
  self.skeleton:evaluate(self.pose)
  self.springs:measure()
  self.springs:reset()

  for i, morph in ipairs(rig.morphs) do
    self.morphIndex[morph.key] = self.morphIndex[morph.key] or i
    self.morphIndex[morph.name] = self.morphIndex[morph.name] or i
  end

  local textures = {}
  local function texture(name)
    if name and not textures[name] then textures[name] = lovr.graphics.newTexture(folder .. '/' .. name, { mipmaps = false }) end
    return textures[name]
  end
  for i, material in ipairs(rig.materials) do
    material.sphereTexture, material.rampTexture = texture(material.sphere), texture(material.toon)
    self.opacity[i] = material.alpha
  end

  self.scratch = { {}, {} }
  return self
end

------------------------------------------------------------------------------------------------------------- playing

-- Starts a movement by id ('wave'), or plays any VMD file: character:play({ id = 'dance2', file = 'motions/dance2.vmd' })
function Character:play(motion, options)
  options = options or {}
  if type(motion) == 'string' then motion = assert(byId[motion], 'no movement called ' .. motion) end
  local clip = getClip(self, motion)

  -- Blend from wherever the body is right now, taking longer when it has to rise from (or sink to) the floor
  if self.motion and not options.cut then
    self.pose, self.from = self.from, self.pose
    local center = self.skeleton.byName['センター']
    local rise = center and math.abs(clip:height(center, self.skeleton) - self.from.y[center]) or 0
    self.fade, self.fadeTime = 0, options.fade or FADE + math.max(0, rise - .05) * 1.6
  else
    self.fade = 1
  end
  self.motion, self.clip = motion, clip
  self.time = options.time or 0
  self.speed = options.speed or 1
  self.after = options.after            -- movement to play next, instead of the default
  self.gait, self.holding = nil, false
  return self
end

local function finish(self)
  local motion = self.motion
  if motion.turn then                   -- the clip ends rotated; hand the rotation over to the character
    self.heading = self.heading + math.rad(motion.turn)
  end
  local following = self.after or motion.next
  if following == nil then following = 'idle' end
  if following then                     -- next = false holds the last frame, e.g. after lying down
    self.after = nil
    local extra = self.time - self.clip.duration
    self:play(following, { cut = motion.turn ~= nil, time = extra })
  else
    self.time = self.clip.duration
    self.holding = true
  end
end

-- Walks or runs in a direction (world space, metres per second).  Call every frame; zero speed stops.
function Character:steer(vx, vz, dt)
  local speed = math.sqrt(vx * vx + vz * vz)
  if speed < .05 then
    if self.gait then self:play('idle') end
    return
  end
  local gait = speed > 1.8 and 'run' or 'walk'
  if self.gait ~= gait then
    self:play(gait)
    self.gait = gait
  end
  self.speed = math.max(.6, math.min(1.5, speed / byId[gait].speed))
  local turn = (math.atan2(vx, vz) - self.heading + math.pi) % (2 * math.pi) - math.pi
  self.heading = self.heading + turn * (1 - math.exp(-8 * dt))
  self.x, self.z = self.x + vx * dt, self.z + vz * dt
end

-- Look at a point in the world (or nothing, to look ahead)
function Character:lookAt(x, y, z)
  if x then self.lookX, self.lookY, self.lookZ = x, y, z else self.lookX = nil end
end

-- Sets a facial morph by its MMD name, on top of whatever the motion does: character:setMorph('あ', .8)
function Character:setMorph(name, weight)
  self.morphOverride[name] = weight ~= 0 and weight or nil
end

------------------------------------------------------------------------------------------------------------- updating

function Character:blendPose(t)
  local a, b, slerp = self.from, self.pose, Skeleton.slerp
  t = t * t * (3 - 2 * t)
  for i = 1, self.skeleton.n do
    b.x[i] = a.x[i] + (b.x[i] - a.x[i]) * t
    b.y[i] = a.y[i] + (b.y[i] - a.y[i]) * t
    b.z[i] = a.z[i] + (b.z[i] - a.z[i]) * t
    if a.qw[i] ~= 1 or b.qw[i] ~= 1 then
      b.qx[i], b.qy[i], b.qz[i], b.qw[i] =
        slerp(a.qx[i], a.qy[i], a.qz[i], a.qw[i], b.qx[i], b.qy[i], b.qz[i], b.qw[i], t)
    end
  end
  for name, weight in pairs(a.morphs) do
    if not b.morphs[name] then b.morphs[name] = weight * (1 - t) end
  end
  for name, weight in pairs(b.morphs) do
    local was = a.morphs[name] or 0
    if b.morphs[name] ~= was * (1 - t) then b.morphs[name] = was + (weight - was) * t end
  end
end

function Character:updateLook(dt)
  local look, sk = self.look, self.skeleton
  local head, neck, eyes = sk.byName['頭'], sk.byName['首'], sk.byName['両目']
  if not head then return end
  local yaw, pitch, amount = 0, 0, 0
  if self.lookX then
    local dx, dy, dz = self.lookX - sk.wx[head], self.lookY - (sk.wy[head] + .1), self.lookZ - sk.wz[head]
    yaw = (math.atan2(dx, dz) - self.heading + math.pi) % (2 * math.pi) - math.pi
    pitch = math.atan2(dy, math.sqrt(dx * dx + dz * dz))
    -- Give up on things behind, rather than straining toward them
    if math.abs(yaw) < math.rad(110) then amount = self.motion and self.motion.look or 0 end
  end
  local k = 1 - math.exp(-6 * dt)
  look.amount = look.amount + (amount - look.amount) * k
  look.yaw = look.yaw + (math.max(-LOOK_YAW, math.min(LOOK_YAW, yaw)) - look.yaw) * k
  look.pitch = look.pitch + (math.max(-LOOK_PITCH, math.min(LOOK_PITCH, pitch)) - look.pitch) * k

  local pose = self.pose
  local function add(bone, share)
    if not bone then return end
    local y, p = look.yaw * look.amount * share / 2, -look.pitch * look.amount * share / 2
    local x1, y1, z1, w1 = mul(0, math.sin(y), 0, math.cos(y), math.sin(p), 0, 0, math.cos(p))
    pose.qx[bone], pose.qy[bone], pose.qz[bone], pose.qw[bone] =
      mul(x1, y1, z1, w1, pose.qx[bone], pose.qy[bone], pose.qz[bone], pose.qw[bone])
  end
  add(neck, .35)
  add(head, .45)
  add(eyes, .12)
end

function Character:updateFace(dt)
  local rig, weights = self.rig, self.weights
  for i = 1, #rig.morphs do weights[i] = 0 end

  for name, weight in pairs(self.pose.morphs) do
    local i = self.morphIndex[name]
    if i then weights[i] = weights[i] + weight end
  end
  for name, weight in pairs(self.morphOverride) do
    local i = self.morphIndex[name]
    if i then weights[i] = math.min(1, weights[i] + weight) end
  end

  -- Blink every few seconds, unless the eyes are already closing for another reason
  local blink = self.blink
  blink.next = blink.next - dt
  if blink.next <= 0 then blink.time, blink.next = 0, 1.5 + math.random() * 4 end
  if blink.time >= 0 then
    blink.time = blink.time + dt
    local i = self.morphIndex['まばたき']
    local closed = 1 - math.abs(blink.time / .16 * 2 - 1)
    if closed <= 0 then
      blink.time = -1
    elseif i then
      local smile = self.morphIndex['笑い']
      local wink = self.morphIndex['ウィンク'] or self.morphIndex['ウインク']
      local shut = weights[i] + (smile and weights[smile] or 0) + (wink and weights[wink] or 0)
      weights[i] = math.max(weights[i], closed * (1 - math.min(1, shut)))
    end
  end

  -- Group morphs pass their weight on to other morphs
  for i, morph in ipairs(rig.morphs) do
    if morph.group and weights[i] ~= 0 then
      for _, child in ipairs(morph.group) do
        if not rig.morphs[child[1]].group then weights[child[1]] = weights[child[1]] + weights[i] * child[2] end
      end
    end
  end

  local pose = self.pose
  for i, material in ipairs(rig.materials) do self.opacity[i] = material.alpha end
  for i, morph in ipairs(rig.morphs) do
    local w = weights[i]
    if morph.shapes then
      for _, shape in ipairs(morph.shapes) do
        if self.shapeWeights[shape] ~= w then
          self.shapeWeights[shape] = w
          self.model:setBlendShapeWeight(shape, w)
        end
      end
    elseif w ~= 0 and morph.bones then      -- e.g. teeth and tongue moving with the mouth
      for _, m in ipairs(morph.bones) do
        local b = m[1]
        pose.x[b], pose.y[b], pose.z[b] = pose.x[b] + m[2] * w, pose.y[b] + m[3] * w, pose.z[b] + m[4] * w
        local x, y, z, s = Skeleton.slerp(0, 0, 0, 1, m[5], m[6], m[7], m[8], w)
        pose.qx[b], pose.qy[b], pose.qz[b], pose.qw[b] = mul(pose.qx[b], pose.qy[b], pose.qz[b], pose.qw[b], x, y, z, s)
      end
    elseif w ~= 0 and morph.materials then  -- e.g. blush fading in
      for _, m in ipairs(morph.materials) do
        local o = self.opacity[m[1]]
        self.opacity[m[1]] = m[2] == 1 and o + m[3] * w or o * (1 + (m[3] - 1) * w)
      end
    end
  end
end

function Character:update(dt)
  if self.motion then
    self.time = self.time + dt * self.speed
    if self.motion.loop then
      self.time = self.time % math.max(self.clip.duration, 1e-3)
    elseif self.time >= self.clip.duration and not self.holding then
      finish(self)
    end
  end

  local sk = self.skeleton
  sk:resetPose(self.pose)
  if self.motion then
    self.clip:sample(math.min(self.time, self.clip.duration), sk, self.pose)
    if self.fade < 1 then
      self.fade = math.min(1, self.fade + dt / self.fadeTime)
      self:blendPose(self.fade)
    end
  end

  -- Looking around, blinking and lip sync are layered on a copy, so they never leak into the next blend
  local played = self.pose
  self.layered = self.layered or sk:newPose()
  for key, values in pairs(played) do
    local copy = self.layered[key]
    if key == 'morphs' or key == 'ikOff' then
      for k in pairs(copy) do copy[k] = nil end
      for k, v in pairs(values) do copy[k] = v end
    else
      for i = 1, sk.n do copy[i] = values[i] end
    end
  end
  self.pose = self.layered
  self:updateFace(dt)
  self:updateLook(dt)

  local base, half = sk.base, self.heading / 2
  if math.abs(base.x - self.x) + math.abs(base.z - self.z) + math.abs(base.y - self.y) > .5 then self.springs:reset() end
  base.x, base.y, base.z, base.qy, base.qw = self.x, self.y, self.z, math.sin(half), math.cos(half)
  sk:evaluate(self.pose)
  self.springs:update(dt)
  self.pose = played

  -- Hand the pose to the model.  Bones are nodes 1..n in the order of the rig.
  local model, position, orientation = self.model, self.scratch[1], self.scratch[2]
  for i = 1, sk.n do
    position[1], position[2], position[3] = sk.lx[i], sk.ly[i], sk.lz[i]
    orientation[1], orientation[2], orientation[3], orientation[4] = sk.lqx[i], sk.lqy[i], sk.lqz[i], sk.lqw[i]
    model:setNodePose(i, position, orientation)
  end
end

-- A stool, for the movements that need something to sit on
function Character:drawProp(pass)
  if not (self.motion and self.motion.prop == 'stool') then return end
  local bones, by = self.rig.bones, self.skeleton.byName
  local hip, knee, foot = bones[by['左足']].pos, bones[by['左ひざ']].pos, bones[by['左足首']].pos
  local leg = (hip[2] - foot[2]) / .764                     -- compared with the skeleton the movements were written for
  local height, back = hip[2] - .38 * leg - .085, .36 * leg -- see seated() in tools/make_motions.py
  local x, z = self.x - math.sin(self.heading) * back, self.z - math.cos(self.heading) * back
  pass:setColor(.42, .32, .25)
  pass:cylinder(x, height - .02, z, .17, .04, math.pi / 2, 1, 0, 0)
  pass:setColor(.30, .23, .18)
  pass:cylinder(x, (height - .04) / 2, z, .035, height - .04, math.pi / 2, 1, 0, 0)
  pass:cylinder(x, .01, z, .13, .02, math.pi / 2, 1, 0, 0)
end

-- World position of a bone, by its MMD name
function Character:getBone(name)
  local i = self.skeleton.byName[name]
  if i then return self.skeleton.wx[i], self.skeleton.wy[i], self.skeleton.wz[i] end
end

-------------------------------------------------------------------------------------------------------------- drawing

function Character:draw(pass)
  local model = self.model
  pass:push('state')
  pass:push()
  pass:translate(self.x, self.y, self.z)
  pass:rotate(self.heading, 0, 1, 0)

  toon.begin(pass)
  for i, material in ipairs(self.rig.materials) do
    local opacity = self.opacity[i]
    if opacity > .004 then
      pass:setFaceCull(material.twosided and 'none' or 'back')
      pass:setBlendMode((material.blend or opacity < 1) and 'alpha' or 'none')
      pass:send('Opacity', math.min(1, opacity))
      pass:send('Ramp', material.rampTexture or toon.white)
      pass:send('HasRamp', material.rampTexture and 1 or 0)
      pass:send('Sphere', material.sphereTexture or toon.white)
      pass:send('SphereMode', material.sphereTexture and material.spheremode or 0)
      pass:drawPart(model, material.mesh, material.part)
    end
  end

  if self.outlines then
    pass:setShader(toon.outline)
    pass:setFaceCull('front')
    pass:setBlendMode('alpha')
    for i, material in ipairs(self.rig.materials) do
      local edge = material.edge
      if edge and self.opacity[i] >= .98 then
        pass:send('EdgeSize', edge[5])
        pass:send('EdgeColor', { edge[1], edge[2], edge[3], edge[4] })
        pass:drawPart(model, material.mesh, material.part)
      end
    end
  end

  pass:pop()
  pass:pop('state')
end

return Character
