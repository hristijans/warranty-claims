// Only one confirm dialog may be open at a time (modals stay one level deep).
let current: symbol | null = null

export function claimDialogSlot(owner: symbol): boolean {
  if (current && current !== owner) return false
  current = owner
  return true
}

export function releaseDialogSlot(owner: symbol): void {
  if (current === owner) current = null
}
