import { ask, bodyFor, sha256Hex } from '../src/lib/ask'

const KNOWN_BODY = '{"question":"What is the late fee?"}'
const KNOWN_HASH = '05e7643feec5ecabb85badb20d884f32eceeb9297a7d47cc8802b59bacd67edc'

const oneSource = {
  title: 'Guide A',
  publisher: 'Test Agency',
  edition: '2020',
  page: 3,
  url: 'https://example.test/a.pdf#page=3',
  quote: 'A late fee may not be more than $50.',
}

function jsonReply(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
}

function replyWith(response: Response | Error) {
  const fetchMock = vi.fn<typeof fetch>(() => (response instanceof Error ? Promise.reject(response) : Promise.resolve(response)))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('the request', () => {
  it('hashes the body with SHA-256 and sends the hash as x-amz-content-sha256', async () => {
    expect(await sha256Hex(KNOWN_BODY)).toBe(KNOWN_HASH)
    const fetchMock = replyWith(jsonReply(200, { status: 'refused' }))
    await ask('What is the late fee?')
    const [, init] = fetchMock.mock.calls[0] ?? []
    expect(init?.body).toBe(KNOWN_BODY)
    expect(new Headers(init?.headers).get('x-amz-content-sha256')).toBe(KNOWN_HASH)
  })

  it('hashes the UTF-8 bytes, not the characters', async () => {
    expect(await sha256Hex('{"question":"café"}')).toBe('4907e7eab5591e5c60bd459ac41287ebc3d2dc25d59a85563d56cafdb8de821c')
  })

  it('posts JSON to /api/ask with the trimmed question in the body and nowhere in the url', async () => {
    const fetchMock = replyWith(jsonReply(200, { status: 'refused' }))
    await ask('  What is the late fee?  ')
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe('/api/ask')
    expect(init?.method).toBe('POST')
    expect(new Headers(init?.headers).get('content-type')).toBe('application/json')
    expect(init?.body).toBe(bodyFor('  What is the late fee?  '))
    expect(init?.body).toBe(KNOWN_BODY)
  })
})

describe('the replies', () => {
  it('reads an answered reply with its sources', async () => {
    replyWith(jsonReply(200, { status: 'answered', answer: 'No.', sources: [oneSource], notice: 'x' }))
    expect(await ask('q')).toEqual({ kind: 'answered', answer: 'No.', sources: [oneSource] })
  })

  it('reads a refused reply', async () => {
    replyWith(jsonReply(200, { status: 'refused', message: 'The documents do not say.', notice: 'x' }))
    expect(await ask('q')).toEqual({ kind: 'refused' })
  })

  it('reads the two limits apart', async () => {
    replyWith(jsonReply(429, { status: 'limited', scope: 'visitor' }))
    expect(await ask('q')).toEqual({ kind: 'limited', scope: 'visitor' })
    replyWith(jsonReply(429, { status: 'limited', scope: 'day' }))
    expect(await ask('q')).toEqual({ kind: 'limited', scope: 'day' })
  })

  it.each([
    ['a 400', jsonReply(400, { status: 'error', code: 'bad_question' })],
    ['a 503', jsonReply(503, { status: 'error', code: 'unavailable' })],
    ['a 404', jsonReply(404, { status: 'error', code: 'not_found' })],
    ['a gateway page', new Response('<html>Bad gateway</html>', { status: 502, headers: { 'content-type': 'text/html' } })],
    ['a page that is not JSON with a 200', new Response('<html>hello</html>', { status: 200 })],
    ['a limit with an unknown scope', jsonReply(429, { status: 'limited', scope: 'moon' })],
    ['a limit with a 200', jsonReply(200, { status: 'limited', scope: 'day' })],
    ['an answer with no sources', jsonReply(200, { status: 'answered', answer: 'No.', sources: [] })],
    ['an answer whose source lacks a quote', jsonReply(200, { status: 'answered', answer: 'No.', sources: [{ ...oneSource, quote: undefined }] })],
    ['an answer whose page is a string', jsonReply(200, { status: 'answered', answer: 'No.', sources: [{ ...oneSource, page: '3' }] })],
    ['an unknown status', jsonReply(200, { status: 'maybe' })],
    ['a list', jsonReply(200, [])],
    ['a lost connection', new TypeError('Failed to fetch')],
  ])('shows the error state for %s', async (_name, response) => {
    replyWith(response)
    expect(await ask('q')).toEqual({ kind: 'error' })
  })
})
