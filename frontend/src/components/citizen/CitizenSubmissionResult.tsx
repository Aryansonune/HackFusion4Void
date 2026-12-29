import type { CitizenDictionary } from '../../i18n/citizenStrings.ts'
import type { SubmittedGrievanceReceipt } from '../../types/intake.ts'
import { Button, CheckIcon, CopyButton, StatusIndicator } from '../ui/index.ts'

interface CitizenSubmissionResultProps {
  t: CitizenDictionary
  receipt: SubmittedGrievanceReceipt
  onTrack: (grievanceId: string) => void
  onReturnHome: () => void
}

function formatDateTime(iso: string): string {
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return iso
  return parsed.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function CitizenSubmissionResult({
  t,
  receipt,
  onTrack,
  onReturnHome,
}: CitizenSubmissionResultProps) {
  return (
    <section
      aria-labelledby="cz-result-heading"
      style={{ maxWidth: '620px', margin: '0 auto', paddingTop: '1rem' }}
    >
      <div className="cz-check-circle" aria-hidden="true">
        <CheckIcon size={24} />
      </div>

      <h1 id="cz-result-heading" style={{ margin: '0 0 0.45rem', fontSize: '1.6rem' }}>
        {t.resultHeading}
      </h1>
      <p style={{ margin: '0 0 1.5rem', color: 'var(--color-text-secondary)' }}>
        {t.resultSubheading}
      </p>

      <table className="cz-review-table">
        <tbody>
          <tr>
            <th>{t.trackingIdLabel}</th>
            <td>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
                <code style={{ fontWeight: 600 }}>{receipt.grievance_id}</code>
                <CopyButton
                  value={receipt.grievance_id}
                  label={t.copyId}
                  copiedLabel={t.copiedId}
                />
              </div>
            </td>
          </tr>
          <tr>
            <th>{t.submittedAtLabel}</th>
            <td>{formatDateTime(receipt.created_at)}</td>
          </tr>
          <tr>
            <th>{t.departmentLabel}</th>
            <td>
              {receipt.policy_department_name} ({receipt.policy_category})
            </td>
          </tr>
          <tr>
            <th>{t.slaLabel}</th>
            <td>{receipt.policy_sla_days} days</td>
          </tr>
          <tr>
            <th>Status</th>
            <td>
              <StatusIndicator status={receipt.status} />
            </td>
          </tr>
        </tbody>
      </table>

      <div style={{ marginTop: '1.5rem' }}>
        <h2 style={{ margin: '0 0 0.35rem', fontSize: '1rem' }}>{t.nextStepsHeading}</h2>
        <p style={{ margin: 0, color: 'var(--color-text-secondary)', fontSize: '0.92rem' }}>
          {t.nextStepsText}
        </p>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem', marginTop: '1.75rem' }}>
        <Button variant="primary" onClick={() => onTrack(receipt.grievance_id)}>
          {t.trackThisGrievance}
        </Button>
        <Button variant="secondary" onClick={onReturnHome}>
          {t.returnHome}
        </Button>
      </div>
    </section>
  )
}
