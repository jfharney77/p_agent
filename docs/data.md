# Customer data: what is kept, where, and for how long

The agent personalizes a support response for the customer who owns one
product, identified by its service tag. This page lists every piece of
customer state the system holds, why, where it lives, how long it stays, and
how the customer removes it.

The customer can see and delete their saved profile in the UI, under
"What the agent knows about you", or through the API below.

## Saved profile

One JSON file per customer at `data/profiles/<hash>.json` (override the
directory with `PROFILE_DIR`). The file name is the first 32 hex characters
of SHA-256 of the upper-cased service tag, so a directory listing does not
reveal service tags. Written by `profile_store.py`, called from the graph's
`action` node after both tools have run. Only the agent service
(`server.py`) writes profiles; `main.py` and the tests without a store keep
nothing.

| Field | What it is | Why it is kept | Retention |
|---|---|---|---|
| `service_tag` | The product's service tag, upper-cased | Identifies whose profile this is | Until the profile is deleted |
| `fields.<name>.value` | One `key: value` line from the context store's "Personalization metrics" or "Derived flags" section | Shows the customer what the agent believed about them on their last visit | `PROFILE_RETENTION_DAYS` (default 30) after `updated_at` |
| `fields.<name>.learned_at` | UTC time the value was saved | Lets the customer see how current it is | Same as the value |
| `fields.<name>.visit_id` | Visit that supplied the value | Traces a wrong value back to a visit | Same as the value |
| `suppressed` | Names of fields the customer removed | Keeps a removed field out of the model's input and out of the profile on later visits | Until the whole profile is deleted |
| `updated_at` | UTC time of the last save | Starts the retention clock | Until the profile is deleted |
| `last_visit_id` | The most recent visit ID | Debugging | Until the profile is deleted |

The `fields` names come from the context store. With the current stub they are:
`customer_tenure_days`, `support_contacts_last_90d`, `preferred_channel`,
`technical_proficiency_estimate`, `sentiment_trend_last_3_contacts`,
`warranty_status`, `product_line`, `csat_last_survey`,
`self_service_success_rate`, `open_dispatches`,
`likely_root_cause_candidates`, `repeat_contact_risk`, `recommended_tone`.
The customer's journey events, the search results, and the chat transcript
are not saved in the profile.

Retention is enforced two ways: expired fields are cleared when a profile
is read, and every profile is swept at agent-service startup. A profile with
no fields and no suppressed names is removed from disk.

### How the customer removes it

| Action | UI | API | Effect |
|---|---|---|---|
| See the profile | "What the agent knows about you" card | `GET /api/profile/{service_tag}` | Returns fields, suppressed names, `expires_at` |
| Remove one field | "Remove" next to the field | `DELETE /api/profile/{service_tag}/fields/{field}` | Deletes the value and adds the name to `suppressed`. On later visits that line is stripped from the context store output before the model sees it and is never saved again |
| Delete everything | "Delete everything" | `DELETE /api/profile/{service_tag}` | Removes the profile file, including `suppressed`. A later visit starts a new profile from the context store |

Tested end to end in `tests/test_profile.py`.

## Per-run state (memory only)

`AgentState` in `state.py` exists only while a run executes and is discarded
when it returns: the customer's message, `service_tag`, `visit_id`,
`begin_date`, `end_date`, the full context store output
(`customer_context`), the search results, and the call counters. The
context store output held here has the customer's removed fields already
stripped.

## Browser

The React UI keeps the last response and transcript in page memory. Nothing
is written to browser storage; reloading the page clears it.

## Logs

`logs/agent.log` (rotating, 5 MB x 4 files) records each run's activity,
including the service tag, visit ID, a preview of the customer's message,
and previews of tool output and the model's answer. Entries age out only by
rotation, and deleting a profile does not remove them.

## Not covered here

- The upstream context store is a stub in `tools.py`. When it becomes a real
  service, deleting a profile here does not delete the customer's data
  there; that needs the upstream system's own deletion path.
- The agent service has no user authentication. Anyone who can reach port
  8101 and knows a service tag can read or delete that profile, which is why
  `scripts/start_backend.sh` binds to 127.0.0.1.
