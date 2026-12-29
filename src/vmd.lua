-- Reads and samples VMD files, MikuMikuDance's motion format: per-bone position/rotation keyframes at 30 fps with
-- Bezier easing, plus per-morph weight keyframes.  Works for the clips in motions/ and for any VMD made for MMD.

local vmd = {}

local FPS = 30

local Clip = {}
Clip.__index = Clip

local function cstring(s)
  return s:match('^[^%z]*')
end

-- MMD is left-handed; negating Z converts to LÖVR's space (see import_pmx.py)
function vmd.load(path, scale)
  local blob = assert(lovr.filesystem.newBlob(path))
  local data = blob:getString()
  assert(data:sub(1, 21) == 'Vocaloid Motion Data ', path .. ' is not a VMD file')
  local at = data:sub(1, 25) == 'Vocaloid Motion Data 0002' and 50 or 40 -- header and model name

  local clip = setmetatable({ bones = {}, morphs = {}, ik = {}, duration = 0, path = path }, Clip)
  local last = 0

  local count = blob:getU32(at)
  at = at + 4
  for _ = 1, count do
    local name = cstring(data:sub(at + 1, at + 15))
    local frame = blob:getU32(at + 15)
    local x, y, z, qx, qy, qz, qw = blob:getF32(at + 19, 7)
    local length = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if length < 1e-6 then qx, qy, qz, qw, length = 0, 0, 0, 1, 1 end

    -- Easing curves for x, y, z and rotation.  The 64 bytes repeat the same 16 values, shifted by one each row;
    -- reading each curve from the start of its own row avoids bytes that newer versions of MMD overwrite.
    local curves
    for c = 0, 3 do
      local base = at + 47 + c * 16 + 1
      local x1, y1, x2, y2 = data:byte(base), data:byte(base + 4), data:byte(base + 8), data:byte(base + 12)
      if x1 ~= y1 or x2 ~= y2 then
        curves = curves or {}
        curves[c + 1] = { x1 / 127, y1 / 127, x2 / 127, y2 / 127 }
      end
    end

    local track = clip.bones[name]
    if not track then track = { cursor = 1 } clip.bones[name] = track end
    track[#track + 1] = {
      frame = frame, curves = curves,
      x = x * scale, y = y * scale, z = -z * scale,
      qx = -qx / length, qy = -qy / length, qz = qz / length, qw = qw / length
    }
    last = math.max(last, frame)
    at = at + 111
  end

  count = at + 4 <= #data and blob:getU32(at) or 0
  at = at + 4
  for _ = 1, count do
    local name = cstring(data:sub(at + 1, at + 15))
    local frame = blob:getU32(at + 15)
    local track = clip.morphs[name]
    if not track then track = { cursor = 1 } clip.morphs[name] = track end
    track[#track + 1] = { frame = frame, weight = blob:getF32(at + 19) }
    last = math.max(last, frame)
    at = at + 23
  end

  -- Skip camera, light and shadow keyframes to reach the IK on/off switches
  for _, size in ipairs({ 61, 28, 9 }) do
    if at + 4 <= #data then at = at + 4 + blob:getU32(at) * size end
  end
  if at + 4 <= #data then
    count = blob:getU32(at)
    at = at + 4
    for _ = 1, count do
      local frame, switches = blob:getU32(at), blob:getU32(at + 5)
      at = at + 9
      for _ = 1, switches do
        local name = cstring(data:sub(at + 1, at + 20))
        clip.ik[name] = clip.ik[name] or {}
        table.insert(clip.ik[name], { frame = frame, on = data:byte(at + 21) ~= 0 })
        at = at + 21
      end
    end
  end

  local function byFrame(a, b) return a.frame < b.frame end
  for _, group in ipairs({ clip.bones, clip.morphs, clip.ik }) do
    for _, track in pairs(group) do table.sort(track, byFrame) end
  end

  clip.duration = last / FPS
  return clip
end

-- Finds the keyframes around a frame.  Playback is mostly sequential, so start from where we were.
local function seek(track, frame)
  local i = track.cursor
  if i > #track or track[i].frame > frame then i = 1 end
  while track[i + 1] and track[i + 1].frame <= frame do i = i + 1 end
  track.cursor = i
  return track[i], track[i + 1]
end

local function ease(curve, t)
  if not curve then return t end
  local x1, y1, x2, y2 = curve[1], curve[2], curve[3], curve[4]
  local lo, hi, s = 0, 1, t
  for _ = 1, 14 do
    local r = 1 - s
    local x = 3 * r * r * s * x1 + 3 * r * s * s * x2 + s * s * s
    if x < t then lo = s else hi = s end
    s = (lo + hi) / 2
  end
  local r = 1 - s
  return 3 * r * r * s * y1 + 3 * r * s * s * y2 + s * s * s
end

-- Height of a bone in the first frame, relative to its rest position
function Clip:height(bone, skeleton)
  local track = self.bones[skeleton.bones[bone].key]
  return track and track[1].y or 0
end

-- Writes the pose at a time (in seconds) into a pose made by Skeleton:newPose
function Clip:sample(time, skeleton, pose)
  local frame = time * FPS

  for name, track in pairs(self.bones) do
    local i = skeleton.byKey[name]
    if i then
      local a, b = seek(track, frame)
      if b and frame > a.frame then
        local t = (frame - a.frame) / (b.frame - a.frame)
        local curves = b.curves
        local tx, ty, tz, tr = t, t, t, t
        if curves then tx, ty, tz, tr = ease(curves[1], t), ease(curves[2], t), ease(curves[3], t), ease(curves[4], t) end
        pose.x[i] = a.x + (b.x - a.x) * tx
        pose.y[i] = a.y + (b.y - a.y) * ty
        pose.z[i] = a.z + (b.z - a.z) * tz
        pose.qx[i], pose.qy[i], pose.qz[i], pose.qw[i] = skeleton.slerp(a.qx, a.qy, a.qz, a.qw, b.qx, b.qy, b.qz, b.qw, tr)
      else
        pose.x[i], pose.y[i], pose.z[i] = a.x, a.y, a.z
        pose.qx[i], pose.qy[i], pose.qz[i], pose.qw[i] = a.qx, a.qy, a.qz, a.qw
      end
    end
  end

  for name, track in pairs(self.morphs) do
    local a, b = seek(track, frame)
    local weight = a.weight
    if b and frame > a.frame then weight = weight + (b.weight - weight) * (frame - a.frame) / (b.frame - a.frame) end
    pose.morphs[name] = weight
  end

  for name, track in pairs(self.ik) do
    local i, on = skeleton.byKey[name], true
    for _, key in ipairs(track) do
      if key.frame <= frame then on = key.on end
    end
    if i then pose.ikOff[i] = not on end
  end
end

return vmd
