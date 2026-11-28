shader_type spatial;
render_mode unshaded, fog_disabled, shadows_disabled;
// playthru look, colour-script mask pass: every mesh gets a duplicate drawn only by the mask camera. 1 = exempt from the colour
// script (keeps its own colour, e.g. the cast), 0 = graded (and occludes exempt things behind it).
uniform float mask_value = 0.0;
void fragment(){ ALBEDO = vec3(mask_value); }
