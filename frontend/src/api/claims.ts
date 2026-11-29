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

export const getClaim = (id: string): Promise<Envelope<Claim>> =>
  settle<Claim>(claimsClient.GET('/api/claims/{claim_id}', { params: { path: { claim_id: id } } }))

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

export const photoUrl = (photoId: string) =>
  settle<{ url: string }>(claimsClient.GET('/api/claim-photos/{photo_id}/url', { params: { path: { photo_id: photoId } } }))
