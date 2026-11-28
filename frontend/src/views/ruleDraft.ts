// Editable shape of a Rule's condition: one group (all of / any of) of terms, each optionally negated.
import type { Condition, FactView } from '@/api/policies'

export type Op = 'lt' | 'le' | 'gt' | 'ge' | 'eq' | 'ne'
export const OPS: { value: Op; label: string }[] = [
  { value: 'lt', label: 'less than' },
  { value: 'le', label: 'at most' },
  { value: 'gt', label: 'greater than' },
  { value: 'ge', label: 'at least' },
  { value: 'eq', label: 'equal to' },
  { value: 'ne', label: 'not equal to' },
]

export type BoundMode = 'closed' | 'open' | 'unbounded'
export interface BoundDraft {
  mode: BoundMode
  value: string
}
export type Group = 'and' | 'or'

export interface TermDraft {
  key: number
  negated: boolean
  factId: string
  yes: boolean
  mode: 'cmp' | 'range'
  op: Op
  value: string
  lower: BoundDraft
  upper: BoundDraft
  options: string[]
}

/** Types a Rule may read: customer text and files never reach a Rule. */
export const CONDITION_TYPES = ['boolean', 'number', 'choice', 'multi_choice'] as const
export const conditionFacts = (facts: FactView[]) => facts.filter((f) => (CONDITION_TYPES as readonly string[]).includes(f.type))

let counter = 0
export const newTerm = (factId = ''): TermDraft => ({
  key: ++counter,
  negated: false,
  factId,
  yes: true,
  mode: 'cmp',
  op: 'lt',
  value: '',
  lower: { mode: 'closed', value: '' },
  upper: { mode: 'open', value: '' },
  options: [],
})

/** A term as it starts for a fact: nothing carried over from a previously chosen fact. */
export function resetTerm(t: TermDraft): void {
  Object.assign(t, { ...newTerm(t.factId), key: t.key, negated: t.negated })
}

type Leaf = Exclude<Condition, { kind: 'and' | 'or' | 'not' }>

function leaf(t: TermDraft, facts: FactView[]): Leaf {
  const fact = facts.find((f) => f.id === t.factId)
  switch (fact?.type) {
    case 'boolean':
      return { kind: 'cmp', fact_id: t.factId, op: 'eq', value: { type: 'boolean', value: t.yes } }
    case 'number':
      if (t.mode === 'cmp') return { kind: 'cmp', fact_id: t.factId, op: t.op, value: { type: 'number', value: t.value.trim() } }
      return {
        kind: 'range',
        fact_id: t.factId,
        interval: {
          lower: t.lower.mode === 'unbounded' ? null : t.lower.value.trim(),
          upper: t.upper.mode === 'unbounded' ? null : t.upper.value.trim(),
          lower_closed: t.lower.mode === 'closed',
          upper_closed: t.upper.mode === 'closed',
        },
      }
    case 'multi_choice':
      return { kind: 'includes', fact_id: t.factId, options: [...t.options] }
    default:
      return { kind: 'one_of', fact_id: t.factId, options: [...t.options] }
  }
}

export function toCondition(group: Group, terms: TermDraft[], facts: FactView[]): Condition {
  const operands = terms.map((t) => {
    const l = leaf(t, facts)
    return t.negated ? ({ kind: 'not', operand: l } as Condition) : (l as Condition)
  })
  return { kind: group, operands }
}

const boundOf = (value: string | null, closed: boolean): BoundDraft =>
  value === null ? { mode: 'unbounded', value: '' } : { mode: closed ? 'closed' : 'open', value }

/** Null when the stored condition is not one flat group, so the form is not offered for it. */
export function fromCondition(c: Condition): { group: Group; terms: TermDraft[] } | null {
  if (c.kind !== 'and' && c.kind !== 'or') return null
  const terms: TermDraft[] = []
  for (const operand of c.operands) {
    const negated = operand.kind === 'not'
    const inner = operand.kind === 'not' ? operand.operand : operand
    if (inner.kind === 'and' || inner.kind === 'or' || inner.kind === 'not') return null
    const t = newTerm(inner.fact_id)
    t.negated = negated
    if (inner.kind === 'cmp') {
      if (inner.value.type === 'boolean') {
        if (inner.op !== 'eq') return null // the form only writes "is"; do not flip a stored "is not"
        t.yes = inner.value.value
      }
      else if (inner.value.type === 'number') {
        t.op = inner.op
        t.value = inner.value.value
      } else return null
    } else if (inner.kind === 'range') {
      t.mode = 'range'
      t.lower = boundOf(inner.interval.lower, inner.interval.lower_closed)
      t.upper = boundOf(inner.interval.upper, inner.interval.upper_closed)
    } else t.options = [...inner.options]
    terms.push(t)
  }
  return { group: c.kind, terms }
}

/** First words of a clause for the searchable clause select. */
export const clauseLabel = (label: string, text: string, words = 8) =>
  `${label}  ${text.split(/\s+/).slice(0, words).join(' ')}`

export const ANSWER_LABEL: Record<string, string> = {
  yes_no: 'Yes/No',
  numeric: 'Number',
  select: 'Select one',
  multi_select: 'Select several',
  free_text: 'Free text',
  file_upload: 'File upload',
}
export const ANSWER_OF: Record<FactView['type'], string> = {
  boolean: 'yes_no',
  number: 'numeric',
  choice: 'select',
  multi_choice: 'multi_select',
  text: 'free_text',
  file: 'file_upload',
  date: 'free_text',
}
