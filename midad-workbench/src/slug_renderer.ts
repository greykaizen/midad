/**
 * Eric Lengyel Slug (2017) WebGL2 Quadratic Bezier Shader Renderer.
 * Evaluates exact resolution-independent winding numbers + anisotropic coverage
 * directly from `SLG1` curve/band DataTextures with zero polygon tessellation.
 */

export interface SlugHandleLike {
  readonly atomCount: number;
  readonly curveCount: number;
  readonly bandHeaderCount: number;
  readonly curveFloats: Float32Array;
  readonly bandRefStarts: Int32Array;
  readonly bandRefCounts: Int32Array;
  readonly bandRefs: Int32Array;
  readonly atomWidths: Float32Array;
  readonly atomHeights: Float32Array;
  readonly atomHBands: Int32Array;
  readonly atomVBands: Int32Array;
  readonly atomHStarts: Int32Array;
  readonly atomVStarts: Int32Array;
}

const TEX_W = 4096;

const VERT_SRC = `#version 300 es
precision highp float;
precision highp int;

layout(location = 0) in vec2 aCorner;      // [0..1] unit quad
layout(location = 1) in vec4 aDstBox;      // (x, y, scaleX, scaleY) in CSS px
layout(location = 2) in vec2 aAtomSize;    // (w, h) in font units
layout(location = 3) in uvec4 aBandInfo;   // (hStart, hBands, vStart, vBands)
layout(location = 4) in vec4 aColor;       // premultiplied RGBA

uniform vec2 uViewport;

out vec2 vAtomPos;
flat out vec2 vAtomSize;
flat out uvec4 vBandInfo;
flat out vec4 vColor;

void main() {
  // Expand quad slightly by 1.5 CSS pixels on each side so AA pixels at bbox edges never clip
  float padX = 1.5 / max(1e-4, aDstBox.z);
  float padY = 1.5 / max(1e-4, aDstBox.w);
  vec2 localPt = mix(vec2(-padX, -padY), aAtomSize + vec2(padX, padY), aCorner);
  vec2 px = aDstBox.xy + localPt * aDstBox.zw;
  vec2 ndc = (px / uViewport) * vec2(2.0, -2.0) + vec2(-1.0, 1.0);
  gl_Position = vec4(ndc, 0.0, 1.0);
  vAtomPos = localPt;
  vAtomSize = aAtomSize;
  vBandInfo = aBandInfo;
  vColor = aColor;
}
`;

const FRAG_SRC = `#version 300 es
precision highp float;
precision highp int;

uniform sampler2D uCurveTex;
uniform highp usampler2D uHeaderTex;
uniform highp usampler2D uRefTex;
uniform float uStemWeight;
uniform float uGrain;

in vec2 vAtomPos;
flat in vec2 vAtomSize;
flat in uvec4 vBandInfo;
flat in vec4 vColor;

out vec4 fragColor;

vec4 fetchCurve0(uint idx) {
  int t = int(idx * 2u);
  return texelFetch(uCurveTex, ivec2(t % ${TEX_W}, t / ${TEX_W}), 0);
}

vec2 fetchCurve1(uint idx) {
  int t = int(idx * 2u + 1u);
  return texelFetch(uCurveTex, ivec2(t % ${TEX_W}, t / ${TEX_W}), 0).xy;
}

uvec2 fetchBand(uint bIdx) {
  int b = int(bIdx);
  return texelFetch(uHeaderTex, ivec2(b % ${TEX_W}, b / ${TEX_W}), 0).xy;
}

uint fetchRef(uint rIdx) {
  int r = int(rIdx);
  return texelFetch(uRefTex, ivec2(r % ${TEX_W}, r / ${TEX_W}), 0).x;
}

uint calcRootCode(float y0, float y1, float y2) {
  uint i0 = floatBitsToUint(y0) >> 31u;
  uint i1 = floatBitsToUint(y1) >> 30u;
  uint i2 = floatBitsToUint(y2) >> 29u;
  uint shift = (i2 & 4u) | (i1 & 2u) | (i0 & 1u);
  return (0x2E74u >> shift) & 0x0101u;
}

vec2 solveHorizRoots(vec2 p0, vec2 p1, vec2 p2) {
  vec2 a = p0 - 2.0 * p1 + p2;
  vec2 b = p0 - p1;
  float ra = 1.0 / a.y;
  float disc = max(b.y * b.y - a.y * p0.y, 0.0);
  float d = sqrt(disc);
  float t1 = (b.y - d) * ra;
  float t2 = (b.y + d) * ra;
  if (abs(a.y) < 1e-4) {
    float lin = p0.y / (2.0 * b.y + 1e-7);
    t1 = lin;
    t2 = lin;
  }
  float x1 = (a.x * t1 - 2.0 * b.x) * t1 + p0.x;
  float x2 = (a.x * t2 - 2.0 * b.x) * t2 + p0.x;
  return vec2(x1, x2);
}

vec2 solveVertRoots(vec2 p0, vec2 p1, vec2 p2) {
  return solveHorizRoots(p0.yx, p1.yx, p2.yx);
}

void main() {
  vec2 fw = fwidth(vAtomPos);
  vec2 ppe = 1.0 / max(fw, vec2(1e-5));

  float xcov = 0.0;
  float xwgt = 0.0;
  float ycov = 0.0;
  float ywgt = 0.0;

  // Horizontal (+X) ray casting
  int hbIdx = clamp(int(floor((vAtomPos.y / max(1e-3, vAtomSize.y)) * float(vBandInfo.y))), 0, int(vBandInfo.y) - 1);
  uvec2 hb = fetchBand(vBandInfo.x + uint(hbIdx));
  uint hCnt = min(hb.y, 256u);
  for (uint i = 0u; i < hCnt; i++) {
    uint cIdx = fetchRef(hb.x + i);
    vec4 c0 = fetchCurve0(cIdx);
    vec2 p2 = fetchCurve1(cIdx) - vAtomPos;
    vec2 p0 = c0.xy - vAtomPos;
    vec2 p1 = c0.zw - vAtomPos;
    if (max(max(p0.x, p1.x), p2.x) * ppe.x < -0.5) break;

    uint code = calcRootCode(p0.y, p1.y, p2.y);
    if (code != 0u) {
      vec2 xs = solveHorizRoots(p0, p1, p2) * ppe.x;
      if ((code & 1u) != 0u) {
        xcov += clamp(xs.x + 0.5 + uStemWeight, 0.0, 1.0);
        xwgt = max(xwgt, clamp(1.0 - abs(xs.x) * 2.0, 0.0, 1.0));
      }
      if (code > 1u) {
        xcov -= clamp(xs.y + 0.5 + uStemWeight, 0.0, 1.0);
        xwgt = max(xwgt, clamp(1.0 - abs(xs.y) * 2.0, 0.0, 1.0));
      }
    }
  }

  // Vertical (+Y) ray casting
  int vbIdx = clamp(int(floor((vAtomPos.x / max(1e-3, vAtomSize.x)) * float(vBandInfo.w))), 0, int(vBandInfo.w) - 1);
  uvec2 vb = fetchBand(vBandInfo.z + uint(vbIdx));
  uint vCnt = min(vb.y, 256u);
  for (uint i = 0u; i < vCnt; i++) {
    uint cIdx = fetchRef(vb.x + i);
    vec4 c0 = fetchCurve0(cIdx);
    vec2 p2 = fetchCurve1(cIdx) - vAtomPos;
    vec2 p0 = c0.xy - vAtomPos;
    vec2 p1 = c0.zw - vAtomPos;
    if (max(max(p0.y, p1.y), p2.y) * ppe.y < -0.5) break;

    uint code = calcRootCode(p0.x, p1.x, p2.x);
    if (code != 0u) {
      vec2 ys = solveVertRoots(p0, p1, p2) * ppe.y;
      if ((code & 1u) != 0u) {
        ycov -= clamp(ys.x + 0.5 + uStemWeight, 0.0, 1.0);
        ywgt = max(ywgt, clamp(1.0 - abs(ys.x) * 2.0, 0.0, 1.0));
      }
      if (code > 1u) {
        ycov += clamp(ys.y + 0.5 + uStemWeight, 0.0, 1.0);
        ywgt = max(ywgt, clamp(1.0 - abs(ys.y) * 2.0, 0.0, 1.0));
      }
    }
  }

  // Combine directional winding coverage under non-zero winding rule
  float denom = max(xwgt + ywgt, 1e-4);
  float cov = clamp((abs(xcov) * xwgt + abs(ycov) * ywgt) / denom, 0.0, 1.0);
  cov = clamp(max(cov, 0.5 * (clamp(abs(xcov), 0.0, 1.0) + clamp(abs(ycov), 0.0, 1.0))), 0.0, 1.0);
  if (cov <= 0.004) discard;

  float grain = 1.0;
  if (uGrain > 0.001) {
    float n = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
    grain = 1.0 - uGrain * 0.06 * n;
  }
  float a = cov * vColor.a;
  fragColor = vec4(vColor.rgb * grain, a);
}
`;

export function parseCssColorRgba(css: string): [number, number, number, number] {
  const c = css.trim();
  if (c.startsWith("#")) {
    const h = c.slice(1);
    if (h.length === 8) {
      return [
        parseInt(h.slice(2, 4), 16) / 255,
        parseInt(h.slice(4, 6), 16) / 255,
        parseInt(h.slice(6, 8), 16) / 255,
        parseInt(h.slice(0, 2), 16) / 255,
      ];
    }
    if (h.length === 6) {
      return [
        parseInt(h.slice(0, 2), 16) / 255,
        parseInt(h.slice(2, 4), 16) / 255,
        parseInt(h.slice(4, 6), 16) / 255,
        1.0,
      ];
    }
  }
  const m = c.match(/rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)/i);
  if (m) {
    return [Number(m[1]) / 255, Number(m[2]) / 255, Number(m[3]) / 255, m[4] !== undefined ? Number(m[4]) : 1.0];
  }
  return [0.1, 0.1, 0.1, 1.0];
}

interface GpuPackTextures {
  curveTex: WebGLTexture;
  headerTex: WebGLTexture;
  refTex: WebGLTexture;
  slug: SlugHandleLike;
}

export class WebGL2SlugRenderer {
  private gl: WebGL2RenderingContext;
  private prog: WebGLProgram;
  private vao: WebGLVertexArrayObject;
  private instBuf: WebGLBuffer;
  private texCache = new Map<string, GpuPackTextures>();
  private uViewportLoc: WebGLUniformLocation | null;
  private uStemWeightLoc: WebGLUniformLocation | null;
  private uGrainLoc: WebGLUniformLocation | null;
  private uCurveTexLoc: WebGLUniformLocation | null;
  private uHeaderTexLoc: WebGLUniformLocation | null;
  private uRefTexLoc: WebGLUniformLocation | null;

  private instCapacity = 0;
  private instArrayBuf: ArrayBuffer = new ArrayBuffer(0);
  private instF32: Float32Array = new Float32Array(0);
  private instU32: Uint32Array = new Uint32Array(0);

  constructor(private canvas: HTMLCanvasElement) {
    const gl = canvas.getContext("webgl2", { antialias: true, alpha: true, premultipliedAlpha: false });
    if (!gl) throw new Error("WebGL2 unavailable in this browser/GPU context");
    this.gl = gl;
    this.prog = this.compileProgram(VERT_SRC, FRAG_SRC);
    this.uViewportLoc = gl.getUniformLocation(this.prog, "uViewport");
    this.uStemWeightLoc = gl.getUniformLocation(this.prog, "uStemWeight");
    this.uGrainLoc = gl.getUniformLocation(this.prog, "uGrain");
    this.uCurveTexLoc = gl.getUniformLocation(this.prog, "uCurveTex");
    this.uHeaderTexLoc = gl.getUniformLocation(this.prog, "uHeaderTex");
    this.uRefTexLoc = gl.getUniformLocation(this.prog, "uRefTex");
    this.vao = gl.createVertexArray()!;
    this.instBuf = gl.createBuffer()!;

    gl.bindVertexArray(this.vao);
    const quadBuf = gl.createBuffer()!;
    gl.bindBuffer(gl.ARRAY_BUFFER, quadBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

    gl.bindBuffer(gl.ARRAY_BUFFER, this.instBuf);
    const stride = 64; // 16 * 4 bytes per instance
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 4, gl.FLOAT, false, stride, 0);
    gl.vertexAttribDivisor(1, 1);

    gl.enableVertexAttribArray(2);
    gl.vertexAttribPointer(2, 2, gl.FLOAT, false, stride, 16);
    gl.vertexAttribDivisor(2, 1);

    gl.enableVertexAttribArray(3);
    gl.vertexAttribIPointer(3, 4, gl.UNSIGNED_INT, stride, 24);
    gl.vertexAttribDivisor(3, 1);

    gl.enableVertexAttribArray(4);
    gl.vertexAttribPointer(4, 4, gl.FLOAT, false, stride, 40);
    gl.vertexAttribDivisor(4, 1);

    gl.bindVertexArray(null);
  }

  private compileShader(type: number, src: string): WebGLShader {
    const gl = this.gl;
    const s = gl.createShader(type)!;
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
      throw new Error(`Shader error: ${gl.getShaderInfoLog(s)}`);
    }
    return s;
  }

  private compileProgram(vs: string, fs: string): WebGLProgram {
    const gl = this.gl;
    const p = gl.createProgram()!;
    gl.attachShader(p, this.compileShader(gl.VERTEX_SHADER, vs));
    gl.attachShader(p, this.compileShader(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
      throw new Error(`Program link error: ${gl.getProgramInfoLog(p)}`);
    }
    return p;
  }

  uploadSlugPack(key: string, slug: SlugHandleLike) {
    if (this.texCache.has(key)) return;
    const gl = this.gl;

    // 1. Curve Texture (2 RGBA32F texels per curve)
    const cTexels = Math.max(2, slug.curveCount * 2);
    const cRows = Math.max(1, Math.ceil(cTexels / TEX_W));
    const cData = new Float32Array(TEX_W * cRows * 4);
    for (let i = 0; i < slug.curveCount; i++) {
      const src = i * 6;
      const dst0 = i * 8;
      cData[dst0] = slug.curveFloats[src];
      cData[dst0 + 1] = slug.curveFloats[src + 1];
      cData[dst0 + 2] = slug.curveFloats[src + 2];
      cData[dst0 + 3] = slug.curveFloats[src + 3];
      cData[dst0 + 4] = slug.curveFloats[src + 4];
      cData[dst0 + 5] = slug.curveFloats[src + 5];
    }
    const curveTex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, curveTex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, TEX_W, cRows, 0, gl.RGBA, gl.FLOAT, cData);

    // 2. Band Header Texture (RG32UI)
    const hRows = Math.max(1, Math.ceil(Math.max(1, slug.bandHeaderCount) / TEX_W));
    const hData = new Uint32Array(TEX_W * hRows * 2);
    for (let i = 0; i < slug.bandHeaderCount; i++) {
      hData[i * 2] = slug.bandRefStarts[i];
      hData[i * 2 + 1] = slug.bandRefCounts[i];
    }
    const headerTex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, headerTex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RG32UI, TEX_W, hRows, 0, gl.RG_INTEGER, gl.UNSIGNED_INT, hData);

    // 3. Band Curve Refs Texture (R32UI)
    const rLen = slug.bandRefs.length;
    const rRows = Math.max(1, Math.ceil(Math.max(1, rLen) / TEX_W));
    const rData = new Uint32Array(TEX_W * rRows);
    rData.set(slug.bandRefs);
    const refTex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, refTex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32UI, TEX_W, rRows, 0, gl.RED_INTEGER, gl.UNSIGNED_INT, rData);

    this.texCache.set(key, { curveTex, headerTex, refTex, slug });
  }

  private ensureInstCapacity(count: number) {
    if (count <= this.instCapacity) return;
    this.instCapacity = Math.max(count, Math.max(256, this.instCapacity * 2));
    this.instArrayBuf = new ArrayBuffer(this.instCapacity * 64);
    this.instF32 = new Float32Array(this.instArrayBuf);
    this.instU32 = new Uint32Array(this.instArrayBuf);
  }

  renderArena(
    packKey: string,
    viewportW: number,
    viewportH: number,
    dpr: number,
    arena: {
      atomCount: number;
      atomIds: Int32Array;
      atomTransforms: Float32Array;
      atomColors: Int32Array;
    },
    stemWeight = 0.0,
    grain = 0.0
  ): { renderedAtoms: number; uploadMs: number; drawMs: number } {
    const gpu = this.texCache.get(packKey);
    if (!gpu) return { renderedAtoms: 0, uploadMs: 0, drawMs: 0 };
    const gl = this.gl;
    const targetW = Math.ceil(viewportW * dpr);
    const targetH = Math.ceil(viewportH * dpr);
    if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
      this.canvas.style.width = `${Math.ceil(viewportW)}px`;
      this.canvas.style.height = `${Math.ceil(viewportH)}px`;
      this.canvas.width = targetW;
      this.canvas.height = targetH;
    }

    gl.viewport(0, 0, targetW, targetH);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    const total = arena.atomCount;
    if (total <= 0) return { renderedAtoms: 0, uploadMs: 0, drawMs: 0 };

    const tUp0 = performance.now();
    this.ensureInstCapacity(total);
    const f32 = this.instF32;
    const u32 = this.instU32;
    const sl = gpu.slug;
    const atomIds = arena.atomIds;
    const xforms = arena.atomTransforms;
    const colors = arena.atomColors;
    const maxAtom = sl.atomCount;
    let validCount = 0;

    for (let i = 0; i < total; i++) {
      const atomIdx = atomIds[i];
      if (atomIdx < 0 || atomIdx >= maxAtom) continue;
      const to = i * 8;
      const alpha = xforms[to + 6];
      if (alpha <= 0.004) continue;
      const fo = validCount * 16;
      f32[fo + 0] = xforms[to + 0];
      f32[fo + 1] = xforms[to + 1];
      f32[fo + 2] = xforms[to + 4];
      f32[fo + 3] = xforms[to + 5];
      f32[fo + 4] = sl.atomWidths[atomIdx];
      f32[fo + 5] = sl.atomHeights[atomIdx];
      u32[fo + 6] = sl.atomHStarts[atomIdx];
      u32[fo + 7] = sl.atomHBands[atomIdx];
      u32[fo + 8] = sl.atomVStarts[atomIdx];
      u32[fo + 9] = sl.atomVBands[atomIdx];
      const argb = colors[i];
      f32[fo + 10] = ((argb >> 16) & 0xff) * (1 / 255);
      f32[fo + 11] = ((argb >> 8) & 0xff) * (1 / 255);
      f32[fo + 12] = (argb & 0xff) * (1 / 255);
      f32[fo + 13] = (((argb >>> 24) & 0xff) * (1 / 255)) * alpha;
      validCount++;
    }
    if (validCount === 0) return { renderedAtoms: 0, uploadMs: performance.now() - tUp0, drawMs: 0 };

    gl.bindBuffer(gl.ARRAY_BUFFER, this.instBuf);
    gl.bufferData(gl.ARRAY_BUFFER, this.instF32.subarray(0, validCount * 16), gl.DYNAMIC_DRAW);
    const tDraw0 = performance.now();

    gl.useProgram(this.prog);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

    gl.uniform2f(this.uViewportLoc, viewportW, viewportH);
    gl.uniform1f(this.uStemWeightLoc, stemWeight);
    gl.uniform1f(this.uGrainLoc, grain);

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, gpu.curveTex);
    gl.uniform1i(this.uCurveTexLoc, 0);

    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, gpu.headerTex);
    gl.uniform1i(this.uHeaderTexLoc, 1);

    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, gpu.refTex);
    gl.uniform1i(this.uRefTexLoc, 2);

    gl.bindVertexArray(this.vao);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, validCount);
    gl.bindVertexArray(null);
    const tDraw1 = performance.now();
    return { renderedAtoms: validCount, uploadMs: tDraw0 - tUp0, drawMs: tDraw1 - tDraw0 };
  }

  renderInstances(
    packKey: string,
    viewportW: number,
    viewportH: number,
    dpr: number,
    instances: Array<[number, number, number, number, number, number, string]>,
    stemWeight = 0.0,
    grain = 0.0
  ) {
    const gpu = this.texCache.get(packKey);
    if (!gpu) return;
    const gl = this.gl;
    this.canvas.style.width = `${Math.ceil(viewportW)}px`;
    this.canvas.style.height = `${Math.ceil(viewportH)}px`;
    this.canvas.width = Math.ceil(viewportW * dpr);
    this.canvas.height = Math.ceil(viewportH * dpr);

    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    if (instances.length === 0) return;

    const buf = new ArrayBuffer(instances.length * 64);
    const f32 = new Float32Array(buf);
    const u32 = new Uint32Array(buf);
    const sl = gpu.slug;
    let validCount = 0;

    for (let i = 0; i < instances.length; i++) {
      const [atomIdx, x, y, sx, sy, alpha, colCss] = instances[i];
      if (atomIdx < 0 || atomIdx >= sl.atomCount || alpha <= 0.004) continue;
      const fo = validCount * 16;
      f32[fo + 0] = x;
      f32[fo + 1] = y;
      f32[fo + 2] = sx;
      f32[fo + 3] = sy;
      f32[fo + 4] = sl.atomWidths[atomIdx];
      f32[fo + 5] = sl.atomHeights[atomIdx];
      u32[fo + 6] = sl.atomHStarts[atomIdx];
      u32[fo + 7] = sl.atomHBands[atomIdx];
      u32[fo + 8] = sl.atomVStarts[atomIdx];
      u32[fo + 9] = sl.atomVBands[atomIdx];
      const [r, g, b, ca] = parseCssColorRgba(colCss);
      f32[fo + 10] = r;
      f32[fo + 11] = g;
      f32[fo + 12] = b;
      f32[fo + 13] = ca * alpha;
      validCount++;
    }
    if (validCount === 0) return;

    gl.useProgram(this.prog);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

    gl.uniform2f(gl.getUniformLocation(this.prog, "uViewport"), viewportW, viewportH);
    gl.uniform1f(gl.getUniformLocation(this.prog, "uStemWeight"), stemWeight);
    gl.uniform1f(gl.getUniformLocation(this.prog, "uGrain"), grain);

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, gpu.curveTex);
    gl.uniform1i(gl.getUniformLocation(this.prog, "uCurveTex"), 0);

    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, gpu.headerTex);
    gl.uniform1i(gl.getUniformLocation(this.prog, "uHeaderTex"), 1);

    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, gpu.refTex);
    gl.uniform1i(gl.getUniformLocation(this.prog, "uRefTex"), 2);

    gl.bindVertexArray(this.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.instBuf);
    gl.bufferData(gl.ARRAY_BUFFER, buf.slice(0, validCount * 64), gl.DYNAMIC_DRAW);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, validCount);
    gl.bindVertexArray(null);
  }
}
