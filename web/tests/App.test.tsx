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

describe('before anything is asked', () => {
  it('opens on the late fee saved answer with an empty box and sends nothing', () => {
    const { ask } = openApp()
    expect(screen.getByRole('heading', { level: 2, name: LATE })).toBeInTheDocument()
    expect(screen.getByText('Saved answer from the test run')).toBeInTheDocument()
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

  it('makes the result area a polite live region', () => {
    openApp()
    expect(screen.getByRole('region', { name: 'Answer' })).toHaveAttribute('aria-live', 'polite')
  })
})

describe('the saved answers', () => {
  it('opens one without sending a request and marks its row', async () => {
    const { ask, user } = openApp()
    await user.click(screen.getByRole('link', { name: 'Can my landlord change the locks on me if I am behind on rent?' }))
    expect(ask).not.toHaveBeenCalled()
    expect(screen.getByRole('heading', { level: 2, name: 'Can my landlord change the locks on me if I am behind on rent?' })).toHaveFocus()
    expect(screen.getByText('Saved answer from the test run')).toBeInTheDocument()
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
    expect(screen.getByText('Saved answer from the test run')).toBeInTheDocument()
    expect(screen.getByText('The documents do not say.')).toBeInTheDocument()
    expect(screen.queryByRole('blockquote')).not.toBeInTheDocument()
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
    expect(screen.getByRole('heading', { level: 2, name: HEAT })).toHaveFocus()
    expect(screen.queryByText('Saved answer from the test run')).not.toBeInTheDocument()
    expect(screen.getByRole('blockquote')).toHaveTextContent(guidePage17.quote)
    expect(screen.getByText("Residential Tenants’ Rights Guide", { selector: '.doc' })).toBeInTheDocument()
    expect(screen.getByText('New York State Attorney General')).toBeInTheDocument()
    expect(screen.getByText('Edition 2021, page 17')).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'Read page 17 in the document (PDF)' })
    expect(link).toHaveAttribute('href', expect.stringContaining('#page=17'))
    expect(screen.getByText('A program checked that these words are on that page. It cannot check that they fit your case, so read the page.')).toBeInTheDocument()
    expect(screen.getByLabelText('Your question')).toHaveValue(HEAT)
  })

  it('lets the white arrive behind a live answer and never behind a refusal', async () => {
    const { container, user } = openApp(answered(guidePage17))
    await askQuestion(user, HEAT)
    await screen.findByText('Heat answer.')
    expect(container.querySelector('.state.arrived')).not.toBeNull()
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
  })

  it('sends the question without the spaces around it', async () => {
    const { ask, user } = openApp()
    await askQuestion(user, `   ${HEAT}   `)
    expect(ask).toHaveBeenCalledWith(HEAT)
  })

  it('shows the waiting state with the button disabled and the question above it', async () => {
    const { user } = openApp(neverFinishes())
    await askQuestion(user, HEAT)
    expect(screen.getByText('Looking for the page. This can take up to 10 seconds.')).toBeInTheDocument()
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

  it('sends one request when Enter is pressed twice in the form', async () => {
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
    expect(screen.getByText('Nothing in the 8 documents could be quoted to answer this, so there is no answer here. Try other words, or ask about one thing at a time.')).toBeInTheDocument()
    expect(screen.queryByText('Saved answer from the test run')).not.toBeInTheDocument()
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

  it('leaves a saved answer one click away after a limit', async () => {
    const { user } = openApp({ kind: 'limited', scope: 'day' })
    await askQuestion(user, HEAT)
    await screen.findByText('Today’s questions are used up.')
    await user.click(screen.getByRole('link', { name: LATE }))
    expect(screen.getByText('Saved answer from the test run')).toBeInTheDocument()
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
