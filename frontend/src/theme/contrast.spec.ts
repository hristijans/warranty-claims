import { describe, expect, it } from 'vitest'

import { colors } from './graphite'

function lum(hex: string) {
  const n = parseInt(hex.slice(1), 16)
  const ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const s = v / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
}
export function ratio(a: string, b: string) {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

type K = keyof typeof colors
const pairs: [K, K, number][] = [
  // DESIGN.md documents 5.4:1 (rounded; measured 5.376). Floor is the measured value so drift fails.
  ['danger', 'dangerTint', 5.37],
  ['info', 'infoTint', 4.5],
  ['accent', 'accentTint', 4.5],
  ['success', 'successTint', 4.5],
  ['warning', 'warningTint', 4.5],
  ['muted', 'bg', 4.5],
  ['muted', 'surface', 4.5],
  ['text', 'bg', 4.5],
  ['text', 'surface', 4.5],
  ['text', 'accentTint', 4.5],
  ['bg', 'accent', 4.5], // primary button text on accent
  ['danger', 'bg', 4.5],
  ['accent', 'bg', 4.5],
  ['accent', 'surface', 4.5],
  ['success', 'bg', 4.5],
  ['info', 'surface', 4.5],
  ['muted', 'accentTint', 4.5],
]

describe('Graphite contrast', () => {
  it.each(pairs)('%s on %s >= %s:1', (fg, bg, min) => {
    expect(ratio(colors[fg], colors[bg])).toBeGreaterThanOrEqual(min)
  })

  it('detects a token change that drops a pair below AA', () => {
    const drifted = { ...colors, muted: '#555555' }
    const failing = pairs.filter(([fg, bg, min]) => ratio(drifted[fg], drifted[bg]) < min)
    expect(failing.length).toBeGreaterThan(0)
  })
})
