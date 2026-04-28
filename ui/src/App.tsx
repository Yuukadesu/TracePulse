import { Link as RouterLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AppBar, Box, Button, Container, Tab, Tabs, Toolbar, Typography } from '@mui/material'
import { AuthProvider, useAuth } from './lib/auth'
import LoginPage from './pages/LoginPage'
import RegisterPage from './pages/RegisterPage'
import SubscriptionsPage from './pages/SubscriptionsPage'
import InboxPage from './pages/InboxPage'
import InboxMessagePage from './pages/InboxMessagePage.tsx'
import SourcesPage from './pages/SourcesPage'
import ProfilePage from './pages/ProfilePage'

function Guard({ children }: { children: React.ReactNode }) {
  const { token } = useAuth()
  if (!token) return <Navigate to="/login" replace />
  return <>{children}</>
}

function NavBar() {
  const { token, email, nickname, logout } = useAuth()
  const location = useLocation()
  const tabValue = location.pathname.startsWith('/subscriptions')
    ? '/subscriptions'
    : location.pathname.startsWith('/inbox')
      ? '/inbox'
      : location.pathname.startsWith('/profile')
        ? '/profile'
      : '/'
  return (
    <AppBar
      position="sticky"
      elevation={0}
      sx={{
        borderBottom: '1px solid rgba(0,0,0,0.08)',
        backgroundColor: 'rgba(255,255,255,0.85)',
        backdropFilter: 'saturate(180%) blur(10px)',
        color: 'text.primary',
      }}
    >
      <Container maxWidth="lg">
        <Toolbar disableGutters sx={{ gap: 2, minHeight: 64 }}>
          <Typography
            variant="h6"
            sx={{ flexGrow: 1, fontWeight: 800, letterSpacing: -0.4 }}
            component={RouterLink}
            to="/"
            style={{ color: 'inherit', textDecoration: 'none' }}
          >
            TracePulse
          </Typography>
          {token ? (
            <Tabs
              value={tabValue}
              textColor="inherit"
              indicatorColor="secondary"
              variant="scrollable"
              allowScrollButtonsMobile
              sx={{
                minHeight: 40,
                '& .MuiTab-root': { minHeight: 40, px: 1.5, textTransform: 'none' },
              }}
            >
              <Tab label="订阅源" value="/" component={RouterLink} to="/" />
              <Tab label="我的订阅" value="/subscriptions" component={RouterLink} to="/subscriptions" />
              <Tab label="站内信" value="/inbox" component={RouterLink} to="/inbox" />
              <Tab label="设置" value="/profile" component={RouterLink} to="/profile" />
            </Tabs>
          ) : null}
          {token ? (
            <>
              <Typography variant="body2" sx={{ ml: 1, mr: 1.5, color: 'text.secondary' }}>
                {nickname || email}
              </Typography>
              <Button variant="outlined" color="inherit" onClick={logout}>
                退出
              </Button>
            </>
          ) : null}
        </Toolbar>
      </Container>
    </AppBar>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <NavBar />
      <Container maxWidth="lg" sx={{ py: { xs: 2, sm: 3 } }}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route
            path="/"
            element={
              <Guard>
                <SourcesPage />
              </Guard>
            }
          />
          <Route
            path="/subscriptions"
            element={
              <Guard>
                <SubscriptionsPage />
              </Guard>
            }
          />
          <Route
            path="/inbox"
            element={
              <Guard>
                <InboxPage />
              </Guard>
            }
          />
          <Route
            path="/inbox/:message_id"
            element={
              <Guard>
                <InboxMessagePage />
              </Guard>
            }
          />
          <Route
            path="/profile"
            element={
              <Guard>
                <ProfilePage />
              </Guard>
            }
          />
          <Route path="*" element={<Box>Not Found</Box>} />
        </Routes>
      </Container>
    </AuthProvider>
  )
}
