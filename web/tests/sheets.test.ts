import { groupIntoSheets, usesSmallQuotes } from '../src/lib/sheets'
import type { Source } from '../src/lib/types'

const page: Source = {
  title: 'Guide',
  publisher: 'Agency',
  edition: '2021',
  page: 3,
  url: 'https://example.test/guide.pdf#page=3',
  quote: 'The owner must give notice.',
}

describe('groupIntoSheets', () => {
  it('keeps one quote once however often it is cited', () => {
    const sheets = groupIntoSheets([page, { ...page }, { ...page, quote: 'A second sentence.' }, { ...page }])
    expect(sheets).toHaveLength(1)
    expect(sheets[0]?.quotes).toEqual(['The owner must give notice.', 'A second sentence.'])
  })

  it('keeps the same words on two different pages as two sheets', () => {
    const other = { ...page, page: 4, url: 'https://example.test/guide.pdf#page=4' }
    expect(groupIntoSheets([page, other]).map((sheet) => sheet.quotes)).toEqual([[page.quote], [page.quote]])
  })
})

describe('usesSmallQuotes', () => {
  it('counts the quotes that are printed, so a repeated quote does not make two', () => {
    expect(usesSmallQuotes(groupIntoSheets([page, { ...page }]))).toBe(false)
    expect(usesSmallQuotes(groupIntoSheets([page, { ...page, quote: 'A second sentence.' }]))).toBe(true)
    expect(usesSmallQuotes(groupIntoSheets([page, { ...page, page: 4, url: 'https://example.test/guide.pdf#page=4' }]))).toBe(true)
    expect(usesSmallQuotes(groupIntoSheets([{ ...page, quote: 'x'.repeat(121) }]))).toBe(true)
  })
})
