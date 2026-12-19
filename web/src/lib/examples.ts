import data from '../examples.json'
import { readReply } from './ask'
import type { DocumentEntry, SavedAnswer } from './types'

function readSaved(entry: (typeof data.examples)[number]): SavedAnswer {
  const result = readReply(200, entry)
  if (result.kind === 'error') throw new Error(`The saved answer ${entry.id} is not a readable reply.`)
  return { id: entry.id, question: entry.question, result }
}

export const savedAnswers: SavedAnswer[] = data.examples.map(readSaved)

export const documents: DocumentEntry[] = data.documents
