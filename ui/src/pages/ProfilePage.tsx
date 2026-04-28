import { useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import { api, formatApiError } from '../lib/api'
import { useAuth } from '../lib/auth'

export default function ProfilePage() {
  const { email, nickname, refreshMe } = useAuth()

  const [nick, setNick] = useState(nickname ?? '')
  const [mail, setMail] = useState(email ?? '')
  const [saving, setSaving] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  const [oldPw, setOldPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const [savingPw, setSavingPw] = useState(false)
  const [pwErr, setPwErr] = useState<string | null>(null)
  const [pwOk, setPwOk] = useState<string | null>(null)
  const [pwOpen, setPwOpen] = useState(false)

  useEffect(() => {
    setNick(nickname ?? '')
    setMail(email ?? '')
  }, [nickname, email])

  const saveProfile = async () => {
    setErr(null)
    setOk(null)
    setSaving(true)
    try {
      await api.updateMe({ nickname: nick.trim() || null, email: mail.trim() || null })
      await refreshMe()
      setOk('已保存')
    } catch (e) {
      setErr(formatApiError(e))
    } finally {
      setSaving(false)
    }
  }

  const changePassword = async () => {
    setPwErr(null)
    setPwOk(null)
    setSavingPw(true)
    try {
      await api.changePassword(oldPw, newPw)
      setOldPw('')
      setNewPw('')
      setPwOk('密码已更新')
    } catch (e) {
      setPwErr(formatApiError(e))
    } finally {
      setSavingPw(false)
    }
  }

  return (
    <Box>
      <Typography variant="h5" sx={{ mb: 2 }}>
        用户资料设置
      </Typography>

      <Stack spacing={2}>
        <Card>
          <CardContent>
            <Typography variant="h6" sx={{ mb: 1 }}>
              基本信息
            </Typography>
            {err ? <Alert severity="error" sx={{ mb: 2 }}>{err}</Alert> : null}
            {ok ? <Alert severity="success" sx={{ mb: 2 }}>{ok}</Alert> : null}
            <Stack spacing={2}>
              <TextField label="昵称" value={nick} onChange={(e) => setNick(e.target.value)} />
              <TextField label="邮箱" value={mail} onChange={(e) => setMail(e.target.value)} />
              <Stack direction="row" spacing={1}>
                <Button onClick={saveProfile} disabled={saving}>
                  保存
                </Button>
              </Stack>
            </Stack>
          </CardContent>
        </Card>

        <Card>
          <CardContent>
            <Typography variant="h6" sx={{ mb: 1 }}>
              修改密码
            </Typography>
            {pwErr ? <Alert severity="error" sx={{ mb: 2 }}>{pwErr}</Alert> : null}
            {pwOk ? <Alert severity="success" sx={{ mb: 2 }}>{pwOk}</Alert> : null}
            <Stack direction="row" spacing={1}>
              <Button
                variant="outlined"
                onClick={() => {
                  setPwErr(null)
                  setPwOk(null)
                  setOldPw('')
                  setNewPw('')
                  setPwOpen(true)
                }}
              >
                修改密码
              </Button>
            </Stack>
          </CardContent>
        </Card>
      </Stack>

      <Dialog open={pwOpen} onClose={() => setPwOpen(false)} maxWidth="xs" fullWidth>
        <DialogTitle>修改密码</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            <TextField
              label="旧密码"
              type="password"
              value={oldPw}
              onChange={(e) => setOldPw(e.target.value)}
            />
            <TextField
              label="新密码（至少 8 位）"
              type="password"
              value={newPw}
              onChange={(e) => setNewPw(e.target.value)}
            />
          </Stack>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button variant="outlined" onClick={() => setPwOpen(false)} disabled={savingPw}>
            取消
          </Button>
          <Button
            onClick={async () => {
              await changePassword()
              setPwOpen(false)
            }}
            disabled={savingPw || !oldPw || newPw.length < 8}
          >
            更新密码
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

