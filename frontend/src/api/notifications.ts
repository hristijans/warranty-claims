import type { components } from './generated/notifications'
import { notificationsClient } from './client'
import { settle } from './brands'

export { newIdempotencyKey } from './brands'

export type Notice = components['schemas']['NotificationOut']
export type NoticeList = components['schemas']['NotificationList']

export const listNotifications = () => settle<NoticeList>(notificationsClient.GET('/api/notifications'))

export const unreadCount = () => settle<{ unread: number }>(notificationsClient.GET('/api/notifications/unread'))

export const markRead = (id: string, key: string) =>
  settle<Notice>(
    notificationsClient.POST('/api/notifications/{notification_id}/read', {
      params: { path: { notification_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )

/** Where a notice leads: the outcome of a decided claim, an awaiting-review claim, a ready policy. */
export function noticePath(n: Pick<Notice, 'kind' | 'target_id'>): string {
  if (n.kind === 'claim_decided') return `/claims/${n.target_id}/outcome`
  if (n.kind === 'claim_escalated') return `/claims/${n.target_id}`
  return `/policies/${n.target_id}/view`
}

export function relativeTime(iso: string, now = Date.now()): string {
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000))
  if (seconds < 60) return 'just now'
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} h ago`
  return `${Math.floor(hours / 24)} d ago`
}
