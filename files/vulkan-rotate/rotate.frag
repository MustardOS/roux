#version 450

layout(set = 0, binding = 0) uniform sampler2D frame;

layout(location = 0) in vec2 source;
layout(location = 0) out vec4 colour;

void main() {
    colour = vec4(texture(frame, source).rgb, 1.0);
}
