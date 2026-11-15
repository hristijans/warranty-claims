export interface NavItem {
  label: string
  to: string
}

export interface NavSection {
  label?: string
  items: NavItem[]
}

const customers: NavItem = { label: 'Customers', to: '/customers' }

/** Nav sections per role; roles with no screens get none. */
export function navFor(role: string | undefined): NavSection[] {
  if (role === 'technician') {
    return [{ items: [{ label: 'New claim', to: '/claims/new' }, { label: 'My claims', to: '/claims' }, customers] }]
  }
  if (role === 'admin') {
    return [
      { items: [customers] },
      {
        label: 'Admin',
        items: [
          { label: 'Policies', to: '/policies' },
          { label: 'Brands and types', to: '/brands' },
          { label: 'Awaiting review', to: '/review' },
          { label: 'All claims', to: '/all-claims' },
        ],
      },
    ]
  }
  return []
}
