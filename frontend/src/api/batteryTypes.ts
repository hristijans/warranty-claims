import { catalogClient } from './client'
import { settle } from './brands'
import type { components } from './generated/catalog'

export { fieldMessage, inUse, newIdempotencyKey } from './brands'

export type BatteryType = components['schemas']['BatteryTypeListItem']
export type BatteryTypeOut = components['schemas']['BatteryTypeOut']
export type Category = components['schemas']['CategoryOut']
export type BatteryTypeUpdate = components['schemas']['BatteryTypeUpdateIn']

export const listBatteryTypes = () => settle<BatteryType[]>(catalogClient.GET('/api/battery-types'))
export const listCategories = () => settle<Category[]>(catalogClient.GET('/api/categories'))

export const createBatteryType = (body: components['schemas']['BatteryTypeIn'], key: string) =>
  settle<BatteryTypeOut>(
    catalogClient.POST('/api/battery-types', { body, params: { header: { 'Idempotency-Key': key } } }),
  )

export const updateBatteryType = (id: string, body: BatteryTypeUpdate, key: string) =>
  settle<BatteryTypeOut>(
    catalogClient.PATCH('/api/battery-types/{type_id}', {
      body,
      params: { path: { type_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )

export const deleteBatteryType = (id: string, key: string) =>
  settle<BatteryTypeOut>(
    catalogClient.DELETE('/api/battery-types/{type_id}', {
      params: { path: { type_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )

