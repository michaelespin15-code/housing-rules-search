import type { AskResult, LimitScope, Source } from './types'

export const ASK_PATH = '/api/ask'
const GIVE_UP_AFTER_MS = 40_000
const ERROR: AskResult = { kind: 'error' }

type Fields = Record<string, unknown>

function isFields(value: unknown): value is Fields {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isText(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0
}

export function bodyFor(question: string): string {
  return JSON.stringify({ question: question.trim() })
}

export async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, '0')).join('')
}

function readSource(value: unknown): Source | null {
  if (!isFields(value)) return null
  const { title, publisher, edition, page, url, quote } = value
  if (!isText(title) || !isText(publisher) || !isText(edition) || !isText(url) || !isText(quote)) return null
  if (typeof page !== 'number' || !Number.isInteger(page) || page < 1) return null
  return { title, publisher, edition, page, url, quote }
}

function readSources(value: unknown): Source[] | null {
  if (!Array.isArray(value) || value.length === 0) return null
  const sources = value.map(readSource)
  return sources.every((source) => source !== null) ? sources : null
}

function readScope(value: unknown): LimitScope | null {
  return value === 'visitor' || value === 'day' ? value : null
}

export function readReply(status: number, body: unknown): AskResult {
  if (!isFields(body)) return ERROR
  if (status === 200 && body.status === 'refused') return { kind: 'refused' }
  if (status === 200 && body.status === 'answered') {
    const sources = readSources(body.sources)
    return isText(body.answer) && sources ? { kind: 'answered', answer: body.answer, sources } : ERROR
  }
  const scope = readScope(body.scope)
  if (status === 429 && body.status === 'limited' && scope) return { kind: 'limited', scope }
  return ERROR
}

export async function ask(question: string): Promise<AskResult> {
  const body = bodyFor(question)
  try {
    const response = await fetch(ASK_PATH, {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-amz-content-sha256': await sha256Hex(body) },
      body,
      cache: 'no-store',
      signal: AbortSignal.timeout(GIVE_UP_AFTER_MS),
    })
    return readReply(response.status, await response.json())
  } catch {
    return ERROR
  }
}
