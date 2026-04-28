import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  FormControl,
  InputLabel,
  Stack,
  Select,
  MenuItem,
  Typography,
} from '@mui/material'
import { api, formatApiError } from '../lib/api'
import type { Source, Subscription } from '../lib/api'
import { useAuth } from '../lib/auth'

export default function SubscribeDialog({
  open,
  source,
  existing,
  onClose,
  onSaved,
}: {
  open: boolean
  source: Source | null
  existing: Subscription[]
  onClose: () => void
  onSaved: () => void | Promise<void>
}) {
  const { preferredLang } = useAuth()
  const current = useMemo(() => {
    if (!source) return null
    return existing.find((s) => s.source_id === source.source_id) ?? null
  }, [existing, source])

  const [chInbox, setChInbox] = useState(true)
  const [chEmail, setChEmail] = useState(false)
  const [lang, setLang] = useState<'zh' | 'en'>('zh')
  const [err, setErr] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!open) return
    setErr(null)
    const ch = current?.channels ?? ['inbox']
    setChInbox(ch.includes('inbox'))
    setChEmail(ch.includes('email'))
    setLang(preferredLang ?? 'zh')
  }, [open, current])

  const save = async () => {
    if (!source) return
    setErr(null)
    if (!chInbox && !chEmail) {
      setErr('请选择至少一种推送方式（站内信/邮箱）')
      return
    }
    setSaving(true)
    try {
      const next: Subscription[] = []
      for (const s of existing) {
        if (s.source_id !== source.source_id) next.push(s)
      }
      const channels: ('inbox' | 'email')[] = []
      if (chInbox) channels.push('inbox')
      if (chEmail) channels.push('email')
      next.push({
        source_id: source.source_id,
        topics: [],
        keywords: [],
        push_time: null,
        channels,
        active: true,
        last_notified_published_at: current?.last_notified_published_at ?? null,
        last_notified_url: current?.last_notified_url ?? null,
        last_notified_at: current?.last_notified_at ?? null,
        min_relevance: 0.0,
        max_items_per_day: 10,
      })
      await api.putSubscriptions(next, lang)
      void onSaved()
    } catch (e) {
      setErr(formatApiError(e))
    } finally {
      setSaving(false)
    }
  }

  const remove = async () => {
    if (!source) return
    setErr(null)
    setSaving(true)
    try {
      const next = existing.map((s) =>
        s.source_id === source.source_id ? { ...s, active: false } : s
      )
      await api.putSubscriptions(next, lang)
      void onSaved()
    } catch (e) {
      setErr(formatApiError(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle>{source ? `订阅：${source.name}` : '订阅'}</DialogTitle>
      <DialogContent>
        {err ? <Alert severity="error" sx={{ mb: 2 }}>{err}</Alert> : null}
        <Stack spacing={2} sx={{ mt: 1 }}>
          <FormControl>
            <InputLabel id="lang-select-label">输出语言</InputLabel>
            <Select
              labelId="lang-select-label"
              label="输出语言"
              value={lang}
              onChange={(e) => setLang(e.target.value as 'zh' | 'en')}
            >
              <MenuItem value="zh">中文</MenuItem>
              <MenuItem value="en">英文</MenuItem>
            </Select>
          </FormControl>
          <Typography variant="subtitle2" color="text.secondary">
            推送方式
          </Typography>
          <Stack direction="row" spacing={2}>
            <FormControlLabel
              control={<Checkbox checked={chInbox} onChange={(e) => setChInbox(e.target.checked)} />}
              label="站内信"
            />
            <FormControlLabel
              control={<Checkbox checked={chEmail} onChange={(e) => setChEmail(e.target.checked)} />}
              label="邮箱"
            />
          </Stack>
          <Typography variant="body2" color="text.secondary">
            系统会对该来源的历史与新增文章自动生成解读，并附原文链接。
          </Typography>
        </Stack>
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2 }}>
        {source && current ? (
          <Button color="inherit" onClick={remove} disabled={saving}>
            取消订阅
          </Button>
        ) : null}
        <Button variant="outlined" onClick={onClose} disabled={saving}>
          关闭
        </Button>
        <Button onClick={save} disabled={saving}>
          {current ? '保存' : '加入订阅'}
        </Button>
      </DialogActions>
    </Dialog>
  )
}

