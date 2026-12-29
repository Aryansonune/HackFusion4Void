import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '../../App.tsx'
import { AuthExperiencePage } from './AuthExperiencePage.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('Dedicated Authentication UI (/login & /register)', () => {
  afterEach(() => {
    window.history.replaceState(null, '', '/')
    vi.restoreAllMocks()
  })

  it('renders /login with Runaway Login state feedback, password reveal, and real login API call', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url === '/api/v1/auth/login') {
        return jsonResponse({
          access_token: 'tok-off',
          token_type: 'bearer',
          expires_in: 1800,
          user: {
            user_id: 'u-off-1',
            email: 'officer@nanded.demo.invalid',
            full_name: 'Officer Demo',
            role: 'OFFICER',
            is_active: true,
          },
        })
      }
      return jsonResponse({}, 404)
    })
    vi.stubGlobal('fetch', fetchMock)

    const onAuth = vi.fn()
    render(
      <AuthExperiencePage
        mode="login"
        onSwitchMode={vi.fn()}
        onNavigateHome={vi.fn()}
        onAuthenticated={onAuth}
      />,
    )

    expect(
      screen.getByText(/Enter a valid email and 8\+ character password to lock the Sign In button\./i),
    ).toBeInTheDocument()

    const passInput = screen.getByLabelText(/Password/i) as HTMLInputElement
    expect(passInput.type).toBe('password')
    fireEvent.click(screen.getByRole('button', { name: /Show input value/i }))
    expect(passInput.type).toBe('text')

    fireEvent.change(screen.getByLabelText(/Email Address/i), {
      target: { value: 'officer@nanded.demo.invalid' },
    })
    fireEvent.change(passInput, { target: { value: 'OfficerPass#123' } })

    expect(screen.getByText(/Credentials look ready — click to sign in\./i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))
    await waitFor(() => expect(onAuth).toHaveBeenCalledTimes(1))
  })

  it('supports /register citizen creation and switching to /login via Create Account / Sign In', async () => {
    let registerCalls = 0
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url === '/api/v1/auth/register') {
        registerCalls += 1
        return jsonResponse({}, 201)
      }
      if (url === '/api/v1/auth/login') {
        return jsonResponse({
          access_token: 'tok-cit',
          token_type: 'bearer',
          expires_in: 1800,
          user: {
            user_id: 'u-cit-1',
            email: 'asha@example.org',
            full_name: 'Asha Kulkarni',
            role: 'CITIZEN',
            is_active: true,
          },
        })
      }
      return jsonResponse({}, 404)
    })
    vi.stubGlobal('fetch', fetchMock)

    const onAuth = vi.fn()
    const onSwitch = vi.fn()
    render(
      <AuthExperiencePage
        mode="register"
        onSwitchMode={onSwitch}
        onNavigateHome={vi.fn()}
        onAuthenticated={onAuth}
      />,
    )

    expect(screen.getByText(/Self-registration creates a Citizen account/i)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText(/Email Address/i), {
      target: { value: 'asha@example.org' },
    })
    fireEvent.change(screen.getByLabelText(/Full Name/i), {
      target: { value: 'Asha Kulkarni' },
    })
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: 'CitizenPass#123' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Create Account & Sign In/i }))

    await waitFor(() => expect(registerCalls).toBe(1))
    await waitFor(() => expect(onAuth).toHaveBeenCalledTimes(1))
  })

  it('routes /login and /register directly in App', () => {
    window.history.replaceState(null, '', '/login')
    const { unmount } = render(<App />)
    expect(screen.getByText(/Access the civic portal or officer operational workspace/i)).toBeInTheDocument()
    unmount()

    window.history.replaceState(null, '', '/register')
    render(<App />)
    expect(screen.getByText(/Register Citizen/i)).toBeInTheDocument()
  })
})

describe('App URL routing & role guards', () => {
  afterEach(() => {
    window.history.replaceState(null, '', '/')
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('redirects unauthenticated direct /citizen, /officer, and /admin refreshes to /login', async () => {
    for (const protectedPath of ['/citizen', '/officer', '/admin']) {
      window.history.replaceState(null, '', protectedPath)
      const { unmount } = render(<App />)
      await waitFor(() => expect(window.location.pathname).toBe('/login'))
      unmount()
    }
  })

  it.each([
    { role: 'CITIZEN', email: 'citizen@nanded.demo.invalid', expectedPath: '/citizen' },
    { role: 'OFFICER', email: 'officer@nanded.demo.invalid', expectedPath: '/officer' },
    { role: 'ADMIN', email: 'admin@nanded.demo.invalid', expectedPath: '/admin' },
  ])('updates URL to $expectedPath on $role login and returns to /login on sign out', async ({ role, email, expectedPath }) => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString()
        if (url === '/api/v1/auth/login') {
          return jsonResponse({
            access_token: `tok-${role.toLowerCase()}`,
            token_type: 'bearer',
            expires_in: 1800,
            user: {
              user_id: `u-${role.toLowerCase()}`,
              email,
              full_name: `${role} Demo`,
              role,
              is_active: true,
            },
          })
        }
        return jsonResponse({ items: [], total: 0 })
      }),
    )

    window.history.replaceState(null, '', '/login')
    const { unmount } = render(<App />)

    fireEvent.change(screen.getByLabelText(/Email Address/i), {
      target: { value: email },
    })
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: 'StrongPass#123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))

    await waitFor(() => expect(window.location.pathname).toBe(expectedPath))

    // Simulate browser back while signed in -> guard keeps URL on role dashboard
    window.history.pushState(null, '', '/login')
    window.dispatchEvent(new PopStateEvent('popstate'))
    await waitFor(() => expect(window.location.pathname).toBe(expectedPath))

    // Sign out -> calls /api/v1/auth/logout and navigates URL back to /login
    fireEvent.click(screen.getAllByRole('button', { name: /Sign Out/i })[0])
    await waitFor(() => expect(window.location.pathname).toBe('/login'))
    unmount()
  })

  it.each([
    { role: 'CITIZEN', email: 'citizen@nanded.demo.invalid', expectedPath: '/citizen' },
    { role: 'OFFICER', email: 'officer@nanded.demo.invalid', expectedPath: '/officer' },
    { role: 'ADMIN', email: 'admin@nanded.demo.invalid', expectedPath: '/admin' },
  ])('restores persistent cookie session on $expectedPath refresh and logs out cleanly', async ({ role, email, expectedPath }) => {
    let logoutCalled = 0
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString()
        if (url === '/api/v1/auth/me') {
          expect(init?.credentials).toBe('include')
          return jsonResponse({
            user_id: `u-${role.toLowerCase()}`,
            email,
            full_name: `${role} Demo`,
            role,
            is_active: true,
          })
        }
        if (url === '/api/v1/auth/logout') {
          expect(init?.credentials).toBe('include')
          logoutCalled += 1
          return jsonResponse({ status: 'logged_out' })
        }
        return jsonResponse({ items: [], total: 0 })
      }),
    )

    window.history.replaceState(null, '', expectedPath)
    const { unmount } = render(<App />)

    await waitFor(() => expect(window.location.pathname).toBe(expectedPath))
    await waitFor(() =>
      expect(screen.getAllByRole('button', { name: /Sign Out/i }).length).toBeGreaterThan(0),
    )

    fireEvent.click(screen.getAllByRole('button', { name: /Sign Out/i })[0])
    await waitFor(() => expect(logoutCalled).toBe(1))
    await waitFor(() => expect(window.location.pathname).toBe('/login'))
    unmount()
  })
})

describe('Role Selection Page & Official Login (/select-role & /official-login)', () => {
  afterEach(() => {
    window.history.replaceState(null, '', '/')
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('navigates from /select-role to /login, /register, and /official-login', async () => {
    window.history.replaceState(null, '', '/select-role')
    const { unmount } = render(<App />)

    expect(screen.getByRole('heading', { name: /Choose Your Portal/i })).toBeInTheDocument()
    expect(
      screen.getByText(/Register grievances, track complaints, and receive live updates/i),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/Authorized government personnel can review, process, and resolve grievances/i),
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Continue as Citizen/i }))
    await waitFor(() => expect(window.location.pathname).toBe('/login'), { timeout: 3000 })
    unmount()

    window.history.replaceState(null, '', '/select-role')
    const { unmount: unmount2 } = render(<App />)
    fireEvent.click(screen.getByRole('button', { name: /New citizen\? Create an account/i }))
    await waitFor(() => expect(window.location.pathname).toBe('/register'), { timeout: 3000 })
    unmount2()

    window.history.replaceState(null, '', '/select-role')
    const { unmount: unmount3 } = render(<App />)
    fireEvent.click(screen.getByRole('button', { name: /Official Login/i }))
    await waitFor(() => expect(window.location.pathname).toBe('/official-login'), { timeout: 3000 })
    expect(screen.getByRole('heading', { name: /Official Portal Sign In/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Create an account/i })).not.toBeInTheDocument()
    unmount3()
  }, 15000)

  it('denies CITIZEN on /official-login and routes OFFICER/ADMIN to their dashboards', async () => {
    let logoutCalled = 0
    let activeRole = 'CITIZEN'
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString()
        if (url === '/api/v1/auth/login') {
          return jsonResponse({
            access_token: `tok-${activeRole.toLowerCase()}`,
            token_type: 'bearer',
            expires_in: 1800,
            user: {
              user_id: `u-${activeRole.toLowerCase()}`,
              email: `${activeRole.toLowerCase()}@nanded.demo.invalid`,
              full_name: `${activeRole} Demo`,
              role: activeRole,
              is_active: true,
            },
          })
        }
        if (url === '/api/v1/auth/logout') {
          logoutCalled += 1
          return jsonResponse({ status: 'logged_out' })
        }
        if (url === '/api/v1/auth/me') {
          return jsonResponse({ detail: 'Not authenticated' }, 401)
        }
        return jsonResponse({ items: [], total: 0 })
      }),
    )

    // 1. CITIZEN denied on /official-login
    window.history.replaceState(null, '', '/official-login')
    const { unmount } = render(<App />)
    fireEvent.change(screen.getByLabelText(/Email Address/i), {
      target: { value: 'citizen@nanded.demo.invalid' },
    })
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: 'StrongPass#123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))

    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent(
        /Access denied: Citizen accounts cannot sign in through the Official Portal/i,
      ),
    )
    expect(logoutCalled).toBe(1)
    expect(window.location.pathname).toBe('/official-login')
    unmount()

    // 2. OFFICER allowed on /official-login -> /officer
    activeRole = 'OFFICER'
    window.history.replaceState(null, '', '/official-login')
    const { unmount: unmountOff } = render(<App />)
    fireEvent.change(screen.getByLabelText(/Email Address/i), {
      target: { value: 'officer@nanded.demo.invalid' },
    })
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: 'StrongPass#123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))
    await waitFor(() => expect(window.location.pathname).toBe('/officer'))
    unmountOff()

    // 3. ADMIN allowed on /official-login -> /admin
    activeRole = 'ADMIN'
    window.history.replaceState(null, '', '/official-login')
    const { unmount: unmountAdm } = render(<App />)
    fireEvent.change(screen.getByLabelText(/Email Address/i), {
      target: { value: 'admin@nanded.demo.invalid' },
    })
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: 'StrongPass#123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))
    await waitFor(() => expect(window.location.pathname).toBe('/admin'))
    unmountAdm()
  })
})
