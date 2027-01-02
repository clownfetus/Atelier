// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// A single screen-space triangle. Match each fixture's input signature.
struct Vertex {
    float4 t : TEXCOORD10_centroid;
    float4 n : TEXCOORD11_centroid;
    float4 uv : TEXCOORD0;
    float4 uv1 : TEXCOORD1;
#ifdef THIRD_UV
    float4 uv2 : TEXCOORD2;
#endif
#ifdef HAIR
    float4 uv3 : TEXCOORD3;
#endif
    nointerpolation uint p : PRIMITIVE_ID;
    nointerpolation uint d : DRAW_INSTANCE_ID;
    float3 aux : TEXCOORD9;
    float4 prev : VELOCITY_PREV_POS;
    float4 pos : SV_Position;
};
Vertex vs(uint id: SV_VertexID) {
    Vertex v = (Vertex)0;
    float2 xy = float2((id << 1) & 2, id & 2);
    v.pos = float4(xy * float2(2, -2) + float2(-1, 1), .5, 1);
    v.prev = v.pos;
    v.uv = float4(xy, 1.0 - xy); // UV1 is deliberately different from UV0.
    v.uv1 = v.uv;
#ifdef THIRD_UV
    v.uv2 = v.uv;
#endif
#ifdef HAIR
    v.uv3 = v.uv;
#endif
    v.t = float4(1,0,0,0);
    v.n = float4(0,0,1,1);
    v.aux = float3(0,0,1);
    return v;
}
