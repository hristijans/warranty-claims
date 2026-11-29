// jsdom has no matchMedia; PrimeVue overlays (Select, MultiSelect) ask for it when they mount.
if (typeof window !== 'undefined' && !window.matchMedia) {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
  })) as never
}

// jsdom has no object URLs; the photo preview asks for one.
if (typeof URL !== 'undefined' && !URL.createObjectURL) {
  URL.createObjectURL = () => 'blob:test-preview'
  URL.revokeObjectURL = () => {}
}
