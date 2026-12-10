# Interactive mail and rule workbench

Start the prompt_toolkit interface with:

```bash
postlatch ui
```

postlatch has one interactive frontend: the keyboard-first `prompt_toolkit` workbench launched by `postlatch ui`. The interface shares application services and does not require a mouse.

## Workspaces and navigation

| Key | Workspace     |
| --- | ------------- |
| `1` | Mail          |
| `2` | Rules         |
| `3` | Jobs          |
| `4` | Config Ledger |
| `5` | System        |

Use `j` and `k` or the arrow keys to navigate lists. In Mail, Tab and Shift-Tab (or Left and Right) change panels. Use `g` and `G` for first and last items where available, and PageUp and PageDown to move through longer Mail views. `?` opens help; `:` opens the command palette. In the palette, type to filter and use Up and Down to select. Escape closes an overlay. `q` quits when no rule job is running.

The footer shows available actions for the current context. Keys can have different meanings in different workspaces. In Jobs, `s` requests a cooperative stop. In a Rules learning preview, `s` saves the proposal.

## Connection

From Mail, press `s` to connect. With prompt authentication, enter the IMAP password. With vault authentication, enter the vault passphrase to unlock the stored IMAP credential. With keyring authentication, the application connects without a secret prompt. Secret entry is masked. If configuration or credentials are missing, use System (`5`) to set them up.

System also provides explicit disconnect, local configuration reload, Doctor diagnostics, and credential management. Session-changing actions and quitting are blocked while a rule job is running or stopping. Open Jobs (`3`) and request a stop with `s`; wait for the job to finish before changing the session.

## Mail and safety

Opening a message is read-only and uses IMAP `BODY.PEEK`. Cursor movement does not run JEV or evaluate rules. Opening mail does not automatically fetch remote images. Use `c` on an opened message to evaluate rules, `e` to explain an existing evaluation, and `a` to review an applicable action. Mutating actions require appropriate confirmation and backend safety checks.

In the folder panel, `n` creates a folder, `F2` renames a folder, and `D` deletes an empty folder after confirmation. INBOX cannot be renamed or deleted. Server-side races are still possible when deleting a folder.

Use `x` to preview rules on the selected folder and `X` to configure a multi-folder rule run. Jobs tracks execution runs and supports cooperative stopping. Use `i` for eligible embedded-image analysis and `I` to review remote-image loading. Remote requests can reveal your network address to external hosts and are not made automatically.

## Rule-run message queues

The `X` form asks which messages to process, not whether to resume an internal run. The default Purpose is `Classify & route`, and the default routing queue is `Continue`.
Use `j` and `k` to move through fields and `h` and `l` to change the selected value. For `Classify & route`, choose Preview or Apply and one of the routing queues below. `Discover matchers` switches to `Read-only`, disables Apply, and offers only `Continue discovery` or `Recheck all for discovery`. Discovery uses separate progress-run identities and check-history scopes, so its sampling does not change routing queues.

| Form label         | Work queue                                                           |
| ------------------ | -------------------------------------------------------------------- |
| `Continue`         | Messages with no prior check history.                                |
| `Pending actions`  | Re-evaluate messages whose Preview found an unapplied action.        |
| `Recheck outdated` | Re-evaluate successful checks made under older rules.                |
| `Retry errors`     | Re-evaluate messages whose latest check failed.                      |
| `Recheck all`      | Deliberately re-evaluate all messages in the selected mailbox range. |

The form shows local `Checked`, `Outdated`, `Pending`, and `Errors` counts when available. They are read from the progress database without scanning the mailbox and may include UIDs no longer present on the server. The history label and counts are scoped to the selected Purpose (`Local` for routing, `Discovery` for Matcher discovery). Preview does not mutate mail, but it does update per-message check history. A new execution record does not erase that history.

## Jobs, failures, and safe continuation

Jobs detail separates Matcher, JEV, and no-match classifications; shows JEV calls avoided, learning calls and outcomes, pending suggestions, and discovery observations, groups, checks, conflicts, and suggestions. A live result resolved by a Matcher shows its ID, provenance, condition, and that JEV was skipped. Press `o` on a visible result to open its Rule or `m` to inspect its Matcher. Stored historical results may not include Matcher identity.

A failed job reports a safe error message and processing stage with the last durable folder and cursor. Per-message failures appear in result rows with safe error codes. Failed and stopped runs retain their durable checkpoint. Jobs labels them resumable, but continuation reuses a saved run only when its account, folder, UIDVALIDITY, rules fingerprint, purpose/mode, rule scope, and sort direction match. Inspect saved progress and mailbox state before retrying. Confirmed mailbox actions remain checkpointed and are not replayed during continuation. Ambiguous MOVE outcomes require reconciliation. A changed identity is not resumed as the same run.

## Rules and Config Ledger

Rules (`2`) provides rule, Matcher, recipe, learning, migration, and testing workflows. Select a Rule and press `L` to change its Off/Review/Auto background-learning mode; Reviews require explicit acceptance, while Auto saves only safe proposals after successful Apply. Rules and Matcher views show enabled, learned, stale, and pending counts, plus `learned_via` provenance (`message`, `background`, or `discovery`; legacy Matchers without it are unknown).
Config Ledger (`4`) provides snapshot browsing, diffs, pushes, and pull previews. Pulls can overwrite local files and require confirmation. Applying a pull to the active configuration reloads the session and disconnects it.

The `X` rule-run form has a Purpose field for `Classify & route` or `Discover matchers`. Discovery is read-only, uses isolated progress history, writes pending suggestions only to the local learning database, and never modifies `rules.toml`, even when a Rule uses `learning = "auto"`. The shared source-tagged Suggestions queue contains message, background, and discovery proposals. In Jobs, press `S` to review proposals from a discovery run; in Rules, `S` opens all pending suggestions and `s` filters to the selected Rule. Enter inspects a proposal; `h`/`l` browse its metadata-only examples, `e` opens the selected message read-only, `a` explicitly accepts the deterministic Matcher, and `x` rejects and suppresses it.

Jobs results explain the winning Rule and Matcher or JEV fallback. On a visible live result, `o` opens its Rule and `m` opens its Matcher. A failed or stopped run can continue from its checkpoint only when the saved run identity is compatible; confirmed mailbox actions are not replayed. See [Jobs, failures, and safe continuation](rules.md#job-explanations-and-safe-recovery) for diagnostics and recovery details.

The command palette and contextual help expose actions for the current workspace. Consult the CLI help for noninteractive operations and their options.
