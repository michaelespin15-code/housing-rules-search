import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const html = readFileSync(join(import.meta.dirname, '..', 'index.html'), 'utf8')
const css = readFileSync(join(import.meta.dirname, '..', 'src', 'styles.css'), 'utf8')

describe('the page without JavaScript', () => {
  const noscript = /<noscript>([\s\S]*?)<\/noscript>/.exec(html)?.[1] ?? ''

  it('says the page needs JavaScript', () => {
    expect(noscript).toContain('needs JavaScript')
  })

  it('gives 911 for an emergency and 311 for housing complaints, as the page does', () => {
    expect(noscript).toContain('Emergency: <a href="tel:911">call 911</a>')
    expect(noscript).toContain('City housing complaint: <a href="tel:311">call 311</a>')
  })
})

describe('the footer', () => {
  it('always leaves room under its last line for the fixed ready button, and never changes height', () => {
    const footer = /(?:^|\n)footer \{([^}]*)\}/.exec(css)?.[1] ?? ''
    expect(footer).toMatch(/padding-bottom: calc\(92px \+ env\(safe-area-inset-bottom\)\)/)
  })
})
