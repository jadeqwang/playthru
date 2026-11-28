shader_type spatial;
render_mode unshaded, cull_disabled, fog_disabled;
// playthru look: procedural open sea (summed directional waves + value-noise ripples -> normal; fresnel mix of a body colour and
// the sky_common sky; sun glint lobe + sparkle). Put it on a large flat PlaneMesh. PlaythruLook.apply_sky(material) copies the
// preset's sky_* values (sun direction, colours, time) onto it. Distances in preset units (world * unit_scale).
#include "sky_common.gdshaderinc"
uniform float unit_scale = 1.0;
uniform vec3 deep_color = vec3(0.004, 0.026, 0.075);
uniform vec3 shallow_color = vec3(0.008, 0.070, 0.095);
uniform vec3 glint_color = vec3(1.7, 1.05, 0.55);
uniform float far_distance = 6000.0;
varying vec3 v_w;
void vertex(){ v_w = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz * unit_scale; }
vec2 wave(vec2 p, vec2 d, float f, float a, float s){ float ph = dot(p,d)*f + sky_time*s; return d * (a*f*cos(ph)); }
void fragment(){
  vec3 V = v_w - CAMERA_POSITION_WORLD * unit_scale; float dist = length(V); V /= max(dist, 1e-5);
  vec2 p = v_w.xz;
  float near = 1.0 / (1.0 + dist*0.0004);
  vec2 g = vec2(0.0);
  g += wave(p, normalize(vec2(1.0,0.3)), 0.010, 1.6, 0.8);
  g += wave(p, normalize(vec2(0.6,-1.0)), 0.019, 0.9, 1.2);
  g += wave(p, normalize(vec2(-0.8,0.5)), 0.041, 0.5, 1.8);
  g += wave(p, normalize(vec2(0.2,1.0)), 0.083, 0.28, 2.5) * near;
  vec2 q = p*0.02 + vec2(sky_time*0.05, -sky_time*0.03);
  g += (vec2(vnoise(q*3.1), vnoise(q*3.1+7.3)) - 0.5) * 0.18;
  g += (vec2(vnoise(q*9.7), vnoise(q*9.7+3.1)) - 0.5) * 0.30 * near;
  g += (vec2(vnoise(q*31.0), vnoise(q*31.0+5.7)) - 0.5) * 0.25 * near * near;
  vec3 N = normalize(vec3(-g.x, 1.0, -g.y));
  vec3 R = reflect(V, N); R.y = abs(R.y) + 0.003;
  float cosT = max(dot(-V, N), 0.0);
  float fr = 0.02 + 0.98 * pow(1.0 - cosT, 5.0);
  vec3 body = mix(deep_color, shallow_color, pow(max(dot(N, sky_sun_dir),0.0), 2.0) * 0.6) * (0.6 + 0.6*max(sky_sun_dir.y,0.0)*4.0);
  vec3 col = mix(body, skyColor(R, false), fr);
  float far = clamp(dist / far_distance, 0.0, 1.0);
  float spec = max(dot(R, sky_sun_dir), 0.0);
  float lobe = pow(spec, mix(3000.0, 700.0, far)) * mix(90.0, 12.0, far);
  float sparkle = step(0.86, vnoise(p * 0.9 + sky_time * 3.0)) * pow(spec, 500.0) * 40.0 * near;
  col += glint_color * (lobe + sparkle);
  ALBEDO = col;
}
