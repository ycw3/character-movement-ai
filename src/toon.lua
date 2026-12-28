-- MMD-style shading: flat colour, a toon ramp for the shadowed side, a sphere map for sheen, and an ink outline.
-- The arithmetic happens in gamma space, as MMD does it, then is converted back for LÖVR's linear canvas.

local toon = {}

local function build()
  toon.fill = lovr.graphics.newShader('unlit', [[
    uniform texture2D Sphere;
    uniform texture2D Ramp;
    uniform float SphereMode;   // 0 none, 1 multiply, 2 add
    uniform float HasRamp;
    uniform float Opacity;
    uniform vec3 LightDirection;

    vec4 lovrmain() {
      vec4 base = DefaultColor;
      base.a *= Opacity;
      if (base.a < .004) discard;
      vec3 color = linearToGamma(base.rgb);

      vec3 n = normalize(Normal);
      if (!FrontFacing) n = -n;

      if (SphereMode > 0.) {
        vec3 view = normalize(CameraPositionWorld - PositionWorld);
        vec3 side = normalize(cross(vec3(0., 1., 0.), view));
        vec2 uv = vec2(dot(n, side), -dot(n, cross(view, side))) * .49 + .5;   // just inside, so edges never wrap around
        vec3 sphere = linearToGamma(getPixel(Sphere, uv).rgb);
        color = SphereMode > 1.5 ? color + sphere : color * sphere;
      }

      if (HasRamp > 0.) {
        float lit = dot(n, LightDirection);
        color *= linearToGamma(getPixel(Ramp, vec2(.5, clamp(.5 - lit * .5, .02, .98))).rgb);
      }

      return vec4(gammaToLinear(clamp(color, 0., 1.)), base.a);
    }
  ]])

  toon.outline = lovr.graphics.newShader([[
    uniform float EdgeSize;

    vec4 lovrmain() {
      vec4 world = WorldFromLocal * VertexPosition;
      float distance = length(world.xyz - CameraPositionWorld);
      vec3 n = normalize(NormalMatrix * VertexNormal);
      world.xyz += n * EdgeSize * clamp(distance, .3, 4.) * .0021;
      return ClipFromWorld * world;
    }
  ]], [[
    uniform vec4 EdgeColor;
    vec4 lovrmain() { return vec4(gammaToLinear(EdgeColor.rgb), EdgeColor.a); }
  ]])

  toon.white = lovr.graphics.newTexture(1, 1, { usage = { 'sample', 'render', 'transfer' } })
  toon.white:clear(1, 1, 1, 1)
end

function toon.load()
  if not toon.fill then build() end
end

toon.light = { .35, .75, .56 }   -- direction toward the light, for characters facing +Z

function toon.begin(pass)
  pass:setShader(toon.fill)
  local l = toon.light
  local n = 1 / math.sqrt(l[1] * l[1] + l[2] * l[2] + l[3] * l[3])
  pass:send('LightDirection', { l[1] * n, l[2] * n, l[3] * n })
end

return toon
