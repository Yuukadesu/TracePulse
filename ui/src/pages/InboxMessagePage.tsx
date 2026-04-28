import { useEffect, useMemo, useState } from 'react'
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom'
import { Box, Button, Divider, Link, Stack, Typography } from '@mui/material'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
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

type DigestV2Update = {
  title?: string
  url?: string
}

function renderDigestV2(body: Record<string, unknown>) {
  const article = isNonEmptyString(body.article_markdown) ? body.article_markdown : ''
  const links = Array.isArray(body.links) ? (body.links as DigestV2Update[]) : []
  return (
    <Stack spacing={2} sx={{ mt: 1.5 }}>
      <Box>
        {article ? (
          <Box sx={{ mb: 1.5 }}>
            <Box
              sx={{
                '& h1': { fontSize: '1.5rem', margin: '12px 0 6px', fontWeight: 800 },
                '& h2': { fontSize: '1.25rem', margin: '12px 0 6px', fontWeight: 800 },
                '& h3': { fontSize: '1.1rem', margin: '10px 0 6px', fontWeight: 800 },
                '& p': { margin: '8px 0', lineHeight: 1.85 },
                '& ul': { paddingLeft: '1.2rem', margin: '8px 0' },
                '& li': { margin: '6px 0', lineHeight: 1.8 },
                '& code': { backgroundColor: 'rgba(0,0,0,0.06)', padding: '0 4px', borderRadius: 6 },
                '& pre': {
                  backgroundColor: 'rgba(0,0,0,0.06)',
                  padding: 12,
                  borderRadius: 12,
                  overflowX: 'auto',
                },
                '& a': { color: 'primary.main' },
                '& table': {
                  width: '100%',
                  borderCollapse: 'collapse',
                  margin: '10px 0',
                  fontSize: '0.95rem',
                },
                '& thead th': { backgroundColor: 'rgba(0,0,0,0.04)' },
                '& th, & td': {
                  border: '1px solid rgba(0,0,0,0.12)',
                  padding: '8px 10px',
                  verticalAlign: 'top',
                  textAlign: 'left',
                },
                '& tbody tr:nth-of-type(2n)': { backgroundColor: 'rgba(0,0,0,0.02)' },
              }}
            >
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{article}</ReactMarkdown>
            </Box>
          </Box>
        ) : null}
        <Stack spacing={0.75}>
          {links.map((u, idx) => {
            const title = u.title ? String(u.title) : '(无标题)'
            const url = u.url ? String(u.url) : ''
            return (
              <Box key={idx} sx={{ py: 0.75 }}>
                <Typography variant="body1" sx={{ fontWeight: 700 }}>
                  {title}
                </Typography>
                {url ? (
                  <Link href={url} target="_blank" rel="noreferrer">
                    打开原文
                  </Link>
                ) : null}
                <Divider sx={{ mt: 1 }} />
              </Box>
            )
          })}
        </Stack>
      </Box>
    </Stack>
  )
}

function renderLegacyDigest(body: Record<string, unknown>) {
  const items = Array.isArray(body.items) ? (body.items as Record<string, unknown>[]) : []
  return (
    <Stack spacing={1} sx={{ mt: 2 }}>
      <Typography variant="subtitle2" color="text.secondary">
        （旧格式消息，已兼容展示）
      </Typography>
      <Divider />
      {items.map((it, idx) => {
        const title = isNonEmptyString(it.title) ? it.title : '(无标题)'
        const url = isNonEmptyString(it.url) ? it.url : ''
        return (
          <Box key={idx} sx={{ py: 1 }}>
            <Typography variant="body1" sx={{ fontWeight: 700 }}>
              {title}
            </Typography>
            {url ? (
              <Link href={url} target="_blank" rel="noreferrer">
                {url}
              </Link>
            ) : null}
            <Divider sx={{ mt: 1 }} />
          </Box>
        )
      })}
    </Stack>
  )
}

export default function InboxMessagePage() {
  const { message_id } = useParams()
  const navigate = useNavigate()
  const [msgs, setMsgs] = useState<Message[]>([])

  const load = async () => {
    const res = await api.listMessages(false)
    setMsgs(res)
  }

  useEffect(() => {
    load().catch(() => {})
  }, [])

  const messageId = useMemo(() => Number(message_id ?? ''), [message_id])
  const msg = useMemo(() => msgs.find((m) => m.message_id === messageId) ?? null, [msgs, messageId])

  // 进入详情页自动标记已读（你选择的行为）
  useEffect(() => {
    if (!msg) return
    if (msg.read_at) return
    api
      .markRead(msg.message_id)
      .then(() => {
        const now = new Date().toISOString()
        setMsgs((prev) => prev.map((x) => (x.message_id === msg.message_id ? { ...x, read_at: now } : x)))
      })
      .catch(() => {})
  }, [msg?.message_id])

  if (!message_id || Number.isNaN(messageId)) {
    return (
      <Box>
        <Typography variant="h6">无效的 message_id</Typography>
        <Button component={RouterLink} to="/inbox" sx={{ mt: 2 }}>
          返回站内信
        </Button>
      </Box>
    )
  }

  if (!msg) {
    return (
      <Box>
        <Typography variant="h6">消息不存在或已被清理</Typography>
        <Button component={RouterLink} to="/inbox" sx={{ mt: 2 }}>
          返回站内信
        </Button>
      </Box>
    )
  }

  const type = String((msg.body as Record<string, unknown>).type ?? '')

  return (
    <Box>
      <Stack direction="row" spacing={2} sx={{ mb: 2, alignItems: 'center' }}>
        <Button variant="outlined" onClick={() => navigate('/inbox')}>
          返回
        </Button>
        <Button
          variant="outlined"
          color="error"
          onClick={async () => {
            if (!confirm('删除这条站内信？')) return
            await api.deleteMessage(messageId)
            navigate('/inbox')
          }}
        >
          删除
        </Button>
        {/* 详情页已自动标记已读，这里不再需要按钮 */}
      </Stack>

      <Typography variant="subtitle2" sx={{ color: msg.read_at ? 'text.secondary' : 'primary.main' }}>
        {msg.read_at ? '已读' : '未读'} · {formatBeijing(msg.created_at)}
      </Typography>
      <Typography variant="h5" sx={{ mt: 0.5 }}>
        {msg.title}
      </Typography>

      {type === 'digest_v2'
        ? renderDigestV2(msg.body as Record<string, unknown>)
        : type === 'digest'
          ? renderLegacyDigest(msg.body as Record<string, unknown>)
          : (
              <Box sx={{ mt: 2 }}>
                <Typography variant="subtitle2" color="text.secondary">
                  （未知消息格式，原始数据如下）
                </Typography>
                <pre style={{ margin: 0, whiteSpace: 'pre-wrap' }}>
                  {JSON.stringify(msg.body as Record<string, unknown>, null, 2)}
                </pre>
              </Box>
            )}
    </Box>
  )
}

