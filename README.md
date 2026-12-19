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

Run on 2026-12-19 with 3 runs per question and method, gpt-4o-mini at temperature 0.3, whole-page units, top 5 pages given to the model. "Top 1" counts only the questions with one expected page. A run that crashed or hit the spend ceiling counts as a failure in every rate (none did). Percentages are the mean over 3 runs, the range in brackets when runs differed. Total spend, including indexing, prompt checks and an earlier full run: $0.40 of a $0.50 ceiling.

Test questions: 16

| Method | Page in top 1 (of 8 one-page questions) | Page in top 5 (of 10 answerable) | Answer cites the expected page (of 10) | Key phrase in answer (of 8) | Correct refusals (of 6) | Wrong refusals (of 10) |
|---|---|---|---|---|---|---|
| keyword | 6/8 | 10/10 | 87% (80-90) | 96% (88-100) | 100% | 3% (0-10) |
| vector | 7/8 | 10/10 | 90% | 100% | 100% | 0% |
| hybrid | 8/8 | 10/10 | 90% | 100% | 83% | 0% |

Dev questions: 31

| Method | Page in top 1 (of 14 one-page questions) | Page in top 5 (of 19 answerable) | Answer cites the expected page (of 19) | Key phrase in answer (of 16) | Correct refusals (of 12) | Wrong refusals (of 19) |
|---|---|---|---|---|---|---|
| keyword | 8/14 | 14/19 | 51% (47-53) | 67% (62-69) | 92% | 18% (11-21) |
| vector | 10/14 | 19/19 | 77% (74-79) | 92% (88-94) | 92% | 2% (0-5) |
| hybrid | 9/14 | 18/19 | 74% | 85% (81-88) | 92% | 5% |

| Method | Seconds per answer | Dollars per answer | Unfinished answers |
|---|---|---|---|
| keyword | 1.54 s | $0.00045 | 0 |
| vector | 1.58 s | $0.00042 | 0 |
| hybrid | 1.61 s | $0.00045 | 0 |

What the numbers say:
- On the 31 dev questions vector search found the page in the top 5 for 19 of 19, hybrid 18, keyword 14. Keyword search loses on tenant wording: "radiator is ice cold" finds a page of phone numbers, not the heat page.
- Hybrid did not beat vector alone. Its top 1 is better on test (8 of 8 against 7) and worse on dev (9 of 14 against 10).
- The test set is too small to rank the methods. There keyword ties the others on page in the top 5. The whole evaluation was run twice with the same prompt and search, and keyword's wrong refusals on the test set went from 13% to 3%; no vector or hybrid test rate moved. The first run is in `evals/results/first-run.json`.

What reading the answers showed (all 89 given on the test questions, and vector's 56 on the dev questions):
- A right page does not make a right answer. On the bedbug question 2 of 9 answers sent the tenant to form DBB-N, which is the owner's notice. The complaint form is DBB-NO. Both answers cite the expected pages and count as correct in the table.
- Keyword search answered "my landlord keeps calling to pay me to leave" from a page about manufactured home parks, 3 of 3 times. Every quote was real, so the citation check passed it.
- All 9 answers to dev questions that should have been refused say the exact figure is not given, or send the reader to the board that sets it. They still count as failures, because the program should have refused.
- 9 of the 15 wrong refusals came from the code, which turned down the model's reply, and 6 from the model.

The 47 questions were asked once more through the web handler, on my machine and not on AWS (`evals/results/web.json`). On the test questions the documents can answer, 80% of answers cite an expected page, against 90% in the saved vector runs: the bedbug question, answered in all 9 saved runs, was refused. Correct refusals stayed at 100%. That run cost $0.02, was made before the number rule below and keeps no quotes, so it was not re-checked; all 409 quotes in the saved runs pass the rule.

## How it works

1. `download` fetches 8 official PDFs listed in `sources.json` with URL, edition and checksum. The documents are not in the repo.
2. `ingest` extracts text page by page. A chunk never crosses a page, so every hit has an exact page number. Whole page, 250 words and 120 words were compared on the dev questions only (`evals/results/chunk-sweep.json`); whole page won for all three methods.
3. `search` is BM25 (own code, light stemming, stop words), cosine on text-embedding-3-small vectors held in a numpy array, and reciprocal rank fusion of the two. Top 5 means 5 different pages.
4. `answer` gives the top 5 pages to gpt-4o-mini as numbered passages. Code then checks that every cited passage was retrieved and every quoted phrase appears in it; a quote may not cut a number, so "5 days" does not match a page that says "15 days". Any failure returns "The documents do not say."
5. A hard ceiling of $0.50 is enforced in code before every paid call, from a ledger kept on disk.

## Run it

```
pip install -e ".[test]"
python -m pytest -q                     # fake model, small fixtures; the package tests download two wheels
export OPENAI_API_KEY=...               # only for the commands below
housing-search download && housing-search ingest && housing-search index
housing-search ask "How many days does a landlord have to return a security deposit?"
housing-search eval && housing-search report
docker build -t housing-search .        # the same command line in a container
docker run --rm -e OPENAI_API_KEY -v "$PWD/data:/data" housing-search ask "Who pays the broker fee?"
```

## Hosting

`infra/` describes hosting for a small public page that sends questions to this search code: a one-time CloudShell script (`bootstrap.sh`) that makes the state bucket, a deploy role only `main` can assume and a $5 cost alert, Terraform (`main.tf`) for the function, its counter table and CloudFront, and `.github/workflows/deploy.yml`. It is validated, not applied: nothing has been deployed from it. The page keeps no question text. The log holds one JSON line per request from the code, plus Lambda's own warnings and errors, and CloudFront access logs are off. To deploy, in this order:
1. Run `bash infra/bootstrap.sh` once in AWS CloudShell. It prints three values.
2. In GitHub, set the secret `AWS_ROLE_ARN` and the variables `AWS_BUCKET` and `AWS_REGION` to them.
3. Run the index workflow, then the deploy workflow (a push to main also runs it). The index comes first because the deploy workflow packages it from the bucket and stops without it.

## Limits

- The check proves a quote is on a retrieved page. It does not prove the quote supports the claim. Example: asked about a monthly pet fee (the documents say nothing about fees) hybrid answered "cannot charge a monthly pet fee" and quoted the pets page, 3 runs out of 3.
- Questions, expected pages and key phrases were written and checked against the extracted page text by one reader, so they carry one reader's judgement. No question, page or phrase has changed since the first commit of `evals/questions.jsonl`. After the first full run one question that asks for two numbers was marked as needing both; it passes either way.
- Before the final run I changed the answer prompt once (added "cite each passage that adds something") after a dev-set run. The test set was not run until after that.
- "Key phrase in answer" is a string match, so a correct answer worded differently counts as a miss. Nothing else about an answer is graded automatically.
- Documents are 2021 to 2025 editions. The 2021 guides conflict with newer fact sheets in places (broker fees, night heat, window guard ages); the answer names the edition but does not resolve the conflict.
- Page numbers are PDF page positions, which match the printed numbers in the two long guides.
- English only, 8 documents, no chat memory. The page is in `web/` and is not online yet.
- The page takes 300 characters a question, 20 questions a day per connection and 200 a day in total, and it refuses when the counter cannot be read. The counter table holds a hashed address for about two days; questions are not stored.
