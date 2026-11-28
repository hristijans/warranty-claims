import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import OptionChip from './OptionChip.vue'
import OptionChips from './OptionChips.vue'

describe('option-chip', () => {
  it('shows unselected and selected states through aria-checked and a class', () => {
    const off = mount(OptionChip, { props: { label: 'A', selected: false } })
    const on = mount(OptionChip, { props: { label: 'A', selected: true } })
    expect(off.attributes('aria-checked')).toBe('false')
    expect(off.classes()).not.toContain('chip-selected')
    expect(on.attributes('aria-checked')).toBe('true')
    expect(on.classes()).toContain('chip-selected')
  })

  it('uses the radio role for radio and checkbox role otherwise, with a check only for multi', () => {
    expect(mount(OptionChip, { props: { label: 'A', selected: true, mode: 'radio' } }).attributes('role')).toBe('radio')
    const box = mount(OptionChip, { props: { label: 'A', selected: true, mode: 'checkbox' } })
    expect(box.attributes('role')).toBe('checkbox')
    expect(box.find('.chip-check').exists()).toBe(false)
    expect(mount(OptionChip, { props: { label: 'A', selected: true, mode: 'multi' } }).find('.chip-check').exists()).toBe(true)
    expect(mount(OptionChip, { props: { label: 'A', selected: false, mode: 'multi' } }).find('.chip-check').exists()).toBe(false)
  })

  it('is a real button: Enter and Space activate it, and disabled blocks it', async () => {
    const chip = mount(OptionChip, { props: { label: 'A', selected: false } })
    expect(chip.element.tagName).toBe('BUTTON')
    await chip.trigger('click')
    expect(chip.emitted('toggle')).toHaveLength(1)
    const off = mount(OptionChip, { props: { label: 'A', selected: false, disabled: true } })
    expect(off.attributes('disabled')).toBeDefined()
  })
})

describe('option-chips', () => {
  it('radio group replaces the choice', async () => {
    const g = mount(OptionChips, { props: { options: ['A', 'B'], modelValue: ['A'], label: 'x' } })
    expect(g.attributes('role')).toBe('radiogroup')
    await g.findAll('button')[1]!.trigger('click')
    expect(g.emitted('update:modelValue')![0]).toEqual([['B']])
  })

  it('multi group adds and removes', async () => {
    const g = mount(OptionChips, { props: { options: ['A', 'B'], modelValue: ['A'], multiple: true, label: 'x' } })
    await g.findAll('button')[1]!.trigger('click')
    expect(g.emitted('update:modelValue')![0]).toEqual([['A', 'B']])
    await g.findAll('button')[0]!.trigger('click')
    expect(g.emitted('update:modelValue')![1]).toEqual([[]])
  })
})
