import { useEffect, useState } from 'react'
import { fetchCitizenProgress, type CitizenProgress } from '../../api/routingClient.ts'

type Lang = 'en' | 'hi' | 'mr'

/* [English, Hindi, Marathi] */
const TEXT = {
  title: ['Department steps', 'विभागीय चरण', 'विभागाचे टप्पे'],
  step: ['Step', 'चरण', 'टप्पा'],
  expected: ['Expected by', 'अपेक्षित तिथि', 'अपेक्षित तारीख'],
  late: ['Running late', 'देरी हो रही है', 'उशीर होत आहे'],
  ready: ['Ready to start', 'शुरू करने के लिए तैयार', 'सुरू करण्यास तयार'],
  working: ['Work in progress', 'काम जारी है', 'काम सुरू आहे'],
  done: ['Completed', 'पूर्ण', 'पूर्ण झाले'],
  waiting: ['Waiting for step {n} to finish', 'चरण {n} पूरा होने की प्रतीक्षा', 'टप्पा {n} पूर्ण होण्याची प्रतीक्षा'],
  of: ['{done} of {total} steps completed', '{total} में से {done} चरण पूर्ण', '{total} पैकी {done} टप्पे पूर्ण'],
  why: [
    'Some work must finish before the next team can start. This avoids repeat digging and repeat visits.',
    'कुछ काम पूरा होने के बाद ही अगली टीम शुरू कर सकती है। इससे बार-बार खुदाई और दौरे नहीं होते।',
    'काही काम पूर्ण झाल्यावरच पुढील पथक सुरू करू शकते. त्यामुळे वारंवार खोदकाम आणि भेटी टळतात.',
  ],
} as const

type Key = keyof typeof TEXT

export function CitizenTaskProgress({
  token,
  grievanceId,
  lang,
}: {
  token: string
  grievanceId: string
  lang: Lang
}) {
  const [progress, setProgress] = useState<CitizenProgress | null>(null)

  useEffect(() => {
    let active = true
    fetchCitizenProgress(token, grievanceId)
      .then((p) => {
        if (active) setProgress(p)
      })
      .catch(() => {
        if (active) setProgress(null)
      })
    return () => {
      active = false
    }
  }, [token, grievanceId])

  if (!progress || progress.total_steps === 0) return null

  const idx = lang === 'hi' ? 1 : lang === 'mr' ? 2 : 0
  const s = (k: Key) => TEXT[k][idx] as string
  const statusText = (step: CitizenProgress['steps'][number]): string => {
    if (step.status === 'BLOCKED') {
      return s('waiting').replace('{n}', step.waiting_on_steps.join(', '))
    }
    if (step.status === 'READY') return s('ready')
    if (step.status === 'IN_PROGRESS') return s('working')
    return s('done')
  }
  const when = (iso: string | null) => {
    const d = iso ? new Date(iso) : null
    return d && !Number.isNaN(d.getTime())
      ? new Intl.DateTimeFormat(`${lang}-IN`, { dateStyle: 'medium' }).format(d)
      : ''
  }

  return (
    <div className="trk-card" aria-label={s('title')}>
      <h2>{s('title')}</h2>
      <p>
        <strong>
          {s('of')
            .replace('{done}', String(progress.completed_steps))
            .replace('{total}', String(progress.total_steps))}
        </strong>
      </p>
      <ol>
        {progress.steps.map((step) => (
          <li key={step.step}>
            <strong>
              {s('step')} {step.step}
              {step.title ? `: ${step.title}` : ''}
            </strong>
            {step.department ? ` · ${step.department}` : ''}
            <div>
              {statusText(step)}
              {step.expected_by && step.status !== 'COMPLETED'
                ? ` · ${s('expected')} ${when(step.expected_by)}`
                : ''}
              {step.is_overdue ? ` · ${s('late')}` : ''}
            </div>
          </li>
        ))}
      </ol>
      {progress.steps.some((st) => st.status === 'BLOCKED') && <p>{s('why')}</p>}
    </div>
  )
}
