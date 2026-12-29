import { useState, type FormEvent } from 'react'
import { createUser, updateUser, type Row } from '../../api/adminClient.ts'
import { adminAssignGrievance } from '../../api/operationsClient.ts'
import { idOf, safeText } from './adminUtils.ts'

interface AdminOfficersSectionProps {
  token: string
  currentAdminEmail: string
  users: Row[]
  departments: Row[]
  grievances: Row[]
  globalQuery: string
  onRefresh: () => Promise<void>
}

type OfficersTab = 'directory' | 'create' | 'balancing' | 'performance'

export function AdminOfficersSection({
  token,
  currentAdminEmail,
  users,
  departments,
  grievances,
  globalQuery,
  onRefresh,
}: AdminOfficersSectionProps) {
  const [tab, setTab] = useState<OfficersTab>('directory')
  const [roleFilter, setRoleFilter] = useState<'ALL' | 'OFFICER' | 'ADMIN'>('OFFICER')
  const [deptFilter, setDeptFilter] = useState('')
  const [selectedUser, setSelectedUser] = useState<Row | null>(null)
  const [newRole, setNewRole] = useState<'OFFICER' | 'ADMIN'>('OFFICER')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [pendingToggle, setPendingToggle] = useState<Row | null>(null)
  const [pendingDeptMove, setPendingDeptMove] = useState<{ user: Row; nextDept: string } | null>(null)
  const [rebalanceTarget, setRebalanceTarget] = useState<{
    grievanceId: string
    officerId: string
    deptId: string
  } | null>(null)

  // Performance filters (Feature 12)
  const [perfDept, setPerfDept] = useState('')
  const [perfFrom, setPerfFrom] = useState('')
  const [perfTo, setPerfTo] = useState('')

  const deptName = (deptId: unknown) => {
    const match = departments.find((d) => String(d.department_id) === String(deptId))
    return match ? String(match.department_name ?? match.name ?? deptId) : safeText(deptId)
  }

  const officers = users.filter((u) => u.role === 'OFFICER')
  const visibleUsers = users.filter((u) => {
    if (roleFilter === 'ALL') {
      if (u.role === 'CITIZEN') return false
    } else if (u.role !== roleFilter) {
      return false
    }
    if (deptFilter && String(u.department_id ?? '') !== deptFilter) return false
    if (globalQuery && !JSON.stringify(u).toLowerCase().includes(globalQuery.toLowerCase())) return false
    return true
  })

  const officerMetrics = (userId: string) => {
    const scoped = grievances.filter((g) => {
      if (String(g.assigned_officer_user_id ?? '') !== userId) return false
      if (perfDept && String(g.department_id) !== perfDept) return false
      if (perfFrom && String(g.created_at ?? '') < perfFrom) return false
      if (perfTo && String(g.created_at ?? '') > `${perfTo}T23:59:59`) return false
      return true
    })
    const resolved = scoped.filter((g) => ['RESOLVED', 'CLOSED'].includes(String(g.status))).length
    const active = scoped.filter((g) =>
      ['ASSIGNED', 'IN_PROGRESS', 'UNDER_HUMAN_REVIEW'].includes(String(g.status)),
    ).length
    const disputed = scoped.filter((g) => String(g.status) === 'DISPUTED').length
    const reopened = scoped.filter((g) => String(g.status) === 'REOPENED').length
    return { total: scoped.length, resolved, active, disputed, reopened }
  }

  async function handleCreate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = e.currentTarget
    const f = new FormData(form)
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      const isOfficer = newRole === 'OFFICER'
      await createUser(token, {
        full_name: String(f.get('full_name') ?? '').trim(),
        email: String(f.get('email') ?? '').trim(),
        password: String(f.get('password') ?? ''),
        role: newRole,
        department_id: isOfficer ? String(f.get('department_id') ?? '') : null,
        can_handle_sensitive: isOfficer && f.get('sensitive') === 'on',
      })
      form.reset()
      setMsg(`${newRole} account created successfully.`)
      await onRefresh()
      setTab('directory')
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Account creation failed.')
    } finally {
      setBusy(false)
    }
  }

  async function confirmStatusToggle() {
    if (!pendingToggle) return
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      await updateUser(token, idOf(pendingToggle, 'user_id'), {
        is_active: !pendingToggle.is_active,
      })
      setMsg(`Updated account status for ${String(pendingToggle.email)}.`)
      setPendingToggle(null)
      setSelectedUser(null)
      await onRefresh()
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Status update failed.')
    } finally {
      setBusy(false)
    }
  }

  async function confirmDeptReassign() {
    if (!pendingDeptMove) return
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      await updateUser(token, idOf(pendingDeptMove.user, 'user_id'), {
        department_id: pendingDeptMove.nextDept,
      })
      setMsg(`Reassigned ${String(pendingDeptMove.user.email)} to ${deptName(pendingDeptMove.nextDept)}.`)
      setPendingDeptMove(null)
      setSelectedUser(null)
      await onRefresh()
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Department reassignment failed.')
    } finally {
      setBusy(false)
    }
  }

  async function confirmGrievanceRebalance() {
    if (!rebalanceTarget) return
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      await adminAssignGrievance(token, rebalanceTarget.grievanceId, {
        officer_user_id: rebalanceTarget.officerId,
        department_id: rebalanceTarget.deptId || null,
        assignment_reason: 'Admin workload balancing reassignment',
      })
      setMsg(`Reassigned grievance ${rebalanceTarget.grievanceId} for workload balance.`)
      setRebalanceTarget(null)
      await onRefresh()
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Grievance reassignment failed.')
    } finally {
      setBusy(false)
    }
  }

  const unassignedActive = grievances.filter(
    (g) => !g.assigned_officer_user_id && !['RESOLVED', 'CLOSED', 'REJECTED'].includes(String(g.status)),
  )

  return (
    <div>
      <div className="ad-subtabs" role="tablist" aria-label="Officer & User Management tabs">
        {(
          [
            ['directory', 'Officer Directory & Profiles'],
            ['create', 'Create Officer / Admin'],
            ['balancing', 'Workload Balancing'],
            ['performance', 'Performance & Accountability'],
          ] as [OfficersTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {msg && <div className="ad-success">{msg}</div>}
      {err && (
        <div className="ad-error" role="alert">
          {err}
        </div>
      )}

      {tab === 'create' && (
        <div className="ad-card">
          <h2>Provision Officer or Administrator Account</h2>
          <p className="ad-note" style={{ marginBottom: '0.9rem' }}>
            Passwords are sent directly to the server and never stored in the browser.
          </p>
          <form onSubmit={(e) => void handleCreate(e)} className="ad-form">
            <input name="full_name" aria-label="Full name" placeholder="Full name" minLength={2} required />
            <input name="email" type="email" aria-label="Email" placeholder="official@gov.demo.invalid" required />
            <input
              name="password"
              type="password"
              aria-label="Initial password"
              placeholder="Initial password (min 12 chars)"
              minLength={12}
              autoComplete="new-password"
              required
            />
            <select
              aria-label="Role"
              value={newRole}
              onChange={(e) => setNewRole(e.target.value as 'OFFICER' | 'ADMIN')}
            >
              <option value="OFFICER">OFFICER</option>
              <option value="ADMIN">ADMIN</option>
            </select>
            {newRole === 'OFFICER' && (
              <>
                <select name="department_id" aria-label="Department" required>
                  <option value="">Select department</option>
                  {departments.map((d) => (
                    <option key={String(d.department_id)} value={String(d.department_id)}>
                      {String(d.department_name ?? d.name ?? d.department_id)}
                    </option>
                  ))}
                </select>
                <label className="ad-note">
                  <input type="checkbox" name="sensitive" /> Sensitive clearance
                </label>
              </>
            )}
            <button type="submit" disabled={busy}>
              {busy ? 'Creating…' : 'Create Account'}
            </button>
          </form>
        </div>
      )}

      {tab === 'directory' && (
        <div className="ad-card">
          <div className="ad-bar">
            <h2 style={{ marginRight: 'auto' }}>Officer & Admin Directory</h2>
            <select
              aria-label="Filter role"
              value={roleFilter}
              onChange={(e) => setRoleFilter(e.target.value as 'ALL' | 'OFFICER' | 'ADMIN')}
            >
              <option value="OFFICER">Officers Only</option>
              <option value="ADMIN">Admins Only</option>
              <option value="ALL">Officers & Admins</option>
            </select>
            <select aria-label="Filter department" value={deptFilter} onChange={(e) => setDeptFilter(e.target.value)}>
              <option value="">All departments</option>
              {departments.map((d) => (
                <option key={String(d.department_id)} value={String(d.department_id)}>
                  {String(d.department_name ?? d.name ?? d.department_id)}
                </option>
              ))}
            </select>
          </div>
          {visibleUsers.length === 0 ? (
            <p className="ad-note">No officers or admins match the current filter.</p>
          ) : (
            <div className="ad-table">
              <table>
                <thead>
                  <tr>
                    <th>Full Name</th>
                    <th>Email</th>
                    <th>Role</th>
                    <th>Department</th>
                    <th>Status</th>
                    <th>Sensitive Clearance</th>
                    <th>Active Cases</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {visibleUsers.map((u) => {
                    const uid = idOf(u, 'user_id')
                    const m = officerMetrics(uid)
                    return (
                      <tr key={uid}>
                        <td>{safeText(u.full_name)}</td>
                        <td>{safeText(u.email)}</td>
                        <td>
                          <span className="ad-badge">{safeText(u.role)}</span>
                        </td>
                        <td>{u.department_id ? deptName(u.department_id) : 'All (Admin)'}</td>
                        <td>
                          <span className={`ad-badge ${u.is_active ? '' : 'ad-badge-danger'}`}>
                            {u.is_active ? 'Active' : 'Inactive'}
                          </span>
                        </td>
                        <td>{u.can_handle_sensitive ? 'Cleared' : 'Standard'}</td>
                        <td>{u.role === 'OFFICER' ? m.active : '—'}</td>
                        <td>
                          <button type="button" onClick={() => setSelectedUser(u)}>
                            Manage
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === 'balancing' && (
        <div className="ad-card">
          <h2>Officer Workload Balancing</h2>
          <p className="ad-note" style={{ marginBottom: '0.85rem' }}>
            Transparent active workload per officer. No grievances are moved automatically—Admin must confirm
            every assignment.
          </p>
          <div className="ad-grid-2">
            <div>
              <h3>Officer Workload Comparison</h3>
              <div className="ad-table">
                <table>
                  <thead>
                    <tr>
                      <th>Officer</th>
                      <th>Department</th>
                      <th>Active</th>
                      <th>Resolved</th>
                      <th>Load Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {officers.map((o) => {
                      const m = officerMetrics(idOf(o, 'user_id'))
                      const overloaded = m.active >= 5
                      return (
                        <tr key={idOf(o, 'user_id')}>
                          <td>{safeText(o.full_name)}</td>
                          <td>{deptName(o.department_id)}</td>
                          <td>{m.active}</td>
                          <td>{m.resolved}</td>
                          <td>
                            <span className={`ad-badge ${overloaded ? 'ad-badge-warn' : ''}`}>
                              {overloaded ? 'High Load' : 'Balanced'}
                            </span>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
            <div>
              <h3>Unassigned Active Grievances ({unassignedActive.length})</h3>
              {unassignedActive.length === 0 ? (
                <p className="ad-note">All active grievances currently have an assigned officer.</p>
              ) : (
                <div className="ad-table">
                  <table>
                    <thead>
                      <tr>
                        <th>Grievance</th>
                        <th>Department</th>
                        <th>Recommended Officer</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {unassignedActive.slice(0, 15).map((g) => {
                        const gid = String(g.grievance_id)
                        const did = String(g.department_id)
                        const eligible = officers
                          .filter((o) => o.is_active && String(o.department_id) === did)
                          .sort(
                            (a, b) =>
                              officerMetrics(idOf(a, 'user_id')).active -
                              officerMetrics(idOf(b, 'user_id')).active,
                          )
                        const rec = eligible[0]
                        return (
                          <tr key={gid}>
                            <td>{gid.slice(0, 10)}…</td>
                            <td>{deptName(did)}</td>
                            <td>{rec ? `${String(rec.full_name)} (${officerMetrics(idOf(rec, 'user_id')).active} active)` : 'No active dept officer'}</td>
                            <td>
                              {rec && (
                                <button
                                  type="button"
                                  className="ad-btn-primary"
                                  onClick={() =>
                                    setRebalanceTarget({
                                      grievanceId: gid,
                                      officerId: idOf(rec, 'user_id'),
                                      deptId: did,
                                    })
                                  }
                                >
                                  Assign
                                </button>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {tab === 'performance' && (
        <div className="ad-card">
          <div className="ad-bar">
            <h2 style={{ marginRight: 'auto' }}>Officer Performance & Accountability</h2>
            <select aria-label="Performance department" value={perfDept} onChange={(e) => setPerfDept(e.target.value)}>
              <option value="">All departments</option>
              {departments.map((d) => (
                <option key={String(d.department_id)} value={String(d.department_id)}>
                  {String(d.department_name ?? d.name ?? d.department_id)}
                </option>
              ))}
            </select>
            <input type="date" aria-label="Performance from" value={perfFrom} onChange={(e) => setPerfFrom(e.target.value)} />
            <input type="date" aria-label="Performance to" value={perfTo} onChange={(e) => setPerfTo(e.target.value)} />
          </div>
          <div className="ad-table">
            <table>
              <thead>
                <tr>
                  <th>Officer</th>
                  <th>Department</th>
                  <th>Assigned</th>
                  <th>Active / Pending</th>
                  <th>Resolved</th>
                  <th>Disputed</th>
                  <th>Reopened</th>
                </tr>
              </thead>
              <tbody>
                {officers
                  .filter((o) => !perfDept || String(o.department_id) === perfDept)
                  .map((o) => {
                    const m = officerMetrics(idOf(o, 'user_id'))
                    return (
                      <tr key={idOf(o, 'user_id')}>
                        <td>{safeText(o.full_name)}</td>
                        <td>{deptName(o.department_id)}</td>
                        <td>{m.total}</td>
                        <td>{m.active}</td>
                        <td>{m.resolved}</td>
                        <td>{m.disputed}</td>
                        <td>{m.reopened}</td>
                      </tr>
                    )
                  })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {selectedUser && (
        <div className="ad-drawer" role="dialog" aria-label="Officer profile">
          <button type="button" onClick={() => setSelectedUser(null)}>
            Close
          </button>
          <h3 style={{ marginTop: '0.85rem' }}>{safeText(selectedUser.full_name)}</h3>
          <dl>
            <dt>User ID</dt>
            <dd>{idOf(selectedUser, 'user_id')}</dd>
            <dt>Email</dt>
            <dd>{safeText(selectedUser.email)}</dd>
            <dt>Role</dt>
            <dd>{safeText(selectedUser.role)}</dd>
            <dt>Department</dt>
            <dd>{selectedUser.department_id ? deptName(selectedUser.department_id) : '—'}</dd>
            <dt>Account Status</dt>
            <dd>{selectedUser.is_active ? 'Active' : 'Inactive'}</dd>
            <dt>Sensitive Clearance</dt>
            <dd>{selectedUser.can_handle_sensitive ? 'Yes' : 'No'}</dd>
          </dl>

          {selectedUser.role === 'OFFICER' && (
            <div className="ad-card" style={{ marginTop: '0.85rem' }}>
              <label className="ad-note">
                Reassign Home Department
                <select
                  aria-label="Reassign home department"
                  value={String(selectedUser.department_id ?? '')}
                  onChange={(e) => {
                    if (e.target.value && e.target.value !== String(selectedUser.department_id ?? '')) {
                      setPendingDeptMove({ user: selectedUser, nextDept: e.target.value })
                    }
                  }}
                >
                  {departments.map((d) => (
                    <option key={String(d.department_id)} value={String(d.department_id)}>
                      {String(d.department_name ?? d.name ?? d.department_id)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}

          {String(selectedUser.email) !== currentAdminEmail ? (
            <button
              type="button"
              className={selectedUser.is_active ? 'ad-btn-danger' : 'ad-btn-primary'}
              onClick={() => setPendingToggle(selectedUser)}
            >
              {selectedUser.is_active ? 'Deactivate Account' : 'Activate Account'}
            </button>
          ) : (
            <p className="ad-note">Self-deactivation is blocked for your active Admin session.</p>
          )}
        </div>
      )}

      {pendingToggle && (
        <div className="ad-modal-backdrop" role="dialog" aria-modal="true" aria-label="Confirm Account Status">
          <div className="ad-modal">
            <h3>Confirm Account {pendingToggle.is_active ? 'Deactivation' : 'Activation'}</h3>
            <p className="ad-note">
              {pendingToggle.is_active ? 'Deactivate' : 'Activate'} account{' '}
              <strong>{String(pendingToggle.email)}</strong>?
            </p>
            <div className="ad-bar" style={{ marginTop: '1rem', marginBottom: 0 }}>
              <button type="button" className="ad-btn-primary" disabled={busy} onClick={() => void confirmStatusToggle()}>
                Confirm
              </button>
              <button type="button" onClick={() => setPendingToggle(null)}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {pendingDeptMove && (
        <div className="ad-modal-backdrop" role="dialog" aria-modal="true" aria-label="Confirm Department Change">
          <div className="ad-modal">
            <h3>Confirm Home Department Reassignment</h3>
            <p className="ad-note">
              Move <strong>{String(pendingDeptMove.user.email)}</strong> from{' '}
              {deptName(pendingDeptMove.user.department_id)} to {deptName(pendingDeptMove.nextDept)}?
            </p>
            <div className="ad-bar" style={{ marginTop: '1rem', marginBottom: 0 }}>
              <button type="button" className="ad-btn-primary" disabled={busy} onClick={() => void confirmDeptReassign()}>
                Confirm Reassignment
              </button>
              <button type="button" onClick={() => setPendingDeptMove(null)}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {rebalanceTarget && (
        <div className="ad-modal-backdrop" role="dialog" aria-modal="true" aria-label="Confirm Workload Assignment">
          <div className="ad-modal">
            <h3>Confirm Grievance Assignment</h3>
            <p className="ad-note">
              Assign grievance <code>{rebalanceTarget.grievanceId}</code> to officer{' '}
              <code>{rebalanceTarget.officerId}</code>?
            </p>
            <div className="ad-bar" style={{ marginTop: '1rem', marginBottom: 0 }}>
              <button type="button" className="ad-btn-primary" disabled={busy} onClick={() => void confirmGrievanceRebalance()}>
                Confirm Assignment
              </button>
              <button type="button" onClick={() => setRebalanceTarget(null)}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}