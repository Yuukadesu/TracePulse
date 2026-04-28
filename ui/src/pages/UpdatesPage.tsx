import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  FormControl,
  InputLabel,
  Link,
  MenuItem,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TextField,
  Typography,
} from '@mui/material'
import { api } from '../lib/api'
import type { Item, ItemsPage, Source, Subscription } from '../lib/api'
import SubscribeDialog from '../components/SubscribeDialog'

export default function UpdatesPage() {
  const [page, setPage] = useState<ItemsPage | null>(null)
  const [sources, setSources] = useState<Source[] | null>(null)
  const [subs, setSubs] = useState<Subscription[] | null>(null)
  const [q, setQ] = useState('')
  const [sourceId, setSourceId] = useState<string>('')
  const [pageIndex, setPageIndex] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(25)
  const [open, setOpen] = useState(false)
  const [activeSource, setActiveSource] = useState<Source | null>(null)

  const load = async (query?: string) => {
    const [src, sub] = await Promise.all([api.listSources(), api.getSubscriptions()])
    const enabled = src.sources.filter((x) => x.enabled)
    setSources(enabled)
    setSubs(sub.subscriptions)
    const p = await api.listItemsPage({
      sourceId: sourceId || undefined,
      q: query,
      limit: rowsPerPage,
      offset: pageIndex * rowsPerPage,
    })
    setPage(p)
  }

  useEffect(() => {
    load().catch(() => {})
  }, [pageIndex, rowsPerPage, sourceId])

  const subscribedSet = useMemo(() => {
    const set = new Set<string>()
    for (const s of subs ?? []) set.add(s.source_id)
    return set
  }, [subs])

  const rows: Item[] = useMemo(() => page?.items ?? [], [page])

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
      <Typography variant="h5" sx={{ mb: 2 }}>
        数据库条目（分页）
      </Typography>
      <Stack spacing={2}>
        <Stack direction="row" spacing={2} sx={{ alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <FormControl sx={{ minWidth: 220 }}>
            <InputLabel id="source-select-label">订阅源</InputLabel>
            <Select
              labelId="source-select-label"
              label="订阅源"
              value={sourceId}
              onChange={(e) => {
                setPageIndex(0)
                setSourceId(String(e.target.value))
              }}
            >
              <MenuItem value="">全部</MenuItem>
              {(sources ?? []).map((s) => (
                <MenuItem key={s.source_id} value={s.source_id}>
                  {s.name}
                </MenuItem>
              ))}
            </Select>
          </FormControl>

          <TextField
            label="搜索标题"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                setPageIndex(0)
                load(q).catch(() => {})
              }
            }}
            sx={{ minWidth: 280 }}
          />

          <Button
            variant="outlined"
            onClick={() => {
              setPageIndex(0)
              load(q).catch(() => {})
            }}
          >
            搜索
          </Button>
        </Stack>

        {sources === null || page === null ? (
          <Alert severity="info">加载中…</Alert>
        ) : page.total === 0 ? (
          <Alert severity="info">数据库暂无条目。</Alert>
        ) : (
          <Card>
            <CardContent>
              <TableContainer>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell sx={{ width: 160 }}>时间</TableCell>
                      <TableCell sx={{ width: 140 }}>来源</TableCell>
                      <TableCell>标题</TableCell>
                      <TableCell sx={{ width: 120, textAlign: 'right' }}>操作</TableCell>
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
                        <TableCell>{it.source_id}</TableCell>
                        <TableCell>
                          <Link href={it.url} target="_blank" rel="noreferrer">
                            {it.title}
                          </Link>
                        </TableCell>
                        <TableCell sx={{ textAlign: 'right' }}>
                          {(() => {
                            const src = (sources ?? []).find((s) => s.source_id === it.source_id) ?? null
                            const isSub = subscribedSet.has(it.source_id)
                            if (!src) return null
                            return (
                              <Button
                                size="small"
                                variant="outlined"
                                onClick={() => {
                                  setActiveSource(src)
                                  setOpen(true)
                                }}
                              >
                                {isSub ? '编辑订阅' : '订阅'}
                              </Button>
                            )
                          })()}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            </CardContent>
            <TablePagination
              component="div"
              count={page.total}
              page={pageIndex}
              onPageChange={(_e, next) => setPageIndex(next)}
              rowsPerPage={rowsPerPage}
              onRowsPerPageChange={(e) => {
                setRowsPerPage(parseInt(e.target.value, 10))
                setPageIndex(0)
              }}
              rowsPerPageOptions={[10, 25, 50, 100]}
              labelRowsPerPage="每页"
            />
          </Card>
        )}
      </Stack>

      <SubscribeDialog
        open={open}
        source={activeSource}
        existing={subs ?? []}
        onClose={() => setOpen(false)}
        onSaved={async () => {
          setOpen(false)
          await load(q)
        }}
      />
    </Box>
  )
}

