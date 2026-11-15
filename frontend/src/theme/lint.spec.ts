import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = join(__dirname, '..')
const ALLOWED = new Set(['theme/graphite.ts'])

const RULES: [string, RegExp][] = [
  ['raw hex color', /#[0-9a-fA-F]{3,8}\b(?![-\w])/],
  ['raw rgb/rgba/hsl color', /\b(?:rgba?|hsla?)\(/],
  ['hard-coded radius', /border-radius\s*:(?!\s*var\()[^;}]*\d/i],
  ['hard-coded row height', /\b(?:min-|max-)?height\s*:\s*\d+(?:\.\d+)?px/i],
  ['hard-coded box-shadow', /box-shadow\s*:(?!\s*(?:var\(|none))[^;}]+/i],
  ['pdf token reference', /pdf-tokens|pdf-page|pdf-text|pdf-muted|pdf-rule/],
]

export function scan(text: string): string[] {
  return RULES.filter(([, re]) => re.test(text)).map(([name]) => name)
}

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f)
    if (statSync(p).isDirectory()) return f === 'generated' ? [] : walk(p)
    return /\.(vue|ts|css)$/.test(f) && !/\.spec\.ts$/.test(f) ? [p] : []
  })
}

describe('token-only styling', () => {
  it('flags raw styles (scanner self-test)', () => {
    expect(scan('color: #d93025')).toContain('raw hex color')
    expect(scan('border-radius: 6px')).toContain('hard-coded radius')
    expect(scan('height: 34px')).toContain('hard-coded row height')
    expect(scan('box-shadow: 0 1px 2px black')).toContain('hard-coded box-shadow')
    expect(scan("import x from '../../design/pdf-tokens'")).toContain('pdf token reference')
    expect(scan('color: var(--p-graphite-danger); border-radius: var(--p-graphite-radii-md)')).toEqual([])
  })

  it('finds no raw styles or pdf tokens in src outside the preset', () => {
    const offenders = walk(SRC)
      .map((p) => relative(SRC, p))
      .filter((p) => !ALLOWED.has(p))
      .flatMap((p) => scan(readFileSync(join(SRC, p), 'utf8')).map((r) => `${p}: ${r}`))
    expect(offenders).toEqual([])
  })
})
