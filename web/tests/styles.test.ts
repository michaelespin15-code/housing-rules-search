import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const css = readFileSync(join(import.meta.dirname, '..', 'src', 'styles.css'), 'utf8')

function withoutHoverBlocks(text: string): string {
  return text.replace(/@media \(hover: hover\) \{(?:[^{}]*\{[^{}]*\})*\s*\}/g, '')
}

describe('the style sheet', () => {
  it('has hover styles, so a phone tap cannot leave one behind', () => {
    expect(css).toContain(':hover')
  })

  it('puts every hover rule inside a hover: hover media query', () => {
    expect(withoutHoverBlocks(css)).not.toContain(':hover')
  })
})
