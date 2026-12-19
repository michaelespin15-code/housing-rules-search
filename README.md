# housing-rules-search

Ask a New York City housing question in plain English. You get an answer with the official document, edition, page and a link, or "The documents do not say." Not legal advice: it points to official documents and their editions, and rules change.

The point of the repo is the measurement. On 47 written questions it compares three ways to find the right page (keyword, vector, both merged) and counts how often the answer is backed by that page and how often it correctly refuses.

## One real question

```
$ housing-search ask "My landlord charged me 75 dollars because my rent was 3 days late. Can they do that?"
No, your landlord cannot charge you $75 for a late fee because the maximum they can charge is $50 or 5% of your monthly rent, whichever is less. [...]
Source: Residential Tenants' Rights Guide, edition 2021, page 17: https://ag.ny.gov/sites/default/files/tenants_rights.pdf#page=17
```

Both facts it uses, the $50 or 5% cap and "late only after five days", are on page 17 of that guide.

## Results

Run on 2026-12-19 with 3 runs per question and method, gpt-4o-mini at temperature 0.3, whole-page units, top 5 pages given to the model. "Top 1" counts only the questions with one expected page. A run that crashed or hit the spend ceiling counts as a failure in every rate (none did). Percentages are the mean over 3 runs, the range in brackets when runs differed. Total spend for everything below, including indexing and prompt checks: $0.22 of a $0.50 ceiling.

Test questions: 16

| Method | Page in top 1 (of 8 one-page questions) | Page in top 5 (of 10 answerable) | Answer cites the expected page (of 10) | Key phrase in answer (of 8) | Correct refusals (of 6) | Wrong refusals (of 10) |
|---|---|---|---|---|---|---|
| keyword | 6/8 | 10/10 | 77% (70-80) | 83% (75-88) | 94% (83-100) | 13% (10-20) |
| vector | 7/8 | 10/10 | 90% | 100% | 100% | 0% |
| hybrid | 8/8 | 10/10 | 90% | 100% | 83% | 0% |

Dev questions: 31

| Method | Page in top 1 (of 14 one-page questions) | Page in top 5 (of 19 answerable) | Answer cites the expected page (of 19) | Key phrase in answer (of 16) | Correct refusals (of 12) | Wrong refusals (of 19) |
|---|---|---|---|---|---|---|
| keyword | 8/14 | 14/19 | 53% (47-58) | 69% (62-75) | 92% | 14% (11-21) |
| vector | 10/14 | 19/19 | 79% | 94% | 92% | 0% |
| hybrid | 9/14 | 18/19 | 75% (63-84) | 83% (75-88) | 92% | 9% (5-16) |

| Method | Seconds per answer | Dollars per answer | Unfinished answers |
|---|---|---|---|
| keyword | 1.66 s | $0.00045 | 0 |
| vector | 1.63 s | $0.00042 | 0 |
| hybrid | 1.64 s | $0.00045 | 0 |

Reading it:
- The test set is 16 questions: 10 answerable, 6 that should be refused. Ten questions cannot separate methods. All three find the right page in the top 5 for all 10; the differences are in top 1 (keyword 6 of 8, vector 7, hybrid 8) and in the answers.
- On the 31 dev questions the picture is clearer: vector found the page in the top 5 for 19 of 19, hybrid 18, keyword 14. Keyword search is the simplest method and it is a real baseline, not a strawman, but it lost on tenant wording ("radiator is ice cold" finds the phone-number page, not the heat page).
- Hybrid did not beat vector alone: same answer rates on test, one more miss in the top 5 on dev. Its top-1 was better on test (8 of 8 against 7) and worse on dev (9 of 14 against 10).
- On the test set keyword ties the others on page in the top 5 and is behind on top 1, on citing the expected page and on wrong refusals. It beats hybrid on correct refusals (94% against 83%) only because it answers less often.
- Questions that need two documents are the weak spot: the model usually cites one of them, so "cites the expected page" counts it as a miss.

## How it works

1. `download` fetches 8 official PDFs listed in `sources.json` with URL, edition and checksum. The documents are not in the repo.
2. `ingest` extracts text page by page. A chunk never crosses a page, so every hit has an exact page number. I tried whole page, 250 words and 120 words on the dev questions only (`evals/results/chunk-sweep.json`); whole page won for all three methods.
3. `search` is BM25 (own code, light stemming, stop words), cosine on text-embedding-3-small vectors held in a numpy array, and reciprocal rank fusion of the two. Top 5 means 5 different pages.
4. `answer` gives the top 5 pages to gpt-4o-mini as numbered passages. Code then checks that every cited passage was retrieved and every quoted phrase appears in it. Any failure returns "The documents do not say."
5. A hard ceiling of $0.50 is enforced in code before every paid call, from a ledger kept on disk.

## Run it

```
pip install -e ".[test]"
python -m pytest -q                     # offline: fake model, small fixtures
export OPENAI_API_KEY=...               # only for the commands below
housing-search download && housing-search ingest && housing-search index
housing-search ask "How many days does a landlord have to return a security deposit?"
housing-search eval && housing-search report
```

`docker build -t housing-search .` builds the same command line.

## Limits

- The check proves a quote is on a retrieved page. It does not prove the quote supports the claim. Example: asked about a monthly pet fee (the documents say nothing about fees) hybrid answered "cannot charge a monthly pet fee" and quoted the pets page, 3 runs out of 3.
- Questions, expected pages and key phrases were written and checked against the extracted page text by one reader, so they carry one reader's judgement. None was changed after the first commit of `evals/questions.jsonl`.
- Before the final run I changed the answer prompt once (added "cite each passage that adds something") after a dev-set run. The test set was not run until after that.
- "Key phrase in answer" is a string match, so a correct answer worded differently counts as a miss. Answer correctness was not graded beyond that match and the cited-page check.
- Documents are 2021 to 2025 editions. The 2021 guides conflict with newer fact sheets in places (broker fees, night heat, window guard ages); the answer names the edition but does not resolve the conflict.
- Page numbers are PDF page positions, which match the printed numbers in the two long guides.
- English only, 8 documents, no web interface, no chat memory.
