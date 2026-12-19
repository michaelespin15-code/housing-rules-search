// @vitest-environment jsdom
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { App } from '../src/App'
import type { AskResult, Source } from '../src/lib/types'

const GUIDE = "Residential Tenants' Rights Guide"
const LATE = 'I paid my rent three days late and got charged seventy five dollars. Can they do that?'
const HEAT = 'During heat season in New York City, what is the lowest daytime temperature an apartment must be heated to?'

const guidePage17: Source = {
  title: GUIDE,
  publisher: 'New York State Attorney General',
  edition: '2021',
  page: 17,
  url: 'https://ag.ny.gov/sites/default/files/tenants_rights.pdf#page=17',
  quote: 'The most your landlord can charge as a late fee is $50 or 5% of your monthly rent, whichever is less.',
}
const abcsPage4: Source = {
  title: 'ABCs of Housing',
  publisher: 'NYC Department of Housing Preservation and Development',
  edition: '2021',
  page: 4,
  url: 'https://www.nyc.gov/assets/hpd/downloads/pdfs/services/abcs-of-housing.pdf#page=4',
  quote: 'building owners must heat apartments to at least 68 degrees Fahrenheit.',
}
const answered = (...sources: Source[]): AskResult => ({ kind: 'answered', answer: 'Heat answer.', sources })

type AskFn = (question: string) => Promise<AskResult>

function openApp(reply: AskResult | Promise<AskResult> = answered(guidePage17)) {
  const ask = vi.fn<AskFn>(() => Promise.resolve(reply))
  const user = userEvent.setup()
  const view = render(<App ask={ask} />)
  return { ask, user, ...view }
}

async function askQuestion(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(screen.getByLabelText('Your question'), text)
  await user.click(screen.getByRole('button', { name: 'Ask' }))
}

function neverFinishes(): Promise<AskResult> {
  return new Promise(() => undefined)
}

function later() {
  let finish: (result: AskResult) => void = () => undefined
  const result = new Promise<AskResult>((resolve) => {
    finish = resolve
  })
  return { result, finish }
}

function useScreenWidth(phone: boolean) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: phone,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }))
}

afterEach(() => {
  useScreenWidth(false)
  vi.restoreAllMocks()
})

describe('before anything is asked', () => {
  it('opens on the late fee saved answer with an empty box and sends nothing', () => {
    const { ask } = openApp()
    expect(screen.getByRole('heading', { level: 2, name: LATE })).toBeInTheDocument()
    expect(screen.getByText('Saved answer from the evaluation run')).toBeInTheDocument()
    expect(screen.getByRole('blockquote')).toHaveTextContent('“The most your landlord can charge as a late fee is $50 or 5% of your monthly rent, whichever is less”')
    expect(screen.getByLabelText('Your question')).toHaveValue('')
    expect(ask).not.toHaveBeenCalled()
  })

  it('says English only before anything is typed, and 911 and 311 are phone links', () => {
    openApp()
    expect(screen.getByText('English only for now')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'call 911' })).toHaveAttribute('href', 'tel:911')
    expect(screen.getByRole('link', { name: 'call 311' })).toHaveAttribute('href', 'tel:311')
    expect(screen.getByText('This is not legal advice. It points to the official documents and their editions.')).toBeInTheDocument()
  })

  it('names the author, says what is not stored and links to the limits and the code', () => {
    openApp()
    expect(screen.getByText(/A portfolio project by Michael Espin\. Not a city website\. Questions are not stored here\. They are sent to OpenAI, which writes the answer\./)).toBeInTheDocument()
    const limits = screen.getAllByRole('link', { name: 'What it gets wrong' })
    expect(limits[0]).toHaveAttribute('href', 'https://github.com/michaelespin15-code/housing-rules-search#limits')
    const code = screen.getAllByRole('link', { name: 'The code' })
    expect(code[0]).toHaveAttribute('href', 'https://github.com/michaelespin15-code/housing-rules-search')
  })

  it('lists the 8 documents with their editions', () => {
    openApp()
    const list = screen.getByRole('region', { name: 'The 8 documents it looks in' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(8)
    expect(within(list).getByRole('link', { name: 'ABCs of Housing' })).toHaveAttribute('href', expect.stringContaining('abcs-of-housing.pdf'))
  })

  it('renders no inline style attribute, which the page policy would block', () => {
    const { container } = openApp()
    expect(container.querySelectorAll('[style]')).toHaveLength(0)
  })

  it('keeps the box without a maxlength, so a pasted question is never silently cut', () => {
    openApp()
    expect(screen.getByLabelText('Your question')).not.toHaveAttribute('maxlength')
  })

  it('keeps the result area silent while a saved answer is on show', () => {
    openApp()
    expect(screen.getByRole('region', { name: 'Answer' })).toHaveAttribute('aria-live', 'off')
  })
})

describe('the saved answers', () => {
  it('opens one without sending a request and marks its row', async () => {
    const { ask, user } = openApp()
    await user.click(screen.getByRole('link', { name: 'Can my landlord change the locks on me if I am behind on rent?' }))
    expect(ask).not.toHaveBeenCalled()
    expect(screen.getByRole('heading', { level: 2, name: 'Can my landlord change the locks on me if I am behind on rent?' })).toHaveFocus()
    expect(screen.getByText('Saved answer from the evaluation run')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Can my landlord change the locks on me if I am behind on rent?' })).toHaveAttribute('aria-current', 'true')
    expect(screen.getByRole('link', { name: LATE })).not.toHaveAttribute('aria-current')
  })

  it('shows the two quotes of the deposit answer on one sheet with one source line', async () => {
    const { user } = openApp()
    await user.click(screen.getByRole('link', { name: /two months of rent upfront/ }))
    expect(screen.getAllByRole('blockquote')).toHaveLength(2)
    expect(screen.getAllByText('Edition 11/2025, page 1')).toHaveLength(1)
    expect(screen.getAllByRole('link', { name: 'Read page 1 in the document (PDF)' })).toHaveLength(1)
  })

  it('shows the refusal example with the saved label and no sheet', async () => {
    const { user } = openApp()
    await user.click(screen.getByRole('link', { name: 'What is the average rent for a one bedroom in Brooklyn?' }))
    expect(screen.getByText('Saved answer from the evaluation run')).toBeInTheDocument()
    expect(screen.getByText('The documents do not say.')).toBeInTheDocument()
    expect(screen.queryByRole('blockquote')).not.toBeInTheDocument()
  })

  it('scrolls the opened answer to the top on a phone and to the nearest edge on a wide screen', async () => {
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView')
    useScreenWidth(true)
    const phone = openApp()
    await phone.user.click(screen.getByRole('link', { name: /change the locks/ }))
    expect(scroll).toHaveBeenLastCalledWith({ block: 'start' })
    phone.unmount()
    useScreenWidth(false)
    const wide = openApp()
    await wide.user.click(screen.getByRole('link', { name: /change the locks/ }))
    expect(scroll).toHaveBeenLastCalledWith({ block: 'nearest' })
  })

  it('leaves what was typed in the box', async () => {
    const { user } = openApp()
    await user.type(screen.getByLabelText('Your question'), 'my own words')
    await user.click(screen.getByRole('link', { name: /change the locks/ }))
    expect(screen.getByLabelText('Your question')).toHaveValue('my own words')
  })
})

describe('asking', () => {
  it('shows the question, the answer, the quote and a source link to the page', async () => {
    const { ask, user } = openApp()
    await askQuestion(user, HEAT)
    expect(ask).toHaveBeenCalledWith(HEAT)
    expect(await screen.findByText('Heat answer.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: HEAT })).not.toHaveFocus()
    expect(screen.queryByText('Saved answer from the evaluation run')).not.toBeInTheDocument()
    expect(screen.getByRole('blockquote')).toHaveTextContent(guidePage17.quote)
    expect(screen.getByText("Residential Tenants’ Rights Guide", { selector: '.doc' })).toBeInTheDocument()
    expect(screen.getByText('New York State Attorney General')).toBeInTheDocument()
    expect(screen.getByText('Edition 2021, page 17')).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'Read page 17 in the document (PDF)' })
    expect(link).toHaveAttribute('href', expect.stringContaining('#page=17'))
    expect(screen.getByText('A program checked that these words are on that page. It cannot check that they fit your case, so read the page.')).toBeInTheDocument()
    expect(screen.getByLabelText('Your question')).toHaveValue(HEAT)
  })

  it('lets the white arrive behind a live answer', async () => {
    const { container, user } = openApp(answered(guidePage17))
    await askQuestion(user, HEAT)
    await screen.findByText('Heat answer.')
    expect(container.querySelector('.state.arrived')).not.toBeNull()
  })

  it('does not let the white arrive behind a refusal', async () => {
    const { container, user } = openApp({ kind: 'refused' })
    await askQuestion(user, HEAT)
    await screen.findByText('The documents do not say.')
    expect(container.querySelector('.state')).not.toBeNull()
    expect(container.querySelector('.state.arrived')).toBeNull()
  })

  it('shows two sheets for two pages and says to read both', async () => {
    const { user } = openApp(answered(guidePage17, abcsPage4))
    await askQuestion(user, HEAT)
    await screen.findByText('Heat answer.')
    expect(screen.getAllByRole('blockquote')).toHaveLength(2)
    expect(screen.getByText('A program checked that these words are on those pages. It cannot check that they fit your case, so read both.')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: /^Read page \d+ in the document \(PDF\)$/ })).toHaveLength(2)
  })

  it('gives quotes from one page one sheet and one source line, each quote shown', async () => {
    const second = { ...guidePage17, quote: 'A second sentence from the same page.' }
    const { user } = openApp(answered(guidePage17, second))
    await askQuestion(user, HEAT)
    await screen.findByText('Heat answer.')
    expect(screen.getAllByRole('blockquote')).toHaveLength(2)
    expect(screen.getAllByText('Edition 2021, page 17')).toHaveLength(1)
    expect(screen.getByText(/on that page\./)).toBeInTheDocument()
  })

  it('prints the same words cited twice once, with no repeated key', async () => {
    const complaint = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const { user } = openApp(answered(guidePage17, { ...guidePage17 }))
    await askQuestion(user, HEAT)
    await screen.findByText('Heat answer.')
    expect(screen.getAllByRole('blockquote')).toHaveLength(1)
    expect(complaint).not.toHaveBeenCalled()
    expect(screen.getByRole('blockquote')).not.toHaveClass('long')
  })

  it('uses the small quote size for two quotes or one long quote, and the large one for one short quote', async () => {
    const long = { ...guidePage17, quote: 'x'.repeat(121) }
    const first = openApp(answered(guidePage17))
    await askQuestion(first.user, HEAT)
    await screen.findByText('Heat answer.')
    expect(screen.getByRole('blockquote')).not.toHaveClass('long')
    first.unmount()
    const second = openApp(answered(long))
    await askQuestion(second.user, HEAT)
    await screen.findByText('Heat answer.')
    expect(screen.getByRole('blockquote')).toHaveClass('long')
    second.unmount()
    const third = openApp(answered(guidePage17, { ...guidePage17, quote: 'Short.' }))
    await askQuestion(third.user, HEAT)
    await screen.findByText('Heat answer.')
    for (const quote of screen.getAllByRole('blockquote')) expect(quote).toHaveClass('long')
  }, 20000)

  it('sends the question without the spaces around it', async () => {
    const { ask, user } = openApp()
    await askQuestion(user, `   ${HEAT}   `)
    expect(ask).toHaveBeenCalledWith(HEAT)
  })

  it('shows the waiting state with the button disabled and the question above it', async () => {
    const { user } = openApp(neverFinishes())
    await askQuestion(user, HEAT)
    expect(screen.getByText('Looking for the page. This usually takes a few seconds.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: HEAT })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Looking' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('sends one request for two fast clicks', async () => {
    const { ask, user } = openApp(neverFinishes())
    await user.type(screen.getByLabelText('Your question'), HEAT)
    const button = screen.getByRole('button', { name: 'Ask' })
    fireEvent.click(button)
    fireEvent.click(button)
    await user.dblClick(screen.getByRole('button', { name: 'Looking' }))
    expect(ask).toHaveBeenCalledTimes(1)
  })

  it('sends one request when Enter is pressed twice on the Ask button', async () => {
    const { ask, user } = openApp(neverFinishes())
    await user.type(screen.getByLabelText('Your question'), HEAT)
    screen.getByRole('button', { name: 'Ask' }).focus()
    await user.keyboard('{Enter}{Enter}')
    expect(ask).toHaveBeenCalledTimes(1)
  })

  it('sends one request when the form is submitted twice', async () => {
    const { ask, user } = openApp(neverFinishes())
    await user.type(screen.getByLabelText('Your question'), HEAT)
    fireEvent.submit(screen.getByLabelText('Your question'))
    fireEvent.submit(screen.getByLabelText('Your question'))
    expect(ask).toHaveBeenCalledTimes(1)
  })
})

describe('refused, limited and error', () => {
  it('says the documents do not say, with the next step', async () => {
    const { user } = openApp({ kind: 'refused' })
    await askQuestion(user, 'What is the average rent for a one bedroom in Brooklyn?')
    expect(await screen.findByText('The documents do not say.')).toBeInTheDocument()
    expect(screen.getByText('Nothing on the pages it found could be quoted to answer this, so there is no answer here. Try other words, or ask about one thing at a time.')).toBeInTheDocument()
    expect(screen.queryByText('Saved answer from the evaluation run')).not.toBeInTheDocument()
    expect(screen.queryByRole('blockquote')).not.toBeInTheDocument()
  })

  it('reads the visitor limit as the visitor limit', async () => {
    const { user } = openApp({ kind: 'limited', scope: 'visitor' })
    await askQuestion(user, HEAT)
    expect(await screen.findByRole('heading', { level: 2, name: 'You have used your 20 questions for today.' })).toBeInTheDocument()
    expect(screen.getByText('Everyone on the same internet connection shares the 20. You can ask again after 12:00 am, New York time.')).toBeInTheDocument()
    expect(screen.getByText('You can still open the saved answers.')).toBeInTheDocument()
    expect(screen.queryByText(/Today’s questions are used up/)).not.toBeInTheDocument()
  })

  it('reads the day limit as the day limit', async () => {
    const { user } = openApp({ kind: 'limited', scope: 'day' })
    await askQuestion(user, HEAT)
    expect(await screen.findByRole('heading', { level: 2, name: 'Today’s questions are used up.' })).toBeInTheDocument()
    expect(screen.getByText('This page has one daily limit for all visitors, to keep the cost down. You can ask again after 12:00 am, New York time.')).toBeInTheDocument()
    expect(screen.getByText('You can still open the saved answers.')).toBeInTheDocument()
    expect(screen.queryByText(/You have used your 20 questions/)).not.toBeInTheDocument()
  })

  it('shows the error state and keeps the typed question in the box', async () => {
    const { ask, user } = openApp({ kind: 'error' })
    await askQuestion(user, HEAT)
    expect(await screen.findByRole('heading', { level: 2, name: 'That did not go through.' })).toBeInTheDocument()
    expect(screen.getByText('No answer came back. Your question is still in the box.')).toBeInTheDocument()
    expect(screen.getByLabelText('Your question')).toHaveValue(HEAT)
    ask.mockResolvedValueOnce(answered(guidePage17))
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Heat answer.')).toBeInTheDocument()
    expect(ask).toHaveBeenCalledTimes(2)
    expect(ask).toHaveBeenLastCalledWith(HEAT)
  })

  it('puts keyboard focus in the question box after Try again, not on the page body', async () => {
    const { ask, user } = openApp({ kind: 'error' })
    await askQuestion(user, HEAT)
    await screen.findByText('That did not go through.')
    const retry = later()
    ask.mockReturnValueOnce(retry.result)
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(screen.getByLabelText('Your question')).toHaveFocus()
    retry.finish(answered(guidePage17))
    await screen.findByText('Heat answer.')
    expect(screen.getByLabelText('Your question')).toHaveFocus()
  })

  it('leaves a saved answer one click away after a limit', async () => {
    const { user } = openApp({ kind: 'limited', scope: 'day' })
    await askQuestion(user, HEAT)
    await screen.findByText('Today’s questions are used up.')
    await user.click(screen.getByRole('link', { name: LATE }))
    expect(screen.getByText('Saved answer from the evaluation run')).toBeInTheDocument()
  })
})

describe('the box', () => {
  it('counts characters and starts at 0 of 300', async () => {
    const { user } = openApp()
    expect(screen.getByText('0 of 300 characters')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Your question'), 'abc')
    expect(screen.getByText('3 of 300 characters')).toBeInTheDocument()
  })

  it('asks for a question when the box is empty or only spaces, and sends nothing', async () => {
    const { ask, user } = openApp()
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    expect(screen.getByText('Type a question first.')).toBeInTheDocument()
    expect(screen.getByLabelText('Your question')).toHaveFocus()
    await user.type(screen.getByLabelText('Your question'), '   ')
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    expect(screen.getByText('Type a question first.')).toBeInTheDocument()
    expect(ask).not.toHaveBeenCalled()
  })

  it('says how many characters to cut and sends nothing when over 300', async () => {
    const { ask, user } = openApp()
    await user.click(screen.getByLabelText('Your question'))
    await user.paste('a'.repeat(312))
    expect(screen.getByText('Too long. Cut 12 characters.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    expect(ask).not.toHaveBeenCalled()
  })

  it('allows exactly 300 characters', async () => {
    const { ask, user } = openApp()
    await user.click(screen.getByLabelText('Your question'))
    await user.paste('a'.repeat(300))
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    expect(ask).toHaveBeenCalledTimes(1)
  })

  it('counts characters the way the server does, one for each emoji', async () => {
    const { ask, user } = openApp()
    await user.click(screen.getByLabelText('Your question'))
    await user.paste('😀'.repeat(300))
    expect(screen.getByText('300 of 300 characters')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    expect(ask).toHaveBeenCalledTimes(1)
  })

  it('counts without the spaces around the question', async () => {
    const { user } = openApp()
    await user.click(screen.getByLabelText('Your question'))
    await user.paste(`  ${'a'.repeat(300)}  `)
    expect(screen.getByText('300 of 300 characters')).toBeInTheDocument()
  })

  it('clears the empty-box message when typing starts', async () => {
    const { user } = openApp()
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    await user.type(screen.getByLabelText('Your question'), 'a')
    expect(screen.queryByText('Type a question first.')).not.toBeInTheDocument()
    expect(screen.getByText('1 of 300 characters')).toBeInTheDocument()
  })
})

describe('where the page scrolls and who gets focus', () => {
  it('scrolls the question to the top of a phone when it starts waiting and again when the answer arrives', async () => {
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView')
    useScreenWidth(true)
    const pending = later()
    const { user } = openApp(pending.result)
    await askQuestion(user, HEAT)
    expect(scroll).toHaveBeenLastCalledWith({ block: 'start' })
    scroll.mockClear()
    pending.finish(answered(guidePage17))
    await screen.findByText('Heat answer.')
    expect(scroll).toHaveBeenCalledWith({ block: 'start' })
  })

  it('on a wide screen does not scroll for a wait and uses the nearest edge for the answer', async () => {
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView')
    const pending = later()
    const { user } = openApp(pending.result)
    await askQuestion(user, HEAT)
    expect(scroll).not.toHaveBeenCalled()
    pending.finish(answered(guidePage17))
    await screen.findByText('Heat answer.')
    expect(scroll).toHaveBeenCalledWith({ block: 'nearest' })
  })

  it('takes the cursor out of the box when a question is sent', async () => {
    const { user } = openApp(neverFinishes())
    await user.type(screen.getByLabelText('Your question'), HEAT)
    fireEvent.submit(screen.getByLabelText('Your question'))
    expect(screen.getByLabelText('Your question')).not.toHaveFocus()
  })

  it('does not scroll or move focus when the answer lands while the person is typing again', async () => {
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView')
    useScreenWidth(true)
    const pending = later()
    const { user } = openApp(pending.result)
    await askQuestion(user, HEAT)
    scroll.mockClear()
    await user.click(screen.getByLabelText('Your question'))
    await user.keyboard(' more')
    pending.finish(answered(guidePage17))
    await screen.findByText('Heat answer.')
    await user.keyboard(' words')
    expect(screen.getByLabelText('Your question')).toHaveFocus()
    expect(screen.getByLabelText('Your question')).toHaveValue(`${HEAT} more words`)
    expect(scroll).not.toHaveBeenCalled()
  })

  it('leaves the result area polite while waiting and for a live answer', async () => {
    const pending = later()
    const { user } = openApp(pending.result)
    await askQuestion(user, HEAT)
    expect(screen.getByRole('region', { name: 'Answer' })).toHaveAttribute('aria-live', 'polite')
    pending.finish(answered(guidePage17))
    await screen.findByText('Heat answer.')
    expect(screen.getByRole('region', { name: 'Answer' })).toHaveAttribute('aria-live', 'polite')
  })

  it('goes silent when a saved answer is opened and moves focus to its heading', async () => {
    const { user } = openApp({ kind: 'refused' })
    await askQuestion(user, HEAT)
    await screen.findByText('The documents do not say.')
    await user.click(screen.getByRole('link', { name: LATE }))
    expect(screen.getByRole('region', { name: 'Answer' })).toHaveAttribute('aria-live', 'off')
    expect(screen.getByRole('heading', { level: 2, name: LATE })).toHaveFocus()
  })
})

describe('a saved answer opened while a question is being looked up', () => {
  async function openSavedDuringWait() {
    const pending = later()
    const app = openApp(pending.result)
    await askQuestion(app.user, HEAT)
    await app.user.click(screen.getByRole('link', { name: /change the locks/ }))
    return { ...app, pending }
  }

  it('keeps saying Looking, sends nothing on another click and keeps the saved answer', async () => {
    const { ask, user } = await openSavedDuringWait()
    const button = screen.getByRole('button', { name: 'Looking' })
    expect(button).toHaveAttribute('aria-disabled', 'true')
    await user.click(button)
    expect(ask).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('heading', { level: 2, name: /change the locks/ })).toBeInTheDocument()
    expect(screen.getByText('Saved answer from the evaluation run')).toBeInTheDocument()
  })

  it('leaves the saved answer open when the reply lands and offers a button for it', async () => {
    const { pending } = await openSavedDuringWait()
    expect(screen.queryByRole('button', { name: 'Your answer is ready. Show it' })).not.toBeInTheDocument()
    pending.finish(answered(guidePage17))
    expect(await screen.findByRole('button', { name: 'Your answer is ready. Show it' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ask' })).not.toHaveAttribute('aria-disabled')
    expect(screen.getByText('Saved answer from the evaluation run')).toBeInTheDocument()
    expect(screen.queryByText('Heat answer.')).not.toBeInTheDocument()
  })

  it('announces the button from a status element that is on the page before the reply lands', async () => {
    const { pending } = await openSavedDuringWait()
    const status = screen.getByRole('status')
    expect(status).toBeEmptyDOMElement()
    pending.finish(answered(guidePage17))
    const button = await screen.findByRole('button', { name: 'Your answer is ready. Show it' })
    expect(screen.getByRole('status')).toBe(status)
    expect(status).toContainElement(button)
  })

  it('keeps the button while another saved answer is opened', async () => {
    const { pending, user } = await openSavedDuringWait()
    pending.finish(answered(guidePage17))
    await screen.findByRole('button', { name: 'Your answer is ready. Show it' })
    await user.click(screen.getByRole('link', { name: /two months of rent upfront/ }))
    expect(screen.getByRole('button', { name: 'Your answer is ready. Show it' })).toBeInTheDocument()
  })

  it('shows the live result and moves focus to its heading when the button is pressed', async () => {
    const { pending, user } = await openSavedDuringWait()
    pending.finish(answered(guidePage17))
    await user.click(await screen.findByRole('button', { name: 'Your answer is ready. Show it' }))
    expect(screen.getByText('Heat answer.')).toBeInTheDocument()
    expect(screen.queryByText('Saved answer from the evaluation run')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Your answer is ready. Show it' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: HEAT })).toHaveFocus()
  })

  const readyLabels: [string, AskResult, string][] = [
    ['refused', { kind: 'refused' }, 'Your answer is ready. Show it'],
    ['limited', { kind: 'limited', scope: 'day' }, 'No answer came back. Show why'],
    ['an error', { kind: 'error' }, 'No answer came back. Show why'],
  ]

  it.each(readyLabels)('words the button truthfully for %s', async (_name, result, label) => {
    const { pending } = await openSavedDuringWait()
    pending.finish(result)
    expect(await screen.findByRole('button', { name: label })).toBeInTheDocument()
  })

  it('shows a result that landed while the wait was on show without any button', async () => {
    const pending = later()
    const { user } = openApp(pending.result)
    await askQuestion(user, HEAT)
    pending.finish(answered(guidePage17))
    await screen.findByText('Heat answer.')
    expect(screen.queryByRole('button', { name: 'Your answer is ready. Show it' })).not.toBeInTheDocument()
  })
})

describe('the error state tells the truth', () => {
  it('says the question is still in the box only while it is', async () => {
    const { user } = openApp({ kind: 'error' })
    await askQuestion(user, HEAT)
    await screen.findByText('No answer came back. Your question is still in the box.')
    await user.type(screen.getByLabelText('Your question'), ' and more')
    expect(screen.queryByText(/Your question is still in the box/)).not.toBeInTheDocument()
    expect(screen.getByText('No answer came back.')).toBeInTheDocument()
  })

  it('sends the question that failed when Try again is pressed, not what is in the box now', async () => {
    const { ask, user } = openApp({ kind: 'error' })
    await askQuestion(user, HEAT)
    await screen.findByText('That did not go through.')
    await user.clear(screen.getByLabelText('Your question'))
    await user.type(screen.getByLabelText('Your question'), 'something else entirely')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(ask).toHaveBeenLastCalledWith(HEAT)
  })
})
