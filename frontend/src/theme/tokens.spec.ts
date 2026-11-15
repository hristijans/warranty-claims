import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

import { colors, primeVueOptions, radii, shadows, spacing, typography } from './graphite'

describe('Graphite tokens', () => {
  it('has every DESIGN.md color', () => {
    expect(Object.keys(colors).sort()).toEqual(
      ['accent', 'accentTint', 'bg', 'border', 'danger', 'dangerTint', 'info', 'infoTint', 'muted', 'scrim',
        'success', 'successTint', 'surface', 'text', 'warning', 'warningTint'].sort(),
    )
    expect(colors.bg).toBe('#121212')
    expect(colors.accent).toBe('#8ab4f8')
  })
  it('has the typography ramp', () => {
    expect(Object.keys(typography).sort()).toEqual(
      ['answer', 'body', 'caption', 'headerValue', 'label', 'mono', 'monoStrong', 'outcomeMessage', 'questionActive', 'title'].sort(),
    )
    expect(typography.label.letterSpacing).toBe('0.06em')
    expect(typography.label.textTransform).toBe('uppercase')
    expect(typography.body.fontFamily).not.toMatch(/https?:/)
  })
  it('has shadows, radii and spacing', () => {
    expect(Object.keys(shadows).sort()).toEqual(['floating', 'menu'])
    expect(radii).toEqual({ sm: '4px', md: '6px', lg: '10px', full: '9999px' })
    expect([spacing['1'], spacing['2'], spacing['3'], spacing['4'], spacing['5'], spacing['6']]).toEqual(
      ['4px', '8px', '12px', '16px', '20px', '28px'],
    )
    expect(spacing.navWidth).toBe('210px')
    expect(spacing.sidebarWidth).toBe('260px')
    expect(spacing.dialogWidth).toBe('420px')
    expect(spacing.trackHeight).toBe('6px')
    expect(spacing.focusRingWidth).toBe('2px')
  })
  it('PDF tokens live outside src and are not exported by the preset', async () => {
    const pdf = await import('../../design/pdf-tokens')
    expect(Object.keys(pdf.pdfTokens)).toEqual(['pdf-page', 'pdf-text', 'pdf-muted', 'pdf-rule'])
    expect(Object.keys(colors).some((k) => k.startsWith('pdf'))).toBe(false)
  })
  it('index.html carries the class named by darkModeSelector', () => {
    const html = readFileSync(join(__dirname, '../../index.html'), 'utf8')
    const cls = primeVueOptions.theme.options.darkModeSelector.replace(/^\./, '')
    expect(html).toMatch(new RegExp(`<html[^>]*class="[^"]*\\b${cls}\\b`))
  })
})
