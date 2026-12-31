// Warm night: a tea-amber light filter that takes blue out of the screen in the evening.

vec3 yfx_warm_night(vec3 c, float s) {
    return c * mix(vec3(1.0), vec3(1.0, 0.80, 0.56), s);
}
