shader_type spatial;
render_mode unshaded, cull_back;
// playthru look: unlit alpha-tested voxel-world material (cutout; opaque pass so the post quad never paints it out)
#define UNLIT
#define SCISSOR
#include "voxel_world.gdshaderinc"
