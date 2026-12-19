import { useEffect, useReducer, useRef, useState } from 'react'
import type { SyntheticEvent } from 'react'
import { ask as askServer } from './lib/ask'
import { documents, savedAnswers } from './lib/examples'
import { EMPTY_LINE, MAX_CHARACTERS, countCharacters, countLine, tooLongLine } from './lib/question'
import { checkedLine, groupIntoSheets, typographic, usesSmallQuotes } from './lib/sheets'
import type { AskResult, SavedAnswer } from './lib/types'

const REPO = 'https://github.com/michaelespin15-code/housing-rules-search'
const NOT_LEGAL_ADVICE = 'This is not legal advice. It points to the official documents and their editions.'
const REFUSAL = 'The documents do not say.'
const SAVED_MARK = 'Saved answer from the evaluation run'
const COME_BACK = 'You can ask again after 12:00 am, New York time.'
const PHONE_WIDTH = '(max-width: 959px)'

type Ask = (question: string) => Promise<AskResult>

interface Landed {
  question: string
  result: AskResult
  arrival: number
}

type View =
  | { kind: 'saved'; id: string; moved: boolean }
  | { kind: 'waiting'; question: string }
  | { kind: 'result'; question: string; result: AskResult; arrival: number; focus: boolean }

interface Screen {
  view: View
  held: Landed | null
  inflight: boolean
}

type Action =
  | { type: 'send'; question: string }
  | { type: 'land'; landed: Landed }
  | { type: 'open'; id: string }
  | { type: 'show' }

function readyLabel(landed: Landed): string {
  return landed.result.kind === 'answered' || landed.result.kind === 'refused' ? 'Your answer is ready. Show it' : 'No answer came back. Show why'
}

function resultView(landed: Landed, focus: boolean): View {
  return { kind: 'result', question: landed.question, result: landed.result, arrival: landed.arrival, focus }
}

function reduce(screen: Screen, action: Action): Screen {
  if (action.type === 'send') return { view: { kind: 'waiting', question: action.question }, held: null, inflight: true }
  if (action.type === 'open') return { ...screen, view: { kind: 'saved', id: action.id, moved: true } }
  if (action.type === 'land') {
    if (screen.view.kind === 'waiting') return { view: resultView(action.landed, false), held: null, inflight: false }
    return { ...screen, held: action.landed, inflight: false }
  }
  return screen.held ? { view: resultView(screen.held, true), held: null, inflight: false } : screen
}

function Links({ className }: { className: string }) {
  return (
    <p className={className}>
      <a href={`${REPO}#limits`}>What it gets wrong</a>
      <a href={REPO}>The code</a>
    </p>
  )
}

function Sheets({ result }: { result: Extract<AskResult, { kind: 'answered' }> }) {
  const sheets = groupIntoSheets(result.sources)
  const small = usesSmallQuotes(sheets)
  return (
    <>
      {sheets.map((sheet) => (
        <figure className="sheet" key={sheet.url}>
          {sheet.quotes.map((quote) => (
            <blockquote cite={sheet.url} className={small ? 'long' : undefined} key={quote}>
              “{quote}”
            </blockquote>
          ))}
          <figcaption>
            <span className="doc">{typographic(sheet.title)}</span>
            <span>{sheet.publisher}</span>
            <span>{`Edition ${sheet.edition}, page ${String(sheet.page)}`}</span>
            <a href={sheet.url}>{`Read page ${String(sheet.page)} in the document (PDF)`}</a>
          </figcaption>
        </figure>
      ))}
      <p className="checked">{checkedLine(sheets.length)}</p>
    </>
  )
}

function Refusal() {
  return (
    <>
      <p className="big">{REFUSAL}</p>
      <p className="next">{'Nothing on the pages it found could be quoted to answer this, so there is no answer here. Try other words, or ask about one thing at a time.'}</p>
    </>
  )
}

function LimitedNotes({ scope }: { scope: 'visitor' | 'day' }) {
  const first =
    scope === 'visitor'
      ? `Everyone on the same internet connection shares the 20. ${COME_BACK}`
      : `This page has one daily limit for all visitors, to keep the cost down. ${COME_BACK}`
  return (
    <>
      <p className="next">{first}</p>
      <p className="next">You can still open the saved answers.</p>
    </>
  )
}

function noticeHeading(result: AskResult): string {
  if (result.kind === 'limited' && result.scope === 'day') return 'Today’s questions are used up.'
  if (result.kind === 'limited') return 'You have used your 20 questions for today.'
  return 'That did not go through.'
}

function ResultBody({ result, boxHolds, onRetry }: { result: AskResult; boxHolds: boolean; onRetry: () => void }) {
  if (result.kind === 'answered') {
    return (
      <>
        <p className="answer">{result.answer}</p>
        <Sheets result={result} />
      </>
    )
  }
  if (result.kind === 'refused') return <Refusal />
  if (result.kind === 'limited') return <LimitedNotes scope={result.scope} />
  return (
    <>
      <p className="next">{boxHolds ? 'No answer came back. Your question is still in the box.' : 'No answer came back.'}</p>
      <button className="btn" type="button" onClick={onRetry}>
        Try again
      </button>
    </>
  )
}

function Heading({ text, big, headingRef }: { text: string; big: boolean; headingRef: React.RefObject<HTMLHeadingElement | null> }) {
  return (
    <h2 className={big ? 'big' : undefined} tabIndex={-1} ref={headingRef}>
      {text}
    </h2>
  )
}

function State({ view, saved, boxText, headingRef, onRetry }: { view: View; saved: SavedAnswer; boxText: string; headingRef: React.RefObject<HTMLHeadingElement | null>; onRetry: () => void }) {
  if (view.kind === 'waiting') {
    return (
      <div className="state">
        <Heading text={view.question} big={false} headingRef={headingRef} />
        <p className="next">Looking for the page. This usually takes a few seconds.</p>
        <div className="feed">
          <span />
        </div>
      </div>
    )
  }
  if (view.kind === 'saved') {
    return (
      <div className="state">
        <Heading text={saved.question} big={false} headingRef={headingRef} />
        <p className="saved-mark">{SAVED_MARK}</p>
        <ResultBody result={saved.result} boxHolds={false} onRetry={onRetry} />
      </div>
    )
  }
  const notice = view.result.kind === 'limited' || view.result.kind === 'error'
  const heading = notice ? noticeHeading(view.result) : view.question
  const className = view.result.kind === 'answered' ? 'state arrived' : 'state'
  return (
    <div className={className} key={view.arrival}>
      <Heading text={heading} big={notice} headingRef={headingRef} />
      <ResultBody result={view.result} boxHolds={boxText.trim() === view.question} onRetry={onRetry} />
    </div>
  )
}

export function App({ ask = askServer }: { ask?: Ask }) {
  const first = savedAnswers[0]
  if (!first) throw new Error('There are no saved answers.')
  const [screen, dispatch] = useReducer(reduce, { view: { kind: 'saved', id: first.id, moved: false }, held: null, inflight: false })
  const [text, setText] = useState('')
  const [emptyLine, setEmptyLine] = useState(false)
  const pending = useRef(false)
  const arrivals = useRef(0)
  const boxRef = useRef<HTMLTextAreaElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const { view, held, inflight } = screen

  useEffect(() => {
    const heading = headingRef.current
    if (!heading) return
    const phone = window.matchMedia(PHONE_WIDTH).matches
    const block = phone ? 'start' : 'nearest'
    if (view.kind === 'waiting') {
      if (phone) heading.scrollIntoView({ block })
      return
    }
    if (view.kind === 'saved' && !view.moved) return
    if (view.kind === 'saved' || view.focus) heading.focus({ preventScroll: true })
    else if (document.activeElement === boxRef.current) return
    heading.scrollIntoView({ block })
  }, [view])

  const count = countCharacters(text)
  const over = count > MAX_CHARACTERS
  const countText = emptyLine ? EMPTY_LINE : over ? tooLongLine(count) : countLine(count)
  const savedNow = savedAnswers.find((answer) => view.kind === 'saved' && answer.id === view.id) ?? first

  async function lookUp(question: string) {
    if (pending.current) return
    pending.current = true
    boxRef.current?.blur()
    dispatch({ type: 'send', question })
    const result = await ask(question)
    pending.current = false
    arrivals.current += 1
    dispatch({ type: 'land', landed: { question, result, arrival: arrivals.current } })
  }

  function submit(event: SyntheticEvent) {
    event.preventDefault()
    if (count === 0 || over) {
      setEmptyLine(count === 0)
      boxRef.current?.focus()
      return
    }
    void lookUp(text.trim())
  }

  function retry() {
    if (view.kind !== 'result') return
    void lookUp(view.question)
    boxRef.current?.focus({ preventScroll: true })
  }

  return (
    <>
      <header>
        <p className="phones">
          <span>
            Emergency: <a href="tel:911">call 911</a>
          </span>
          <span>
            City housing complaint: <a href="tel:311">call 311</a>
          </span>
        </p>
        <Links className="top-links" />
      </header>
      <main>
        <div className="ask">
          <h1>Ask a New York City housing question</h1>
          <p className="lede">
            You get a short answer, the exact words from an official document, and a link to that page. If the documents do not cover it, you are told so.
          </p>
          <form onSubmit={submit}>
            <div className="labels">
              <label htmlFor="q">Your question</label>
              <strong id="lang">English only for now</strong>
            </div>
            <textarea
              id="q"
              rows={3}
              ref={boxRef}
              value={text}
              aria-describedby="lang count"
              onChange={(event) => {
                setText(event.target.value)
                setEmptyLine(false)
              }}
            />
            <div className="send">
              <button className="btn" type="submit" aria-disabled={inflight ? 'true' : undefined}>
                {inflight ? 'Looking' : 'Ask'}
              </button>
              <span id="count" className={emptyLine || over ? 'over' : undefined}>
                {countText}
              </span>
            </div>
          </form>
          <p className="notice">{NOT_LEGAL_ADVICE}</p>
        </div>
        <section className="result" aria-live={view.kind === 'saved' ? 'off' : 'polite'} aria-label="Answer">
          <div className="ready" role="status" aria-live="polite">
            {held && view.kind === 'saved' ? (
              <button className="btn" type="button" onClick={() => {
                  dispatch({ type: 'show' })
                }}>
                {readyLabel(held)}
              </button>
            ) : null}
          </div>
          <State view={view} saved={savedNow} boxText={text} headingRef={headingRef} onRetry={retry} />
        </section>
        <nav className="saved" aria-labelledby="saved-h">
          <h2 id="saved-h">Saved answers</h2>
          <ul>
            {savedAnswers.map((answer) => (
              <li key={answer.id}>
                <a
                  href={`#${answer.id}`}
                  aria-current={view.kind === 'saved' && view.id === answer.id ? 'true' : undefined}
                  onClick={(event) => {
                    event.preventDefault()
                    dispatch({ type: 'open', id: answer.id })
                  }}
                >
                  {answer.question}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <section className="docs" aria-labelledby="docs-h">
          <h2 id="docs-h">{`The ${String(documents.length)} documents it looks in`}</h2>
          <ul>
            {documents.map((document) => (
              <li key={document.url}>
                <a href={document.url}>{typographic(document.title)}</a> <span className="ed">{document.edition}</span>
              </li>
            ))}
          </ul>
        </section>
      </main>
      <footer>
        <Links className="foot-links" />
        <p>A portfolio project by Michael Espin. Not a city website. Questions are not stored here. They are sent to OpenAI, which writes the answer.</p>
      </footer>
    </>
  )
}
