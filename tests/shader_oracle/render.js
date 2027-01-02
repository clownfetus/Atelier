// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// 32 x 32 linear float texels, evaluated before tone mapping and colour conversion.
({inputs,values,source,direction,mapped}) => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 32;
    const gl = canvas.getContext('webgl2', {antialias:false});
    if (!gl || !gl.getExtension('EXT_color_buffer_float')) throw Error('Need WebGL 2 and float attachments');
    const p = gl.createProgram();
    const shader = (type, code) => {
        let s = gl.createShader(type);
        gl.shaderSource(s, '#version 300 es\nprecision highp float;\n'+code);
        gl.compileShader(s);
        if (!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
        gl.attachShader(p,s);
    };
    shader(gl.VERTEX_SHADER, 'void main(){gl_Position=vec4(float((gl_VertexID<<1)&2)*2.-1., float(gl_VertexID&2)*2.-1.,0.,1.);}');
    const uniforms = inputs.map((_,i)=> 'uniform highp sampler2D uTex'+i+';').join('\n');
    const params = inputs.map((_,i)=>mapped ? 'uTex'+i : 'texelFetch(uTex'+i+',ivec2(gl_FragCoord.xy),0)');
    if (mapped) params.push('gl_FragCoord.xy / vec2(32.0)');
    if (direction) params.push('vec3(' + direction.map(v => v.toFixed(10)).join(',') + ')');
    const args = params.join(',');
    shader(gl.FRAGMENT_SHADER,uniforms+'\n'+source+'\nout vec4 frag;\nvoid main(){ frag = vec4(oracleColour('+args+'),1.0);}');
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(p));
    gl.useProgram(p);
    gl.uniform4fv(gl.getUniformLocation(p,'uOracle[0]'),new Float32Array(values));
    const makeTex = data => {
        const t=gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D,t);
        gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA32F,32,32,0,gl.RGBA,gl.FLOAT,data);
        return t;
    };
    gl.bindFramebuffer(gl.FRAMEBUFFER,gl.createFramebuffer());
    gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,makeTex(null),0);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE) throw Error('Bad framebuffer');
    inputs.forEach((samples,i) => {
        gl.activeTexture(gl.TEXTURE0+i);
        makeTex(new Float32Array(samples));
        gl.uniform1i(gl.getUniformLocation(p,'uTex'+i),i);
    });
    gl.drawArrays(gl.TRIANGLES,0,3);
    let data = new Float32Array(32*32*4);
    gl.readPixels(0,0,32,32,gl.RGBA,gl.FLOAT,data);
    const error = gl.getError();
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    if(error) throw Error('WebGL '+error);
    return Array.from(data);
}
