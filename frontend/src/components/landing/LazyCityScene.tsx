import { useEffect, useRef, useState } from 'react'
import { StaticCityFallback } from './StaticCityFallback.tsx'

interface BoxSpec {
  cx: number
  cz: number
  w: number
  h: number
  d: number
  accent?: boolean
}

const CITY_BLOCKS: BoxSpec[] = [
  { cx: -2.2, cz: -0.6, w: 0.9, h: 1.4, d: 0.9 },
  { cx: -1.1, cz: -0.9, w: 1.0, h: 2.0, d: 1.0 },
  { cx: 0.0, cz: -0.5, w: 1.35, h: 2.7, d: 1.15, accent: true },
  { cx: 1.25, cz: -0.8, w: 1.0, h: 1.85, d: 0.95 },
  { cx: 2.3, cz: -0.4, w: 0.75, h: 2.25, d: 0.75 },
  { cx: -1.5, cz: 0.9, w: 0.85, h: 1.1, d: 0.85 },
  { cx: 0.9, cz: 0.85, w: 0.95, h: 1.25, d: 0.85 },
]

function buildWireframeVertices(): { primary: Float32Array; secondary: Float32Array } {
  const primary: number[] = []
  const secondary: number[] = []

  for (const b of CITY_BLOCKS) {
    const x0 = b.cx - b.w / 2
    const x1 = b.cx + b.w / 2
    const y0 = -0.9
    const y1 = y0 + b.h
    const z0 = b.cz - b.d / 2
    const z1 = b.cz + b.d / 2
    const target = b.accent ? primary : secondary

    const edges: Array<[number, number, number, number, number, number]> = [
      // bottom
      [x0, y0, z0, x1, y0, z0],
      [x1, y0, z0, x1, y0, z1],
      [x1, y0, z1, x0, y0, z1],
      [x0, y0, z1, x0, y0, z0],
      // top
      [x0, y1, z0, x1, y1, z0],
      [x1, y1, z0, x1, y1, z1],
      [x1, y1, z1, x0, y1, z1],
      [x0, y1, z1, x0, y1, z0],
      // verticals
      [x0, y0, z0, x0, y1, z0],
      [x1, y0, z0, x1, y1, z0],
      [x1, y0, z1, x1, y1, z1],
      [x0, y0, z1, x0, y1, z1],
    ]

    for (const e of edges) {
      target.push(...e)
    }
  }

  // Ground street grid
  for (let i = -3; i <= 3; i += 1) {
    secondary.push(i, -0.9, -2.2, i, -0.9, 2.2)
  }
  for (let j = -2; j <= 2; j += 1) {
    secondary.push(-3.2, -0.9, j, 3.2, -0.9, j)
  }

  return {
    primary: new Float32Array(primary),
    secondary: new Float32Array(secondary),
  }
}

function detectWebGLAvailable(): boolean {
  if (typeof document === 'undefined') return false
  try {
    const testCanvas = document.createElement('canvas')
    return Boolean(
      testCanvas.getContext('webgl2', { antialias: true }) ??
        testCanvas.getContext('webgl', { antialias: true }),
    )
  } catch {
    return false
  }
}

export default function LazyCityScene() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const [webglAvailable] = useState<boolean>(() => detectWebGLAvailable())

  useEffect(() => {
    if (!webglAvailable) return
    const canvas = canvasRef.current
    if (!canvas) return

    let gl: WebGLRenderingContext | null = null
    try {
      gl =
        (canvas.getContext('webgl2', { antialias: true }) as WebGLRenderingContext | null) ??
        (canvas.getContext('webgl', { antialias: true }) as WebGLRenderingContext | null)
    } catch {
      gl = null
    }

    if (!gl) return

    const vsSource = `
      attribute vec3 aPos;
      void main() {
        // Static isometric architectural projection
        float angleY = 0.58;
        float angleX = 0.36;
        float cy = cos(angleY);
        float sy = sin(angleY);
        float cx = cos(angleX);
        float sx = sin(angleX);

        vec3 r1 = vec3(aPos.x * cy - aPos.z * sy, aPos.y, aPos.x * sy + aPos.z * cy);
        vec3 r2 = vec3(r1.x, r1.y * cx - r1.z * sx, r1.y * sx + r1.z * cx);

        float scale = 0.27;
        gl_Position = vec4(r2.x * scale, (r2.y - 0.15) * scale, r2.z * 0.1, 1.0);
      }
    `
    const fsSource = `
      precision mediump float;
      uniform vec4 uColor;
      void main() {
        gl_FragColor = uColor;
      }
    `

    function compile(type: number, src: string): WebGLShader | null {
      if (!gl) return null
      const shader = gl.createShader(type)
      if (!shader) return null
      gl.shaderSource(shader, src)
      gl.compileShader(shader)
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
        gl.deleteShader(shader)
        return null
      }
      return shader
    }

    const vs = compile(gl.VERTEX_SHADER, vsSource)
    const fs = compile(gl.FRAGMENT_SHADER, fsSource)
    if (!vs || !fs) return

    const program = gl.createProgram()
    if (!program) return
    gl.attachShader(program, vs)
    gl.attachShader(program, fs)
    gl.linkProgram(program)
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return

    const posLoc = gl.getAttribLocation(program, 'aPos')
    const colorLoc = gl.getUniformLocation(program, 'uColor')
    const { primary, secondary } = buildWireframeVertices()

    const buffer = gl.createBuffer()
    if (!buffer) return

    const dpr = Math.min(window.devicePixelRatio || 1, 2)
    const width = Math.max(320, Math.floor((canvas.clientWidth || 520) * dpr))
    const height = Math.max(200, Math.floor((canvas.clientHeight || 320) * dpr))
    canvas.width = width
    canvas.height = height

    gl.viewport(0, 0, width, height)
    gl.clearColor(1.0, 1.0, 1.0, 1.0)
    gl.clear(gl.COLOR_BUFFER_BIT)
    gl.useProgram(program)
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
    gl.enableVertexAttribArray(posLoc)
    gl.vertexAttribPointer(posLoc, 3, gl.FLOAT, false, 0, 0)

    // Secondary civic blocks & street grid (#525252)
    gl.bufferData(gl.ARRAY_BUFFER, secondary, gl.STATIC_DRAW)
    gl.uniform4f(colorLoc, 0.32, 0.32, 0.32, 1.0)
    gl.drawArrays(gl.LINES, 0, secondary.length / 3)

    // Central Civic Hall (#111111)
    gl.bufferData(gl.ARRAY_BUFFER, primary, gl.STATIC_DRAW)
    gl.uniform4f(colorLoc, 0.067, 0.067, 0.067, 1.0)
    gl.drawArrays(gl.LINES, 0, primary.length / 3)

    return () => {
      gl?.deleteBuffer(buffer)
      gl?.deleteProgram(program)
      gl?.deleteShader(vs)
      gl?.deleteShader(fs)
    }
  }, [webglAvailable])

  if (!webglAvailable) {
    return <StaticCityFallback />
  }

  return (
    <canvas
      ref={canvasRef}
      className="lp-city-canvas"
      aria-label="3D architectural wireframe of a civic neighbourhood"
    />
  )
}
