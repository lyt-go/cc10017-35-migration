import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  credentialId?: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, credential_id: credentialId }),
  })
  return await response.json()
}

export type CoordinateReceipt = {
  receipt_id: number
  profile_id: number
  credential_id: string | null
  reference: string | null
  same_reference: boolean
  can_submit: boolean
  blocking_reasons: string[]
  pending_corrections: Record<string, unknown>[]
  endpoint_trace: Record<string, unknown>[]
}

export async function submitProfileReview(
  profileRef: string,
  credentialId: string,
): Promise<{ ok: boolean; message: string; receipt: CoordinateReceipt }> {
  const response = await request(
    `/api/coordinate-reference/profiles/${encodeURIComponent(profileRef)}/submit-review`,
    { method: 'POST', body: JSON.stringify({ credential_id: credentialId }) },
  )
  const payload = await response.json()
  if (!response.ok) throw new Error(payload.detail ?? '剖面交审失败')
  return payload
}

export async function loadCoordinateReferences(): Promise<{
  default_credential: string
  credentials: { 凭据编号: string; 目标参考: string }[]
}> {
  const response = await request('/api/coordinate-reference/references')
  if (!response.ok) throw new Error('坐标参考读取失败')
  return await response.json()
}

export async function loadPointHistory(code: string): Promise<Record<string, any>> {
  const response = await request(
    `/api/coordinate-reference/points/${encodeURIComponent(code)}/history`,
  )
  if (!response.ok) throw new Error('测点历史读取失败')
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
