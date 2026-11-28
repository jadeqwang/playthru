// playthru look: procedural sunset sky (gradient horizon/mid/zenith split toward the sun side, sun glow, fbm clouds).
// Shared by sky.gdshader, post3d.gdshader (atmosphere in-scatter) and sea.gdshader. Directions only (unit-free).
// PlaythruLook sets every sky_* uniform from preset.sky on each material that includes this file.
uniform vec3 sky_sun_dir = vec3(0.971, 0.130, -0.200);   // unit vector TOWARD the sun (world space)
uniform float sky_time = 0.0;                             // seconds (cloud drift); PlaythruLook sets it to the look clock
uniform vec3 sky_sun_color = vec3(1.0, 0.62, 0.30);
uniform vec3 sky_zenith = vec3(0.075, 0.17, 0.40);
uniform vec3 sky_mid_away = vec3(0.32, 0.42, 0.66);
uniform vec3 sky_mid_sun = vec3(0.78, 0.62, 0.55);
uniform vec3 sky_hz_away = vec3(0.82, 0.58, 0.58);
uniform vec3 sky_hz_sun = vec3(1.45, 0.72, 0.32);
uniform vec3 sky_below = vec3(0.30, 0.26, 0.30);
uniform vec3 sky_glow_wide = vec3(1.3, 0.55, 0.18);       // * pow(mu, 10) * 0.38
uniform vec3 sky_glow_tight = vec3(1.6, 0.95, 0.45);      // * pow(mu, 120) * 1.6
uniform float sky_clouds = 1.0;                           // 0 = no clouds
uniform vec3 sky_cloud_lit = vec3(1.7, 1.0, 0.55);
uniform vec3 sky_cloud_shade = vec3(0.50, 0.40, 0.48);
uniform vec2 sky_cloud_drift = vec2(0.012, 0.004);
uniform vec3 sky_sun_disc = vec3(40.0, 26.0, 13.0);
float h21(vec2 p){ p = fract(p*vec2(123.34, 456.21)); p += dot(p, p+45.32); return fract(p.x*p.y); }
float vnoise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
  return mix(mix(h21(i),h21(i+vec2(1,0)),f.x), mix(h21(i+vec2(0,1)),h21(i+vec2(1,1)),f.x), f.y); }
float fbm(vec2 p){ float a=0.5, s=0.0; for(int i=0;i<5;i++){ s+=a*vnoise(p); p=p*2.03+vec2(1.7,9.2); a*=0.5; } return s; }
vec3 sunColor(){ return sky_sun_color; }
vec3 skyBase(vec3 dir){
  float h = dir.y;
  float mu = max(dot(dir, sky_sun_dir), 0.0);
  vec2 dh = normalize(dir.xz + 1e-5), sh = normalize(sky_sun_dir.xz + 1e-5);
  float side = pow(dot(dh, sh) * 0.5 + 0.5, 2.0);
  vec3 hz = mix(sky_hz_away, sky_hz_sun, side), md = mix(sky_mid_away, sky_mid_sun, side * 0.75);
  float hh = max(h, 0.0);
  vec3 c = mix(hz, md, smoothstep(0.0, 0.16, hh));
  c = mix(c, sky_zenith, smoothstep(0.10, 0.65, hh));
  c += sky_glow_wide * pow(mu, 10.0) * 0.38;
  c += sky_glow_tight * pow(mu, 120.0) * 1.6;
  if (h < 0.0) c = mix(hz * 0.9, sky_below, smoothstep(0.0, -0.25, h));
  return c;
}
vec4 clouds(vec3 dir){
  if (dir.y <= 0.0 || sky_clouds <= 0.0) return vec4(0.0);
  vec2 uv = dir.xz / (dir.y + 0.06) * 1.3 + sky_time * sky_cloud_drift;
  float n = fbm(uv * 1.1) * 0.65 + fbm(uv * 3.7 + 4.0) * 0.35;
  float cov = smoothstep(0.50, 0.78, n);
  cov *= smoothstep(0.015, 0.10, dir.y) * (1.0 - smoothstep(0.35, 0.8, dir.y));
  float mu = max(dot(dir, sky_sun_dir), 0.0);
  float thick = smoothstep(0.55, 0.95, n);
  vec3 lit = sky_cloud_lit * (0.6 + 1.6 * pow(mu, 6.0));
  vec3 col = mix(lit, sky_cloud_shade, thick * 0.75);
  col += vec3(1.8, 1.0, 0.45) * pow(mu, 30.0) * (1.0 - thick) * 2.0;
  return vec4(col, cov * 0.85 * sky_clouds);
}
vec3 skyColor(vec3 dir, bool withSun){
  vec3 c = skyBase(dir);
  vec4 cl = clouds(dir);
  c = mix(c, cl.rgb, cl.a);
  if (withSun) c += sky_sun_disc * smoothstep(0.99986, 0.99993, dot(dir, sky_sun_dir)) * (1.0 - cl.a);
  return c;
}
