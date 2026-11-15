import { mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { describe, expect, it } from 'vitest'

import ThemeSampleView from '@/views/ThemeSampleView.vue'

import { createGraphitePreset, primeVueOptions } from './graphite'

function mountSample(options: object = primeVueOptions) {
  return mount(ThemeSampleView, { global: { plugins: [[PrimeVue, options]] } })
}

describe('themed buttons and input', () => {
  it('renders the button variants, disabled and busy states', async () => {
    const w = mountSample()
    const buttons = w.findAll('button')
    expect(buttons.map((b) => b.text())).toEqual(['Primary', 'Secondary', 'Delete', 'Disabled', 'Save'])
    expect(buttons[1].classes()).toContain('p-button-secondary')
    expect(buttons[2].classes()).toContain('p-button-danger')
    expect(buttons[3].attributes('disabled')).toBeDefined()
    await buttons[4].trigger('click')
    expect(w.findAll('button')[4].text()).toBe('Saving...')
    expect(w.findAll('button')[4].attributes('disabled')).toBeDefined()
  })

  it('shows a visible label and a danger message under an invalid input', () => {
    const w = mountSample()
    expect(w.get('label[for=sample-error]').text()).toBe('Serial')
    const input = w.get('#sample-error')
    expect(input.attributes('aria-invalid')).toBe('true')
    expect(input.classes()).toContain('p-invalid')
    expect(w.get('#sample-error-msg').text()).toBe('Serial is not valid.')
    expect(w.get('#sample-name').attributes('placeholder')).toBeUndefined()
  })

  function themeCss() {
    return Array.from(document.head.querySelectorAll('style')).map((s) => s.textContent ?? '').join('\n')
  }

  it('propagates one overridden token to the button', () => {
    mountSample()
    const before = themeCss()
    expect(before).toContain('#8ab4f8')
    document.head.querySelectorAll('style').forEach((s) => s.remove())
    mountSample({
      theme: {
        preset: createGraphitePreset({ colors: { accent: '#ff00aa' } }),
        options: primeVueOptions.theme.options,
      },
    })
    const after = themeCss()
    expect(after).toContain('#ff00aa')
    expect(after).not.toContain('#8ab4f8')
  })
})
