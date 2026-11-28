import type { components } from './generated/policies'
import { policiesClient } from './client'
import { settle } from './brands'

export { fieldMessage, newIdempotencyKey } from './brands'

export type PolicyUpload = components['schemas']['UploadOut']
export type PolicyAttempt = components['schemas']['AttemptOut']

export const MAX_PDF_BYTES = 10 * 1024 * 1024

export const listUploads = () => settle<PolicyUpload[]>(policiesClient.GET('/api/policy-uploads'))

export const createUpload = (brandId: string, typeIds: string[], file: File, key: string) =>
  settle<PolicyUpload>(
    policiesClient.POST('/api/policy-uploads', {
      // The generated body type describes a multipart form; the serializer builds the real one.
      body: { brand_id: brandId, battery_type_ids: typeIds, file: file as unknown as string },
      bodySerializer: () => {
        const form = new FormData()
        form.set('brand_id', brandId)
        typeIds.forEach((id) => form.append('battery_type_ids', id))
        form.set('file', file)
        return form
      },
      params: { header: { 'Idempotency-Key': key } },
    }),
  )

export const reupload = (uploadId: string, file: File, key: string) =>
  settle<PolicyUpload>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/reupload', {
      body: { file: file as unknown as string },
      bodySerializer: () => {
        const form = new FormData()
        form.set('file', file)
        return form
      },
      params: { path: { upload_id: uploadId }, header: { 'Idempotency-Key': key } },
    }),
  )

export type Clause = components['schemas']['ClauseOut']
export type PolicySource = components['schemas']['SourceOut']

export const getSource = (uploadId: string) =>
  settle<PolicySource>(policiesClient.GET('/api/policy-uploads/{upload_id}/source', { params: { path: { upload_id: uploadId } } }))

export const splitClause = (uploadId: string, clauseId: string, offset: number, key: string) =>
  settle<PolicySource>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/clauses/{clause_id}/split', {
      body: { offset },
      params: { path: { upload_id: uploadId, clause_id: clauseId }, header: { 'Idempotency-Key': key } },
    }),
  )

export const mergeWithNext = (uploadId: string, clauseId: string, key: string) =>
  settle<PolicySource>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/clauses/{clause_id}/merge-next', {
      params: { path: { upload_id: uploadId, clause_id: clauseId }, header: { 'Idempotency-Key': key } },
    }),
  )

export { inUse } from './brands'
