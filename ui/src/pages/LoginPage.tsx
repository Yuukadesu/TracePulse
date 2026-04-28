import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Box, Button, Card, CardContent, Stack, TextField, Typography } from '@mui/material'
import { api, formatApiError } from '../lib/api'
import { useAuth } from '../lib/auth'

export default function LoginPage() {
  const nav = useNavigate()
  const { setToken } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const emailOk = email.trim().includes('@') && email.trim().includes('.')
  const canSubmit = !loading && email.trim().length > 0 && password.length > 0 && emailOk

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErr(null)
    if (!emailOk) {
      setErr('请输入正确的邮箱地址')
      return
    }
    if (!password) {
      setErr('请输入密码')
      return
    }
    setLoading(true)
    try {
      const t = await api.login(email, password)
      setToken(t.access_token)
      nav('/')
    } catch (e2) {
      setErr(formatApiError(e2))
    } finally {
      setLoading(false)
    }
  }

  return (
    <Box sx={{ display: 'flex', justifyContent: 'center' }}>
      <Card sx={{ width: '100%', maxWidth: 440 }}>
        <CardContent sx={{ p: 3 }}>
          <Stack spacing={2.5}>
            <Box>
              <Typography variant="h5" sx={{ mb: 0.5 }}>
                登录
              </Typography>
              <Typography variant="body2" color="text.secondary">
                登录后管理订阅与查看站内信
              </Typography>
            </Box>
            {err ? <Alert severity="error">{err}</Alert> : null}
            <Box component="form" onSubmit={onSubmit}>
              <Stack spacing={2}>
                <TextField
                  label="邮箱"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  autoComplete="email"
                  error={email.length > 0 && !emailOk}
                  helperText={email.length > 0 && !emailOk ? '邮箱格式不正确' : ' '}
                />
                <TextField
                  label="密码"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                />
                <Button type="submit" disabled={!canSubmit}>
                  {loading ? '登录中…' : '登录'}
                </Button>
                <Typography variant="body2" color="text.secondary">
                  没有账号？<Link to="/register">去注册</Link>
                </Typography>
              </Stack>
            </Box>
          </Stack>
        </CardContent>
      </Card>
    </Box>
  )
}

