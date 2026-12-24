# Vendor quote comparer

Put vendor quotes on the same basis and see what to ask before you sign.

![Three quotes side by side, with the total for the same quantities, the ranking and the open questions](docs/images/main.png)

## What it does

You ask three vendors for a price and get three different answers: other pack sizes, another currency, tax in or out,
delivery extra or not mentioned. This tool puts them on the same basis. It is for people who buy for a small company.

- List what you need: name, quantity, unit. Paste the text of each quote or email.
- See the cost for **your** quantity, in whole packs, with delivery, fees, discounts, minimum orders, tax and the value
  of the payment terms.
- Open any amount to see the line of the quote it came from.
- See what to ask each vendor: missing terms, contract traps, priced lines that are not in the total.
- Weigh cost, lead time, warranty and payment. The page says whether another weight would change the winner.
- Enter your own exchange rates, with their dates. Without a rate, a quote in another currency is not ranked.
- Download the comparison as CSV. Your whole team sees the same comparisons.

## How it works

```
quote text ── reader (rules, or AI and checks) ──► items, terms, warnings, each with its line
                                                          │
your list of needs ──────────────► matching by words ◄────┘
                                          │
       packs × price − discount + delivery + fees − tax − value of credit = comparable total
                                          │
                       score for cost, lead time, warranty, payment ──► ranking
```

A background job reads the quote. The totals and the ranking are calculated each time you open the page, so a new
weight or rate counts at once. The score of a vendor is relative to the best vendor in the same comparison: the
cheapest gets 100 for cost, the longest warranty 100 for warranty. A term that is not stated scores 0.

## Where AI is used, and how it is checked

Reading with AI is optional, per quote. It is meant for emails that are not a list. The model returns items and terms,
each with a passage copied from the quote. Code then checks every fact: the passage must be in the quote, and the price,
pack size and term must be numbers in that passage. Free delivery needs words that say so. A fact that fails is dropped
and listed. Currency, tax wording and contract warnings always come from the rules.

The model does no arithmetic and no ranking. Without AI, or when it fails, the rules read the quote and the page says so.
The checks are tested with prepared answers. Output of the live model has not been tried.

## Try it with the API

Create a key on the account page. The outputs are shortened.

```sh
curl $URL/api/v1/vendor-quote-comparer/comparisons -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"name": "Gloves", "currency": "USD", "needs": [{"name": "Nitrile gloves", "quantity": 5000, "unit": "each"}]}'
# {"id":"01a2a696-c4d2-774a-bae1-b9872b06145f","name":"Gloves","currency":"USD", ... "quotes":[],"ranked":[]}

curl $URL/api/v1/vendor-quote-comparer/comparisons/$ID/quotes -H "Authorization: Bearer $KEY" \
  -H 'Content-Type: application/json' -d '{"vendor": "Harbour", "text":
  "Nitrile gloves, box of 100 each - $7.90 per box\nDelivery: $65.00, free over $1,500.00\nPayment terms: Net 30"}'
# {"id":"01a2a696-...", "quotes":[{"vendor":"Harbour","status":"reading","run":1, ...}], ...}

curl $URL/api/v1/vendor-quote-comparer/comparisons/$ID -H "Authorization: Bearer $KEY"
# "ranked":[{"vendor":"Harbour","lines":[{"need":"Nitrile gloves","packs":50,"pack_price":"7.9000","cost":"395.00",
#   "evidence":"Nitrile gloves, box of 100 each - $7.90 per box"}],
#   "steps":[{"label":"Goods","amount":"395.00"},{"label":"Delivery","amount":"65.00"},
#            {"label":"Value of 30 days' credit at 8% a year","amount":"-3.02"}],
#   "invoice":"460.00","total":"456.98",
#   "flags":["The quote does not say whether tax is included. Treated as excluded.", ...]}]
```

## Limits

- **The rules read English**, one item or term per line. In other languages, items may be read but terms such as delivery
  and tax are not. Try the AI reading for those.
- Plain text only. There is no PDF, Word or Excel upload: copy the text.
- Items are matched to your needs by shared words. A line with only some of the words is used when no better one exists,
  and the page asks you to check it. Another name for the same thing (“serviettes” for “napkins”) is not found.
- Price tiers are not understood. In “5+ boxes $7.50, 50+ boxes $6.90” the last price counts, and the page says so.
- A quantity with one amount, such as “50 boxes of gloves, $395.00”, is read as the price of one box, with a warning.
- “$” means US dollars unless the quote names one other dollar.
- “1.250” can mean 1250 or 1.25. Such amounts are flagged.
- Missing delivery and missing tax wording do not stop a ranking. They are flagged, and the total may be too low.
- Longer payment terms count twice: they lower the comparable total, and they have a weight of their own. Set the payment
  weight or the yearly cost of money to 0 if you want only one of them.
- The expiry date of a quote is not read.
- The CSV holds amounts and evidence, not the questions to ask.
- Sizes: 50 needs and 20 quotes per comparison, 50,000 characters and 300 items per quote, 1,000 characters per line for
  the rules. Units: mass, volume, length and pieces, listed on the page.

## Data and privacy

Stored: the comparison, the pasted text of each quote, what was read from it, and who saved it. Everyone in your
organization can see and change it. It stays until somebody deletes it.

Only when you tick “Read with AI”, the text of that quote and the names of your needs are sent to Anthropic. Vendor
names that are not in the text, quantities and weights are not sent.

Deleting a quote or a comparison removes its rows at once. Daily backups keep them for up to 14 more days.


## Run it on your computer

Needs [uv](https://docs.astral.sh/uv/) and Docker or Podman.

```sh
uv sync
deploy/dev.sh up                                                        # database, Redis, migrations
uv run uvicorn --factory entrypoints.api:create --port 8000 --reload    # http://127.0.0.1:8000
uv run platform-worker                                                  # in a second terminal
```

Sign up on the page. Without a mail server, the link to confirm your address is printed in the worker's log.
Everything except the AI features works without a key. To switch them on, set `ANTHROPIC_API_KEY` for the worker.

## Put it online

```sh
deploy/setup.sh                 # asks for domain, email and AI settings; creates passwords
deploy/deploy.sh --monitoring   # builds, backs up, migrates and starts everything with HTTPS
```

One server with 2 CPUs and 4 GB memory is enough to start. [docs/OPERATIONS.md](docs/OPERATIONS.md) covers the first
deployment, updates and undoing them, backups and restore, and what to do when something is wrong.

## What it comes with

| Part | What it does |
|---|---|
| Accounts | Sign-up, email confirmation, password reset, teams with roles, API keys, history |
| Separate customers | Every query names the customer, and Postgres row-level security enforces it again |
| AI spending limits | Per customer and for the whole service, reserved before each call |
| Background jobs | A queue in Postgres, saved together with the change that needs it |
| Monitoring | Grafana dashboard, Prometheus, and warnings by email: errors, speed, jobs, AI cost, database, disk, backups |
| Backups | Every day, checked when they are made, with a tested restore script |
| Build | GitHub checks lint, types and all tests against real Postgres and Redis, then publishes the image |

## Code

```
src/
  products/vendor_quote_comparer/
    domain/             rules and calculations, without any framework
    application/        use cases, and the interfaces they need
    infrastructure/     Postgres and other outside systems
    api/  web/          HTTP routes, pages
  foundation/           accounts, limits, jobs, AI access, in the same layers
  entrypoints/          API server, worker, operator's commands
migrations/  deploy/  tests/  docs/
```

- [API](docs/API.md): every route. A running service describes each field at `/docs`.
- [Architecture](docs/ARCHITECTURE.md): how the parts work together, and why.

```sh
uv run ruff check . && uv run mypy && uv run pytest -q -n 4    # needs deploy/dev.sh up
```

## Not included

- Payments. Plans exist and are enforced; an operator sets them with `platform-admin set-plan`.
- Terms of service and a privacy policy. You need both before you take customers. Customers' texts are sent to
  Anthropic for the AI features, so name it as a processor of their data.
- Two-factor sign-in, single sign-on, and running on more than one server without changes to `compose.yaml`.

This repository is generated from a larger one that shares the foundation between products.
