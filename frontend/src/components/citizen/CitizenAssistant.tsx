import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import {
  analyzeIntakeImages,
  confirmIntakeDraft,
  createTextIntakeDraft,
  fetchCategories,
  fetchIntakeDraft,
  patchIntakeDraft,
  uploadCitizenEvidence,
  uploadVoiceIntake,
} from '../../api/intakeClient.ts'
import {
  classifySubmissionError,
  clearLocalDraft,
  isLikelyNetworkError,
  listPendingSubmissions,
  loadLocalDraft,
  putPendingSubmission,
  removePendingSubmission,
  saveLocalDraft,
  type PendingSubmissionItem,
} from '../../lib/offlineOutbox.ts'
import type { CitizenUiLang } from '../../i18n/citizenStrings.ts'
import type {
  CategoryOption,
  IntakeDraft,
  IntakeImageAnalysisResponse,
  SubmittedGrievanceReceipt,
} from '../../types/intake.ts'
import type { CitizenGrievanceSummary } from '../../types/operations.ts'

const TEXT = {
  en: {
    hi: 'What needs fixing',
    ph: 'Describe the problem, or tap the mic and speak',
    next: 'Continue',
    send: 'Confirm & Submit',
    where: 'Where is it?',
    more: 'A few details',
    check: 'Check and submit',
  },
  hi: {
    hi: 'क्या ठीक करना है',
    ph: 'समस्या लिखें, या माइक दबाकर बोलें',
    next: 'आगे बढ़ें',
    send: 'पुष्टि करें और भेजें',
    where: 'समस्या कहाँ है?',
    more: 'कुछ और जानकारी',
    check: 'जाँचें और भेजें',
  },
  mr: {
    hi: 'काय दुरुस्त करायचे आहे',
    ph: 'समस्या लिहा, किंवा माइक दाबून बोला',
    next: 'पुढे जा',
    send: 'पुष्टी करा आणि पाठवा',
    where: 'समस्या कुठे आहे?',
    more: 'थोडी अधिक माहिती',
    check: 'तपासा आणि पाठवा',
  },
}

const QUESTIONS: Record<string, { label: string; options: string[] }> = {
  started: {
    label: 'When did it start?',
    options: ['Today', 'This week', 'This month', 'Longer ago'],
  },
  happening: {
    label: 'Is it still happening right now?',
    options: ['Yes, active now', 'Intermittent', 'Resolved / no longer active'],
  },
  frequency: {
    label: 'How often does it happen?',
    options: ['Continuously', 'Daily', 'Weekly', 'Occasionally', 'First time'],
  },
  severity: {
    label: 'How severe is the impact?',
    options: [
      'Low (inconvenience)',
      'Medium (disrupts routine)',
      'High (major disruption)',
      'Critical (safety hazard)',
    ],
  },
  scope: {
    label: 'Who is affected?',
    options: ['Only my home', 'My lane / building', 'Entire street / society', 'Whole area / ward'],
  },
  blocked: {
    label: 'Is public access, road, or service blocked?',
    options: ['Yes, completely', 'Partially', 'No'],
  },
  risk: {
    label: 'Is there any immediate safety risk?',
    options: ['Yes', 'No', 'Not sure'],
  },
  vulnerable: {
    label: 'Are children, elderly, or hospitals/schools nearby affected?',
    options: ['Yes', 'No'],
  },
  reportedBefore: {
    label: 'Has this been reported before?',
    options: ['No, first report', 'Yes, offline / helpline', 'Yes, online portal'],
  },
  bestTime: {
    label: 'Best time for an officer to inspect?',
    options: ['Morning (8–12)', 'Afternoon (12–4)', 'Evening (4–8)', 'Anytime'],
  },
}

const ISSUE_CONTEXT_CHIPS = [
  'Urgent attention needed',
  'Affecting multiple families',
  'Repeat issue',
  'Near school / hospital',
]

const EMPTY = {
  text: '',
  title: '',
  category: '',
  customCategory: '',
  customFlag: '',
  taluka: '',
  locality: '',
  landmark: '',
  pin: '',
  notes: '',
  quickTags: [] as string[],
  answers: {} as Record<string, string>,
  addr: {
    place: '',
    street: '',
    block: '',
    city: '',
    district: '',
    state: '',
    pin: '',
    country: '',
  },
}
const DEFAULT_CATEGORIES: CategoryOption[] = [
  {
    category_id: 'road',
    category: 'Road',
    subcategory: 'Potholes, broken road & footpath',
    responsible_department: 'Public Works Department (PWD)',
    responsible_department_id: 'pwd',
    sla_days: 7,
    default_priority: 'medium',
    requires_human_review: false,
  },
  {
    category_id: 'water',
    category: 'Water',
    subcategory: 'Leakage, no supply & low pressure',
    responsible_department: 'Water Supply Department',
    responsible_department_id: 'water_supply',
    sla_days: 3,
    default_priority: 'high',
    requires_human_review: false,
  },
  {
    category_id: 'electricity',
    category: 'Electricity',
    subcategory: 'Power cut, wire & transformer',
    responsible_department: 'Electricity Department',
    responsible_department_id: 'electricity',
    sla_days: 2,
    default_priority: 'high',
    requires_human_review: true,
  },
  {
    category_id: 'streetlight',
    category: 'Streetlight',
    subcategory: 'Non-working or flickering lights',
    responsible_department: 'Electrical & Streetlight Wing',
    responsible_department_id: 'streetlight',
    sla_days: 4,
    default_priority: 'medium',
    requires_human_review: false,
  },
  {
    category_id: 'garbage',
    category: 'Garbage',
    subcategory: 'Uncollected waste & overflowing bins',
    responsible_department: 'Solid Waste Management',
    responsible_department_id: 'solid_waste',
    sla_days: 2,
    default_priority: 'medium',
    requires_human_review: false,
  },
  {
    category_id: 'drainage',
    category: 'Drainage',
    subcategory: 'Blocked drain & waterlogging',
    responsible_department: 'Drainage & Sewerage Department',
    responsible_department_id: 'drainage',
    sla_days: 3,
    default_priority: 'high',
    requires_human_review: false,
  },
]

const ADDRESS_FIELDS: {
  key: keyof typeof EMPTY.addr
  label: string
  placeholder: string
  required?: boolean
}[] = [
  { key: 'place', label: 'Exact place / building name', placeholder: 'e.g. Nanded City Main Gate / Building C2' },
  { key: 'street', label: 'Street or road', placeholder: 'e.g. Sinhagad Road / Main Internal Road', required: true },
  { key: 'block', label: 'Block / sector / phase', placeholder: 'e.g. Phase 2, Sector B, Ward 14' },
  { key: 'city', label: 'Village or city', placeholder: 'e.g. Nanded / Pune', required: true },
  { key: 'district', label: 'District', placeholder: 'e.g. Nanded / Pune', required: true },
  { key: 'state', label: 'State', placeholder: 'e.g. Maharashtra', required: true },
  { key: 'pin', label: 'PIN code', placeholder: 'e.g. 431606' },
  { key: 'country', label: 'Country', placeholder: 'e.g. India' },
]

const words = (s: string) =>
  new Set(s.toLowerCase().split(/[^\p{L}\p{M}\p{N}]+/u).filter((w) => w.length > 3))

function makeIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `cz-${crypto.randomUUID()}`
  }
  return `cz-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

type Step = 1 | 2 | 3

interface Props {
  preset: string
  token: string
  userEmail: string
  userName: string
  lang: CitizenUiLang
  grievances: CitizenGrievanceSummary[]
  onOpen: (id: string) => void
  onSubmitted: (receipt: SubmittedGrievanceReceipt) => void
}

export function CitizenAssistant({
  token,
  userEmail,
  userName,
  lang,
  grievances,
  onOpen,
  onSubmitted,
  preset,
}: Props) {
  const t = TEXT[lang]
  const key = `intake-draft:${userEmail}`

  const [form, setForm] = useState<typeof EMPTY>(() => {
    try {
      const savedData = JSON.parse(localStorage.getItem(key) ?? '{}')
      return {
        ...EMPTY,
        ...savedData,
        addr: { ...EMPTY.addr, ...(savedData.addr ?? {}) },
        answers: { ...(savedData.answers ?? {}) },
        quickTags: Array.isArray(savedData.quickTags) ? savedData.quickTags : [],
      }
    } catch {
      return EMPTY
    }
  })

  const [step, setStep] = useState<Step>(1)
  const [saved, setSaved] = useState('')
  const [draft, setDraft] = useState<IntakeDraft | null>(null)
  const [cats, setCats] = useState<CategoryOption[]>([])
  const [suggested, setSuggested] = useState('')
  const [busy, setBusy] = useState(false)
  const [recording, setRecording] = useState(false)
  const [agreed, setAgreed] = useState(false)
  const [msg, setMsg] = useState('')
  const [paused, setPaused] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [locating, setLocating] = useState(false)
  const [found, setFound] = useState('')
  const [stage, setStage] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [locationAccepted, setLocationAccepted] = useState(false)
  const [evidenceFiles, setEvidenceFiles] = useState<File[]>([])
  const [imageAnalysis, setImageAnalysis] = useState<IntakeImageAnalysisResponse | null>(null)
  const [analyzingImages, setAnalyzingImages] = useState(false)
  const [imageError, setImageError] = useState<string | null>(null)
  const [isOnline, setIsOnline] = useState<boolean>(
    () => (typeof navigator !== 'undefined' ? navigator.onLine !== false : true),
  )
  const [pendingOutbox, setPendingOutbox] = useState<PendingSubmissionItem[]>([])
  const [retryingKey, setRetryingKey] = useState<string | null>(null)
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() => makeIdempotencyKey())
  const [savedDraftId, setSavedDraftId] = useState<string | null>(null)

  const recorder = useRef<MediaRecorder | null>(null)
  const cancelled = useRef(false)
  const mapEl = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const draftJob = useRef<Promise<IntakeDraft> | null>(null)
  const draftTextRef = useRef('')
  const lookup = useRef(0)
  const flying = useRef(false)
  const topRef = useRef<HTMLDivElement>(null)
  const detailsRef = useRef<HTMLElement>(null)
  const fieldRefs = useRef<Record<string, HTMLElement | null>>({})
  const retryingRef = useRef(false)
  const submitInFlightRef = useRef(false)

  const set = (patch: Partial<typeof EMPTY>) => setForm((f) => ({ ...f, ...patch }))
  const setAddr = (field: keyof typeof EMPTY.addr, value: string) => {
    clearError(field)
    setForm((f) => ({ ...f, addr: { ...f.addr, [field]: value } }))
  }

  function clearError(field: string) {
    setErrors((prev) => {
      if (!prev[field]) return prev
      const next = { ...prev }
      delete next[field]
      return next
    })
  }

  function focusFirstError(newErrors: Record<string, string>) {
    setErrors(newErrors)
    const firstKey = Object.keys(newErrors)[0]
    const el = firstKey ? fieldRefs.current[firstKey] : null
    if (el) {
      el.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
      el.focus?.({ preventScroll: true })
    }
  }

  useEffect(() => {
    fetchCategories(token)
      .then((items) => setCats(items.length > 0 ? items : DEFAULT_CATEGORIES))
      .catch(() => setCats(DEFAULT_CATEGORIES))
  }, [token])

  // Hydrate pending offline submissions & original server draft snapshot from IndexedDB on mount
  useEffect(() => {
    let active = true
    Promise.all([loadLocalDraft(userEmail), listPendingSubmissions(userEmail)])
      .then(async ([localSnap, outbox]) => {
        if (!active) return
        setPendingOutbox(outbox.filter((item) => item.status !== 'SYNCED'))
        if (localSnap) {
          if (localSnap.idempotencyKey) {
            setIdempotencyKey(localSnap.idempotencyKey)
          }
          if (localSnap.draftId) {
            setSavedDraftId(localSnap.draftId)
            try {
              const serverDraft = await fetchIntakeDraft(token, localSnap.draftId)
              if (!active) return
              if (serverDraft.status !== 'CONFIRMED_SUBMITTED' && serverDraft.status !== 'ABANDONED') {
                setDraft(serverDraft)
                draftJob.current = Promise.resolve(serverDraft)
                setSuggested(serverDraft.candidate_category_id ?? '')
              }
            } catch {
              // Keep savedDraftId locally while offline so we do not create duplicate server drafts
            }
          }
        }
      })
      .catch(() => undefined)
    return () => {
      active = false
    }
  }, [token, userEmail])

  useEffect(() => {
    if (!form.text) return
    const id = setTimeout(() => {
      try {
        localStorage.setItem(key, JSON.stringify(form))
        setSaved(new Date().toLocaleTimeString())
      } catch {
        setSaved('')
      }
      void saveLocalDraft({
        userKey: userEmail,
        draftId: draft?.draft_id ?? savedDraftId ?? null,
        messageInput: form.text,
        categoryId: form.category,
        title: form.title,
        description: form.text,
        transcript: '',
        confirmedLanguage: lang,
        taluka: form.taluka,
        locality: form.locality,
        district: form.addr.district,
        stateName: form.addr.state,
        idempotencyKey,
        savedAt: new Date().toISOString(),
      })
    }, 600)
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => {
      clearTimeout(id)
      window.removeEventListener('beforeunload', warn)
    }
  }, [form, key, userEmail, draft, savedDraftId, lang, idempotencyKey])

  async function retryPendingItem(item: PendingSubmissionItem) {
    if (retryingRef.current) return
    retryingRef.current = true
    setRetryingKey(item.idempotencyKey)
    setMsg('')
    try {
      await putPendingSubmission({
        ...item,
        status: 'SYNCING',
        attempts: item.attempts + 1,
        updatedAt: new Date().toISOString(),
      })
      const res = await confirmIntakeDraft(token, item.draftId, item.idempotencyKey)
      await removePendingSubmission(item.idempotencyKey)
      await clearLocalDraft(userEmail)
      try {
        localStorage.removeItem(key)
      } catch {
        /* ignore */
      }
      setPendingOutbox((prev) => prev.filter((p) => p.idempotencyKey !== item.idempotencyKey))
      setMsg(
        res.is_idempotent_replay
          ? `Already received! Returning existing grievance ${res.grievance.grievance_id} (no duplicate created).`
          : `Pending submission synced! Grievance ID: ${res.grievance.grievance_id}.`,
      )
      onSubmitted(res.grievance)
    } catch (err) {
      const classified = classifySubmissionError(err)
      const updatedItem: PendingSubmissionItem = {
        ...item,
        status: classified.status,
        attempts: item.attempts + 1,
        lastError: classified.message,
        updatedAt: new Date().toISOString(),
      }
      await putPendingSubmission(updatedItem)
      setPendingOutbox((prev) =>
        prev.map((p) => (p.idempotencyKey === item.idempotencyKey ? updatedItem : p)),
      )
      setMsg(classified.message)
    } finally {
      retryingRef.current = false
      setRetryingKey(null)
    }
  }

  // Track online/offline status & auto-retry only retryable pending submissions on reconnect
  useEffect(() => {
    const onOnline = () => {
      setIsOnline(true)
      setMsg('Back online! Checking pending submissions…')
      void listPendingSubmissions(userEmail).then((items) => {
        const retryable = items.filter(
          (i) => i.status === 'PENDING_SYNC' || i.status === 'RETRYABLE_ERROR',
        )
        setPendingOutbox(items.filter((i) => i.status !== 'SYNCED'))
        if (retryable.length > 0 && !retryingRef.current) {
          void retryPendingItem(retryable[0])
        }
      })
    }
    const onOffline = () => {
      setIsOnline(false)
      setMsg('You are offline. Drafts and pending submissions stay safely saved on this device.')
    }
    window.addEventListener('online', onOnline)
    window.addEventListener('offline', onOffline)
    return () => {
      window.removeEventListener('online', onOnline)
      window.removeEventListener('offline', onOffline)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userEmail, token])

  useEffect(() => () => {
    recorder.current?.stream.getTracks().forEach((s) => s.stop())
  }, [])

  useEffect(() => {
    if (!recording || paused) return
    const id = setInterval(() => setSeconds((n) => n + 1), 1000)
    return () => clearInterval(id)
  }, [recording, paused])

  useEffect(() => {
    const match = cats.filter(
      (c) => preset && c.category.toLowerCase().includes(preset.toLowerCase()),
    )
    if (match.length === 1) {
      void Promise.resolve().then(() => setForm((f) => ({ ...f, category: match[0].category_id })))
    }
  }, [cats, preset])

  function goToStep(next: Step) {
    setStep(next)
    setMsg('')
    setTimeout(() => topRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }), 40)
  }

  async function transcribe(file: File) {
    setBusy(true)
    try {
      const res = await uploadVoiceIntake(token, file, file.name, {
        draftId: draft?.draft_id ?? null,
        languageHint: lang,
      })
      setDraft(res)
      draftJob.current = Promise.resolve(res)
      setForm((f) => ({ ...f, text: `${f.text} ${res.transcript_text ?? ''}`.trim() }))
      setMsg('Check the transcript and edit anything that is wrong.')
    } catch (err) {
      setMsg(err instanceof Error ? err.message : 'Voice upload failed.')
    }
    setBusy(false)
  }

  function togglePause() {
    if (paused) recorder.current?.resume()
    else recorder.current?.pause()
    setPaused(!paused)
  }

  async function place(lat: number, lon: number) {
    const id = ++lookup.current
    set({
      pin: `${lat.toFixed(5)}, ${lon.toFixed(5)}`,
      taluka: '',
      locality: '',
      addr: { ...EMPTY.addr },
    })
    setFound('')
    setLocationAccepted(false)
    setLocating(true)
    try {
      const res = await fetch(
        `https://nominatim.openstreetmap.org/reverse?format=jsonv2&addressdetails=1&zoom=18&lat=${lat}&lon=${lon}`,
        { signal: AbortSignal.timeout(8000) },
      )
      if (!res.ok) throw new Error('lookup failed')
      const data = await res.json()
      if (id !== lookup.current) return
      const a = data.address
      if (!a) throw new Error('no address')

      const locality =
        a.suburb ?? a.neighbourhood ?? a.quarter ?? a.residential ?? a.hamlet ?? a.village ?? ''
      const taluka = a.subdistrict ?? a.county ?? a.state_district ?? ''
      const street = a.road ?? a.pedestrian ?? a.path ?? a.footway ?? ''
      const block = a.city_block ?? a.borough ?? a.quarter ?? a.neighbourhood ?? ''
      const city = a.city ?? a.town ?? a.municipality ?? a.village ?? ''
      const district = a.state_district ?? a.county ?? ''

      setForm((f) => ({
        ...f,
        locality,
        taluka,
        addr: {
          place: data.name || a.amenity || a.building || a.office || '',
          street,
          block,
          city,
          district,
          state: a.state ?? '',
          pin: a.postcode ?? '',
          country: a.country ?? '',
        },
      }))
      setFound(data.display_name ?? '')
      if (!street || !locality || !taluka) {
        setMsg(
          'Some exact street/area details were unavailable from the map. Please complete them manually below.',
        )
      }
    } catch {
      if (id === lookup.current) {
        setMsg('Could not fetch the address automatically. Enter it manually below.')
      }
    }
    if (id === lookup.current) setLocating(false)
  }

  function useMyLocation() {
    if (!navigator.geolocation) {
      setMsg('This browser has no location support. Enter the address manually.')
      return
    }
    setMsg('')
    setLocating(true)
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        const m = map.current
        if (m) {
          const target: [number, number] = [coords.latitude, coords.longitude]
          if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
            m.setView(target, 17)
          } else {
            m.setView([20, 0], 2, { animate: false })
            flying.current = true
            m.flyTo(target, 17, { duration: 4.5 })
          }
        }
        void place(coords.latitude, coords.longitude)
      },
      (err) => {
        setLocating(false)
        setMsg(
          err.code === 1
            ? 'Location permission was denied. Enter the address manually.'
            : 'Location is unavailable. Tap the map or enter the address manually.',
        )
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 },
    )
  }

  useEffect(() => {
    if (step !== 2 || !mapEl.current) return
    const m = L.map(mapEl.current).setView([18.4601, 73.7858], 15)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '© OpenStreetMap contributors',
    }).addTo(m)
    m.on('click', (e) => void place(e.latlng.lat, e.latlng.lng))
    m.on('zoom', () => {
      const z = m.getZoom()
      setStage(z < 4 ? 'World' : z < 7 ? 'Country' : z < 10 ? 'State' : z < 14 ? 'City' : 'Street')
    })
    m.on('moveend', () => setStage(''))
    map.current = m
    return () => {
      m.remove()
      map.current = null
    }
  }, [step])

  useEffect(() => {
    const m = map.current
    if (!m || !form.pin) return
    const [lat, lon] = form.pin.split(',').map(Number)
    const dot = L.marker([lat, lon], {
      draggable: true,
      icon: L.divIcon({ className: 'loc-pin', iconSize: [18, 18] }),
    })
    dot.on('dragend', () => {
      const p = dot.getLatLng()
      void place(p.lat, p.lng)
    })
    const drop = () => {
      flying.current = false
      dot.addTo(m)
    }
    if (flying.current) m.once('moveend', drop)
    else {
      drop()
      m.panTo([lat, lon])
    }
    return () => {
      m.off('moveend', drop)
      dot.remove()
    }
  }, [form.pin, step])

  async function toggleMic() {
    if (recording) {
      recorder.current?.stop()
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const rec = new MediaRecorder(stream)
      const chunks: Blob[] = []
      rec.ondataavailable = (e) => chunks.push(e.data)
      rec.onstop = () => {
        stream.getTracks().forEach((x) => x.stop())
        setRecording(false)
        setPaused(false)
        if (cancelled.current) {
          setMsg('Recording discarded.')
          return
        }
        void transcribe(new File(chunks, 'voice.webm', { type: 'audio/webm' }))
      }
      cancelled.current = false
      setSeconds(0)
      recorder.current = rec
      rec.start()
      setRecording(true)
      setMsg('Recording. Tap stop when you finish.')
    } catch {
      setMsg('Microphone is blocked. Allow it in your browser, or type instead.')
    }
  }

  function ensureDraft(): Promise<IntakeDraft> {
    const trimmed = form.text.trim()
    if (!draftJob.current || (draftTextRef.current && draftTextRef.current !== trimmed && !draft)) {
      draftTextRef.current = trimmed
      const job: Promise<IntakeDraft> = createTextIntakeDraft(token, trimmed, lang).then(
        (d: IntakeDraft) => {
          const guess = (d as { candidate_category_id?: string | null }).candidate_category_id ?? ''
          setDraft(d)
          setSuggested(guess)
          setForm((f) => ({ ...f, category: f.category || guess }))
          return d
        },
      )
      draftJob.current = job
      job.catch((err: unknown) => {
        draftJob.current = null
        setMsg(
          `No category suggestion: ${err instanceof Error ? err.message : 'service unavailable'}. Choose one yourself.`,
        )
      })
    }
    return draftJob.current!
  }

  function handleStep1Continue() {
    const errs: Record<string, string> = {}
    if (form.text.trim().length < 15) {
      errs.text = 'Please describe the problem in at least 15 characters.'
    }
    if (form.title.trim() && form.title.trim().length < 5) {
      errs.title = 'Short title must be at least 5 characters.'
    }
    if (Object.keys(errs).length > 0) {
      focusFirstError(errs)
      return
    }
    setErrors({})
    setForm((f) => ({ ...f, title: f.title || f.text.trim().slice(0, 70) }))
    void ensureDraft().catch(() => {})
    goToStep(2)
  }

  function handleStep2Continue() {
    const errs: Record<string, string> = {}
    if (!form.addr.street.trim()) errs.street = 'Please enter the street or road name.'
    if (!form.locality.trim()) errs.locality = 'Please enter the area or locality.'
    if (!form.taluka.trim()) errs.taluka = 'Please enter the taluka or tehsil.'
    if (Object.keys(errs).length > 0) {
      focusFirstError(errs)
      return
    }
    setErrors({})
    goToStep(3)
  }

  function toggleQuickTag(tag: string) {
    setForm((f) => ({
      ...f,
      quickTags: f.quickTags.includes(tag)
        ? f.quickTags.filter((x) => x !== tag)
        : [...f.quickTags, tag],
    }))
  }

  const cat = cats.find((c) => c.category_id === form.category)
  const addressParts = [
    form.addr.place,
    form.addr.street,
    form.addr.block,
    form.locality,
    form.addr.city,
    form.taluka,
    form.addr.district,
    form.addr.state,
    form.addr.pin,
    form.addr.country,
  ].filter(Boolean)

  const full = [
    form.text.trim(),
    form.customCategory.trim() && `Custom category: ${form.customCategory.trim()}`,
    form.quickTags.length > 0 && `Tags: ${form.quickTags.join(', ')}`,
    form.customFlag.trim() && `Citizen note: ${form.customFlag.trim()}`,
    addressParts.length > 0 && `Address: ${addressParts.join(', ')}`,
    form.landmark && `Landmark: ${form.landmark}`,
    form.pin && `Map pin: ${form.pin}`,
    ...Object.entries(QUESTIONS).map(([k, q]) => form.answers[k] && `${q.label} ${form.answers[k]}`),
    form.notes.trim() && `Additional notes: ${form.notes.trim()}`,
  ]
    .filter(Boolean)
    .join('\n')

  const mine = words(form.text)
  const similar = grievances
    .filter((g) => [...words(g.title)].filter((w) => mine.has(w)).length >= 2)
    .slice(0, 3)
  const danger =
    form.answers.risk === 'Yes' ||
    /live wire|electric shock|fire|gas leak|collapse|करंट|आग/i.test(form.text)
  const custom = form.category === '__custom__' && form.customCategory.trim().length >= 3
  const ready =
    (Boolean(cat) || custom) &&
    form.title.trim().length >= 5 &&
    Boolean(form.taluka.trim()) &&
    Boolean(form.locality.trim()) &&
    agreed

  async function submit() {
    if (busy || !ready || submitInFlightRef.current) return
    submitInFlightRef.current = true
    setBusy(true)
    let confirmKey = idempotencyKey
    try {
      const current =
        draft ??
        (await Promise.race([
          ensureDraft(),
          new Promise<never>((_, reject) =>
            setTimeout(
              () =>
                reject(new Error('The server is slow. Your draft is safe, so try Submit again.')),
              45000,
            ),
          ),
        ]))
      setSavedDraftId(current.draft_id)
      // Fallback ids ('road', 'water'...) are not server ids: match the real one by name.
      let categoryId: string | undefined
      if (cat) {
        const live = await fetchCategories(token)
        categoryId = live.find((c) => c.category.toLowerCase() === cat.category.toLowerCase())?.category_id
        if (live.some((c) => c.category_id === form.category)) categoryId = form.category
        if (!categoryId) throw new Error('This category is not available on the server right now. Your draft is safe.')
      }
      const patched = await patchIntakeDraft(token, current.draft_id, {
        ...(categoryId ? { candidate_category_id: categoryId } : {}),
        title: form.title.trim(),
        complaint_text: full,
        citizen_confirmed_language: lang,
        broad_location_taluka: form.taluka.trim(),
        broad_location_locality: form.locality.trim(),
      })

      confirmKey = idempotencyKey || `cz-chat-${patched.draft_id}`
      const nowIso = new Date().toISOString()
      const queued: PendingSubmissionItem = {
        idempotencyKey: confirmKey,
        userKey: userEmail,
        draftId: patched.draft_id,
        title: form.title.trim() || 'Pending citizen grievance',
        categoryId: categoryId ?? '',
        taluka: form.taluka.trim(),
        locality: form.locality.trim(),
        status: 'SYNCING',
        attempts: 1,
        lastError: null,
        serverGrievanceId: null,
        isIdempotentReplay: false,
        createdAt: nowIso,
        updatedAt: nowIso,
      }
      // Persist outbox item BEFORE network confirm so disconnects/reloads retain exact key
      await putPendingSubmission(queued)
      setPendingOutbox((prev) => [queued, ...prev.filter((p) => p.idempotencyKey !== confirmKey)])

      try {
        const res = await confirmIntakeDraft(token, patched.draft_id, confirmKey)
        await removePendingSubmission(confirmKey)
        await clearLocalDraft(userEmail)
        setPendingOutbox((prev) => prev.filter((p) => p.idempotencyKey !== confirmKey))
        if (evidenceFiles.length > 0) {
          await uploadCitizenEvidence(token, res.grievance.grievance_id, evidenceFiles).catch(
            () => undefined,
          )
        }
        try {
          localStorage.removeItem(key)
        } catch {
          /* ignore */
        }
        if (res.is_idempotent_replay) {
          setMsg(
            `Already received! Returning existing grievance ${res.grievance.grievance_id} (no duplicate created).`,
          )
        }
        onSubmitted(res.grievance)
      } catch (confirmErr) {
        const classified = classifySubmissionError(confirmErr)
        const updated: PendingSubmissionItem = {
          ...queued,
          status: classified.status,
          lastError: classified.message,
          updatedAt: new Date().toISOString(),
        }
        await putPendingSubmission(updated)
        setPendingOutbox((prev) => [updated, ...prev.filter((p) => p.idempotencyKey !== confirmKey)])
        setMsg(classified.message)
      }
    } catch (err) {
      if (isLikelyNetworkError(err)) {
        setMsg('You appear to be offline. Your draft is safely saved on this device — reconnect and try Submit again.')
      } else {
        setMsg(err instanceof Error ? err.message : 'Submission failed. Your draft is safe.')
      }
    } finally {
      submitInFlightRef.current = false
      setBusy(false)
    }
  }

  return (
    <div className={`ai ai-wizard ${step > 1 ? 'is-review' : ''}`} ref={topRef}>
      {/* Falling snow effect preserved */}
      <div className="ai-snow" aria-hidden="true">
        {Array.from({ length: 45 }, (_, i) => (
          <span
            key={i}
            style={{
              left: `${(i * 37) % 100}%`,
              width: 4 + (i % 4),
              height: 4 + (i % 4),
              animationDuration: `${9 + (i % 7) * 2}s`,
              animationDelay: `-${i % 13}s`,
            }}
          />
        ))}
      </div>

      {/* Stepper Header */}
      <div className="ai-stepper" role="navigation" aria-label="Report progress">
        {[
          { n: 1 as Step, label: '1. Describe & Category' },
          { n: 2 as Step, label: '2. Location & Details' },
          { n: 3 as Step, label: '3. Check & Submit' },
        ].map((item) => (
          <button
            key={item.n}
            type="button"
            className={`ai-step-pill ${step === item.n ? 'is-current' : ''} ${step > item.n ? 'is-done' : ''}`}
            onClick={() => {
              if (item.n < step || (item.n === 2 && form.text.trim().length >= 15)) {
                goToStep(item.n)
              }
            }}
          >
            {item.label}
          </button>
        ))}
      </div>

      <h1>
        {t.hi}, {userName}?
      </h1>

      {!isOnline && (
        <p className="ai-danger" role="alert">
          Offline mode — drafts are auto-saved on this device and submissions stay pending until you reconnect.
        </p>
      )}

      {pendingOutbox.length > 0 && (
        <div
          role="status"
          aria-label="Pending offline submissions"
          style={{
            marginBottom: '1rem',
            padding: '0.85rem 1rem',
            borderRadius: 12,
            border: '1px solid #cbd5e1',
            background: '#f8fafc',
            display: 'grid',
            gap: 8,
            textAlign: 'left',
          }}
        >
          <strong style={{ color: '#0f2942' }}>
            Pending Offline Submissions ({pendingOutbox.length}) — Zero duplicates guaranteed on retry:
          </strong>
          {pendingOutbox.map((item) => (
            <div
              key={item.idempotencyKey}
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 8,
                fontSize: 13,
              }}
            >
              <div>
                <strong>{item.title}</strong> · Key: <code>{item.idempotencyKey.slice(0, 14)}…</code> · Status:{' '}
                <strong>{item.status}</strong> (attempts: {item.attempts})
                {item.lastError && (
                  <div style={{ fontSize: 12, color: '#991b1b', marginTop: 2 }}>{item.lastError}</div>
                )}
              </div>
              <button
                type="button"
                className="db-tab"
                disabled={retryingKey === item.idempotencyKey}
                onClick={() => void retryPendingItem(item)}
              >
                {retryingKey === item.idempotencyKey ? 'Retrying…' : 'Retry Now'}
              </button>
            </div>
          ))}
        </div>
      )}

      {danger && (
        <p className="ai-danger" role="alert">
          If anyone is in immediate danger, call 112 now. Do not wait for this complaint.
        </p>
      )}

      {msg && (
        <p className="ai-note" role="status">
          {msg} {saved && `Draft saved at ${saved}.`}
        </p>
      )}

      {/* ==================== STEP 1 ==================== */}
      {step === 1 && (
        <div className="ai-step-card">
          <div className="ai-bar">
            {/* Snow-cap SVG preserved */}
            <svg className="ai-cap" viewBox="0 0 400 30" preserveAspectRatio="none" aria-hidden="true">
              <path d="M0 30V20Q8 6 30 10Q55 0 85 9Q120 3 150 12Q185 6 215 11Q250 1 285 10Q315 4 345 9Q380 2 392 14L400 30Q388 17 375 16Q368 28 360 16Q300 13 250 16Q243 25 236 16Q160 13 98 16Q90 30 82 16Q40 13 18 18Q10 18 0 30Z" />
            </svg>
            <textarea
              ref={(el) => {
                fieldRefs.current.text = el
              }}
              className={errors.text ? 'is-error' : ''}
              aria-label={t.ph}
              rows={4}
              placeholder={t.ph}
              value={form.text}
              onChange={(e) => {
                clearError('text')
                set({ text: e.target.value })
              }}
            />
            {errors.text && (
              <span className="ai-field-error" role="alert">
                {errors.text}
              </span>
            )}
            <div className="ai-bar-actions">
              <button
                type="button"
                className="db-tab"
                aria-pressed={recording}
                disabled={busy}
                onClick={toggleMic}
              >
                {recording ? `Stop (${seconds}s)` : 'Speak'}
              </button>
              {recording ? (
                <>
                  <button type="button" className="db-tab" onClick={togglePause}>
                    {paused ? 'Resume' : 'Pause'}
                  </button>
                  <button
                    type="button"
                    className="db-tab"
                    onClick={() => {
                      cancelled.current = true
                      recorder.current?.stop()
                    }}
                  >
                    Cancel
                  </button>
                </>
              ) : (
                <label className="db-tab">
                  Upload audio
                  <input
                    type="file"
                    accept="audio/*"
                    hidden
                    disabled={busy}
                    onChange={(e) => {
                      const file = e.target.files?.[0]
                      e.target.value = ''
                      if (file?.type.startsWith('audio/')) void transcribe(file)
                      else if (file) setMsg('Choose an audio file.')
                    }}
                  />
                </label>
              )}
            </div>
          </div>

          {similar.length > 0 && (
            <section className="ai-subcard">
              <h2>You may have reported this already</h2>
              <div className="ai-chip-row">
                {similar.map((g) => (
                  <button
                    key={g.grievance_id}
                    type="button"
                    className="db-tab"
                    onClick={() => onOpen(g.grievance_id)}
                  >
                    {g.title} ({g.status})
                  </button>
                ))}
              </div>
              <p className="ai-meta">You can still submit a new complaint below.</p>
            </section>
          )}

          {/* Category & Short Title separated on their own full-width lines */}
          <section className="ai-subcard">
            <div className="ai-stack">
              <label>
                Category {suggested && form.category === suggested ? '(AI suggestion)' : ''}
                <select
                  value={form.category}
                  onChange={(e) => {
                    const val = e.target.value
                    set({
                      category: val,
                      customCategory: val === '__custom__' ? form.customCategory : '',
                    })
                  }}
                >
                  <option value="">Choose a category</option>
                  {cats.map((c) => (
                    <option key={c.category_id} value={c.category_id}>
                      {c.category}: {c.subcategory}
                    </option>
                  ))}
                  <option value="__custom__">Other (write your own)</option>
                </select>
              </label>

              {form.category === '__custom__' && (
                <label>
                  Write your category
                  <input
                    value={form.customCategory}
                    placeholder="e.g. Stray animals, illegal parking, broken manhole cover"
                    onChange={(e) => set({ customCategory: e.target.value })}
                  />
                </label>
              )}

              {cat && (
                <p className="ai-dept-hint">
                  Assigned department: <strong>{cat.responsible_department}</strong> ({cat.subcategory})
                </p>
              )}

              <label>
                Short title
                <input
                  ref={(el) => {
                    fieldRefs.current.title = el
                  }}
                  className={errors.title ? 'is-error' : ''}
                  value={form.title}
                  placeholder="e.g. Broken streetlight near Gate 2"
                  onChange={(e) => {
                    clearError('title')
                    set({ title: e.target.value })
                  }}
                />
                {errors.title && (
                  <span className="ai-field-error" role="alert">
                    {errors.title}
                  </span>
                )}
              </label>
            </div>
          </section>

          <section className="ai-subcard">
            <h2>Quick issue flags</h2>
            <p className="ai-meta">Select any that apply so the right team prioritizes this faster.</p>
            <div className="ai-chip-row">
              {ISSUE_CONTEXT_CHIPS.map((tag) => (
                <button
                  key={tag}
                  type="button"
                  className="db-tab"
                  aria-pressed={form.quickTags.includes(tag)}
                  onClick={() => toggleQuickTag(tag)}
                >
                  {tag}
                </button>
              ))}
              {form.quickTags
                .filter((tag) => !ISSUE_CONTEXT_CHIPS.includes(tag))
                .map((tag) => (
                  <button
                    key={tag}
                    type="button"
                    className="db-tab"
                    aria-pressed={true}
                    onClick={() => toggleQuickTag(tag)}
                  >
                    {tag} ×
                  </button>
                ))}
            </div>
            <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.35rem' }}>
              <input
                value={form.customFlag}
                placeholder="Add custom flag"
                onChange={(e) => set({ customFlag: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    const tag = form.customFlag.trim()
                    if (!tag) return
                    setForm((f) => ({
                      ...f,
                      quickTags: f.quickTags.includes(tag) ? f.quickTags : [...f.quickTags, tag],
                      customFlag: '',
                    }))
                  }
                }}
              />
              <button
                type="button"
                className="db-tab"
                onClick={() => {
                  const tag = form.customFlag.trim()
                  if (!tag) return
                  setForm((f) => ({
                    ...f,
                    quickTags: f.quickTags.includes(tag) ? f.quickTags : [...f.quickTags, tag],
                    customFlag: '',
                  }))
                }}
              >
                + Add
              </button>
            </div>
          </section>

          <section className="ai-subcard">
            <div className="ai-card-head">
              <div>
                <h2>Evidence photos (optional)</h2>
                <p className="ai-meta">
                  Upload up to 5 photos (JPEG, PNG, or WebP) to help officers verify the issue faster.
                </p>
              </div>
              <label className="db-tab ai-upload-btn" htmlFor="citizen-evidence-upload">
                + Add photos ({evidenceFiles.length}/5)
                <input
                  id="citizen-evidence-upload"
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  multiple
                  className="ai-file-input"
                  onChange={(e) => {
                    const picked = Array.from(e.target.files ?? [])
                    e.target.value = ''
                    if (picked.length === 0) return
                    const merged = [...evidenceFiles, ...picked]
                    const capped = merged.slice(0, 5)
                    setImageError(
                      merged.length > 5
                        ? 'Up to 5 photos can be attached per grievance; extra files were skipped.'
                        : null,
                    )
                    setEvidenceFiles(capped)
                    setAnalyzingImages(true)
                    void analyzeIntakeImages(
                      token,
                      capped,
                      form.text.trim() || form.title.trim() || undefined,
                    )
                      .then((res) => {
                        setImageAnalysis(res)
                      })
                      .catch((err) => {
                        setImageError(
                          err instanceof Error
                            ? err.message
                            : 'Image analysis unavailable; your photos will still be attached.',
                        )
                      })
                      .finally(() => {
                        setAnalyzingImages(false)
                      })
                  }}
                />
              </label>
            </div>

            {imageError && (
              <p className="ai-field-error" role="alert">
                {imageError}
              </p>
            )}

            {evidenceFiles.length > 0 && (
              <ul className="ai-evidence-list">
                {evidenceFiles.map((file, idx) => (
                  <li key={`${file.name}-${file.size}-${idx}`} className="ai-evidence-item">
                    <span>
                      <strong>{file.name}</strong> ({Math.max(1, Math.round(file.size / 1024))} KB)
                    </span>
                    <button
                      type="button"
                      className="ai-link-btn"
                      aria-label={`Remove ${file.name}`}
                      onClick={() => {
                        const next = evidenceFiles.filter((_, i) => i !== idx)
                        setEvidenceFiles(next)
                        setImageError(null)
                        if (next.length === 0) {
                          setImageAnalysis(null)
                          return
                        }
                        setAnalyzingImages(true)
                        void analyzeIntakeImages(
                          token,
                          next,
                          form.text.trim() || form.title.trim() || undefined,
                        )
                          .then((res) => setImageAnalysis(res))
                          .catch(() => undefined)
                          .finally(() => setAnalyzingImages(false))
                      }}
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {analyzingImages && <p className="ai-meta">Analyzing uploaded photos…</p>}

            {imageAnalysis && (
              <div className="ai-image-analysis">
                {imageAnalysis.items.map((item) => (
                  <div key={`${item.filename}-${item.size_bytes}`} className="ai-image-card">
                    <div className="ai-image-card-head">
                      <strong>{item.filename}</strong>
                      <span
                        className={`ai-risk-badge ai-risk-${item.provenance_risk.toLowerCase()}`}
                      >
                        {item.authenticity_status.replace(/_/g, ' ')} · {item.provenance_risk} RISK
                      </span>
                    </div>
                    <p className="ai-meta">{item.visual_summary}</p>
                    {item.detected_issue_tags.length > 0 && (
                      <p className="ai-meta">
                        Detected tags: {item.detected_issue_tags.join(', ')}
                      </p>
                    )}
                    {item.provenance_signals.length > 0 && (
                      <p className="ai-meta">Signals: {item.provenance_signals.join(' · ')}</p>
                    )}
                  </div>
                ))}
                <p className="ai-dept-hint">{imageAnalysis.advisory_note}</p>
              </div>
            )}
          </section>

          {/* Continue Button #1 */}
          <div className="ai-step-footer">
            <span className="ai-meta">
              {saved ? `Draft saved at ${saved}` : 'Draft auto-saves locally'}
            </span>
            <button
              type="button"
              className="ai-go"
              disabled={busy || recording}
              onClick={handleStep1Continue}
            >
              {busy ? 'Working…' : t.next}
            </button>
          </div>
        </div>
      )}

      {/* ==================== STEP 2 ==================== */}
      {step === 2 && (
        <div className="ai-step-card">
          <section className="ai-subcard">
            <div className="ai-card-head">
              <div>
                <h2>{t.where}</h2>
                <p className="ai-meta">
                  Pin the exact spot on the map, drag the pin to your gate, or use device GPS.
                </p>
              </div>
              <button type="button" className="ai-go" disabled={locating} onClick={useMyLocation}>
                {locating ? 'Finding your location…' : 'Use My Location'}
              </button>
            </div>

            <div className="ai-map-wrap">
              <div ref={mapEl} className="ai-map" />
              {stage && (
                <span className="ai-stage-badge" role="status">
                  {stage}
                </span>
              )}
            </div>

            {/* Directly BELOW the map: fetched exact address summary card */}
            {found && (
              <div className="loc-detected-card" role="region" aria-label="Detected location">
                <div className="loc-detected-head">
                  <strong>Detected location</strong>
                  {form.pin && <span className="ai-meta">Pin: {form.pin}</span>}
                </div>
                <p className="loc-detected-full">{found}</p>
                <div className="loc-detected-grid">
                  <span>
                    <em>Area / Locality:</em> {form.locality || 'Not found — enter below'}
                  </span>
                  <span>
                    <em>Street / Road:</em> {form.addr.street || 'Not found — enter below'}
                  </span>
                  <span>
                    <em>Block / Sector:</em> {form.addr.block || 'Optional'}
                  </span>
                  <span>
                    <em>City / Village:</em> {form.addr.city || 'Not found — enter below'}
                  </span>
                  <span>
                    <em>Taluka:</em> {form.taluka || 'Not found — enter below'}
                  </span>
                  <span>
                    <em>District:</em> {form.addr.district || 'Not found — enter below'}
                  </span>
                </div>
                <button
                  type="button"
                  className={`ai-go ${locationAccepted ? 'is-accepted' : ''}`}
                  onClick={() => {
                    setLocationAccepted(true)
                    setMsg('Location accepted! Complete any missing fields below.')
                    detailsRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
                    window.setTimeout(() => setLocationAccepted(false), 1800)
                  }}
                >
                  {locationAccepted ? '✓ Location Selected' : 'Continue with This Location'}
                </button>
              </div>
            )}
          </section>

          <section className="ai-subcard">
            <h2>Enter Address Manually</h2>
            <p className="ai-meta">
              Fields marked * help route your complaint to the exact ward team.
            </p>
            <div className="ai-form-grid">
              {ADDRESS_FIELDS.map(({ key: fieldKey, label, placeholder, required }) => (
                <label key={fieldKey}>
                  {label} {required ? '*' : ''}
                  <input
                    ref={(el) => {
                      if (fieldKey === 'street') fieldRefs.current.street = el
                    }}
                    className={errors[fieldKey] ? 'is-error' : ''}
                    value={form.addr[fieldKey] ?? ''}
                    placeholder={placeholder}
                    onChange={(e) => setAddr(fieldKey, e.target.value)}
                  />
                  {errors[fieldKey] && (
                    <span className="ai-field-error" role="alert">
                      {errors[fieldKey]}
                    </span>
                  )}
                </label>
              ))}
              <label>
                Area or locality *
                <input
                  ref={(el) => {
                    fieldRefs.current.locality = el
                  }}
                  className={errors.locality ? 'is-error' : ''}
                  value={form.locality}
                  placeholder="e.g. Anand Nagar / Nanded City Phase 1"
                  onChange={(e) => {
                    clearError('locality')
                    set({ locality: e.target.value })
                  }}
                />
                {errors.locality && (
                  <span className="ai-field-error" role="alert">
                    {errors.locality}
                  </span>
                )}
              </label>
              <label>
                Taluka or tehsil *
                <input
                  ref={(el) => {
                    fieldRefs.current.taluka = el
                  }}
                  className={errors.taluka ? 'is-error' : ''}
                  value={form.taluka}
                  placeholder="e.g. Nanded / Haveli"
                  onChange={(e) => {
                    clearError('taluka')
                    set({ taluka: e.target.value })
                  }}
                />
                {errors.taluka && (
                  <span className="ai-field-error" role="alert">
                    {errors.taluka}
                  </span>
                )}
              </label>
              <label className="ai-span-full">
                Landmark
                <input
                  value={form.landmark}
                  placeholder="e.g. Opposite water tank, near gate 3 or medical store"
                  onChange={(e) => set({ landmark: e.target.value })}
                />
              </label>
            </div>
          </section>

          <section className="ai-subcard" ref={detailsRef}>
            <h2>{t.more}</h2>
            <p className="ai-meta">
              These common details help municipal officers assess priority and dispatch the right crew.
            </p>
            <div className="ai-questions-grid">
              {Object.entries(QUESTIONS).map(([k, { label, options }]) => (
                <fieldset key={k} className="ai-fieldset">
                  <legend>{label}</legend>
                  <div className="ai-chip-row">
                    {options.map((o) => (
                      <button
                        key={o}
                        type="button"
                        className="db-tab"
                        aria-pressed={form.answers[k] === o}
                        onClick={() => set({ answers: { ...form.answers, [k]: o } })}
                      >
                        {o}
                      </button>
                    ))}
                  </div>
                </fieldset>
              ))}
            </div>

            <label style={{ marginTop: '1rem' }}>
              Additional context for the officer (optional)
              <textarea
                rows={2}
                placeholder="e.g. Pole number, water timing, alternate contact landmark"
                value={form.notes}
                onChange={(e) => set({ notes: e.target.value })}
              />
            </label>
          </section>

          {/* Continue Button #2 */}
          <div className="ai-step-footer">
            <button type="button" className="db-tab" onClick={() => goToStep(1)}>
              ← Back
            </button>
            <button type="button" className="ai-go" onClick={handleStep2Continue}>
              {t.next}
            </button>
          </div>
        </div>
      )}

      {/* ==================== STEP 3: CHECK & SUBMIT ==================== */}
      {step === 3 && (
        <div className="ai-step-card">
          <div className="ai-review-head">
            <h2>{t.check}</h2>
            <p className="ai-meta">
              Review every detail below before submitting. An officer will review your complaint and
              you can follow its status under Track.
            </p>
          </div>

          <div className="ai-review-grid">
            <div className="ai-review-box">
              <div className="ai-review-box-head">
                <strong>Issue Summary</strong>
                <button type="button" className="ai-link-btn" onClick={() => goToStep(1)}>
                  Edit
                </button>
              </div>
              <dl className="ai-dl">
                <dt>Title</dt>
                <dd>{form.title || '—'}</dd>
                <dt>Category</dt>
                <dd>{cat ? `${cat.category}: ${cat.subcategory}` : 'Not selected'}</dd>
                {form.customCategory.trim() && (
                  <>
                    <dt>Custom type</dt>
                    <dd>{form.customCategory}</dd>
                  </>
                )}
                <dt>Department</dt>
                <dd>{cat?.responsible_department ?? 'To be assigned'}</dd>
                <dt>Description</dt>
                <dd className="ai-pre">{form.text.trim()}</dd>
                <dt>Evidence photos</dt>
                <dd>
                  {evidenceFiles.length > 0
                    ? `${evidenceFiles.length} photo${evidenceFiles.length > 1 ? 's' : ''} attached`
                    : 'None'}
                </dd>
                {(form.quickTags.length > 0 || form.customFlag.trim()) && (
                  <>
                    <dt>Flags & note</dt>
                    <dd>
                      {[...form.quickTags, form.customFlag.trim()].filter(Boolean).join(', ')}
                    </dd>
                  </>
                )}
              </dl>
            </div>

            <div className="ai-review-box">
              <div className="ai-review-box-head">
                <strong>Location</strong>
                <button type="button" className="ai-link-btn" onClick={() => goToStep(2)}>
                  Edit
                </button>
              </div>
              <dl className="ai-dl">
                <dt>Area / Locality</dt>
                <dd>{form.locality || '—'}</dd>
                <dt>Street / Road</dt>
                <dd>{form.addr.street || '—'}</dd>
                <dt>Block / Sector</dt>
                <dd>{form.addr.block || '—'}</dd>
                <dt>City / Taluka</dt>
                <dd>{[form.addr.city, form.taluka].filter(Boolean).join(', ') || '—'}</dd>
                <dt>District / State</dt>
                <dd>
                  {[form.addr.district, form.addr.state, form.addr.pin].filter(Boolean).join(', ') ||
                    '—'}
                </dd>
                <dt>Landmark</dt>
                <dd>{form.landmark || '—'}</dd>
                {form.pin && (
                  <>
                    <dt>Map Coordinates</dt>
                    <dd>{form.pin}</dd>
                  </>
                )}
              </dl>
            </div>
          </div>

          <div className="ai-review-box">
            <div className="ai-review-box-head">
              <strong>Civic Details</strong>
              <button type="button" className="ai-link-btn" onClick={() => goToStep(2)}>
                Edit
              </button>
            </div>
            <div className="ai-answers-summary">
              {Object.entries(QUESTIONS).map(([k, q]) =>
                form.answers[k] ? (
                  <div key={k} className="ai-answer-chip">
                    <span>{q.label}</span>
                    <strong>{form.answers[k]}</strong>
                  </div>
                ) : null,
              )}
              {Object.values(form.answers).every((v) => !v) && (
                <p className="ai-meta">No optional details selected.</p>
              )}
            </div>
          </div>

          {!ready && (
            <p className="ai-warn">
              Before submitting, ensure a Category, Short title (5+ chars), Area/Locality, Taluka,
              and the confirmation checkbox are completed.
            </p>
          )}

          <label className="ai-check">
            <input
              type="checkbox"
              checked={agreed}
              onChange={(e) => setAgreed(e.target.checked)}
            />
            I confirm these details are accurate and do not include sensitive personal documents.
          </label>

          {msg && (
            <p className="ai-note" role="alert" style={{ marginBottom: '0.75rem' }}>
              {msg} {saved && `Draft saved at ${saved}.`}
            </p>
          )}

          {/* Final Confirm & Submit Button */}
          <div className="ai-step-footer">
            <button type="button" className="db-tab" onClick={() => goToStep(2)}>
              ← Back
            </button>
            <button type="button" className="ai-go" disabled={!ready || busy} onClick={submit}>
              {busy ? 'Submitting…' : t.send}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}