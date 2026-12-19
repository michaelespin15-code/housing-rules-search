export interface Source {
  title: string
  publisher: string
  edition: string
  page: number
  url: string
  quote: string
}

export type LimitScope = 'visitor' | 'day'

export type AskResult =
  | { kind: 'answered'; answer: string; sources: Source[] }
  | { kind: 'refused' }
  | { kind: 'limited'; scope: LimitScope }
  | { kind: 'error' }

export interface SavedAnswer {
  id: string
  question: string
  result: AskResult
}

export interface DocumentEntry {
  title: string
  edition: string
  url: string
}
