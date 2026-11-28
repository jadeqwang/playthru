shader_type sky;
// playthru look: background = the procedural sky (sky_common); radiance (ambient + reflections) = the sky darkened below the
// horizon, a sun lobe, times env_intensity, plus a two-tone hemisphere term (irradiance of a two-tone sphere = the classic
// hemisphere-light formula). Godot ignores ambient_light_energy for the sky part when sky_contribution = 1, so the ambient
// strength is applied here (env_intensity), not on the Environment.
#include "sky_common.gdshaderinc"
uniform vec3 hemi_sky = vec3(0.42, 0.56, 1.0);
uniform vec3 hemi_ground = vec3(0.64, 0.52, 0.42);
uniform float hemi_intensity = 0.3;
uniform float env_intensity = 0.55;
uniform vec3 env_ground = vec3(0.20, 0.19, 0.14);
uniform vec3 env_sun_lobe = vec3(12.0, 7.0, 3.0);
void sky(){
  vec3 d = normalize(EYEDIR);
  if (AT_CUBEMAP_PASS) {
    vec3 c = skyColor(d, false); if (d.y < 0.0) c = mix(env_ground, c, exp(d.y * 30.0));
    c += env_sun_lobe * pow(max(dot(d, sky_sun_dir), 0.0), 400.0);
    COLOR = c * env_intensity + (d.y >= 0.0 ? hemi_sky : hemi_ground) * hemi_intensity / PI;
  } else {
    COLOR = skyColor(d, true);
  }
}
