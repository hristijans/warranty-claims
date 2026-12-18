import type { components } from './generated/policies'
import { policiesClient } from './client'
import { settle } from './brands'

export { fieldMessage, newIdempotencyKey } from './brands'
export type { ErrorBody } from './brands'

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

export type RuleSet = components['schemas']['RuleSetOut']
export type FactView = components['schemas']['FactOut']
export type Finding = components['schemas']['FindingOut']
export type RuleView = components['schemas']['RuleOut']
export type FactInput = components['schemas']['FactIn']
export type RuleInput = components['schemas']['RuleIn']
export type FindingsResult = components['schemas']['FindingsOut']
export type ApprovalCheck = components['schemas']['ApprovalCheck']
export type ApprovalGate = components['schemas']['Gate']
export type Condition = RuleInput['condition']
export type Outcome = RuleInput['outcome']
export type FactType = FactView['type']

const header = (key: string) => ({ 'Idempotency-Key': key })
const at = (upload_id: string) => ({ upload_id })

export const getRuleSet = (uploadId: string) =>
  settle<RuleSet>(policiesClient.GET('/api/policy-uploads/{upload_id}/rule-set', { params: { path: at(uploadId) } }))

export const getRangeFindings = (uploadId: string) =>
  settle<FindingsResult>(
    policiesClient.GET('/api/policy-uploads/{upload_id}/range-findings', { params: { path: at(uploadId) } }),
  )

export const getApprovalCheck = (uploadId: string) =>
  settle<ApprovalCheck>(
    policiesClient.GET('/api/policy-uploads/{upload_id}/approval-check', { params: { path: at(uploadId) } }),
  )

export const createFact = (uploadId: string, body: FactInput, key: string) =>
  settle<RuleSet>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/facts', { body, params: { path: at(uploadId), header: header(key) } }),
  )

export const updateFact = (uploadId: string, factId: string, body: FactInput, expectedHash: string, key: string) =>
  settle<RuleSet>(
    policiesClient.PUT('/api/policy-uploads/{upload_id}/facts/{fact_id}', {
      body: { ...body, expected_hash: expectedHash },
      params: { path: { ...at(uploadId), fact_id: factId }, header: header(key) },
    }),
  )

export const deleteFact = (uploadId: string, factId: string, expectedHash: string, key: string) =>
  settle<RuleSet>(
    policiesClient.DELETE('/api/policy-uploads/{upload_id}/facts/{fact_id}', {
      params: { path: { ...at(uploadId), fact_id: factId }, query: { expected_hash: expectedHash }, header: header(key) },
    }),
  )

export const createRule = (uploadId: string, body: RuleInput, key: string) =>
  settle<RuleSet>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/rules', { body, params: { path: at(uploadId), header: header(key) } }),
  )

export const updateRule = (uploadId: string, ruleId: string, body: RuleInput, expectedHash: string, key: string) =>
  settle<RuleSet>(
    policiesClient.PUT('/api/policy-uploads/{upload_id}/rules/{rule_id}', {
      body: { ...body, expected_hash: expectedHash },
      params: { path: { ...at(uploadId), rule_id: ruleId }, header: header(key) },
    }),
  )

export const deleteRule = (uploadId: string, ruleId: string, expectedHash: string, key: string) =>
  settle<RuleSet>(
    policiesClient.DELETE('/api/policy-uploads/{upload_id}/rules/{rule_id}', {
      params: { path: { ...at(uploadId), rule_id: ruleId }, query: { expected_hash: expectedHash }, header: header(key) },
    }),
  )

export type QuestionView = components['schemas']['QuestionOut']
export type QuestionInput = components['schemas']['QuestionIn']
export type QuestionEdit = Omit<components['schemas']['QuestionEditIn'], 'expected_hash'>

export const createQuestion = (uploadId: string, body: QuestionInput, key: string) =>
  settle<RuleSet>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/questions', { body, params: { path: at(uploadId), header: header(key) } }),
  )

export const updateQuestion = (uploadId: string, questionId: string, body: QuestionEdit, expectedHash: string, key: string) =>
  settle<RuleSet>(
    policiesClient.PUT('/api/policy-uploads/{upload_id}/questions/{question_id}', {
      body: { ...body, expected_hash: expectedHash },
      params: { path: { ...at(uploadId), question_id: questionId }, header: header(key) },
    }),
  )

export const deleteQuestion = (uploadId: string, questionId: string, expectedHash: string, key: string) =>
  settle<RuleSet>(
    policiesClient.DELETE('/api/policy-uploads/{upload_id}/questions/{question_id}', {
      params: { path: { ...at(uploadId), question_id: questionId }, query: { expected_hash: expectedHash }, header: header(key) },
    }),
  )

export const moveQuestion = (uploadId: string, questionId: string, direction: 'up' | 'down', expectedHash: string, key: string) =>
  settle<RuleSet>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/questions/{question_id}/move', {
      body: { direction, expected_hash: expectedHash },
      params: { path: { ...at(uploadId), question_id: questionId }, header: header(key) },
    }),
  )

export { inUse } from './brands'

export const draftAgain = (uploadId: string, key: string) =>
  settle<RuleSet>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/draft-again', {
      params: { path: at(uploadId), header: header(key) },
    }),
  )

export type DraftState = components['schemas']['DraftOut']

export const markReviewed = (uploadId: string, itemId: string, expectedHash: string, key: string) =>
  settle<RuleSet>(
    policiesClient.PUT('/api/policy-uploads/{upload_id}/review/{item_id}', {
      body: { expected_hash: expectedHash },
      params: { path: { ...at(uploadId), item_id: itemId }, header: header(key) },
    }),
  )

export const clearReviewed = (uploadId: string, itemId: string, key: string) =>
  settle<RuleSet>(
    policiesClient.DELETE('/api/policy-uploads/{upload_id}/review/{item_id}', {
      params: { path: { ...at(uploadId), item_id: itemId }, header: header(key) },
    }),
  )

export const keepGuidance = (uploadId: string, clauseId: string, key: string) =>
  settle<PolicySource>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/clauses/{clause_id}/guidance', {
      params: { path: { upload_id: uploadId, clause_id: clauseId }, header: header(key) },
    }),
  )

export const removeGuidance = (uploadId: string, clauseId: string, key: string) =>
  settle<PolicySource>(
    policiesClient.DELETE('/api/policy-uploads/{upload_id}/clauses/{clause_id}/guidance', {
      params: { path: { upload_id: uploadId, clause_id: clauseId }, header: header(key) },
    }),
  )

export type FlagView = components['schemas']['FlagOut']
export type FlagState = components['schemas']['FlagState']

export const flagItem = (uploadId: string, itemId: string, note: string, key: string) =>
  settle<RuleSet>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/worklist', {
      body: { item_id: itemId, note },
      params: { path: at(uploadId), header: header(key) },
    }),
  )

export const setFlagResolved = (uploadId: string, flagId: string, resolved: boolean, key: string) =>
  resolved
    ? settle<RuleSet>(
        policiesClient.POST('/api/policy-uploads/{upload_id}/worklist/{flag_id}/resolve', {
          params: { path: { ...at(uploadId), flag_id: flagId }, header: header(key) },
        }),
      )
    : settle<RuleSet>(
        policiesClient.POST('/api/policy-uploads/{upload_id}/worklist/{flag_id}/reopen', {
          params: { path: { ...at(uploadId), flag_id: flagId }, header: header(key) },
        }),
      )

export const acknowledgeFinding = (uploadId: string, findingId: string, key: string) =>
  settle<FindingsResult>(
    policiesClient.PUT('/api/policy-uploads/{upload_id}/range-findings/{finding_id}/acknowledge', {
      params: { path: { ...at(uploadId), finding_id: findingId }, header: header(key) },
    }),
  )

export const saveDraft = (uploadId: string, expectedStatus: string, key: string) =>
  settle<RuleSet>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/save-draft', {
      body: { expected_status: expectedStatus },
      params: { path: at(uploadId), header: header(key) },
    }),
  )

export type ApproveInput = components['schemas']['ApproveIn']
export const approveVersion = (uploadId: string, body: ApproveInput, key: string) =>
  settle<RuleSet>(
    policiesClient.POST('/api/policy-uploads/{upload_id}/approve', {
      body,
      params: { path: at(uploadId), header: header(key) },
    }),
  )

export type VersionView = components['schemas']['VersionView']
export type GuidanceItem = components['schemas']['GuidanceOut']
export const getVersionView = (uploadId: string) =>
  settle<VersionView>(policiesClient.GET('/api/policy-uploads/{upload_id}/version-view', { params: { path: at(uploadId) } }))
export const listGuidance = (uploadId: string) =>
  settle<components['schemas']['GuidanceList']>(
    policiesClient.GET('/api/policy-uploads/{upload_id}/guidance', { params: { path: at(uploadId) } }),
  )
