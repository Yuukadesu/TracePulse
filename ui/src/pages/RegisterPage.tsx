import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Box, Button, Card, CardContent, Stack, TextField, Typography } from '@mui/material'
import { api, formatApiError } from '../lib/api'

export default function RegisterPage() {
  const nav = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const emailOk = email.trim().includes('@') && email.trim().includes('.')
  const pwOk = password.length >= 8
  const canSubmit = !loading && emailOk && pwOk

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErr(null)
    if (!emailOk) {
      setErr('请输入正确的邮箱地址')
      return
    }
    if (!pwOk) {
      setErr('密码至少 8 位')
      return
    }
    setLoading(true)
    try {
      await api.register(email, password)
      nav('/login')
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
                注册
              </Typography>
              <Typography variant="body2" color="text.secondary">
                创建账号后即可订阅与接收摘要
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
                  label="密码（至少 8 位）"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="new-password"
                  error={password.length > 0 && !pwOk}
                  helperText={password.length > 0 && !pwOk ? '至少 8 位' : ' '}
                />
                <Button type="submit" disabled={!canSubmit}>
                  {loading ? '创建中…' : '创建账号'}
                </Button>
                <Typography variant="body2" color="text.secondary">
                  已有账号？<Link to="/login">去登录</Link>
                </Typography>
              </Stack>
            </Box>
          </Stack>
        </CardContent>
      </Card>
    </Box>
  )
}

