import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Link,
  LinearProgress,
  Snackbar,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  Typography,
} from '@mui/material'
import { api, formatApiError } from '../lib/api'
import type { BackfillJob, Item, ItemsPage, Source, Subscription } from '../lib/api'
import SubscribeDialog from '../components/SubscribeDialog'
import { useAuth } from '../lib/auth'

export default function SourcesPage() {
  const { preferredLang } = useAuth()
  const [sources, setSources] = useState<Source[] | null>(null)
  const [subs, setSubs] = useState<Subscription[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [activeSource, setActiveSource] = useState<Source | null>(null)
  const [itemsBySource, setItemsBySource] = useState<Record<string, ItemsPage>>({})
  const [pageBySource, setPageBySource] = useState<Record<string, number>>({})
  const [rowsPerPageBySource, setRowsPerPageBySource] = useState<Record<string, number>>({})
  const [jobs, setJobs] = useState<BackfillJob[]>([])
  const [toast, setToast] = useState<string | null>(null)

  const load = async () => {
    setErr(null)
    try {
      const [s, su] = await Promise.all([api.listSources(), api.getSubscriptions()])
      const enabled = s.sources.filter((x) => x.enabled)
      setSources(enabled)
      setSubs(su.subscriptions)

      const pages = await Promise.all(
        enabled.map(async (src) => {
          const pageIndex = pageBySource[src.source_id] ?? 0
          const rpp = rowsPerPageBySource[src.source_id] ?? 5
          const p = await api.listItemsPage({ sourceId: src.source_id, limit: rpp, offset: pageIndex * rpp })
          return [src.source_id, p] as const
        })
      )
      const next: Record<string, ItemsPage> = {}
      for (const [sid, p] of pages) next[sid] = p
      setItemsBySource(next)
    } catch (e) {
      setErr(formatApiError(e))
    }
  }

  useEffect(() => {
    load().catch(() => {})
  }, [pageBySource, rowsPerPageBySource])

  const loadJobs = async () => {
    try {
      const j = await api.listBackfillJobs({ activeOnly: true, limit: 50 })
      setJobs(j)
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    loadJobs().catch(() => {})
  }, [])

  useEffect(() => {
    if (!jobs.length) return
    const t = window.setInterval(() => {
      loadJobs().catch(() => {})
    }, 1500)
    return () => window.clearInterval(t)
  }, [jobs.length])

  const subscribedSet = useMemo(() => {
    const set = new Set<string>()
    for (const s of subs ?? []) set.add(s.source_id)
    return set
  }, [subs])

  const fmtYmd = (s: string | null) => {
    if (!s) return ''
    const t = Date.parse(s)
    if (!Number.isFinite(t)) return s
    const d = new Date(t)
    const y = d.getUTCFullYear()
    const m = String(d.getUTCMonth() + 1).padStart(2, '0')
    const dd = String(d.getUTCDate()).padStart(2, '0')
    return `${y}${m}${dd}`
  }

  return (
    <Box>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Box sx={{ flexGrow: 1, textAlign: 'center' }}>
          <Typography variant="h5">订阅源</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mx: 'auto', maxWidth: 720 }}>
            选择订阅源，查看已有更新（分页），并设置推送时间与内容需求。
          </Typography>
        </Box>
        <Button variant="outlined" onClick={() => load().catch(() => {})}>
          刷新
        </Button>
      </Box>

      {err ? <Alert severity="error">{err}</Alert> : null}

      {jobs.length ? (
        <Alert
          severity="info"
          sx={{ mb: 2 }}
        >
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, alignItems: 'center' }}>
              <Box sx={{ flexGrow: 1 }}>
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
                  {jobs.slice(0, 3).map((j) => (
                    <Box key={j.job_id} sx={{ display: 'flex', gap: 0.75, alignItems: 'center' }}>
                      <Chip size="small" label={j.source_id} />
                      <Typography variant="body2" color="text.secondary">
                        {j.message ?? '生成中…'}
                      </Typography>
                    </Box>
                  ))}
                  {jobs.length > 3 ? (
                    <Typography variant="body2" color="text.secondary">
                      还有 {jobs.length - 3} 个任务…
                    </Typography>
                  ) : null}
                </Box>
              </Box>
              <Button size="small" variant="text" onClick={() => loadJobs().catch(() => {})}>
                刷新进度
              </Button>
            </Box>
            <LinearProgress
              variant="determinate"
              value={Math.max(
                5,
                Math.min(
                  100,
                  Math.round(jobs.reduce((acc, j) => acc + (Number.isFinite(j.progress) ? j.progress : 0), 0) / jobs.length)
                )
              )}
            />
          </Box>
        </Alert>
      ) : null}

      {sources === null ? (
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: 'repeat(3, 1fr)' },
          }}
        >
          {Array.from({ length: 3 }).map((_, i) => (
            <Card key={i}>
              <CardContent>
                <Skeleton variant="text" width="60%" />
                <Skeleton variant="text" width="90%" />
                <Skeleton variant="rectangular" height={80} sx={{ mt: 2 }} />
              </CardContent>
            </Card>
          ))}
        </Box>
      ) : (
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: '1fr' },
          }}
        >
          {sources.map((s) => {
            const isSub = subscribedSet.has(s.source_id)
            const url = s.list_url ?? s.sitemap_url ?? s.base_url
            const page = itemsBySource[s.source_id]
            const pageIndex = pageBySource[s.source_id] ?? 0
            const rpp = rowsPerPageBySource[s.source_id] ?? 5
            const rows: Item[] = page?.items ?? []
            return (
              <Card key={s.source_id}>
                <CardContent sx={{ pb: 1 }}>
                  <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 2 }}>
                    <Box>
                      <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', mb: 0.5 }}>
                        <Typography variant="h6">{s.name}</Typography>
                        {isSub ? <Chip size="small" color="secondary" label="已订阅" /> : null}
                      </Box>
                      <Typography variant="body2" color="text.secondary">
                        {s.source_id}
                      </Typography>
                    </Box>
                    <Box sx={{ display: 'flex', gap: 1 }}>
                      <Button
                        variant="outlined"
                        onClick={() => {
                          setActiveSource(s)
                          setOpen(true)
                        }}
                      >
                        {isSub ? '编辑订阅' : '订阅'}
                      </Button>
                      <Button component="a" href={url ?? s.base_url} target="_blank" rel="noreferrer" variant="outlined">
                        官网
                      </Button>
                    </Box>
                  </Box>

                  <Typography variant="subtitle2" color="text.secondary" sx={{ mt: 2, mb: 1 }}>
                    已有的更新
                  </Typography>
                  {!page ? (
                    <Skeleton variant="rectangular" height={120} />
                  ) : page.total === 0 ? (
                    <Typography variant="body2" color="text.secondary">
                      暂无条目
                    </Typography>
                  ) : (
                    <Box>
                      <TableContainer>
                        <Table size="small">
                          <TableHead>
                            <TableRow>
                              <TableCell sx={{ width: 110 }}>时间</TableCell>
                              <TableCell>标题</TableCell>
                            </TableRow>
                          </TableHead>
                          <TableBody>
                            {rows.map((it) => (
                              <TableRow key={it.item_id}>
                                <TableCell>
                                  <Typography variant="body2" color="text.secondary">
                                    {fmtYmd(it.published_at) || fmtYmd(it.discovered_at)}
                                  </Typography>
                                </TableCell>
                                <TableCell>
                                  <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.25 }}>
                                    <Link href={it.url} target="_blank" rel="noreferrer">
                                      {it.title}
                                    </Link>
                                    <Typography variant="body2" color="text.secondary">
                                      {preferredLang === 'en'
                                        ? it.title_en ?? '译文生成中'
                                        : it.title_zh ?? '译文生成中'}
                                    </Typography>
                                  </Box>
                                </TableCell>
                              </TableRow>
                            ))}
                          </TableBody>
                        </Table>
                      </TableContainer>
                      <TablePagination
                        component="div"
                        count={page.total}
                        page={pageIndex}
                        onPageChange={(_e, next) => setPageBySource((m) => ({ ...m, [s.source_id]: next }))}
                        rowsPerPage={rpp}
                        onRowsPerPageChange={(e) => {
                          const next = parseInt(e.target.value, 10)
                          setRowsPerPageBySource((m) => ({ ...m, [s.source_id]: next }))
                          setPageBySource((m) => ({ ...m, [s.source_id]: 0 }))
                        }}
                        rowsPerPageOptions={[5, 10, 20]}
                        labelRowsPerPage="每页"
                      />
                    </Box>
                  )}
                </CardContent>
              </Card>
            )
          })}
        </Box>
      )}

      <SubscribeDialog
        open={open}
        source={activeSource}
        existing={subs ?? []}
        onClose={() => setOpen(false)}
        onSaved={async () => {
          setOpen(false)
          await load()
          await loadJobs()
          setToast('已保存订阅，历史总览正在后台生成并推送…')
        }}
      />

      <Snackbar
        open={Boolean(toast)}
        autoHideDuration={2500}
        onClose={() => setToast(null)}
        message={toast ?? ''}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      />
    </Box>
  )
}

