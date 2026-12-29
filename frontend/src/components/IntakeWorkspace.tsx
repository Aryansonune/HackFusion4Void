import { useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import '../i18n/index.ts'
import {
  ApiClientError,
  appendTextIntakeTurn,
  confirmIntakeDraft,
  createTextIntakeDraft,
  fetchCategories,
  fetchIntakeDraft,
  fetchSupportedLanguages,
  patchIntakeDraft,
  uploadVoiceIntake,
} from '../api/intakeClient.ts'
import { CitizenCommunicationsSection } from './CitizenCommunicationsSection.tsx'
import {
  classifySubmissionError,
  clearLocalDraft,
  isLikelyNetworkError,
  listPendingSubmissions,
  loadLocalDraft,
  putPendingSubmission,
  removePendingSubmission,
  saveLocalDraft,
  type OfflineDraftSnapshot,
  type PendingSubmissionItem,
} from '../lib/offlineOutbox.ts'
import type {
  CategoryOption,
  ConfirmedLanguageCode,
  IntakeConfirmSubmitResponse,
  IntakeDraft,
  LanguageCapabilityItem,
} from '../types/intake.ts'

const DEFAULT_LANGUAGES: LanguageCapabilityItem[] = [
  { language_code: 'mr', language_name: 'Marathi', native_label: 'मराठी (Marathi)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: '' },
  { language_code: 'hi', language_name: 'Hindi', native_label: 'हिन्दी (Hindi)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: '' },
  { language_code: 'en', language_name: 'English', native_label: 'English', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: '' },
  { language_code: 'kn', language_name: 'Kannada', native_label: 'ಕನ್ನಡ (Kannada)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: '' },
  { language_code: 'te', language_name: 'Telugu', native_label: 'తెలుగు (Telugu)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: '' },
  { language_code: 'bho', language_name: 'Bhojpuri', native_label: 'भोजपुरी (Bhojpuri)', text_understanding_supported: true, speech_recognition_status: 'UNSUPPORTED', notes: 'Bhojpuri ASR is unsupported; text input and transcript editing supported.' },
  { language_code: 'gu', language_name: 'Gujarati', native_label: 'ગુજરાતી (Gujarati)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: '' },
  { language_code: 'bn', language_name: 'Bengali', native_label: 'বাংলা (Bengali)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: '' },
  { language_code: 'ta', language_name: 'Tamil', native_label: 'தமிழ் (Tamil)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: '' },
  { language_code: 'fr', language_name: 'French', native_label: 'Français (French)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: '' },
]

interface IntakeWorkspaceProps {
  token: string
  userEmail: string
  onSignOut: () => void
}

function makeIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `ui-${crypto.randomUUID()}`
  }
  return `ui-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

export function IntakeWorkspace({ token, userEmail, onSignOut }: IntakeWorkspaceProps) {
  const { t } = useTranslation(['grievance', 'common'])
  const [languages, setLanguages] = useState<LanguageCapabilityItem[]>(DEFAULT_LANGUAGES)
  const [categories, setCategories] = useState<CategoryOption[]>([])
  const [preferredLanguage, setPreferredLanguage] = useState<string>('')
  const [messageInput, setMessageInput] = useState('')
  const [draft, setDraft] = useState<IntakeDraft | null>(null)
  const [receipt, setReceipt] = useState<IntakeConfirmSubmitResponse | null>(null)
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() => makeIdempotencyKey())

  // Editable review form fields synced from current draft
  const [editCategoryId, setEditCategoryId] = useState<string>('')
  const [editTitle, setEditTitle] = useState<string>('')
  const [editDescription, setEditDescription] = useState<string>('')
  const [editTranscript, setEditTranscript] = useState<string>('')
  const [editConfirmedLang, setEditConfirmedLang] = useState<ConfirmedLanguageCode | ''>('')
  const [editTaluka, setEditTaluka] = useState<string>('')
  const [editLocality, setEditLocality] = useState<string>('')
  const [editDistrict, setEditDistrict] = useState<string>('')
  const [editState, setEditState] = useState<string>('')
  const [explicitConfirmChecked, setExplicitConfirmChecked] = useState(false)

  // Async processing & voice recording states
  const [processingLabel, setProcessingLabel] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [statusNotice, setStatusNotice] = useState<string | null>(null)
  const [isRecording, setIsRecording] = useState(false)
  const [recordingSeconds, setRecordingSeconds] = useState(0)

  // Offline draft recovery & pending submission outbox (Phase 2 & 3)
  const [isOnline, setIsOnline] = useState<boolean>(
    () => (typeof navigator !== 'undefined' ? navigator.onLine !== false : true),
  )
  const [recoverableDraft, setRecoverableDraft] = useState<OfflineDraftSnapshot | null>(null)
  const [pendingOutbox, setPendingOutbox] = useState<PendingSubmissionItem[]>([])
  const [retryingKey, setRetryingKey] = useState<string | null>(null)

  const mediaRecorderRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const timerRef = useRef<number | null>(null)
  const recSecondsRef = useRef<number>(0)
  const submitInFlightRef = useRef<boolean>(false)
  const retryingRef = useRef<boolean>(false)

  useEffect(() => {
    let active = true
    async function loadReferenceData() {
      try {
        const [langsRes, catsRes] = await Promise.all([
          fetchSupportedLanguages(token),
          fetchCategories(token),
        ])
        if (!active) return
        if (langsRes.items.length > 0) {
          setLanguages(langsRes.items)
        }
        setCategories(catsRes)
      } catch (err) {
        if (!active) return
        if (err instanceof ApiClientError && err.status === 401) {
          onSignOut()
          return
        }
        setErrorMsg(err instanceof Error ? err.message : 'Failed to load catalog metadata.')
      }
    }
    void loadReferenceData()
    return () => {
      active = false
    }
  }, [token, onSignOut])

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearInterval(timerRef.current)
      }
      streamRef.current?.getTracks().forEach((track) => track.stop())
    }
  }, [])

  // Load saved offline draft & pending submissions for this citizen on mount
  useEffect(() => {
    let active = true
    async function hydrateOfflineState() {
      const [saved, outbox] = await Promise.all([
        loadLocalDraft(userEmail),
        listPendingSubmissions(userEmail),
      ])
      if (!active) return
      if (saved && (saved.messageInput || saved.title || saved.description || saved.draftId)) {
        setRecoverableDraft(saved)
      }
      setPendingOutbox(outbox.filter((item) => item.status !== 'SYNCED'))
    }
    void hydrateOfflineState()
    return () => {
      active = false
    }
  }, [userEmail])

  // Debounced auto-save of unfinished draft to IndexedDB
  useEffect(() => {
    if (receipt || (!messageInput.trim() && !editTitle.trim() && !editDescription.trim() && !draft)) {
      return
    }
    const timer = window.setTimeout(() => {
      void saveLocalDraft({
        userKey: userEmail,
        draftId: draft?.draft_id ?? null,
        messageInput,
        categoryId: editCategoryId,
        title: editTitle,
        description: editDescription,
        transcript: editTranscript,
        confirmedLanguage: editConfirmedLang,
        taluka: editTaluka,
        locality: editLocality,
        district: editDistrict,
        stateName: editState,
        idempotencyKey,
        savedAt: new Date().toISOString(),
      })
    }, 500)
    return () => window.clearTimeout(timer)
  }, [
    userEmail, draft, receipt, messageInput, editCategoryId, editTitle, editDescription,
    editTranscript, editConfirmedLang, editTaluka, editLocality, editDistrict, editState, idempotencyKey,
  ])

  async function retryPendingItem(item: PendingSubmissionItem) {
    if (retryingRef.current) return
    retryingRef.current = true
    setRetryingKey(item.idempotencyKey)
    setErrorMsg(null)
    try {
      await putPendingSubmission({
        ...item,
        status: 'SYNCING',
        attempts: item.attempts + 1,
        updatedAt: new Date().toISOString(),
      })
      const confirmed = await confirmIntakeDraft(token, item.draftId, item.idempotencyKey)
      await removePendingSubmission(item.idempotencyKey)
      await clearLocalDraft(userEmail)
      setPendingOutbox((prev) => prev.filter((p) => p.idempotencyKey !== item.idempotencyKey))
      syncDraftToForm(confirmed.draft)
      setReceipt(confirmed)
      setStatusNotice(
        confirmed.is_idempotent_replay
          ? `Already received! Returning existing grievance ${confirmed.grievance.grievance_id} (no duplicate created).`
          : `Pending submission synced! Grievance ID: ${confirmed.grievance.grievance_id}.`,
      )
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
      setErrorMsg(classified.message)
      if (classified.status === 'AUTH_REQUIRED') {
        setStatusNotice('Your pending submission is safely saved. Please sign in again and retry.')
      }
    } finally {
      retryingRef.current = false
      setRetryingKey(null)
    }
  }

  // Track online/offline status & auto-retry only retryable pending submissions on reconnect
  useEffect(() => {
    const onOnline = () => {
      setIsOnline(true)
      setStatusNotice('Back online! Checking pending submissions...')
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
      setStatusNotice('You are offline. Drafts and submissions stay safely saved on this device.')
    }
    window.addEventListener('online', onOnline)
    window.addEventListener('offline', onOffline)
    return () => {
      window.removeEventListener('online', onOnline)
      window.removeEventListener('offline', onOffline)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userEmail, token])

  async function handleResumeLocalDraft() {
    if (!recoverableDraft) return
    const snapshot = recoverableDraft
    const preservedKey = snapshot.idempotencyKey || makeIdempotencyKey()
    setErrorMsg(null)
    setProcessingLabel(snapshot.draftId ? 'Restoring your saved draft...' : null)

    try {
      if (snapshot.draftId) {
        const serverDraft = await fetchIntakeDraft(token, snapshot.draftId)
        syncDraftToForm(serverDraft, { preserveIdempotencyKey: true })
        setIdempotencyKey(preservedKey)
        // Overlay any unsaved local edits made before refresh
        if (snapshot.messageInput) setMessageInput(snapshot.messageInput)
        if (snapshot.categoryId) setEditCategoryId(snapshot.categoryId)
        if (snapshot.title) setEditTitle(snapshot.title)
        if (snapshot.description) setEditDescription(snapshot.description)
        if (snapshot.transcript) setEditTranscript(snapshot.transcript)
        if (snapshot.confirmedLanguage) {
          setEditConfirmedLang(snapshot.confirmedLanguage as ConfirmedLanguageCode)
        }
        if (snapshot.taluka) setEditTaluka(snapshot.taluka)
        if (snapshot.locality) setEditLocality(snapshot.locality)
        if (snapshot.district) setEditDistrict(snapshot.district)
        if (snapshot.stateName) setEditState(snapshot.stateName)
        setRecoverableDraft(null)
        setStatusNotice(`Resumed your existing draft (${serverDraft.draft_id}).`)
        return
      }
      // Purely local unsent text (no server draft created yet)
      setMessageInput(snapshot.messageInput)
      setEditCategoryId(snapshot.categoryId)
      setEditTitle(snapshot.title)
      setEditDescription(snapshot.description)
      setEditTranscript(snapshot.transcript)
      setEditConfirmedLang((snapshot.confirmedLanguage as ConfirmedLanguageCode | '') || '')
      setEditTaluka(snapshot.taluka)
      setEditLocality(snapshot.locality)
      setEditDistrict(snapshot.district)
      setEditState(snapshot.stateName)
      setIdempotencyKey(preservedKey)
      setRecoverableDraft(null)
      setStatusNotice('Resumed your unfinished draft from this device.')
    } catch (err) {
      if (err instanceof ApiClientError && (err.status === 404 || err.status === 409)) {
        await clearLocalDraft(userEmail)
        setRecoverableDraft(null)
        setErrorMsg('Saved draft is no longer active on the server. You can start a new draft.')
      } else if (isLikelyNetworkError(err)) {
        // Keep recoverableDraft & original draftId intact so we never create a duplicate draft offline
        setMessageInput(snapshot.messageInput)
        setEditCategoryId(snapshot.categoryId)
        setEditTitle(snapshot.title)
        setEditDescription(snapshot.description)
        setEditTranscript(snapshot.transcript)
        setEditConfirmedLang((snapshot.confirmedLanguage as ConfirmedLanguageCode | '') || '')
        setEditTaluka(snapshot.taluka)
        setEditLocality(snapshot.locality)
        setEditDistrict(snapshot.district)
        setEditState(snapshot.stateName)
        setIdempotencyKey(preservedKey)
        setErrorMsg(
          `Offline: kept original draft (${snapshot.draftId}) pending. Reconnect and click Resume Saved Draft to reload the server review form.`,
        )
      } else {
        setErrorMsg(err instanceof Error ? err.message : 'Unable to resume saved draft.')
      }
    } finally {
      setProcessingLabel(null)
    }
  }

  function handleDiscardLocalDraft() {
    void clearLocalDraft(userEmail)
    setRecoverableDraft(null)
  }

  function resolveInitialConfirmedLanguage(targetDraft: IntakeDraft): ConfirmedLanguageCode | '' {
    return (
      targetDraft.citizen_confirmed_language ??
      (targetDraft.detected_language !== 'uncertain'
        ? (targetDraft.detected_language as ConfirmedLanguageCode)
        : '')
    )
  }

  function normalizeOptionalText(value: string | null | undefined): string | null {
    const trimmed = (value ?? '').trim()
    return trimmed.length > 0 ? trimmed : null
  }

  function buildDraftPatchPayload() {
    return {
      candidate_category_id: normalizeOptionalText(editCategoryId),
      title: normalizeOptionalText(editTitle),
      complaint_text: normalizeOptionalText(editDescription),
      transcript_text: normalizeOptionalText(editTranscript),
      citizen_confirmed_language: editConfirmedLang || null,
      broad_location_taluka: normalizeOptionalText(editTaluka),
      broad_location_locality: normalizeOptionalText(editLocality),
      location_district: normalizeOptionalText(editDistrict),
      location_state: normalizeOptionalText(editState),
    }
  }

  function hasUnsavedDraftEdits(targetDraft: IntakeDraft): boolean {
    const patch = buildDraftPatchPayload()
    const expectedLang = normalizeOptionalText(resolveInitialConfirmedLanguage(targetDraft))
    return (
      patch.candidate_category_id !== normalizeOptionalText(targetDraft.candidate_category_id) ||
      patch.title !== normalizeOptionalText(targetDraft.title) ||
      patch.complaint_text !== normalizeOptionalText(targetDraft.complaint_text) ||
      patch.transcript_text !== normalizeOptionalText(targetDraft.transcript_text) ||
      (patch.citizen_confirmed_language ?? null) !== expectedLang ||
      patch.broad_location_taluka !== normalizeOptionalText(targetDraft.broad_location_taluka) ||
      patch.broad_location_locality !== normalizeOptionalText(targetDraft.broad_location_locality) ||
      patch.location_district !== normalizeOptionalText(targetDraft.location_district) ||
      patch.location_state !== normalizeOptionalText(targetDraft.location_state)
    )
  }

  function syncDraftToForm(
    nextDraft: IntakeDraft,
    options?: { preserveConfirmation?: boolean; preserveIdempotencyKey?: boolean },
  ) {
    setDraft(nextDraft)
    setReceipt(null)
    if (!options?.preserveConfirmation) {
      setExplicitConfirmChecked(false)
    }
    if (!options?.preserveIdempotencyKey) {
      setIdempotencyKey(makeIdempotencyKey())
    }
    setEditCategoryId(nextDraft.candidate_category_id ?? '')
    setEditTitle(nextDraft.title ?? '')
    setEditDescription(nextDraft.complaint_text ?? '')
    setEditTranscript(nextDraft.transcript_text ?? '')
    setEditConfirmedLang(resolveInitialConfirmedLanguage(nextDraft))
    setEditTaluka(nextDraft.broad_location_taluka ?? '')
    setEditLocality(nextDraft.broad_location_locality ?? '')
    setEditDistrict(nextDraft.location_district ?? '')
    setEditState(nextDraft.location_state ?? '')
  }

  const selectedLanguageCapability = useMemo(
    () => languages.find((item) => item.language_code === preferredLanguage) ?? null,
    [languages, preferredLanguage],
  )

  async function handleTextSubmit(event: FormEvent) {
    event.preventDefault()
    const trimmed = messageInput.trim()
    if (!trimmed) {
      setErrorMsg('Please describe your complaint before sending.')
      return
    }
    setErrorMsg(null)
    setStatusNotice(null)
    setProcessingLabel(draft ? 'Analyzing follow-up response...' : 'Analyzing complaint text...')
    try {
      const updated = draft
        ? await appendTextIntakeTurn(token, draft.draft_id, trimmed, preferredLanguage || undefined)
        : await createTextIntakeDraft(token, trimmed, preferredLanguage || undefined)
      syncDraftToForm(updated)
      setMessageInput('')
      setStatusNotice('Draft updated. Please review all extracted details carefully before confirming.')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Text intake failed.')
    } finally {
      setProcessingLabel(null)
    }
  }

  async function processAudioBlob(blob: Blob, filename: string, durationSec: number | null) {
    setErrorMsg(null)
    setStatusNotice(null)
    setProcessingLabel('Transcribing voice recording and extracting draft...')
    try {
      const updated = await uploadVoiceIntake(token, blob, filename, {
        draftId: draft?.draft_id ?? null,
        languageHint: preferredLanguage || null,
        durationSeconds: durationSec,
      })
      syncDraftToForm(updated)
      setStatusNotice('Voice transcribed into draft. Verify the transcript text and confirm before submitting.')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Voice transcription failed.')
    } finally {
      setProcessingLabel(null)
    }
  }

  async function handleStartRecording() {
    setErrorMsg(null)
    setStatusNotice(null)
    if (
      typeof navigator === 'undefined' ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getUserMedia !== 'function' ||
      typeof MediaRecorder === 'undefined'
    ) {
      setErrorMsg(
        'Microphone recording is unavailable in this browser. Please upload an audio recording file instead.',
      )
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      streamRef.current = stream
      chunksRef.current = []
      const mimeCandidate = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : ''
      const recorder = mimeCandidate
        ? new MediaRecorder(stream, { mimeType: mimeCandidate })
        : new MediaRecorder(stream)
      mediaRecorderRef.current = recorder

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          chunksRef.current.push(ev.data)
        }
      }
      recorder.onstop = () => {
        if (timerRef.current !== null) {
          window.clearInterval(timerRef.current)
          timerRef.current = null
        }
        const elapsed = recSecondsRef.current
        stream.getTracks().forEach((track) => track.stop())
        streamRef.current = null
        const outType = recorder.mimeType || 'audio/webm'
        const ext = outType.includes('ogg') ? 'ogg' : outType.includes('wav') ? 'wav' : 'webm'
        const combined = new Blob(chunksRef.current, { type: outType })
        chunksRef.current = []
        void processAudioBlob(combined, `recording.${ext}`, Math.max(1, elapsed))
      }

      recSecondsRef.current = 0
      setRecordingSeconds(0)
      setIsRecording(true)
      recorder.start()
      timerRef.current = window.setInterval(() => {
        recSecondsRef.current += 1
        setRecordingSeconds(recSecondsRef.current)
      }, 1000)
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? `Microphone access failed: ${err.message}` : 'Unable to start recording.',
      )
      setIsRecording(false)
    }
  }

  function handleStopRecording() {
    setIsRecording(false)
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop()
    }
  }

  function handleAudioFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    void processAudioBlob(file, file.name, null)
  }

  async function handleSaveEdits(event: FormEvent) {
    event.preventDefault()
    if (!draft || submitInFlightRef.current) return
    submitInFlightRef.current = true
    setErrorMsg(null)
    setStatusNotice(null)
    setProcessingLabel('Saving your draft edits...')
    try {
      const updated = await patchIntakeDraft(token, draft.draft_id, buildDraftPatchPayload())
      syncDraftToForm(updated)
      setStatusNotice('Draft changes saved cleanly.')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to save draft edits.')
    } finally {
      submitInFlightRef.current = false
      setProcessingLabel(null)
    }
  }

  async function handleConfirmSubmission() {
    if (!draft || submitInFlightRef.current || isSubmitting) return
    if (!explicitConfirmChecked) {
      setErrorMsg('You must check the explicit confirmation box before submitting.')
      return
    }

    submitInFlightRef.current = true
    setErrorMsg(null)
    setStatusNotice(null)
    setIsSubmitting(true)

    const confirmKey = idempotencyKey
    let activeDraft = draft

    try {
      if (hasUnsavedDraftEdits(draft)) {
        setProcessingLabel('Saving your draft edits before submitting...')
        try {
          activeDraft = await patchIntakeDraft(token, draft.draft_id, buildDraftPatchPayload())
          syncDraftToForm(activeDraft, {
            preserveConfirmation: true,
            preserveIdempotencyKey: true,
          })
        } catch (err) {
          setErrorMsg(
            err instanceof Error ? err.message : 'Unable to save draft edits before submission.',
          )
          return
        }
      }

      const nowIso = new Date().toISOString()
      const queued: PendingSubmissionItem = {
        idempotencyKey: confirmKey,
        userKey: userEmail,
        draftId: activeDraft.draft_id,
        title: editTitle || activeDraft.title || 'Pending citizen grievance',
        categoryId: editCategoryId || activeDraft.candidate_category_id || '',
        taluka: editTaluka || activeDraft.broad_location_taluka || '',
        locality: editLocality || activeDraft.broad_location_locality || '',
        status: 'SYNCING',
        attempts: 1,
        lastError: null,
        serverGrievanceId: null,
        isIdempotentReplay: false,
        createdAt: nowIso,
        updatedAt: nowIso,
      }
      // Persist outbox entry BEFORE sending the network request so mid-flight drops keep the exact key
      await putPendingSubmission(queued)
      setPendingOutbox((prev) => [queued, ...prev.filter((p) => p.idempotencyKey !== confirmKey)])

      setProcessingLabel('Submitting confirmed grievance through Phase 3 workflow...')
      try {
        const confirmed = await confirmIntakeDraft(token, activeDraft.draft_id, confirmKey)
        await removePendingSubmission(confirmKey)
        await clearLocalDraft(userEmail)
        setPendingOutbox((prev) => prev.filter((p) => p.idempotencyKey !== confirmKey))
        syncDraftToForm(confirmed.draft)
        setReceipt(confirmed)
        setStatusNotice(
          confirmed.is_idempotent_replay
            ? 'Idempotent replay confirmed: existing grievance returned without duplication.'
            : 'Grievance officially confirmed and submitted.',
        )
      } catch (err) {
        const classified = classifySubmissionError(err)
        const updated: PendingSubmissionItem = {
          ...queued,
          status: classified.status,
          lastError: classified.message,
          updatedAt: new Date().toISOString(),
        }
        await putPendingSubmission(updated)
        setPendingOutbox((prev) => [updated, ...prev.filter((p) => p.idempotencyKey !== confirmKey)])
        if (classified.status === 'PENDING_SYNC') {
          setStatusNotice(classified.message)
          setErrorMsg(null)
        } else {
          setErrorMsg(classified.message)
        }
      }
    } finally {
      submitInFlightRef.current = false
      setIsSubmitting(false)
      setProcessingLabel(null)
    }
  }

  function handleStartNewDraft() {
    setDraft(null)
    setReceipt(null)
    setMessageInput('')
    setErrorMsg(null)
    setStatusNotice(null)
    setExplicitConfirmChecked(false)
    setIdempotencyKey(makeIdempotencyKey())
  }

  const isConfirmed = draft?.status === 'CONFIRMED_SUBMITTED'

  return (
    <div className="workspace">
      <header className="topbar">
        <div>
          <h1>{t('grievance:conversationalTitle')}</h1>
          <p className="muted">
            Signed in as <strong>{userEmail}</strong> — Text & Voice intake in 10 languages with review before submission
          </p>
        </div>
        <div className="topbar-actions">
          {draft && (
            <button type="button" className="btn secondary" onClick={handleStartNewDraft}>
              Start New Draft
            </button>
          )}
          <button type="button" className="btn secondary" onClick={onSignOut}>
            Sign Out
          </button>
        </div>
      </header>

      {!isOnline && (
        <div className="alert error" role="alert">
          Offline mode — drafts are auto-saved on this device and submissions stay pending until you reconnect.
        </div>
      )}
      {recoverableDraft && !draft && !receipt && (
        <div className="alert info" role="status" style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
          <span>
            Unfinished report saved locally ({recoverableDraft.title || recoverableDraft.messageInput.slice(0, 48) || 'Draft'}).
          </span>
          <span style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn primary" onClick={() => void handleResumeLocalDraft()}>
              Resume Saved Draft
            </button>
            <button type="button" className="btn secondary" onClick={handleDiscardLocalDraft}>
              Discard
            </button>
          </span>
        </div>
      )}
      {pendingOutbox.length > 0 && (
        <div className="alert info" role="status" style={{ display: 'grid', gap: 8 }}>
          <strong>Pending Offline Submissions ({pendingOutbox.length}) — Zero duplicates guaranteed on retry:</strong>
          {pendingOutbox.map((item) => (
            <div key={item.idempotencyKey} style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
              <span>
                <strong>{item.title}</strong> · Key: <code>{item.idempotencyKey.slice(0, 14)}…</code> · Status: <strong>{item.status}</strong> (attempts: {item.attempts})
                {item.lastError && <div style={{ fontSize: 12, color: '#991b1b', marginTop: 2 }}>{item.lastError}</div>}
              </span>
              <button
                type="button"
                className="btn primary"
                disabled={retryingKey === item.idempotencyKey}
                onClick={() => void retryPendingItem(item)}
              >
                {retryingKey === item.idempotencyKey ? 'Retrying...' : 'Retry Now'}
              </button>
            </div>
          ))}
        </div>
      )}
      {errorMsg && (
        <div className="alert error" role="alert">
          {errorMsg}
        </div>
      )}
      {statusNotice && (
        <div className="alert success" role="status" aria-live="polite">
          {statusNotice}
        </div>
      )}
      {processingLabel && (
        <div className="alert info" role="status" aria-live="polite" aria-busy="true">
          {processingLabel}
        </div>
      )}

      <div className="intake-grid">
        <section className="card" aria-labelledby="composer-heading">
          <h2 id="composer-heading">
            {draft ? '1. Conversation & Voice / Text Follow-Up' : '1. Describe Your Complaint (Text or Voice)'}
          </h2>

          <label className="field">
            <span>Preferred Input Language (10 Languages)</span>
            <select
              aria-label="Preferred Input Language"
              value={preferredLanguage}
              onChange={(e) => setPreferredLanguage(e.target.value)}
              disabled={isConfirmed || processingLabel !== null}
            >
              <option value="">Auto-detect language</option>
              {languages.map((lang) => (
                <option key={lang.language_code} value={lang.language_code}>
                  {lang.native_label} [{lang.language_code}]
                </option>
              ))}
            </select>
          </label>

          {selectedLanguageCapability && (
            <div className="lang-capability-banner" role="note">
              <span>
                Text understanding: <strong>Supported</strong> · Speech recognition:{' '}
                <strong>{selectedLanguageCapability.speech_recognition_status}</strong>
              </span>
              {selectedLanguageCapability.notes && <small>{selectedLanguageCapability.notes}</small>}
            </div>
          )}

          <div className="voice-controls" aria-label="Voice input controls">
            <div className="voice-buttons">
              {!isRecording ? (
                <button
                  type="button"
                  className="btn secondary"
                  onClick={() => void handleStartRecording()}
                  disabled={isConfirmed || processingLabel !== null}
                >
                  Record Voice Complaint
                </button>
              ) : (
                <button
                  type="button"
                  className="btn danger"
                  onClick={handleStopRecording}
                >
                  Stop Recording ({recordingSeconds}s)
                </button>
              )}

              <label className="btn secondary file-btn">
                Upload Audio File
                <input
                  type="file"
                  accept="audio/*"
                  aria-label="Upload audio recording"
                  onChange={handleAudioFileChange}
                  disabled={isConfirmed || isRecording || processingLabel !== null}
                  hidden
                />
              </label>
            </div>
            <p className="muted small">
              Supports WAV, MP3, WebM, OGG, FLAC, M4A (max size & duration enforced by backend; audio is not permanently stored).
            </p>
          </div>

          <form className="stack" onSubmit={handleTextSubmit}>
            <label className="field">
              <span>{draft ? 'Reply / Additional Details' : 'Complaint Message'}</span>
              <textarea
                rows={4}
                value={messageInput}
                onChange={(e) => setMessageInput(e.target.value)}
                disabled={isConfirmed || processingLabel !== null}
                placeholder="Write naturally in Marathi, Hindi, English, Kannada, Telugu, Bhojpuri, Gujarati, Bengali, Tamil, French, or mixed language..."
              />
            </label>
            <button
              type="submit"
              className="btn primary"
              disabled={isConfirmed || processingLabel !== null}
            >
              {draft ? 'Send Follow-Up' : 'Analyze & Create Draft'}
            </button>
          </form>

          {draft && draft.turns.length > 0 && (
            <div className="conversation-thread" aria-label="Conversation history">
              <h3>{t('grievance:conversationTurns', { count: draft.turns.length })}</h3>
              <ul className="turn-list">
                {draft.turns.map((turn) => (
                  <li
                    key={turn.turn_id}
                    className={turn.role === 'CITIZEN' ? 'turn citizen' : 'turn assistant'}
                  >
                    <div className="turn-meta">
                      <strong>{turn.role === 'CITIZEN' ? 'You' : 'Intake Assistant'}</strong>
                      <span>{turn.input_modality}</span>
                      {turn.detected_language && <span>lang: {turn.detected_language}</span>}
                    </div>
                    <p>{turn.message_text}</p>
                    {turn.transcript_text && turn.input_modality === 'VOICE' && (
                      <p className="muted small">Transcript: {turn.transcript_text}</p>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>

        <section className="card" aria-labelledby="review-heading">
          <h2 id="review-heading">{t('grievance:reviewEditHeading')}</h2>

          {!draft ? (
            <p className="muted">
              Submit text or voice on the left to generate a structured grievance draft. Nothing is submitted to authorities until you inspect and explicitly confirm it.
            </p>
          ) : (
            <div className="stack">
              <div className="draft-badges">
                <span className="badge">Status: {draft.status}</span>
                <span className="badge">
                  Detected Language: {draft.detected_language}
                  {draft.language_confidence !== null
                    ? ` (${Math.round(draft.language_confidence * 100)}%)`
                    : ''}
                </span>
                {draft.suggested_urgency && (
                  <span className="badge advisory">
                    Advisory Urgency: {draft.suggested_urgency}
                  </span>
                )}
              </div>

              {draft.language_uncertainty_reason && (
                <div className="alert warning" role="note">
                  Language notice: {draft.language_uncertainty_reason}
                </div>
              )}

              {draft.uncertainties && draft.uncertainties.length > 0 && (
                <div className="alert warning" role="note">
                  <strong>Uncertainties to check:</strong>
                  <ul>
                    {draft.uncertainties.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}

              {draft.missing_details && draft.missing_details.length > 0 && (
                <div className="missing-box">
                  <strong>Missing details needed before confirmation:</strong>
                  <ul>
                    {draft.missing_details.map((detail) => (
                      <li key={detail}>{detail}</li>
                    ))}
                  </ul>
                </div>
              )}

              {draft.urgency_evidence && (
                <p className="muted small">
                  Advisory urgency evidence (non-binding; human/category policy remains authoritative):{' '}
                  {draft.urgency_evidence}
                </p>
              )}

              <form className="stack" onSubmit={handleSaveEdits}>
                {(draft.transcript_text !== null || editTranscript !== '') && (
                  <label className="field">
                    <span>Voice Transcript (Inspect & Correct)</span>
                    <textarea
                      rows={3}
                      value={editTranscript}
                      disabled={isConfirmed}
                      onChange={(e) => setEditTranscript(e.target.value)}
                    />
                  </label>
                )}

                <label className="field">
                  <span>Category *</span>
                  <select
                    aria-label="Draft Category"
                    value={editCategoryId}
                    disabled={isConfirmed}
                    onChange={(e) => setEditCategoryId(e.target.value)}
                  >
                    <option value="">-- Select grievance category --</option>
                    {categories.map((cat) => (
                      <option key={cat.category_id} value={cat.category_id}>
                        {cat.category_id} — {cat.category}: {cat.subcategory}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="field">
                  <span>Confirmed Complaint Language *</span>
                  <select
                    aria-label="Confirmed Complaint Language"
                    value={editConfirmedLang}
                    disabled={isConfirmed}
                    onChange={(e) =>
                      setEditConfirmedLang(e.target.value as ConfirmedLanguageCode | '')
                    }
                  >
                    <option value="">-- Confirm language --</option>
                    {languages.map((lang) => (
                      <option key={lang.language_code} value={lang.language_code}>
                        {lang.native_label}
                      </option>
                    ))}
                    <option value="mixed">Mixed / Code-switched (mixed)</option>
                  </select>
                </label>

                <label className="field">
                  <span>Grievance Title *</span>
                  <input
                    type="text"
                    value={editTitle}
                    disabled={isConfirmed}
                    minLength={5}
                    maxLength={200}
                    onChange={(e) => setEditTitle(e.target.value)}
                    placeholder="Concise title (min 5 chars)"
                  />
                </label>

                <label className="field">
                  <span>Complaint Description *</span>
                  <textarea
                    rows={4}
                    value={editDescription}
                    disabled={isConfirmed}
                    minLength={10}
                    maxLength={5000}
                    onChange={(e) => setEditDescription(e.target.value)}
                  />
                </label>

                <div className="two-col">
                  <label className="field">
                    <span>Taluka *</span>
                    <input
                      type="text"
                      value={editTaluka}
                      disabled={isConfirmed}
                      onChange={(e) => setEditTaluka(e.target.value)}
                    />
                  </label>
                  <label className="field">
                    <span>Village / Locality *</span>
                    <input
                      type="text"
                      value={editLocality}
                      disabled={isConfirmed}
                      onChange={(e) => setEditLocality(e.target.value)}
                    />
                  </label>
                </div>

                <div className="two-col">
                  <label className="field">
                    <span>District (optional)</span>
                    <input
                      type="text"
                      value={editDistrict}
                      disabled={isConfirmed}
                      onChange={(e) => setEditDistrict(e.target.value)}
                    />
                  </label>
                  <label className="field">
                    <span>State (optional)</span>
                    <input
                      type="text"
                      value={editState}
                      disabled={isConfirmed}
                      onChange={(e) => setEditState(e.target.value)}
                    />
                  </label>
                </div>

                {!isConfirmed && (
                  <button
                    type="submit"
                    className="btn secondary"
                    disabled={isSubmitting || processingLabel !== null}
                  >
                    Save Draft Changes
                  </button>
                )}
              </form>

              {!isConfirmed && (
                <div className="confirm-gate">
                  <label className="checkbox-row">
                    <input
                      type="checkbox"
                      checked={explicitConfirmChecked}
                      onChange={(e) => setExplicitConfirmChecked(e.target.checked)}
                    />
                    <span>
                      I have reviewed the category, text, transcript, language, and location details above, and I explicitly confirm submission of this grievance.
                    </span>
                  </label>
                  <button
                    type="button"
                    className="btn primary"
                    disabled={!explicitConfirmChecked || isSubmitting || processingLabel !== null}
                    onClick={() => void handleConfirmSubmission()}
                  >
                    Confirm & Submit Grievance
                  </button>
                </div>
              )}

              {receipt && (
                <div className="receipt-card" role="region" aria-label="Submitted grievance confirmation">
                  <h3>{t('grievance:submittedReceiptHeading')}</h3>
                  <dl>
                    <dt>Grievance ID</dt>
                    <dd>{receipt.grievance.grievance_id}</dd>
                    <dt>Status</dt>
                    <dd>{receipt.grievance.status}</dd>
                    <dt>Department</dt>
                    <dd>{receipt.grievance.policy_department_name}</dd>
                    <dt>Human Review Required</dt>
                    <dd>{receipt.grievance.policy_requires_human_review ? 'Yes' : 'No'}</dd>
                    <dt>Confirmed Language</dt>
                    <dd>{receipt.grievance.input_language}</dd>
                  </dl>
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      <CitizenCommunicationsSection
        token={token}
        highlightedGrievanceId={receipt?.grievance.grievance_id ?? null}
      />
    </div>
  )
}
