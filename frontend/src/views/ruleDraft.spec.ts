import { describe, expect, it } from 'vitest'

import type { FactView } from '@/api/policies'

import { clauseLabel, conditionFacts, fromCondition, newTerm, resetTerm, toCondition } from './ruleDraft'

const fact = (id: string, type: FactView['type'], extra: Partial<FactView> = {}): FactView => ({
  id,
  name: id,
  type,
  unit: null,
  valid_range: null,
  options: [],
  used_by: 0,
  asked: false,
  content_hash: 'f'.repeat(64),
  ...extra,
})
const facts = [
  fact('v', 'number', { unit: 'V' }),
  fact('s', 'boolean'),
  fact('c', 'choice', { options: ['A', 'B'] }),
  fact('m', 'multi_choice', { options: ['X', 'Y'] }),
  fact('t', 'text'),
  fact('f', 'file'),
]

describe('ruleDraft', () => {
  it('offers only yes/no, number and choice facts to conditions', () => {
    expect(conditionFacts(facts).map((f) => f.id)).toEqual(['v', 's', 'c', 'm'])
  })

  it('builds each term kind with decimals kept as strings and ends as chosen', () => {
    const num = newTerm('v')
    num.mode = 'range'
    num.lower = { mode: 'closed', value: ' 12.0 ' }
    num.upper = { mode: 'unbounded', value: 'ignored' }
    const cmp = newTerm('v')
    cmp.op = 'ge'
    cmp.value = '3.50'
    const bool = newTerm('s')
    bool.yes = false
    bool.negated = true
    const one = newTerm('c')
    one.options = ['A']
    const many = newTerm('m')
    many.options = ['X', 'Y']
    expect(toCondition('or', [num, cmp, bool, one, many], facts)).toEqual({
      kind: 'or',
      operands: [
        { kind: 'range', fact_id: 'v', interval: { lower: '12.0', upper: null, lower_closed: true, upper_closed: false } },
        { kind: 'cmp', fact_id: 'v', op: 'ge', value: { type: 'number', value: '3.50' } },
        { kind: 'not', operand: { kind: 'cmp', fact_id: 's', op: 'eq', value: { type: 'boolean', value: false } } },
        { kind: 'one_of', fact_id: 'c', options: ['A'] },
        { kind: 'includes', fact_id: 'm', options: ['X', 'Y'] },
      ],
    })
  })

  it('round-trips a stored condition and refuses nested groups', () => {
    const t = newTerm('v')
    t.mode = 'range'
    t.lower = { mode: 'open', value: '1' }
    t.upper = { mode: 'closed', value: '2' }
    const condition = toCondition('and', [t], facts)
    const back = fromCondition(condition)!
    expect(toCondition(back.group, back.terms, facts)).toEqual(condition)
    expect(fromCondition({ kind: 'and', operands: [condition] })).toBeNull()
    expect(fromCondition({ kind: 'cmp', fact_id: 'v', op: 'eq', value: { type: 'number', value: '1' } })).toBeNull()
  })

  it('labels a clause with its first words', () => {
    expect(clauseLabel('C2', 'one two three four five six seven eight nine ten')).toBe('C2  one two three four five six seven eight')
  })

  it('does not show a stored "is not" yes/no term as "is"', () => {
    const c = { kind: 'and', operands: [{ kind: 'cmp', fact_id: 's', op: 'ne', value: { type: 'boolean', value: true } }] } as const
    expect(fromCondition(c as never)).toBeNull()
  })

  it('clears a term when its fact changes, keeping the negation', () => {
    const t = newTerm('v')
    t.negated = true
    t.value = '9'
    t.options = ['A']
    t.factId = 'c'
    resetTerm(t)
    expect(t).toMatchObject({ negated: true, factId: 'c', value: '', options: [] })
  })
})
