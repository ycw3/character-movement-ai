-- What to show, and how much of it.  Everything here is optional.
local mobile = lovr.system and lovr.system.getOS() == 'Android'

return {
  -- Characters to put on stage at the start, by folder name in characters/.  Leave nil to pick automatically.
  stage = nil,

  -- How many to pick automatically.  Each has 35-77k vertices, so standalone headsets should show one or two.
  automatic = mobile and 1 or 5,

  -- Ink outlines draw every character twice
  outlines = not mobile
}
