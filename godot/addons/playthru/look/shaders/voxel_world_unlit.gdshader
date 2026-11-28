shader_type spatial;
render_mode unshaded, cull_back;
// playthru look: unlit voxel-world material (MeshBasic-like; see voxel_world.gdshaderinc)
#define UNLIT
#include "voxel_world.gdshaderinc"
