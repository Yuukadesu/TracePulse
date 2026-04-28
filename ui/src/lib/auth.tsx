import React, { createContext, useContext, useEffect, useMemo, useState } from 'react'
import { ApiError, api } from './api'

type AuthState = {
  token: string | null
  email: string | null
  userId: string | null
  preferredLang: 'zh' | 'en'
  nickname: string | null
}

type AuthContextValue = AuthState & {
  setToken: (token: string | null) => void
  refreshMe: () => Promise<void>
  logout: () => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setTokenState] = useState<string | null>(localStorage.getItem('tracepulse_token'))
  const [email, setEmail] = useState<string | null>(null)
  const [userId, setUserId] = useState<string | null>(null)
  const [preferredLang, setPreferredLang] = useState<'zh' | 'en'>('zh')
  const [nickname, setNickname] = useState<string | null>(null)

  const setToken = (t: string | null) => {
    setTokenState(t)
    if (t) localStorage.setItem('tracepulse_token', t)
    else localStorage.removeItem('tracepulse_token')
  }

  const refreshMe = async () => {
    if (!token) return
    const me = await api.me()
    setEmail(me.email)
    setUserId(me.user_id)
    setPreferredLang(me.preferred_lang ?? 'zh')
    setNickname(me.nickname ?? null)
  }

  const logout = () => {
    setToken(null)
    setEmail(null)
    setUserId(null)
    setPreferredLang('zh')
    setNickname(null)
  }

  useEffect(() => {
    refreshMe().catch((e) => {
      if (e instanceof ApiError && e.status === 401) {
        logout()
      }
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token])

  const value = useMemo(
    () => ({ token, email, userId, preferredLang, nickname, setToken, refreshMe, logout }),
    [token, email, userId, preferredLang, nickname]
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}

