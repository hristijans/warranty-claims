import type { components } from './generated/customers'
import { customersClient } from './client'
import { settle, type Envelope } from './brands'

export { fieldMessage, newIdempotencyKey, type Envelope } from './brands'

export type Customer = components['schemas']['CustomerOut']
export type CustomerPage = components['schemas']['CustomerPage']
export type CustomerKind = Customer['kind']

export interface CustomerFields {
  name: string
  contact_person: string
  phone: string
  email: string
  address: string
}

export const listCustomers = (q: string, page: number, size = 25): Promise<Envelope<CustomerPage>> =>
  settle<CustomerPage>(customersClient.GET('/api/customers', { params: { query: { q, page, size } } }))

export const getCustomer = (id: string): Promise<Envelope<Customer>> =>
  settle<Customer>(customersClient.GET('/api/customers/{customer_id}', { params: { path: { customer_id: id } } }))

export const createCustomer = (kind: CustomerKind, fields: CustomerFields, key: string) =>
  settle<Customer>(
    customersClient.POST('/api/customers', { body: { kind, ...fields }, params: { header: { 'Idempotency-Key': key } } }),
  )

export const updateCustomer = (id: string, fields: CustomerFields, key: string) =>
  settle<Customer>(
    customersClient.PATCH('/api/customers/{customer_id}', {
      body: fields,
      params: { path: { customer_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )

export const deleteCustomer = (id: string, key: string) =>
  settle<Customer>(
    customersClient.DELETE('/api/customers/{customer_id}', {
      params: { path: { customer_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )
