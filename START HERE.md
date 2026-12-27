# First draft

Run `python -B practice.py` first. It uses a temporary local server, a random test key and fictional messages. The storage failure and timeout messages are intentional. Expect a final PASS and no guest sends. The installation does not connect or subscribe an inbox.

## Connect one account

1. Use a dedicated installation and private persistent disk per Hospitable account. Copy `properties.example.json` to `private/properties.json` if absent. Replace the example key with the exact Hospitable property ID. Each value is a short string of host-approved facts. Use another entry for each home. Omit door codes, passwords and guest names.
2. Use the hosting service's secret manager for `HOSPITABLE_WEBHOOK_SECRET` (the signing key verified for your webhook) and `ANTHROPIC_API_KEY`. Set `ANTHROPIC_MODEL` to a [structured output](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) compatible Messages API model available to your account. Do not paste secrets into Claude Code. No Hospitable API token or send permission is needed. A Claude chat subscription alone does not supply an API key.
3. Use an always-on host with Python 3.13 and SQLite 3.35 or later. Run `python -B guest.py serve` from the installed folder under a service manager with automatic restart. It binds only to 127.0.0.1 on port 8787 by default. PORT can change the local port. One service handles intake and drafting. Keep private/ on durable local storage. Use a dedicated non-admin user and encrypted storage.
4. Put a managed HTTPS proxy on that same host. Forward only POST /webhook/message to the loopback listener. Preserve Signature and the exact request bytes, set a 256 KiB body limit and rate-limit at the proxy. Never expose files, the database or a shell. Do not open a public port as part of setup.
5. Once the host approves a test, use [Hospitable v2 message events](https://help.hospitable.com/en/articles/10008203-webhooks-for-reservations-properties-messages-and-reviews) for that HTTPS endpoint. Verify a controlled test property and reconcile one test message against the private inbox. A 401 means check the signing key, header and raw body. Never disable validation. Keep the native inbox monitored. Confirm the actual event shape before relying on any automation.

## What happens

[Hospitable](https://hospitable.com/features/hospitable-api) signs the original bytes with HMAC-SHA256. The receiver checks Signature, message.created, data.id, guest role, property ID, conversation and creation time. Host events are ignored. Incomplete identities, unknown homes, attachments and old messages go to review. A missing message ID gets 400. A failure to save gets 503 for provider redelivery. SQLite commits valid deliveries before returning 200 and retains one record per ID through restarts.

Only eligible guest text and that home's facts go to the [Claude Messages API](https://platform.claude.com/docs/en/api/messages/create). This uses metered API calls. Guest text can contain personal information. Confirm your data-sharing permissions first. The model has no tools. It proposes a draft or requests review. The host must verify facts, context and the latest inbox before responding separately. No software here can post a guest reply.

### Private access questions

The worker checks for common access terms before calling Claude. A match such as “What is the door code?” goes straight to host review with no draft and no model call. Verify the reservation and follow your own access procedure. Wording varies, so check drafts manually. Never put credentials in the facts file.

Claude returns a structured result containing a review flag and draft text. A failed request stays in the retry queue. Review items may contain a proposed answer, an internal note or no text. Read the original conversation before acting. The agent cannot contact guests.

## Operate privately

- `python -B guest.py status` prints counts only. Configure service monitoring for process exit and check this command regularly. Exit 2 indicates retries, reviews or stalled work. There is no built-in outbound alert. Keep checking drafts even on exit 0.
- `python -B guest.py inbox` displays private records locally, including message text. Never paste this into support. Use the number field for the commands below.
- A failed generation retries after approximately 30, 120 and 480 seconds. A crashed job becomes eligible after 180 seconds. A retry can incur another API charge. The stored draft remains unique. After four failed attempts the job requires review. After correcting the issue use `python -B guest.py retry NUMBER` for a failed generation only.
- `python -B guest.py resolve NUMBER` clears the selected draft or review content while retaining its ID for deduplication. Resolve only after dealing with the real conversation. Protect database files and backups under your retention policy.
- To pause, disable delivery at the provider and stop the service. Check the original inbox for missed messages. Restart after settings or version changes. Back up the stopped database before migrations. Updates do not manage your hosting service.
