import type { Source } from './types'

export interface Sheet {
  url: string
  title: string
  publisher: string
  edition: string
  page: number
  quotes: string[]
}

const LONG_QUOTE_CHARACTERS = 120

export function groupIntoSheets(sources: Source[]): Sheet[] {
  const sheets: Sheet[] = []
  for (const source of sources) {
    const same = sheets.find((sheet) => sheet.url === source.url)
    if (same) {
      if (!same.quotes.includes(source.quote)) same.quotes.push(source.quote)
    }
    else sheets.push({ url: source.url, title: source.title, publisher: source.publisher, edition: source.edition, page: source.page, quotes: [source.quote] })
  }
  return sheets
}

export function usesSmallQuotes(sheets: Sheet[]): boolean {
  const quotes = sheets.flatMap((sheet) => sheet.quotes)
  return quotes.length >= 2 || quotes.some((quote) => Array.from(quote).length > LONG_QUOTE_CHARACTERS)
}

export function checkedLine(sheetCount: number): string {
  if (sheetCount === 1) return 'A program checked that these words are on that page. It cannot check that they fit your case, so read the page.'
  const read = sheetCount === 2 ? 'read both' : 'read them all'
  return `A program checked that these words are on those pages. It cannot check that they fit your case, so ${read}.`
}

export function typographic(title: string): string {
  return title.replaceAll("'", '’')
}
