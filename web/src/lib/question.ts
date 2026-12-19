export const MAX_CHARACTERS = 300

export function countCharacters(text: string): number {
  return Array.from(text.trim()).length
}

export function countLine(count: number): string {
  return `${String(count)} of ${String(MAX_CHARACTERS)} characters`
}

export function tooLongLine(count: number): string {
  return `Too long. Cut ${String(count - MAX_CHARACTERS)} characters.`
}

export const EMPTY_LINE = 'Type a question first.'
