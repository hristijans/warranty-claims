import type { components } from './generated/claims'
import { claimsClient } from './client'
import { settle, type Envelope } from './brands'

export { fieldMessage, newIdempotencyKey, type Envelope } from './brands'

export type Claim = components['schemas']['ClaimOut']

export interface AdmitInput {
  brand_id: string
  battery_type_id: string
  serial_number: string
  purchase_date: string
  customer_id: string
}

export const admitClaim = (body: AdmitInput, key: string) =>
  settle<Claim>(claimsClient.POST('/api/claims', { body, params: { header: { 'Idempotency-Key': key } } }))

export const getClaim = (id: string): Promise<Envelope<Claim>> =>
  settle<Claim>(claimsClient.GET('/api/claims/{claim_id}', { params: { path: { claim_id: id } } }))

export const serialCount = (brandId: string, serial: string) =>
  settle<{ count: number }>(claimsClient.GET('/api/claims/serial-count', { params: { query: { brand_id: brandId, serial } } }))

export const policyCovered = (brandId: string, typeId: string) =>
  settle<{ covered: boolean }>(
    claimsClient.GET('/api/claims/policy-check', { params: { query: { brand_id: brandId, battery_type_id: typeId } } }),
  )
