import { useEffect, useState } from 'react'
import { Alert, Box, Button, Card, CardActions, CardContent, Chip, Stack, Typography } from '@mui/material'
import { api, formatApiError } from '../lib/api'
import type { Subscription } from '../lib/api'
import type { Source } from '../lib/api'
import SubscribeDialog from '../components/SubscribeDialog'

export default function SubscriptionsPage() {
  const [subs, setSubs] = useState<Subscription[]>([])
  const [sources, setSources] = useState<Record<string, Source>>({})
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState(false)
  const [activeSourceId, setActiveSourceId] = useState<string | null>(null)

  const load = async () => {
    const [r, s] = await Promise.all([api.getSubscriptions(), api.listSources()])
    setSubs(r.subscriptions)
    const map: Record<string, Source> = {}
    for (const src of s.sources) map[src.source_id] = src
    setSources(map)
  }

  useEffect(() => {
    load().catch((e) => setErr(formatApiError(e)))
  }, [])

  const activeSource = activeSourceId ? sources[activeSourceId] ?? null : null

  return (
    <Box>
      <Typography variant="h5" sx={{ mb: 2 }}>
        我的订阅
      </Typography>
      {err ? <Alert severity="error">{err}</Alert> : null}
      <Stack direction="row" spacing={1} sx={{ mb: 2 }}>
        <Button
          variant="outlined"
          onClick={() => load().catch((e) => setErr(formatApiError(e)))}
          disabled={busy}
        >
          刷新
        </Button>
        <Button
          color="error"
          variant="outlined"
          disabled={busy || subs.length === 0}
          onClick={async () => {
            if (!confirm('确定要删除全部订阅吗？此操作不可撤销。')) return
            setBusy(true)
            setErr(null)
            try {
              await api.deleteSubscriptions()
              await load()
            } catch (e) {
              setErr(formatApiError(e))
            } finally {
              setBusy(false)
            }
          }}
        >
          删除全部订阅
        </Button>
      </Stack>
      {subs.length === 0 ? (
        <Alert severity="info" sx={{ mt: 2 }}>
          你还没有订阅任何来源。去首页「订阅源」开始订阅。
        </Alert>
      ) : (
        <Stack spacing={2} sx={{ mt: 2 }}>
          {subs.map((s) => {
            const src = sources[s.source_id]
            const channelsLabel =
              (s.channels ?? [])
                .map((c) => (c === 'email' ? '邮箱' : c === 'inbox' ? '站内信' : c))
                .join(' / ') || '未设置'
            return (
              <Card key={s.source_id}>
                <CardContent>
                  <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center', gap: 2 }}>
                    <Typography variant="h6">{src?.name ?? s.source_id}</Typography>
                    {s.active ? <Chip size="small" color="secondary" label="已订阅" /> : <Chip size="small" label="已取消" />}
                  </Stack>
                  <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                    {s.source_id}
                  </Typography>
                  <Typography variant="body2">推送方式：{channelsLabel}</Typography>
                </CardContent>
                <CardActions sx={{ px: 2, pb: 2 }}>
                  <Button
                    variant="outlined"
                    onClick={() => {
                      setActiveSourceId(s.source_id)
                      setOpen(true)
                    }}
                  >
                    编辑
                  </Button>
                </CardActions>
              </Card>
            )
          })}
        </Stack>
      )}

      <SubscribeDialog
        open={open}
        source={activeSource}
        existing={subs}
        onClose={() => setOpen(false)}
        onSaved={async () => {
          await load()
          setOpen(false)
        }}
      />
    </Box>
  )
}

