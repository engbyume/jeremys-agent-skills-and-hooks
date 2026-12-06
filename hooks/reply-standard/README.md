# Codex Reply Standard

This local setup adds a short response card to each Codex prompt and measures a few visible style signals after a reply. It does not block or rewrite replies.

## Data handling

- The prompt hook does not read or store prompt text.
- The stop hook reads the latest assistant message in memory, then discards it.
- The only stored data is a timestamp, word count, longest sentence length, and counts for any detected style signals.
- The pending score is removed on the next prompt. If no prompt arrives, it can remain until a later prompt removes it after 24 hours.
- The score file is local, has private file permissions, and stays under the Codex home directory. No network or external service is used.
- To inspect or delete a pending score, open or remove the pending.json file in this folder.

## Disable

Remove only the two reply-standard command entries from the UserPromptSubmit and Stop lists in the Codex hooks.json file. Keep the other hook entries.

## Limits

The meter uses simple text patterns. It can miss issues or flag text that fits the task. It is a reminder, not a quality grade. User intent, accuracy, safety, citations, and useful detail take priority.

Codex requires a review and trust action for new or changed hooks. The hooks stay inactive until you trust them in Codex Settings under Hooks.
