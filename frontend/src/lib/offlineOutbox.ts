/**
 * Offline Draft Recovery & Pending Submission Outbox (IndexedDB with memory fallback).
 * Guarantees a single immutable Idempotency-Key per confirmed submission so retries
 * after disconnect/refresh NEVER create duplicate grievances.
 */

export interface OfflineDraftSnapshot {
  userKey: string
  draftId: string | null
  messageInput: string
  categoryId: string
  title: string
  description: string
  transcript: string
  confirmedLanguage: string
  taluka: string
  locality: string
  district: string
  stateName: string
  idempotencyKey: string
  savedAt: string
}

export type PendingSubmissionStatus =
  | 'PENDING_SYNC'
  | 'SYNCING'
  | 'RETRYABLE_ERROR'
  | 'AUTH_REQUIRED'
  | 'FORBIDDEN'
  | 'VALIDATION_ERROR'
  | 'CONFLICT'
  | 'SYNCED'

export interface ClassifiedSubmissionError {
  status: PendingSubmissionStatus
  message: string
  autoRetry: boolean
}

export interface PendingSubmissionItem {
  idempotencyKey: string
  userKey: string
  draftId: string
  title: string
  categoryId: string
  taluka: string
  locality: string
  status: PendingSubmissionStatus
  attempts: number
  lastError: string | null
  serverGrievanceId: string | null
  isIdempotentReplay: boolean
  createdAt: string
  updatedAt: string
}

const DB_NAME = 'hackfusion_offline_v1'
const DB_VERSION = 1
const DRAFTS_STORE = 'offline_drafts'
const OUTBOX_STORE = 'pending_submissions'

// Safe fallback when IndexedDB is unavailable (e.g. Vitest/jsdom or private browsing)
const memDrafts = new Map<string, OfflineDraftSnapshot>()
const memOutbox = new Map<string, PendingSubmissionItem>()

function hasIndexedDB(): boolean {
  return typeof window !== 'undefined' && typeof window.indexedDB !== 'undefined'
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = window.indexedDB.open(DB_NAME, DB_VERSION)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(DRAFTS_STORE)) {
        db.createObjectStore(DRAFTS_STORE, { keyPath: 'userKey' })
      }
      if (!db.objectStoreNames.contains(OUTBOX_STORE)) {
        db.createObjectStore(OUTBOX_STORE, { keyPath: 'idempotencyKey' })
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

export async function saveLocalDraft(snapshot: OfflineDraftSnapshot): Promise<void> {
  if (!hasIndexedDB()) {
    memDrafts.set(snapshot.userKey, snapshot)
    return
  }
  try {
    const db = await openDb()
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(DRAFTS_STORE, 'readwrite')
      tx.objectStore(DRAFTS_STORE).put(snapshot)
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
    })
    db.close()
  } catch {
    memDrafts.set(snapshot.userKey, snapshot)
  }
}

export async function loadLocalDraft(userKey: string): Promise<OfflineDraftSnapshot | null> {
  if (!hasIndexedDB()) {
    return memDrafts.get(userKey) ?? null
  }
  try {
    const db = await openDb()
    const result = await new Promise<OfflineDraftSnapshot | null>((resolve, reject) => {
      const tx = db.transaction(DRAFTS_STORE, 'readonly')
      const req = tx.objectStore(DRAFTS_STORE).get(userKey)
      req.onsuccess = () => resolve((req.result as OfflineDraftSnapshot) ?? null)
      req.onerror = () => reject(req.error)
    })
    db.close()
    return result
  } catch {
    return memDrafts.get(userKey) ?? null
  }
}

export async function clearLocalDraft(userKey: string): Promise<void> {
  memDrafts.delete(userKey)
  if (!hasIndexedDB()) return
  try {
    const db = await openDb()
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(DRAFTS_STORE, 'readwrite')
      tx.objectStore(DRAFTS_STORE).delete(userKey)
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
    })
    db.close()
  } catch {
    // ignore cleanup failure safely
  }
}

export async function putPendingSubmission(item: PendingSubmissionItem): Promise<void> {
  memOutbox.set(item.idempotencyKey, item)
  if (!hasIndexedDB()) return
  try {
    const db = await openDb()
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(OUTBOX_STORE, 'readwrite')
      tx.objectStore(OUTBOX_STORE).put(item)
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
    })
    db.close()
  } catch {
    // fallback already written
  }
}

export async function listPendingSubmissions(userKey: string): Promise<PendingSubmissionItem[]> {
  let all: PendingSubmissionItem[] = []
  if (hasIndexedDB()) {
    try {
      const db = await openDb()
      all = await new Promise<PendingSubmissionItem[]>((resolve, reject) => {
        const tx = db.transaction(OUTBOX_STORE, 'readonly')
        const req = tx.objectStore(OUTBOX_STORE).getAll()
        req.onsuccess = () => resolve((req.result as PendingSubmissionItem[]) ?? [])
        req.onerror = () => reject(req.error)
      })
      db.close()
    } catch {
      all = Array.from(memOutbox.values())
    }
  } else {
    all = Array.from(memOutbox.values())
  }
  return all
    .filter((i) => i.userKey === userKey)
    .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt))
}

export async function removePendingSubmission(idempotencyKey: string): Promise<void> {
  memOutbox.delete(idempotencyKey)
  if (!hasIndexedDB()) return
  try {
    const db = await openDb()
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(OUTBOX_STORE, 'readwrite')
      tx.objectStore(OUTBOX_STORE).delete(idempotencyKey)
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
    })
    db.close()
  } catch {
    // ignore
  }
}

export function isLikelyNetworkError(err: unknown): boolean {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return true
  if (err instanceof TypeError) return true
  const msg = err instanceof Error ? err.message.toLowerCase() : ''
  return (
    msg.includes('failed to fetch') ||
    msg.includes('networkerror') ||
    msg.includes('network request failed') ||
    msg.includes('load failed') ||
    msg.includes('offline')
  )
}

export function isTimeoutError(err: unknown): boolean {
  if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
    return true
  }
  const msg = err instanceof Error ? err.message.toLowerCase() : ''
  return msg.includes('timeout') || msg.includes('timed out')
}

export function classifySubmissionError(err: unknown): ClassifiedSubmissionError {
  const httpStatus =
    err && typeof err === 'object' && 'status' in err && typeof (err as { status?: unknown }).status === 'number'
      ? (err as { status: number }).status
      : null
  const rawMessage = err instanceof Error && err.message.trim() ? err.message : 'Submission failed.'

  if (isLikelyNetworkError(err)) {
    return {
      status: 'PENDING_SYNC',
      message: 'Connection unavailable — submission remains pending and will retry when back online.',
      autoRetry: true,
    }
  }
  if (isTimeoutError(err) || httpStatus === 408) {
    return {
      status: 'PENDING_SYNC',
      message: 'Request timed out — submission remains pending with the same Idempotency-Key.',
      autoRetry: true,
    }
  }
  if (httpStatus === 401) {
    return {
      status: 'AUTH_REQUIRED',
      message: 'Session expired — sign in again to submit your saved pending grievance.',
      autoRetry: false,
    }
  }
  if (httpStatus === 403) {
    return {
      status: 'FORBIDDEN',
      message: `Not authorized to submit this grievance (${rawMessage}). Pending copy preserved.`,
      autoRetry: false,
    }
  }
  if (httpStatus === 409) {
    return {
      status: 'CONFLICT',
      message: `Idempotency or draft conflict: ${rawMessage}`,
      autoRetry: false,
    }
  }
  if (httpStatus === 400 || httpStatus === 422) {
    return {
      status: 'VALIDATION_ERROR',
      message: `Validation error: ${rawMessage}`,
      autoRetry: false,
    }
  }
  if (httpStatus !== null && (httpStatus === 500 || httpStatus === 502 || httpStatus === 503 || httpStatus === 504)) {
    return {
      status: 'RETRYABLE_ERROR',
      message: `Temporary server error (${httpStatus}) — saved safely and eligible for retry.`,
      autoRetry: true,
    }
  }
  return {
    status: 'RETRYABLE_ERROR',
    message: rawMessage,
    autoRetry: false,
  }
}
