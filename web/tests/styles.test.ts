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

function rule(selector: string): string {
  const found = css.match(new RegExp(`(?:^|\\n)\\s*${selector.replace('.', '\\.')}\\s*\\{([^}]*)\\}`))
  return found?.[1] ?? ''
}

describe('the ready button', () => {
  it('is fixed at the bottom of the screen above the safe area, over everything', () => {
    const ready = rule('.ready')
    expect(ready).toContain('position: fixed')
    expect(ready).toContain('env(safe-area-inset-bottom)')
    expect(ready).toMatch(/z-index: \d+/)
  })

  it('has a 3px paper border, no shadow and no radius', () => {
    const button = rule('.ready .btn')
    expect(button).toContain('border: 3px solid var(--paper)')
    expect(button).not.toContain('shadow')
    expect(button).not.toContain('radius')
  })
})
