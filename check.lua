-- Checks every movement on every imported character, without graphics:  lovr . check
--
-- Looks for loops that don't close, gestures that don't end where idle begins, feet that miss their targets, slide or
-- sink into the floor, and numbers that aren't.

local Skeleton = require 'src.skeleton'
local vmd = require 'src.vmd'
local motions = require 'motions.index'

local STANDING_END = { sit_down = true, sit_idle = true, kneel = true, lie_down = true, sleep = true, crouch = true }

local function difference(a, b, sk)
  local worst, where = 0, nil
  for i = 1, sk.n do
    local d = math.abs(a.qx[i] * b.qx[i] + a.qy[i] * b.qy[i] + a.qz[i] * b.qz[i] + a.qw[i] * b.qw[i])
    local angle = 2 * math.deg(math.acos(math.min(1, d)))
    local move = math.sqrt((a.x[i] - b.x[i]) ^ 2 + (a.y[i] - b.y[i]) ^ 2 + (a.z[i] - b.z[i]) ^ 2) * 1000
    if math.max(angle, move) > worst then worst, where = math.max(angle, move), sk.bones[i].name end
  end
  return worst, where                      -- degrees or millimetres, whichever is larger
end

return function()
  local problems, checked, worstReach = 0, 0, 0
  local function report(...) problems = problems + 1 print('  ' .. string.format(...)) end

  for _, id in ipairs(lovr.filesystem.getDirectoryItems('characters')) do
    local rig = lovr.filesystem.load('characters/' .. id .. '/rig.lua')()
    local sk = Skeleton.new(rig)
    local first, last, pose, idle = sk:newPose(), sk:newPose(), sk:newPose(), sk:newPose()
    vmd.load('characters/' .. id .. '/motions/idle.vmd', rig.scale):sample(0, sk, idle)
    print(id)

    for _, motion in ipairs(motions) do
      local clip = vmd.load('characters/' .. id .. '/motions/' .. motion.id .. '.vmd', rig.scale)
      checked = checked + 1
      sk:resetPose(first) sk:resetPose(last)
      clip:sample(0, sk, first)
      clip:sample(clip.duration, sk, last)

      if motion.loop then
        local d, bone = difference(first, last, sk)
        if d > .5 then report('%s: loop jumps by %.1f at %s', motion.id, d, bone) end
      elseif not STANDING_END[motion.id] and not motion.turn then
        local d, bone = difference(last, idle, sk)
        if d > .5 then report('%s: ends %.1f away from idle at %s', motion.id, d, bone) end
      end

      local low, reach, slide, slides, before = 1, 0, 0, 0, {}
      for frame = 0, math.floor(clip.duration * 30 + .5) do
        sk:resetPose(pose)
        clip:sample(frame / 30, sk, pose)
        sk:evaluate(pose)
        for i = 1, sk.n do
          if sk.wx[i] ~= sk.wx[i] or sk.wqw[i] ~= sk.wqw[i] then report('%s: invalid number at %s', motion.id, sk.bones[i].name) return problems end
        end
        for _, side in ipairs({ '左', '右' }) do
          local foot, goal, toe = sk.byName[side .. '足首'], sk.byName[side .. '足ＩＫ'], sk.byName[side .. 'つま先']
          local dx, dy, dz = sk.wx[foot] - sk.wx[goal], sk.wy[foot] - sk.wy[goal], sk.wz[foot] - sk.wz[goal]
          reach = math.max(reach, math.sqrt(dx * dx + dy * dy + dz * dz))
          low = math.min(low, sk.wy[toe] - rig.bones[toe].pos[2], sk.wy[foot] - .02)
          -- A planted, flat foot has to move backward exactly as fast as the character moves forward
          if (motion.id == 'walk' or motion.id == 'run') then
            local flat = math.abs(sk.wy[foot] - rig.bones[foot].pos[2]) < .002
            local was = before[side]
            if was and was.flat and flat then slide, slides = slide + (was.z - sk.wz[foot]) * 30, slides + 1 end
            before[side] = { flat = flat, z = sk.wz[foot] }
          end
        end
      end
      worstReach = math.max(worstReach, reach)
      if reach > .03 then report('%s: a foot is %.0f mm short of its target', motion.id, reach * 1000) end
      if low < -.03 then report('%s: a foot is %.0f mm under the floor', motion.id, -low * 1000) end
      if slides > 0 and math.abs(slide / slides - motion.speed) > motion.speed * .06 then
        report('%s: feet move at %.2f m/s but the character at %.2f', motion.id, slide / slides, motion.speed)
      end
    end
  end
  print(('%d movements checked, %d problems; feet reach within %.0f mm'):format(checked, problems, worstReach * 1000))
  return problems
end
