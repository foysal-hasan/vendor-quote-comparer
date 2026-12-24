# API of Vendor quote comparer

Create a key on the account page and send it as `Authorization: Bearer <key>`. Errors have a `code` and a `message` that can be shown to people. A running service describes every field at `/docs`.

| Status | Meaning |
|---|---|
| 202 | Accepted; the result follows in the background |
| 401, 403 | Not signed in, or not allowed |
| 402 | A limit of the plan is reached |
| 404 | Not found, also for things of other customers |
| 409 | Somebody else changed it first |
| 422 | The input cannot be used; the message says why |
| 429 | Too many requests; `Retry-After` says how long to wait |

## Vendor quote comparer

| Route | What it does |
|---|---|
| `GET /api/v1/vendor-quote-comparer/comparisons` | Your comparisons, newest first. |
| `POST /api/v1/vendor-quote-comparer/comparisons` | Name what you need to buy, with quantities and units. Quotes are added afterwards. |
| `GET /api/v1/vendor-quote-comparer/comparisons/{comparison_id}` | The quotes, the ranking, what is missing and what to ask each vendor. |
| `DELETE /api/v1/vendor-quote-comparer/comparisons/{comparison_id}` | Deletes the comparison with its quotes. |
| `PUT /api/v1/vendor-quote-comparer/comparisons/{comparison_id}/settings` | Weights, the yearly cost of money, and your own exchange rates with their dates. |
| `GET /api/v1/vendor-quote-comparer/comparisons/{comparison_id}/export.csv` | The ranking as CSV: one row per amount, with the line of the quote that proves it. |
| `POST /api/v1/vendor-quote-comparer/comparisons/{comparison_id}/quotes` | Reading runs in the background. Read the comparison until no quote has the status `reading`. |
| `GET /api/v1/vendor-quote-comparer/comparisons/{comparison_id}/quotes/{quote_id}` | The text of a quote as it was pasted. |
| `PUT /api/v1/vendor-quote-comparer/comparisons/{comparison_id}/quotes/{quote_id}` | Saves a corrected text and reads it again in the background. |
| `DELETE /api/v1/vendor-quote-comparer/comparisons/{comparison_id}/quotes/{quote_id}` | Removes one vendor from the comparison. |

## Sign in

| Route | What it does |
|---|---|
| `POST /api/v1/auth/register` | Create an account and an organization. Always answers the same, also when the address is known. |
| `POST /api/v1/auth/verify` | Confirm an email address with the token from the message. |
| `POST /api/v1/auth/login` | Sign in and get the session cookie. |
| `POST /api/v1/auth/logout` | End this session. |
| `POST /api/v1/auth/request-reset` | Send a link for a new password, if the account exists. |
| `POST /api/v1/auth/reset` | Choose a new password with the token from the message. Ends every session. |
| `POST /api/v1/auth/accept-invitation` | Join an organization with the token from the invitation. |

## Account

| Route | What it does |
|---|---|
| `GET /api/v1/account/me` | Who is signed in, and for which organization. |
| `GET /api/v1/account/members` | The people in your organization. |
| `POST /api/v1/account/invitations` | Invite somebody by email. Needs the admin role. |
| `DELETE /api/v1/account/members/{user_id}` | Remove somebody from your organization. Needs the admin role. |
| `GET /api/v1/account/api-keys` | Your organization's API keys, without the keys themselves. |
| `POST /api/v1/account/api-keys` | Create a key for your own programs. It is shown only once. |
| `DELETE /api/v1/account/api-keys/{key_id}` | Make a key useless at once. |
| `GET /api/v1/account/ai-usage` | AI cost of your organization this month, and its limit. |
| `GET /api/v1/account/history` | The latest 100 changes to members, keys and plan. |
| `GET /api/v1/products` | The products of this service. |
