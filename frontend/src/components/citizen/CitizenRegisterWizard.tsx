import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import {
  ApiClientError,
  confirmIntakeDraft,
  createTextIntakeDraft,
  fetchCategories,
  patchIntakeDraft,
  uploadVoiceIntake,
} from '../../api/intakeClient.ts'
import type { CitizenDictionary, CitizenUiLang } from '../../i18n/citizenStrings.ts'
import type {
  CategoryOption,
  IntakeDraft,
  SubmittedGrievanceReceipt,
} from '../../types/intake.ts'
import {
  Button,
  CheckIcon,
  ErrorState,
  FileUploadField,
  Input,
  Skeleton,
  Textarea,
} from '../ui/index.ts'

interface CitizenRegisterWizardProps {
  token: string
  lang: CitizenUiLang
  t: CitizenDictionary
  onSubmitted: (receipt: SubmittedGrievanceReceipt) => void
  onCancel: () => void
}

export function CitizenRegisterWizard({
  token,
  lang,
  t,
  onSubmitted,
  onCancel,
}: CitizenRegisterWizardProps) {
  const prefersReducedMotion = useReducedMotion()
  const [step, setStep] = useState(1)
  const [direction, setDirection] = useState(1)

  // Step 1: Categories
  const [categories, setCategories] = useState<CategoryOption[]>([])
  const [catsLoading, setCatsLoading] = useState(true)
  const [catsError, setCatsError] = useState<string | null>(null)
  const [selectedCategoryId, setSelectedCategoryId] = useState('')

  // Step 2: Details (preserved across steps and language switches)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [taluka, setTaluka] = useState('')
  const [locality, setLocality] = useState('')

  // Step 3: Optional voice audio evidence
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [audioDraft, setAudioDraft] = useState<IntakeDraft | null>(null)
  const [uploadingAudio, setUploadingAudio] = useState(false)
  const [audioError, setAudioError] = useState<string | null>(null)
  const [audioUploadedName, setAudioUploadedName] = useState<string | null>(null)

  // Step 4: Confirmation & submission
  const [confirmed, setConfirmed] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const submitGuardRef = useRef(false)
  const [stepError, setStepError] = useState<string | null>(null)

  const loadCats = async () => {
    setCatsLoading(true)
    setCatsError(null)
    try {
      const items = await fetchCategories(token)
      setCategories(items)
    } catch (err) {
      setCatsError(err instanceof Error ? err.message : 'Unable to load categories.')
    } finally {
      setCatsLoading(false)
    }
  }

  useEffect(() => {
    let active = true
    ;(async () => {
      try {
        const items = await fetchCategories(token)
        if (active) {
          setCategories(items)
        }
      } catch (err) {
        if (active) {
          setCatsError(err instanceof Error ? err.message : 'Unable to load categories.')
        }
      } finally {
        if (active) {
          setCatsLoading(false)
        }
      }
    })()
    return () => {
      active = false
    }
  }, [token])

  const selectedCategory = categories.find((c) => c.category_id === selectedCategoryId) ?? null

  function goToStep(next: number) {
    setStepError(null)
    setDirection(next >= step ? 1 : -1)
    setStep(next)
  }

  function handleNext() {
    setStepError(null)
    if (step === 1) {
      if (!selectedCategoryId) {
        setStepError(t.step1Error)
        return
      }
      goToStep(2)
      return
    }
    if (step === 2) {
      if (title.trim().length < 5) {
        setStepError(t.valTitleMin)
        return
      }
      if (description.trim().length < 15) {
        setStepError(t.valDescMin)
        return
      }
      if (!taluka.trim() || !locality.trim()) {
        setStepError(t.valLocationReq)
        return
      }
      goToStep(3)
      return
    }
    if (step === 3) {
      goToStep(4)
    }
  }

  async function handleUploadAudio() {
    if (!selectedFile || uploadingAudio) return
    setUploadingAudio(true)
    setAudioError(null)
    try {
      const uploaded = await uploadVoiceIntake(token, selectedFile, selectedFile.name, {
        draftId: audioDraft?.draft_id ?? null,
        languageHint: lang,
      })
      setAudioDraft(uploaded)
      setAudioUploadedName(selectedFile.name)
      if (!description.trim() && uploaded.transcript_text) {
        setDescription(uploaded.transcript_text)
      }
    } catch (err) {
      setAudioError(
        err instanceof ApiClientError ? err.message : 'Audio upload failed. Please try again.',
      )
      setAudioUploadedName(null)
    } finally {
      setUploadingAudio(false)
    }
  }

  async function handleSubmitGrievance() {
    if (submitGuardRef.current || submitting || !confirmed) return
    submitGuardRef.current = true
    setSubmitting(true)
    setStepError(null)
    try {
      let draft = audioDraft
      if (!draft) {
        draft = await createTextIntakeDraft(token, description.trim(), lang)
      }
      const patched = await patchIntakeDraft(token, draft.draft_id, {
        candidate_category_id: selectedCategoryId,
        title: title.trim(),
        complaint_text: description.trim(),
        citizen_confirmed_language: lang,
        broad_location_taluka: taluka.trim(),
        broad_location_locality: locality.trim(),
      })
      setAudioDraft(patched)
      const idemKey = `cz-submit-${patched.draft_id}-${Date.now()}`
      const res = await confirmIntakeDraft(token, patched.draft_id, idemKey)
      onSubmitted(res.grievance)
    } catch (err) {
      setStepError(
        err instanceof ApiClientError ? err.message : 'Submission failed. Please retry.',
      )
    } finally {
      setSubmitting(false)
      submitGuardRef.current = false
    }
  }

  return (
    <section className="cz-wizard" aria-labelledby="cz-wizard-heading">
      <div className="cz-stepper" aria-label="Registration steps">
        {t.stepLabels.map((label, idx) => {
          const num = idx + 1
          const state = num < step ? 'done' : num === step ? 'current' : 'upcoming'
          return (
            <div key={label} className="cz-step-item" data-state={state}>
              <span className="cz-step-num" aria-hidden="true">
                {num < step ? <CheckIcon size={13} /> : num}
              </span>
              <span>{label}</span>
            </div>
          )
        })}
      </div>

      {stepError && (
        <div
          role="alert"
          style={{
            padding: '0.75rem 0.9rem',
            border: '1px solid var(--color-danger-border)',
            borderRadius: 'var(--radius-input)',
            color: 'var(--color-danger)',
            fontSize: '0.88rem',
            marginBottom: '1.1rem',
          }}
        >
          {stepError}
        </div>
      )}

      <AnimatePresence initial={false}>
        <motion.div
          key={step}
          initial={prefersReducedMotion ? false : { opacity: 0, x: direction * 12 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
        >
          {step === 1 && (
            <div>
              <h1 id="cz-wizard-heading" style={{ margin: '0 0 0.35rem', fontSize: '1.4rem' }}>
                {t.step1Heading}
              </h1>
              <p className="cz-meta" style={{ margin: 0 }}>
                {t.step1Helper}
              </p>

              {catsLoading && (
                <div style={{ display: 'grid', gap: '0.75rem', marginTop: '1rem' }}>
                  <Skeleton height="64px" />
                  <Skeleton height="64px" />
                </div>
              )}

              {!catsLoading && catsError && (
                <div style={{ marginTop: '1rem' }}>
                  <ErrorState
                    title="Unable to load categories"
                    message={catsError}
                    onRetry={() => void loadCats()}
                  />
                </div>
              )}

              {!catsLoading && !catsError && (
                <div className="cz-cat-list" role="group" aria-label={t.step1Heading}>
                  {categories.map((cat) => {
                    const selected = cat.category_id === selectedCategoryId
                    return (
                      <button
                        key={cat.category_id}
                        type="button"
                        className="cz-cat-option"
                        aria-pressed={selected}
                        onClick={() => {
                          setSelectedCategoryId(cat.category_id)
                          setStepError(null)
                        }}
                      >
                        <div style={{ fontWeight: 600, fontSize: '0.96rem' }}>
                          {cat.category} — {cat.subcategory}
                        </div>
                        <div className="cz-meta" style={{ marginTop: '0.2rem' }}>
                          {cat.responsible_department} · {cat.sla_days}d SLA
                        </div>
                      </button>
                    )
                  })}
                </div>
              )}
            </div>
          )}

          {step === 2 && (
            <div className="stack">
              <div>
                <h1 id="cz-wizard-heading" style={{ margin: '0 0 0.35rem', fontSize: '1.4rem' }}>
                  {t.step2Heading}
                </h1>
                <p className="cz-meta" style={{ margin: 0 }}>
                  {t.step2Helper}
                </p>
              </div>

              <Input
                label={t.titleLabel}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={t.titlePlaceholder}
                required
              />

              <Textarea
                label={t.descLabel}
                rows={4}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder={t.descPlaceholder}
                helperText={`${description.trim().length} ${t.charCount}`}
                required
              />

              <div className="two-col">
                <Input
                  label={t.talukaLabel}
                  value={taluka}
                  onChange={(e) => setTaluka(e.target.value)}
                  placeholder={t.talukaPlaceholder}
                  required
                />
                <Input
                  label={t.localityLabel}
                  value={locality}
                  onChange={(e) => setLocality(e.target.value)}
                  placeholder={t.localityPlaceholder}
                  required
                />
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="stack">
              <div>
                <h1 id="cz-wizard-heading" style={{ margin: '0 0 0.35rem', fontSize: '1.4rem' }}>
                  {t.step3Heading}
                </h1>
                <p className="cz-meta" style={{ margin: '0 0 0.25rem' }}>
                  {t.step3Optional}
                </p>
                <p className="cz-meta" style={{ margin: 0 }}>
                  {t.step3Helper}
                </p>
              </div>

              <FileUploadField
                label={t.uploadAudioBtn}
                accept=".wav,.mp3,.ogg,.webm,.m4a,.flac,.aac,audio/*"
                file={selectedFile}
                onFileChange={(file: File | null) => {
                  setSelectedFile(file)
                  setAudioError(null)
                  if (!file) {
                    setAudioUploadedName(null)
                  }
                }}
              />

              {selectedFile && (
                <div>
                  <Button
                    variant="secondary"
                    loading={uploadingAudio}
                    loadingText={t.uploadingAudio}
                    onClick={() => void handleUploadAudio()}
                  >
                    {t.uploadAudioBtn}
                  </Button>
                </div>
              )}

              {audioError && (
                <div
                  role="alert"
                  style={{
                    padding: '0.7rem 0.85rem',
                    border: '1px solid var(--color-danger-border)',
                    borderRadius: 'var(--radius-input)',
                    color: 'var(--color-danger)',
                    fontSize: '0.86rem',
                  }}
                >
                  {audioError}
                </div>
              )}

              {audioUploadedName && (
                <div
                  role="status"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '0.45rem',
                    fontSize: '0.88rem',
                    fontWeight: 500,
                  }}
                >
                  <CheckIcon size={16} />
                  <span>
                    {t.uploadSuccessNote} ({audioUploadedName})
                  </span>
                </div>
              )}
            </div>
          )}

          {step === 4 && (
            <div>
              <h1 id="cz-wizard-heading" style={{ margin: '0 0 0.35rem', fontSize: '1.4rem' }}>
                {t.step4Heading}
              </h1>
              <p className="cz-meta" style={{ margin: '0 0 1rem' }}>
                {t.step4Helper}
              </p>

              <table className="cz-review-table">
                <tbody>
                  <tr>
                    <th>{t.stepLabels[0]}</th>
                    <td>
                      {selectedCategory
                        ? `${selectedCategory.category} — ${selectedCategory.subcategory} (${selectedCategory.responsible_department})`
                        : '—'}{' '}
                      <Button variant="text" size="sm" onClick={() => goToStep(1)}>
                        {t.editStep}
                      </Button>
                    </td>
                  </tr>
                  <tr>
                    <th>{t.titleLabel}</th>
                    <td>
                      {title}{' '}
                      <Button variant="text" size="sm" onClick={() => goToStep(2)}>
                        {t.editStep}
                      </Button>
                    </td>
                  </tr>
                  <tr>
                    <th>{t.descLabel}</th>
                    <td>{description}</td>
                  </tr>
                  <tr>
                    <th>{t.talukaLabel} / {t.localityLabel}</th>
                    <td>
                      {taluka}, {locality}
                    </td>
                  </tr>
                  <tr>
                    <th>{t.stepLabels[2]}</th>
                    <td>
                      {audioUploadedName ?? 'None'}{' '}
                      <Button variant="text" size="sm" onClick={() => goToStep(3)}>
                        {t.editStep}
                      </Button>
                    </td>
                  </tr>
                </tbody>
              </table>

              <label
                style={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: '0.6rem',
                  marginTop: '1.25rem',
                  cursor: 'pointer',
                  fontSize: '0.92rem',
                }}
              >
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                  style={{ width: '18px', height: '18px', marginTop: '2px' }}
                />
                <span>{t.confirmCheckbox}</span>
              </label>
            </div>
          )}
        </motion.div>
      </AnimatePresence>

      <div className="cz-wizard-footer">
        <Button
          variant="secondary"
          disabled={submitting}
          onClick={() => (step === 1 ? onCancel() : goToStep(step - 1))}
        >
          {t.back}
        </Button>

        {step < 4 ? (
          <Button variant="primary" onClick={handleNext}>
            {t.next}
          </Button>
        ) : (
          <Button
            variant="primary"
            disabled={!confirmed}
            loading={submitting}
            loadingText={t.submitting}
            onClick={() => void handleSubmitGrievance()}
          >
            {t.submitGrievance}
          </Button>
        )}
      </div>
    </section>
  )
}
