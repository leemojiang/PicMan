---
name: picman-filter
description: Create or edit Bridge-compatible PicMan filter JSON records under .picman-filters for agent-driven photo selection, keywords, labels, or ranking. Use when authoring a photo-review task or filling a PicMan filter result file.
---

# PicMan Filter Authoring

PicMan filters describe a photo task and hold one result record per image asset. Save each standalone filter as `.picman-filters/task-YYYYMMDD-HHMMSS.json` under the source photo folder, replacing the placeholders with the current timestamp. Set `filter.name` to the filename stem.

- [Versioned JSON Schema](references/picman-filter-v1.schema.json)
- [Copyable JSON template](assets/picman-filter-v1.json)

## Write the task

Start from the template and keep `"schema": "picman.filter/v1"`. Use a name matching `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`. For example, create `task-20261202-153045`. If the JSON file already exists, append `-2`, then `-3`, and so on, and use the resulting stem as `filter.name`. Reopen an existing filter only when resuming that specific task.

Put the task in `filter.prompt`. State what to inspect, how to decide, which result fields to fill, and how to handle uncertainty. For example, ask the agent to tag photographs whose main subject is a natural landscape and add a short comment for ambiguous scenes.

Replace the sample photo keys with exact paths relative to the source folder, using `/` separators. Use one key per asset, such as `day-1/IMG_1001.JPG` and `day-1/IMG_1001.CR3`. Start unprocessed records with `"status": "pending"` and `"result": {}`.

## Create the photo list

PicMan has no public filter-creation command. Enumerate the intended source-relative photo assets yourself and write one `pending` record for each asset. Use an exclusive create operation so racing or repeated work cannot replace an existing filter.

## Fill results

Process `pending` records and retry `error` records. For each completed asset, write a `result` object and an ISO 8601 `updated_at` timestamp, then set `status` to `complete`. Keep existing complete results when resuming. If processing fails, use `error` status and write a short `result.error` message.

Save progress after each photo. Write valid UTF-8 JSON to a temporary file in the same folder, then replace the previous result file. Keep all authoring changes in the JSON. Bridge applies results in a separate step.

`result` accepts task-specific fields. Bridge supports these fields.

| Field | Meaning |
|---|---|
| `score` | Number used by threshold, stars, rank, and selection modes. |
| `suggested_label` or `label` | Explicit Bridge color label, for example `Select`, `Reject`, or an empty string to clear it. |
| `tags` | String array appended to XMP Keywords. |
| `select` | Optional boolean that overrides the score threshold in thumbnail selection mode. |
| `comment` | Short explanation stored as PicMan comment metadata in label mode. |

For a keyword-only task, include `tags` and omit `suggested_label`, `label`, and the legacy singular `tag` alias.

## Bridge defaults

`filter.apply_defaults.threshold` can set the initial Bridge threshold and labels.

```json
{
  "value": 60,
  "selected_label": "Select",
  "unselected_label": "Reject"
}
```

Threshold mode applies labels to numeric scores. The Bridge prompt can override the saved defaults.

## Validate and hand off

Check the JSON against the schema. If PicMan is installed, list filters or check progress without modifying them.

```bash
pm filter list --source-dir "./photos"
pm filter status --name task-20261202-153045 --source-dir "./photos"
```

Open the source photo folder in Adobe Bridge. Run **Tools → PicMan: Apply Filter**, choose the JSON file, and select `label`, `threshold`, `stars`, `rank`, or `selection`. Bridge applies `complete` records. Selection mode resets the current thumbnail selection. For recursive results, use selection one folder at a time.
