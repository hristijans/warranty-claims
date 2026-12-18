import type { components } from './generated/claims'
import { claimsClient } from './client'
import { settle, type Envelope } from './brands'

export { fieldMessage, newIdempotencyKey, type Envelope } from './brands'

export type Claim = components['schemas']['ClaimOut']
export type Photo = components['schemas']['PhotoOut']
export const MAX_PHOTO_BYTES = 10 * 1024 * 1024

export interface AdmitInput {
  brand_id: string
  battery_type_id: string
  serial_number: string
  purchase_date: string
  customer_id: string
  photo_id?: string | null
}

export const admitClaim = (body: AdmitInput, key: string) =>
  settle<Claim>(claimsClient.POST('/api/claims', { body, params: { header: { 'Idempotency-Key': key } } }))

/** A claim that does not exist (never did, or was deleted) comes back as code "NotFound". */
export async function getClaim(id: string): Promise<Envelope<Claim>> {
  try {
    const call = await claimsClient.GET('/api/claims/{claim_id}', { params: { path: { claim_id: id } } })
    if (call.response.status === 404) {
      return { ok: false, error: { code: 'NotFound' as never, message: 'This claim no longer exists.', details: null } }
    }
    return settle<Claim>(Promise.resolve(call))
  } catch {
    return settle<Claim>(Promise.reject(new Error('network')))
  }
}

export const serialCount = (brandId: string, serial: string) =>
  settle<{ count: number }>(claimsClient.GET('/api/claims/serial-count', { params: { query: { brand_id: brandId, serial } } }))

export const policyCovered = (brandId: string, typeId: string) =>
  settle<{ covered: boolean }>(
    claimsClient.GET('/api/claims/policy-check', { params: { query: { brand_id: brandId, battery_type_id: typeId } } }),
  )

export const uploadPhoto = (file: File, key: string) =>
  settle<Photo>(
    claimsClient.POST('/api/claim-photos', {
      // The generated body type describes a multipart form; the serializer builds the real one.
      body: { file: file as unknown as string },
      bodySerializer: () => {
        const form = new FormData()
        form.set('file', file)
        return form
      },
      params: { header: { 'Idempotency-Key': key } },
    }),
  )

export const setPhoto = (claimId: string, photoId: string, key: string) =>
  settle<Claim>(
    claimsClient.POST('/api/claims/{claim_id}/photo', {
      body: { photo_id: photoId },
      params: { path: { claim_id: claimId }, header: { 'Idempotency-Key': key } },
    }),
  )

export const removePhoto = (claimId: string, key: string) =>
  settle<Claim>(
    claimsClient.DELETE('/api/claims/{claim_id}/photo', {
      params: { path: { claim_id: claimId }, header: { 'Idempotency-Key': key } },
    }),
  )

export type PolicyContent = components['schemas']['PolicyContent']
export type PolicyClause = components['schemas']['QuotedClauseOut']

export const claimPolicy = (claimId: string) =>
  settle<PolicyContent>(claimsClient.GET('/api/claims/{claim_id}/policy', { params: { path: { claim_id: claimId } } }))

export type Outcome = components['schemas']['OutcomeOut']

/** A claim that does not exist comes back as code "NotFound", like getClaim. */
export async function getOutcome(claimId: string): Promise<Envelope<Outcome>> {
  try {
    const call = await claimsClient.GET('/api/claims/{claim_id}/outcome', { params: { path: { claim_id: claimId } } })
    if (call.response.status === 404) {
      return { ok: false, error: { code: 'NotFound' as never, message: 'This claim no longer exists.', details: null } }
    }
    return settle<Outcome>(Promise.resolve(call))
  } catch {
    return settle<Outcome>(Promise.reject(new Error('network')))
  }
}

export const photoUrl = (photoId: string) =>
  settle<{ url: string }>(claimsClient.GET('/api/claim-photos/{photo_id}/url', { params: { path: { photo_id: photoId } } }))

export type ClaimRow = components['schemas']['ClaimRow']
export type ClaimPage = components['schemas']['ClaimPage']

export const listClaims = (q: string, page: number): Promise<Envelope<ClaimPage>> =>
  settle<ClaimPage>(claimsClient.GET('/api/claims', { params: { query: { q, page } } }))

/** The plain outcome PDF of a decided claim; a download link, the browser sends the session cookie. */
export const outcomePdfUrl = (claimId: string) => `/api/claims/${claimId}/outcome.pdf`

export const listAllClaims = (q: string, page: number): Promise<Envelope<ClaimPage>> =>
  settle<ClaimPage>(claimsClient.GET('/api/claims/all', { params: { query: { q, page } } }))

export const listAwaitingReview = (page: number): Promise<Envelope<ClaimPage>> =>
  settle<ClaimPage>(claimsClient.GET('/api/claims/awaiting-review', { params: { query: { page } } }))

export type Escalation = components['schemas']['EscalationOut']

/** Code "StaleClaimState" means the claim is no longer awaiting a decision. */
export async function getEscalation(claimId: string): Promise<Envelope<Escalation>> {
  try {
    const call = await claimsClient.GET('/api/claims/{claim_id}/escalation', { params: { path: { claim_id: claimId } } })
    if (call.response.status === 404) {
      return { ok: false, error: { code: 'NotFound' as never, message: 'This claim no longer exists.', details: null } }
    }
    return settle<Escalation>(Promise.resolve(call))
  } catch {
    return settle<Escalation>(Promise.reject(new Error('network')))
  }
}

export type DecideOutcome = 'replace' | 'repair' | 'reject'

export const decideClaim = (claimId: string, body: { outcome: DecideOutcome; reason: string }, key: string) =>
  settle<Claim>(
    claimsClient.POST('/api/claims/{claim_id}/decide', {
      body,
      params: { path: { claim_id: claimId }, header: { 'Idempotency-Key': key } },
    }),
  )

export const deleteClaim = (id: string, key: string) =>
  settle<Claim>(
    claimsClient.DELETE('/api/claims/{claim_id}', {
      params: { path: { claim_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )

export const submitInspection = (inspectionId: string, body: { expected_answer_seq: number }, key: string) =>
  settle<Claim>(
    claimsClient.POST('/api/inspections/{inspection_id}/submit', {
      body,
      params: { path: { inspection_id: inspectionId }, header: { 'Idempotency-Key': key } },
    }),
  )

/** Status is derived for display: Completed once decided, In progress before that. */
export const statusLabel = (status: string): 'In progress' | 'Completed' =>
  status === 'decided' ? 'Completed' : 'In progress'

export const claimsByCustomer = (customerId: string, page: number): Promise<Envelope<ClaimPage>> =>
  settle<ClaimPage>(claimsClient.GET('/api/claims/by-customer', { params: { query: { customer_id: customerId, page } } }))

export type Inspection = components['schemas']['InspectionOut']

export const listInspections = (claimId: string) =>
  settle<{ items: Inspection[] }>(
    claimsClient.GET('/api/claims/{claim_id}/inspections', { params: { path: { claim_id: claimId } } }),
  )

export const startInspection = (claimId: string, mode: 'form' | 'chat', key: string) =>
  settle<Inspection>(
    claimsClient.POST('/api/claims/{claim_id}/inspections', {
      body: { mode },
      params: { path: { claim_id: claimId }, header: { 'Idempotency-Key': key } },
    }),
  )

export type InspectionState = components['schemas']['StateOut']
export type ActiveQuestion = components['schemas']['QuestionOut']
export type AnsweredRow = components['schemas']['AnsweredOut']

export const inspectionState = (inspectionId: string) =>
  settle<InspectionState>(
    claimsClient.GET('/api/inspections/{inspection_id}/state', { params: { path: { inspection_id: inspectionId } } }),
  )

export const submitAnswer = (
  inspectionId: string,
  body: { question_id: string; value: boolean | string | string[]; expected_answer_seq: number },
  key: string,
) =>
  settle<InspectionState>(
    claimsClient.POST('/api/inspections/{inspection_id}/answers', {
      body,
      params: { path: { inspection_id: inspectionId }, header: { 'Idempotency-Key': key } },
    }),
  )

export const editAnswer = (
  inspectionId: string,
  answerId: string,
  body: { value: boolean | string | string[]; expected_answer_seq: number },
  key: string,
) =>
  settle<InspectionState>(
    claimsClient.PUT('/api/inspections/{inspection_id}/answers/{answer_id}', {
      body,
      params: { path: { inspection_id: inspectionId, answer_id: answerId }, header: { 'Idempotency-Key': key } },
    }),
  )

export type Proposal = components['schemas']['ProposalOut']
export type ChatToken = components['schemas']['TokenOut']

export const chatToken = (inspectionId: string) =>
  settle<ChatToken>(
    claimsClient.POST('/api/inspections/{inspection_id}/chat-token', { params: { path: { inspection_id: inspectionId } } }),
  )

export const getProposal = (id: string) =>
  settle<Proposal>(claimsClient.GET('/api/proposals/{proposal_id}', { params: { path: { proposal_id: id } } }))

export const confirmProposal = (id: string, normalizedValueHash: string, key: string) =>
  settle<Proposal>(
    claimsClient.POST('/api/proposals/{proposal_id}/confirm', {
      body: { normalized_value_hash: normalizedValueHash },
      params: { path: { proposal_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )

export const rejectProposal = (id: string, key: string) =>
  settle<Proposal>(
    claimsClient.POST('/api/proposals/{proposal_id}/reject', {
      params: { path: { proposal_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )
