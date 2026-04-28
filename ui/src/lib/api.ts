export type TokenResponse = { access_token: string; token_type: string }

export type Me = { user_id: string; email: string; preferred_lang: 'zh' | 'en'; nickname?: string | null }

export type Subscription = {
  source_id: string
  topics: string[]
  keywords: string[]
  push_time: string | null
  channels: ('email' | 'inbox')[]
  active: boolean
  last_notified_published_at: string | null
  last_notified_url: string | null
  last_notified_at: string | null
  min_relevance: number
  max_items_per_day: number
}

export type Source = {
  source_id: string
  name: string
  base_url: string
  entrypoint: string
  sitemap_url: string | null
  list_url: string | null
  enabled: boolean
}

export type Message = {
  message_id: number
  title: string
  source_url: string
  created_at: string
  read_at: string | null
  body: Record<string, unknown>
}

export type Item = {
  item_id: number
  source_id: string
  url: string
  title: string
  title_zh?: string | null
  title_en?: string | null
  published_at: string | null
  discovered_at: string
}

export type ItemsPage = { total: number; items: Item[] }

export type BackfillJob = {
  job_id: string
  source_id: string
  status: string
  progress: number
  message: string | null
  created_at: string
  updated_at: string
  finished_at: string | null
  error: string | null
}

const API_BASE = import.meta.env.VITE_API_BASE ?? ''

export class ApiError extends Error {
  status: number
  bodyText: string
  constructor(status: number, bodyText: string) {
    super(bodyText || `HTTP ${status}`)
    this.status = status
    this.bodyText = bodyText
  }
}

function tryParseDetail(bodyText: string): string | null {
  const t = (bodyText ?? '').trim()
  if (!t) return null
  try {
    const obj = JSON.parse(t) as unknown
    if (obj && typeof obj === 'object' && 'detail' in obj) {
      const d = (obj as { detail?: unknown }).detail
      if (typeof d === 'string' && d.trim()) return d.trim()
    }
  } catch {
    // ignore
  }
  return null
}

export function formatApiError(e: unknown): string {
  if (e instanceof ApiError) {
    const detail = tryParseDetail(e.bodyText) ?? e.bodyText
    const d = String(detail ?? '').trim()

    if (e.status === 400 && d === 'email already registered') return '该邮箱已注册，请直接登录'
    if (e.status === 401 && d === 'invalid credentials') return '邮箱或密码错误'
    if (e.status === 401 && d === 'missing bearer token') return '登录已过期，请重新登录'
    if (e.status === 401 && d === 'invalid token') return '登录已过期，请重新登录'
    if (e.status === 401 && d === 'invalid token payload') return '登录已过期，请重新登录'
    if (e.status === 401 && d === 'user not found') return '账号不存在或已被删除'

    if (d) return d
    return `请求失败（${e.status}）`
  }

  if (e instanceof TypeError) {
    const s = String(e)
    if (s.includes('Load failed') || s.includes('Failed to fetch')) return '网络异常，请稍后重试'
    return '网络异常，请稍后重试'
  }

  return '操作失败，请稍后重试'
}

function authHeader(): Record<string, string> {
  const token = localStorage.getItem('tracepulse_token')
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const doFetch = async () => {
    const res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init.headers ?? {}),
        ...authHeader(),
      },
    })
    if (!res.ok) {
      const text = await res.text()
      throw new ApiError(res.status, text)
    }
    return (await res.json()) as T
  }

  try {
    return await doFetch()
  } catch (e) {
    // 开发环境下偶发 500/瞬断：对 GET 做一次轻量重试，减少“同秒 500→200”抖动
    const method = (init.method ?? 'GET').toUpperCase()
    if (method === 'GET') {
      const retryable =
        (e instanceof ApiError && e.status >= 500) ||
        (e instanceof TypeError && String(e).includes('Load failed'))
      if (retryable) {
        await new Promise((r) => setTimeout(r, 200))
        return await doFetch()
      }
    }
    throw e
  }
}

export const api = {
  register: (email: string, password: string) =>
    request<{ user_id: string; email: string }>('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  login: (email: string, password: string) =>
    request<TokenResponse>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  me: () => request<Me>('/api/me'),
  updateMe: (payload: { nickname?: string | null; email?: string | null }) =>
    request<Me>('/api/me', { method: 'PUT', body: JSON.stringify(payload) }),
  changePassword: (oldPassword: string, newPassword: string) =>
    request<{ ok: boolean }>('/api/me/password', {
      method: 'POST',
      body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
    }),
  listSources: () => request<{ sources: Source[] }>('/api/sources'),
  getSubscriptions: () => request<{ user_id: string; subscriptions: Subscription[] }>('/api/subscriptions'),
  deleteSubscriptions: () => request<{ ok: boolean; deleted: number }>('/api/subscriptions', { method: 'DELETE' }),
  putSubscriptions: (subscriptions: Subscription[], preferredLang?: 'zh' | 'en') =>
    request<{ ok: boolean; backfill_job_ids?: string[] }>('/api/subscriptions', {
      method: 'PUT',
      body: JSON.stringify({ subscriptions, preferred_lang: preferredLang }),
    }),
  listItems: (opts?: { q?: string; sourceId?: string; limit?: number }) => {
    const limit = opts?.limit ?? 100
    const q = opts?.q
    const sourceId = opts?.sourceId
    const qs: string[] = [`limit=${encodeURIComponent(String(limit))}`]
    if (q) qs.push(`q=${encodeURIComponent(q)}`)
    if (sourceId) qs.push(`source_id=${encodeURIComponent(sourceId)}`)
    return request<Item[]>(`/api/items?${qs.join('&')}`)
  },
  listItemsPage: (opts?: { q?: string; sourceId?: string; limit?: number; offset?: number }) => {
    const limit = opts?.limit ?? 50
    const offset = opts?.offset ?? 0
    const q = opts?.q
    const sourceId = opts?.sourceId
    const qs: string[] = [
      `limit=${encodeURIComponent(String(limit))}`,
      `offset=${encodeURIComponent(String(offset))}`,
    ]
    if (q) qs.push(`q=${encodeURIComponent(q)}`)
    if (sourceId) qs.push(`source_id=${encodeURIComponent(sourceId)}`)
    return request<ItemsPage>(`/api/items_page?${qs.join('&')}`)
  },
  listMessages: (unreadOnly?: boolean) =>
    request<Message[]>(`/api/messages?limit=100${unreadOnly ? '&unread_only=true' : ''}`),
  markRead: (messageId: number) => request<{ ok: boolean }>(`/api/messages/${messageId}/read`, { method: 'POST' }),
  deleteAllMessages: () => request<{ ok: boolean; deleted: number }>('/api/messages', { method: 'DELETE' }),
  deleteMessage: (messageId: number) =>
    request<{ ok: boolean }>(`/api/messages/${encodeURIComponent(String(messageId))}`, { method: 'DELETE' }),

  listBackfillJobs: (opts?: { activeOnly?: boolean; limit?: number }) => {
    const activeOnly = opts?.activeOnly ?? true
    const limit = opts?.limit ?? 50
    return request<BackfillJob[]>(
      `/api/backfill_jobs?active_only=${encodeURIComponent(String(activeOnly))}&limit=${encodeURIComponent(String(limit))}`
    )
  },
}

