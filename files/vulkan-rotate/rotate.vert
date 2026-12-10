#version 450

layout(push_constant) uniform Rotation {
    int turns;
} rotation;

layout(location = 0) out vec2 source;

void main() {
    vec2 corner = vec2((gl_VertexIndex << 1) & 2, gl_VertexIndex & 2);
    gl_Position = vec4(corner * 2.0 - 1.0, 0.0, 1.0);

    if (rotation.turns == 1) {
        source = vec2(corner.y, 1.0 - corner.x);
    } else if (rotation.turns == 2) {
        source = vec2(1.0 - corner.x, 1.0 - corner.y);
    } else if (rotation.turns == 3) {
        source = vec2(1.0 - corner.y, corner.x);
    } else {
        source = corner;
    }
}
