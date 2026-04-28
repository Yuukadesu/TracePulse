import { useEffect, useMemo, useState } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import { Box, Button, Divider, Stack, Typography } from '@mui/material'
import { api } from '../lib/api'
import type { Message } from '../lib/api'

function formatBeijing(ts: string): string {
  const d = new Date(ts)
  if (Number.isNaN(d.getTime())) return ts
  const parts = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(d)
  const m = new Map(parts.map((p) => [p.type, p.value]))
  return `${m.get('year')}-${m.get('month')}-${m.get('day')} ${m.get('hour')}:${m.get('minute')}`
}

function isNonEmptyString(x: unknown): x is string {
  return typeof x === 'string' && x.trim().length > 0
}

function buildPreview(body: Record<string, unknown>): { summaryLines: string[]; sources: string[]; count: number } {
  const type = String(body.type ?? '')
  if (type === 'digest_v2') {
    const links = Array.isArray(body.links) ? (body.links as Record<string, unknown>[]) : []
    const sources = isNonEmptyString(body.source_id) ? [body.source_id] : []
    const article = isNonEmptyString(body.article_markdown) ? body.article_markdown : ''
    const summaryLines = article
      ? article
          .split('\n')
          .map((s) => s.trim())
          .filter((s) => s && !s.startsWith('#'))
          .slice(0, 2)
      : []
    return { summaryLines, sources, count: links.length }
  }

  // 兼容旧消息：type=digest
  if (type === 'digest') {
    const items = Array.isArray(body.items) ? (body.items as Record<string, unknown>[]) : []
    const summaryLines = items.slice(0, 2).map((it) => (isNonEmptyString(it.title) ? it.title : '(无标题)'))
    return { summaryLines, sources: [], count: items.length }
  }

  return { summaryLines: ['（未知消息格式）'], sources: [], count: 0 }
}

export default function InboxPage() {
  const [msgs, setMsgs] = useState<Message[]>([])
  const [busy, setBusy] = useState(false)

  const load = async () => {
    const res = await api.listMessages(false)
    setMsgs(res)
  }

  useEffect(() => {
    load().catch(() => {})
  }, [])

  const unreadCount = useMemo(() => msgs.filter((m) => !m.read_at).length, [msgs])

  return (
    <Box>
      <Typography variant="h5" sx={{ mb: 2 }}>
        站内信（未读 {unreadCount}）
      </Typography>
      <Stack direction="row" spacing={1} sx={{ mb: 2 }}>
        <Button variant="outlined" onClick={() => load().catch(() => {})} disabled={busy}>
          刷新
        </Button>
        <Button
          variant="outlined"
          color="error"
          disabled={busy || msgs.length === 0}
          onClick={async () => {
            if (!confirm('确定要清空所有站内信吗？此操作不可撤销。')) return
            setBusy(true)
            try {
              await api.deleteAllMessages()
              await load()
            } finally {
              setBusy(false)
            }
          }}
        >
          清空站内信
        </Button>
      </Stack>
      <Stack spacing={2}>
        {msgs.map((m) => (
          <Box
            key={m.message_id}
            sx={{
              border: '1px solid',
              borderColor: 'divider',
              p: 2,
              borderRadius: 2,
              borderLeftWidth: 6,
              borderLeftStyle: 'solid',
              borderLeftColor: m.read_at ? 'transparent' : 'primary.main',
              backgroundColor: m.read_at ? 'transparent' : 'rgba(25,118,210,0.03)',
            }}
          >
            <Typography variant="subtitle2" sx={{ color: m.read_at ? 'text.secondary' : 'primary.main' }}>
              {m.read_at ? '已读' : '未读'} · {formatBeijing(m.created_at)}
            </Typography>
            <Typography variant="h6" sx={{ fontWeight: m.read_at ? 700 : 800 }}>
              {m.title}
            </Typography>
            {(() => {
              const preview = buildPreview(m.body)
              return (
                <Box sx={{ mt: 1 }}>
                  <Typography variant="body2" color="text.secondary">
                    条目数：{preview.count}
                    {preview.sources.length ? ` · 来源：${preview.sources.join(' / ')}` : ''}
                  </Typography>
                  {preview.summaryLines.length ? (
                    <Stack spacing={0.5} sx={{ mt: 1 }}>
                      {preview.summaryLines.map((line, idx) => (
                        <Typography key={idx} variant="body2">
                          {line}
                        </Typography>
                      ))}
                    </Stack>
                  ) : null}
                </Box>
              )
            })()}
            <Stack direction="row" spacing={1} sx={{ mt: 1 }}>
              <Button component={RouterLink} to={`/inbox/${m.message_id}`} variant="outlined">
                查看详情
              </Button>
              <Button
                size="small"
                variant="text"
                color="error"
                disabled={busy}
                onClick={async () => {
                  if (!confirm('删除这条站内信？')) return
                  setBusy(true)
                  try {
                    await api.deleteMessage(m.message_id)
                    await load()
                  } finally {
                    setBusy(false)
                  }
                }}
              >
                删除
              </Button>
              {!m.read_at ? (
                <Button
                  size="small"
                  variant="text"
                  onClick={async () => {
                    await api.markRead(m.message_id)
                    const now = new Date().toISOString()
                    setMsgs((prev) => prev.map((x) => (x.message_id === m.message_id ? { ...x, read_at: now } : x)))
                  }}
                >
                  标记已读
                </Button>
              ) : null}
            </Stack>
            {!m.read_at ? (
              <Divider sx={{ mt: 2 }} />
            ) : null}
          </Box>
        ))}
      </Stack>
    </Box>
  )
}

