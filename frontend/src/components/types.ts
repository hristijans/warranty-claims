// Shared component types. Unions are closed on purpose: an unknown status or variant is a compile error.
export const CLAIM_STATUSES = ['In progress', 'Completed'] as const
export const POLICY_STATUSES = [
  'Ingesting',
  'In review',
  'Ready for review',
  'Active',
  'Ingestion failed',
  'Archived',
] as const

export type ClaimStatus = (typeof CLAIM_STATUSES)[number]
export type PolicyStatus = (typeof POLICY_STATUSES)[number]
export type Status = ClaimStatus | PolicyStatus

export type BadgeTone = 'info' | 'warning' | 'success' | 'danger' | 'muted'

export const STATUS_TONE: Record<Status, BadgeTone> = {
  'In progress': 'info',
  Ingesting: 'info',
  'In review': 'info',
  'Ready for review': 'warning',
  Completed: 'success',
  Active: 'success',
  'Ingestion failed': 'danger',
  Archived: 'muted',
}

export const OUTCOME_LABELS = ['Replace', 'Repair', 'Reject', 'Awaiting review'] as const
export type OutcomeLabel = (typeof OUTCOME_LABELS)[number]
export type OutcomeTone = 'accent' | 'success' | 'danger' | 'warning'

export const OUTCOME_TONE: Record<OutcomeLabel, OutcomeTone> = {
  Replace: 'accent',
  Repair: 'success',
  Reject: 'danger',
  'Awaiting review': 'warning',
}

/** The label for an API outcome; null means none yet. */
export const OUTCOME_FROM_API: Record<string, OutcomeLabel> = {
  replace: 'Replace',
  repair: 'Repair',
  reject: 'Reject',
  awaiting_review: 'Awaiting review',
}

export type BannerVariant = 'info' | 'warning' | 'danger'

/** Text label shown with the icon so the message never relies on color alone. */
export const BANNER_LABEL: Record<BannerVariant, string> = {
  info: 'Info',
  warning: 'Warning',
  danger: 'Error',
}

export interface ComponentAction {
  label: string
}

/** A single action object: a second action (array or extra prop) is a type error. */
export interface EmptyStateProps {
  title: string
  message?: string
  action?: ComponentAction
}

export const EMPTY_STATES = {
  claims: { title: 'No claims yet.', action: { label: 'New claim' } },
  review: { title: 'Nothing awaiting review.' },
  policies: { title: 'No policies uploaded.', action: { label: 'Upload policy' } },
} as const satisfies Record<string, EmptyStateProps>

export interface DataTableColumn {
  key: string
  header: string
  searchable?: boolean
  /** ID column: mono-strong type. */
  mono?: boolean
}

export interface DataTableRow {
  id: string
  [key: string]: unknown
}

export const PAGE_SIZE = 25

export const POLICY_PDF_LIMIT = 10 * 1024 * 1024
