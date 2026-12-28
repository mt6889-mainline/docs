#version 450
layout(location = 0) in vec2 uv;
layout(location = 0) out vec4 color;
void main() {
    vec2 delta = abs(uv * 16.0 - gl_FragCoord.xy);
    color = all(lessThan(delta, vec2(0.01))) ? vec4(0, 1, 0, 1) : vec4(1, 0, 0, 1);
}
