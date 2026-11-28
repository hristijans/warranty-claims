import { mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { describe, expect, it } from 'vitest'

import FileDrop from './FileDrop.vue'
import { POLICY_PDF_LIMIT } from './types'

const props = { accept: '.pdf,application/pdf', typeLabel: 'PDF', maxBytes: POLICY_PDF_LIMIT }
const make = (extra: Record<string, unknown> = {}) =>
  mount(FileDrop, { props: { ...props, ...extra }, global: { plugins: [PrimeVue] } })
const pdf = (name = 'p.pdf') => new File(['%PDF-1.7'], name, { type: 'application/pdf' })
const drop = (w: ReturnType<typeof make>, file: File) =>
  w.get('.fd-zone').trigger('drop', { dataTransfer: { files: [file] } })

describe('file-drop', () => {
  it('idle shows the hint and Choose file', () => {
    const w = make()
    expect(w.text()).toContain('Drop a PDF here (10 MB max)')
    expect(w.findAll('button').map((b) => b.text())).toEqual(['Choose file'])
  })

  it('highlights while dragging over and clears on leave', async () => {
    const w = make()
    await w.get('.fd-zone').trigger('dragover')
    expect(w.get('.fd-zone').classes()).toContain('fd-over')
    await w.get('.fd-zone').trigger('dragleave')
    expect(w.get('.fd-zone').classes()).not.toContain('fd-over')
  })

  it('emits select for a dropped PDF', async () => {
    const w = make()
    const file = pdf()
    await drop(w, file)
    expect(w.emitted('select')).toEqual([[file]])
  })

  it('rejects the wrong type and too large files with the copy and emits nothing', async () => {
    const w = make()
    await drop(w, new File(['x'], 'a.png', { type: 'image/png' }))
    expect(w.get('[role=alert]').text()).toBe('File type not accepted (PDF only).')
    await drop(w, new File([new Uint8Array(POLICY_PDF_LIMIT + 1)], 'big.pdf', { type: 'application/pdf' }))
    expect(w.get('[role=alert]').text()).toBe('File is too large (max 10 MB).')
    expect(w.emitted('select')).toBeUndefined()
  })

  it('accepts a PDF with an empty MIME type by extension', async () => {
    const w = make()
    await drop(w, new File(['x'], 'P.PDF'))
    expect(w.emitted('select')).toHaveLength(1)
  })

  it('selected shows name and size with Remove file', async () => {
    const w = make({ file: pdf('policy.pdf') })
    expect(w.text()).toContain('policy.pdf')
    await w.findAll('button').find((b) => b.text() === 'Remove file')!.trigger('click')
    expect(w.emitted('clear')).toHaveLength(1)
  })

  it('busy shows Uploading, has no Remove and ignores drops', async () => {
    const w = make({ file: pdf(), busy: true })
    expect(w.get('[role=status]').text()).toBe('Uploading...')
    expect(w.findAll('button')).toHaveLength(0)
    await drop(w, pdf('other.pdf'))
    expect(w.emitted('select')).toBeUndefined()
  })

  it('failed shows the copy and Retry emits retry', async () => {
    const w = make({ file: pdf(), failed: true })
    expect(w.get('[role=alert]').text()).toContain('Upload failed. Try again.')
    await w.findAll('button').find((b) => b.text() === 'Retry')!.trigger('click')
    expect(w.emitted('retry')).toHaveLength(1)
  })
})
