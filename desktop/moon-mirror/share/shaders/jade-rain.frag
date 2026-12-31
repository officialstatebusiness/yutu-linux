// Jade Rain: soft columns of falling jade light, like rain lit by a street lamp.
float hash(float n) { return fract(sin(n) * 43758.5453); }

void main() {
    vec2 uv = gl_FragCoord.xy / u_res;
    vec3 col = u_bg;
    float cols = floor(u_res.x / 14.0);
    float c = floor(uv.x * cols);
    float speed = 0.15 + hash(c) * 0.35;
    float head = fract(hash(c * 3.7) - u_time * speed * 0.25);
    float dist = uv.y - head;
    if (dist < 0.0) dist += 1.0;
    float trail = exp(-dist * 9.0) * step(0.35, hash(c * 1.3));
    float cx = abs(fract(uv.x * cols) - 0.5);
    float line = smoothstep(0.5, 0.0, cx);
    col += mix(u_c1, u_c2, hash(c * 9.1)) * trail * line * 0.6;
    col += u_c1 * 0.05 * (1.0 - uv.y);
    o = vec4(col, 1.0);
}
