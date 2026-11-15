// The single contract for Graphite design tokens (DESIGN.md). This is the only file in src/ where raw
// hex, radii, row heights and box-shadows may appear. Dark only: there is no light scheme.
import { definePreset } from '@primeuix/themes'

export const colors = {
  bg: '#121212',
  surface: '#1c1c1e',
  border: '#3a3a3d',
  text: '#ececec',
  muted: '#a1a1a6',
  accent: '#8ab4f8',
  success: '#6fcf97',
  warning: '#e5b94e',
  danger: '#f28b82',
  info: '#6cb6ff',
  accentTint: '#2e3441',
  successTint: '#293931',
  warningTint: '#3c3526',
  dangerTint: '#3e2e2e',
  infoTint: '#293542',
  scrim: 'rgba(0, 0, 0, 0.6)',
}

const sans = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
const monoFamily = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
const t = (fontFamily: string, fontSize: string, fontWeight: string, lineHeight: string, letterSpacing?: string) => ({
  fontFamily,
  fontSize,
  fontWeight,
  lineHeight,
  ...(letterSpacing ? { letterSpacing } : {}),
})

export const typography = {
  body: t(sans, '14px', '400', '1.4'),
  label: { ...t(sans, '11px', '400', '1.3', '0.06em'), textTransform: 'uppercase' },
  caption: t(sans, '12px', '400', '1.3'),
  answer: t(sans, '14px', '700', '1.4'),
  headerValue: t(sans, '15px', '600', '1.3'),
  title: t(sans, '18px', '600', '1.3'),
  questionActive: t(sans, '20px', '700', '1.3'),
  outcomeMessage: t(sans, '24px', '600', '1.3'),
  mono: t(monoFamily, '14px', '400', '1.4'),
  monoStrong: t(monoFamily, '15px', '600', '1.3'),
}

export const shadows = {
  floating: '0 4px 16px rgba(0, 0, 0, 0.4)',
  menu: '0 2px 8px rgba(0, 0, 0, 0.35)',
}

export const radii = { sm: '4px', md: '6px', lg: '10px', full: '9999px' }

export const spacing = {
  '1': '4px',
  '2': '8px',
  '3': '12px',
  '4': '16px',
  '5': '20px',
  '6': '28px',
  navWidth: '210px',
  sidebarWidth: '260px',
  rowHeightCompact: '32px',
  rowHeight: '34px',
  rowHeightComfortable: '36px',
  dialogWidth: '420px',
  trackHeight: '6px',
  focusRingWidth: '2px',
}

export interface GraphiteTokens {
  colors: typeof colors
  typography: typeof typography
  shadows: typeof shadows
  radii: typeof radii
  spacing: typeof spacing
}

export const defaultTokens: GraphiteTokens = { colors, typography, shadows, radii, spacing }

/** Builds the preset; `overrides` lets a test change one token and re-measure a component. */
export function createGraphitePreset(overrides: { colors?: Partial<typeof colors> } = {}) {
  const c = { ...colors, ...overrides.colors }
  const v = (name: string) => `var(--p-graphite-${name})`
  return definePreset(
    {},
    {
      semantic: {
        // Emitted as --p-graphite-* CSS variables: the only styling vocabulary components may use.
        graphite: {
          ...c,
          typography,
          shadows,
          radii,
          spacing,
        },
        focusRing: { width: spacing.focusRingWidth, style: 'solid', color: c.accent, offset: '2px', shadow: 'none' },
        colorScheme: {
          dark: {
            surface: { 0: c.text, 950: c.bg },
            text: { color: c.text, mutedColor: c.muted },
            formField: { background: c.bg, color: c.text, borderColor: c.border },
          },
        },
      },
      components: {
        button: {
          root: {
            borderRadius: radii.md,
            paddingX: spacing['3'],
            paddingY: '0',
            gap: spacing['2'],
            transitionDuration: '0s',
            label: { fontWeight: '400' },
            focusRing: { width: spacing.focusRingWidth, style: 'solid', offset: '2px' },
          },
          colorScheme: {
            dark: {
              root: {
                primary: {
                  background: c.accent,
                  hoverBackground: c.accent,
                  activeBackground: c.accent,
                  borderColor: c.accent,
                  hoverBorderColor: c.accent,
                  activeBorderColor: c.accent,
                  color: c.bg,
                  hoverColor: c.bg,
                  activeColor: c.bg,
                  focusRing: { color: c.accent, shadow: 'none' },
                },
                secondary: {
                  background: 'transparent',
                  hoverBackground: c.surface,
                  activeBackground: c.surface,
                  borderColor: c.border,
                  hoverBorderColor: c.border,
                  activeBorderColor: c.border,
                  color: c.text,
                  hoverColor: c.text,
                  activeColor: c.text,
                  focusRing: { color: c.accent, shadow: 'none' },
                },
                danger: {
                  background: c.dangerTint,
                  hoverBackground: c.dangerTint,
                  activeBackground: c.dangerTint,
                  borderColor: c.danger,
                  hoverBorderColor: c.danger,
                  activeBorderColor: c.danger,
                  color: c.danger,
                  hoverColor: c.danger,
                  activeColor: c.danger,
                  focusRing: { color: c.accent, shadow: 'none' },
                },
              },
            },
          },
          css: () => `
.p-button:not(.p-button-sm):not(.p-button-lg):not(.p-button-icon-only) { height: ${v('spacing-row-height-compact')}; }
.p-button:disabled, .p-button.p-disabled {
  opacity: 1;
  background: transparent;
  border-color: ${v('border')};
  color: ${v('muted')};
}`,
        },
        datatable: {
          bodyCell: { padding: `0 ${spacing['3']}` },
          row: { background: c.bg, hoverBackground: c.surface, color: c.text },
          css: () => `
.p-datatable { --graphite-row: ${v('spacing-row-height')}; }
.p-datatable.p-datatable-sm { --graphite-row: ${v('spacing-row-height-compact')}; }
.p-datatable.p-datatable-lg { --graphite-row: ${v('spacing-row-height-comfortable')}; }
.p-datatable-tbody > tr > td { box-sizing: border-box; height: var(--graphite-row); padding-top: 0; padding-bottom: 0; }`,
        },
        select: {
          root: { background: c.bg, borderColor: c.border, color: c.text, borderRadius: radii.sm, shadow: 'none' },
          overlay: { background: c.surface, borderColor: c.border, color: c.text, shadow: shadows.menu },
          option: { padding: `0 ${spacing['3']}`, selectedBackground: c.accentTint, selectedColor: c.text },
          css: () => `
.p-select { --graphite-row: ${v('spacing-row-height')}; }
.p-select.p-select-sm { --graphite-row: ${v('spacing-row-height-compact')}; }
.p-select.p-select-lg { --graphite-row: ${v('spacing-row-height-comfortable')}; }
.p-select-option { box-sizing: border-box; display: flex; align-items: center; height: var(--graphite-row, ${v('spacing-row-height')}); }`,
        },
        inputtext: {
          root: {
            background: c.bg,
            disabledBackground: c.bg,
            filledBackground: c.bg,
            filledHoverBackground: c.bg,
            filledFocusBackground: c.bg,
            borderColor: c.border,
            hoverBorderColor: c.border,
            focusBorderColor: c.accent,
            invalidBorderColor: c.danger,
            color: c.text,
            disabledColor: c.muted,
            placeholderColor: c.muted,
            invalidPlaceholderColor: c.muted,
            shadow: 'none',
            paddingX: spacing['3'],
            paddingY: '0',
            borderRadius: radii.sm,
            transitionDuration: '0s',
            focusRing: { width: '0', style: 'none', color: 'transparent', offset: '0', shadow: 'none' },
          },
          css: () => `
.p-inputtext { height: ${v('spacing-row-height')}; font-family: ${v('typography-body-font-family')}; font-size: ${v('typography-body-font-size')}; }
.p-inputtext.p-invalid { border-color: ${v('danger')}; }`,
        },
      },
    },
  )
}

export const graphitePreset = createGraphitePreset()

/** Dark mode is fixed on: index.html carries class graphite-dark permanently; no toggle exists. */
export const primeVueOptions = {
  theme: { preset: graphitePreset, options: { darkModeSelector: '.graphite-dark', cssLayer: false } },
} as const
