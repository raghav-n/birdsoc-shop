# Bot API

Server-to-server API for the Society's Telegram bot. singaporebirds.com calls it to do
something in the shop as a member of staff: with that person's permissions, through the
console's own endpoints, and under their name in the activity log ("through the bot").

Code: `apps/bot/` (`signing.py` who is asking, `actions.py` what there is, `engine.py`
preview, run and undo, `sending.py` emails to many), tests in `apps/api/tests/test_bot.py`.

## Setting it up

1. Put the same secret, 32 characters or more, in `BOT_API_SECRET` on both sides
   (`openssl rand -hex 32`). Without it every call gets `503 {"error": "not_configured"}`.
2. Link each person's shop account to their Auth0 `sub` (`ws_people.auth0_sub`): in the
   console under Users, superusers only. It also happens when someone signs in through
   Auth0 (`/dashboard/login/`), unless a superuser has set or removed the link by hand.

Only an active staff account with a link can be acted for. Taking away staff access, or
the link, works from the next request on.

## Signing

Every request carries four headers:

| Header | |
| --- | --- |
| `X-Bot-Time` | Unix time in seconds; good for 60 seconds either side |
| `X-Bot-Nonce` | 16 to 64 letters, digits, `-` or `_`; a new one for every request, retries too |
| `X-Bot-User` | the person's Auth0 `sub` |
| `X-Bot-Signature` | hex HMAC-SHA256, with the secret, of the lines below joined by `\n` |

```
v1
POST
/api/v1/bot/actions/event.publish/preview
1798862400
3f0c2b7e9a414d5c8e21
auth0|5f7c8ec7c33c6c004bbafe82
<hex SHA-256 of the body exactly as sent; of nothing for a GET>
```

To check yours: with the secret `0123456789abcdef0123456789abcdef` and the body
`{"input": {"event_id": 41}}` the signature is
`c1dcf5d0c8d6e8350e6cafb7a3bbc1bec6516c35c65cecf3de5743daf2a29027`.

## Calls

All under `https://shop.birdsociety.sg/api/v1/bot`.

### `GET /actions`

What there is, for this person. Ask for it rather than keep a copy.

```json
{"person": {"name": "Jeff Tan"},
 "actions": [{"name": "event.publish", "title": "Publish an event",
   "needs": [{"name": "event_id", "type": "id", "required": true},
             {"name": "is_listed", "type": "yes_no", "required": false, "about": "…"}],
   "permission": "Events", "allowed": true, "kinds": ["public"]}],
 "lookups": [{"name": "events.find", "title": "Find events", "needs": […], …}]}
```

`kinds` is what an action may turn out to be; the preview says what it is this time:

- `ordinary`
- `public`: people outside the Society will see it
- `money`: records a payment, a refund or a sale (the shop never moves money itself)
- `messages`: emails people
- `permanent`: can't be undone; `why_no_undo` says why

Types: `id`, `ids`, `number`, `money` (`"12.50"`), `text`, `long_text`, `yes_no` (true or
false, never a string), `when` (ISO 8601), `choice`, `list`, `object`, `any`. An optional
text, number, date or id can be `null`, to empty it.

### `POST /lookups/<name>` `{"input": {…}}`

`{"found": …}`. To find the ids actions need, and to tell people how things stand. Emails
and phone numbers are left out unless the lookup is about them.

### `POST /actions/<name>/preview` `{"input": {…}}`

Makes the real request and takes it back, so nothing changes and nobody is emailed.

```json
{"action": "event.update", "title": "Change an event",
 "input": {"event_id": 41, "title": "Ubin walk"},
 "kinds": ["public"],
 "changes": [{"action": "changed", "kind": "event", "type": "event.organizedevent", "id": 41,
   "name": "Ubin walk",
   "fields": [{"field": "title", "before": "Sentosa walk", "after": "Ubin walk"}]}],
 "messages": {"people": 0},
 "undo": {"possible": true, "days": 7},
 "stamp": "9a7c…"}
```

Show `changes`, `kinds` and `messages.people`. Pass `input` on as it comes back: it may
have gained something, such as the seed of a lottery draw. A new guide link shows as
`null`. Ids and order numbers of new things come with the run.

### `POST /actions/<name>/run` `{"input": {…}, "stamp": "…", "key": "…"}`

Does what the preview showed. `key` is 8 to 64 letters, digits, `-` or `_`: one for each
confirmation shown, sent again for a second tap or a retry. Then it isn't done twice: the
same answer comes back with `"again": true`. Keep it for undo.

```json
{"done": true, "kinds": […], "changes": […], "messages": {"people": 0},
 "undo": {"possible": true, "days": 7}, "result": {}}
```

- `result` has what is new, such as `{"id": 52, "title": "…"}` or `{"guide_link": "…"}`.
- `messages.not_sent` counts emails that failed. The change itself stands.
- Emails to many go a few at a time. While `done` is false, send the same body again
  (signed afresh); `messages` has `people` so far and how many are `left`. Anyone already
  emailed is skipped.
- `orders.email` goes out in the background: `people` is how many it was handed to.

### `POST /undo` `{"key": "…"}`

`{"undone": true, "title": "Change an event"}`. For 7 days, by the person who did it, while
they still have the permission. All of it is put back, or none.

## When it says no

| Status | `error` | |
| --- | --- | --- |
| 400 | `bad_input` | `fields` says what is wrong with each |
| 400, 404, 409 | `refused` | the console refused it; `detail` is for the person |
| 400 | `bad_request` | the request itself is wrong |
| 401 | `bad_signature`, `expired`, `bad_nonce`, `replayed` | |
| 403 | `not_linked`, `no_access` | no linked account; or it is no longer active staff |
| 403 | `not_allowed` | `permission` is what it takes |
| 404 | `not_found` | no such action, lookup or key |
| 409 | `changed` | it isn't as the preview showed; `preview` has a new one to confirm |
| 409 | `key_used` | this key was for something else |
| 409 | `in_progress` | the emails of an earlier tap are going out; try again shortly |
| 409 | `cannot_undo` | `why` |
| 409 | `changed_since` | somebody has changed `fields` since, so nothing was undone |
| 502 | `refused` | an email or another service failed; nothing was done |
| 503 | `not_configured` | |

After a 500 or no answer at all, send the same run again with the same key.

## Not here

Uploading pictures, vouchers, offers, categories, shipping methods, email wording and the
Django admin stay in the browser. So does linking accounts to the bot.
