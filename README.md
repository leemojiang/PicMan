# PicMan

PicMan is a Python command-line tool for organizing photos by date, file type, or rating, making Adobe Bridge stacks, and culling photos by image quality.

### Updates 10.10.2025
  Using Typer to build Cli tool.


## Features

### Date-based Organization
- Automatically sorts photos into folders based on their creation date
- Creates a structured directory hierarchy for easy navigation
- Option to include camera model in folder names

### Video File Management
- Identifies and moves video files (and related files) into a dedicated "Videos" folder
- Moves MP4 and MKV by default. Use `--suffix` for other formats.
- Preserves file relationships by moving files with the same base name

### Rating and Tag Management
- Organizes photos based on ratings 
- Automatically moves files with rating "-1" or tag "Reject" to a "delete" folder
- Automatically moves files without rating to a "pending" folder
- Reads embedded XMP and Adobe Bridge sidecar metadata

## Installation
```bash
# Check and previou version
uv tool list 

# uninstall previous version if exists
uv tool uninstall picman

# Install the package
uv tool install git+https://github.com/leemojiang/PicMan.git

```

## Development Setup

```bash
# Clone the repository
git clone https://github.com/yourusername/picman.git

# Navigate to the project directory
cd picman

# Sync project with uv
uv sync

# # Install the package
# uv tool install -e . --upgrade
```

## Requirements

- Python 3.11 or higher
- Python dependencies are installed with PicMan, including Pillow and pillow-heif for HEIC/HEIF.
- [ExifTool](https://exiftool.org/) on `PATH` to read RAW capture times and embedded previews, and to write Select labels.

## Usage

Run `pm <command> --help` for the available options. All commands use the current directory by default and accept `--source-dir` to choose another directory. Quote paths with spaces. For example, `pm group --source-dir "E:\Photos\Shoot 01" --debug` uses a Windows drive path. The colon belongs to the drive letter.

`date`, `type`, `group`, and `select` display the resolved source directory and ask before processing. `--debug` previews the operation without asking or moving photos. `group` and `select` also accept `--dry-run` for previews and `--yes` to confirm the displayed source in scripts.

### Organize Photos by Date

```bash
# Basic usage (uses current directory as source and parent directory as target)
pm date 

# Specify source and target directories
pm date --source-dir "./photos" --target-dir "./sorted"

# Enable debug mode (shows operations without moving files)
pm date --debug
```

During execution, you'll be prompted to confirm the operation and optionally provide a camera model to include in the folder names.

When a directory has a PicMan stack manifest, `date` moves each stack together with its RAW/JPEG pairs and XMP sidecars. It uses the earliest available capture date in the stack, so a stack that spans midnight stays together. If the stack has no usable capture date, it falls back to file timestamps. A filename collision skips the full stack. The destination manifest retains the representative and any existing stacks in that folder.

### Organize Videos by File Type

```bash
# Move video files to a "Videos" subfolder in the current directory
pm type

# Enable debug mode
pm type --debug
```

This command moves files with the default suffixes `.mkv` and `.mp4`, along with related files sharing the same base name, into `Videos`. When a related photo is in a PicMan stack, the manifest follows the moved members.

### Organize Photos by Rating

```bash
# Organize photos in the current directory based on ratings
pm rate

# Enable debug mode
pm rate --debug
```

This command reads ratings and labels from images and sidecars.

- Captures with a positive star rating stay in the source folder.
- Captures with a rating of `-1` or the `Reject` label go to `delete` when the capture has no positive rating.
- Captures with the `Select` label stay in the source folder.
- Remaining unrated captures go to `pending`.

The RAW/JPEG pair and its sidecars follow the same decision. If photos in one stack go to different folders, each folder's manifest retains the members it received when at least two remain together. Open the destination folder in Bridge and import its updated manifest to recreate native stacks after moving files.

### Group Similar Photos in Adobe Bridge

```bash
pm group --debug
pm group --source-dir "./photos" --select
pm group --select --method local --debug
pm group --source-dir "./photos" --seconds 20 --min-similarity 0.78 --recursive
```

PicMan uses EXIF capture time and preview similarity to group nearby photos. Same-folder, same-stem RAW and JPEG files count as one capture and stay together, including when the capture time is missing.

With **`--select`**, PicMan scores the captures within each resulting stack and marks one winner per stack `Select`. The winning capture goes first in the Bridge import plan. Its JPEG serves as the preferred preview when a RAW/JPEG pair is available. The default scoring method is **`sharpness`**. For full-directory culling, use `pm select` below.

| Option | Effect |
|---|---|
| `[SOURCE]` or `--source-dir DIR` | Choose the source directory. Defaults to the current directory. |
| `--seconds N` | Maximum span in seconds between the earliest and latest capture in a stack. Default `12`. |
| `--min-similarity N` | Minimum preview similarity for every pair in a stack. Default `0.81`. Higher values make grouping stricter. |
| `--select` / `--no-select` | Choose and label a winner in each stack with `--select`. Defaults to grouping only. |
| `--method METHOD` | Scoring method for `--select`. Choose `sharpness` or `local`. Defaults to `sharpness`. The time and similarity options set group membership. |
| `--recursive` / `--no-recursive` | Include subdirectories and build separate stacks in each directory. Defaults to scanning the source directory only. |
| `--debug` / `--dry-run` | Preview stacks and any winners without writing a manifest or labels. |
| `--yes` / `-y` | Skip the source-directory confirmation and apply the operation. |
| `--bridge-script FILE.jsx` | Export the Bridge import script to the given file as a standalone action. |
| `--help` | Show command usage. |

PicMan writes `.picman-stacks.txt` in each folder with proposed stacks. Adobe Bridge creates the native stacks when you import this plan.

1. Export the script once with `pm group --bridge-script PicMan.jsx`.
2. In Bridge, open **Preferences → Startup Scripts → Reveal My Startup Scripts**. Copy the exported script to that folder and restart Bridge. Enable the script if Bridge prompts you.
3. Open the photo folder in Bridge, clear any active filters, and run **Tools → PicMan: Import Stacks**. For a recursive scan, run it in each folder with a manifest. The importer preserves existing stacks and skips proposals that overlap them.

### Create Local Photo Filters and Initial Culling

`pm select` evaluates photos and writes a resumable filter file under `.picman-filters/`. It does not change XMP labels by default. This keeps scoring and selection suggestions separate from the metadata that Bridge and other photo tools own.

```bash
# Evaluate the current folder with the default sharpness filter
pm select --debug

# Evaluate photos outside existing PicMan stacks and write the cache
pm select --source-dir "./photos"

# Also evaluate groups that already contain a Select-labeled member
pm select --source-dir "./photos" --stack-policy selected

# Evaluate every capture, including grouped photos
pm select --source-dir "./photos" --stack-policy all --recursive

# Resume the same filter after adding photos
pm select --source-dir "./photos"

# Recalculate all scores even when complete cached results exist
pm select --source-dir "./photos" --rescore
```

Each run uses `.picman-filters/<filter-name>.json` and `.picman-filters/<filter-name>.prompt.md`. The JSON contains one record for every discovered image asset. RAW and JPEG files from the same capture receive the same result but remain separate records, so a later Bridge operation can update both. A result is saved after every scored photo. An interrupted run resumes from completed records and adds newly discovered files as `pending`.

The default filter name is the scoring method, normally `sharpness`. The default output contains:

- a continuous `score` from 0 to 100;
- `rank` and `percentile` values across the processed candidates;
- a non-destructive `suggested_label`: `Select`, `Reject`, or empty.

The suggested labels are metadata only. They become Bridge labels only when you run **Tools → PicMan: Apply Filter**. The default suggestion uses the sharpest 10% and the least-sharp 20%; change these percentages for the subject matter you shoot. Composition and tonality heuristics are available with `--method local`, but sharpness is the default for speed and predictability.

| Option | Effect |
|---|---|
| `[SOURCE]` or `--source-dir DIR` | Choose the source directory. Defaults to the current directory. |
| `--method sharpness\|local` | Choose the built-in filter. Defaults to `sharpness`. |
| `--filter-name NAME`, `-f NAME` | Choose the local result file name. Defaults to the method name. Reusing a name resumes its cache; a name already tied to another method is rejected. |
| `--select-percent N` / `--top-percent N` | Put a `Select` suggestion on the top `N` percent. Default `10`. Set to `0` to disable Select suggestions. |
| `--reject-percent N` | Put a `Reject` suggestion on the bottom `N` percent. Default `20`. Set to `0` to disable Reject suggestions. |
| `--min-score N` | Minimum score used when assigning the Select suggestion. Default `0`; Bridge's threshold prompt independently defaults to `50`. |
| `--stack-policy skip\|selected\|all` | `skip` (default) evaluates ungrouped captures and skips members of multi-capture stacks. `selected` additionally evaluates a group only when one of its members already has the `Select` label. `all` evaluates every capture. A RAW/JPEG pair alone counts as one capture and remains eligible. |
| `--recursive` / `--no-recursive` | Include subdirectories in one filter. Paths stay relative to the source folder. Defaults to the current folder only. |
| `--rescore` / `--no-rescore` | Ignore existing complete scores and evaluate again. Defaults to reusing the cache. |
| `--debug` / `--dry-run` | Show scores and suggestions, and update the filter cache, without changing Bridge or XMP labels. |
| `--yes`, `-y` | Skip the displayed source-directory confirmation. |
| `--help` | Show command usage. |

### Agent-Editable Filters

A built-in filter is one kind of filter. PicMan also provides a template for arbitrary agent work such as finding landscapes, portraits, or photos with a specific expression.

```bash
# Create one JSON work queue plus a short prompt for the agent
pm filter init --name landscapes --description "Select strong landscape photos" --prompt "Favor a clear subject, intentional composition, and usable tonal range. Add a short comment." --source-dir "./photos"

# Check progress and recent filters
pm filter list --source-dir "./photos"
pm filter status --name landscapes --source-dir "./photos"
```

| Option | Effect |
|---|---|
| `--name NAME`, `-n NAME` | Required filter name. |
| `[SOURCE]` or `--source-dir DIR` | Folder represented by the filter. Defaults to the current directory. |
| `--description TEXT` | One-line summary stored in the filter metadata. |
| `--prompt TEXT` | Task instructions stored in JSON and `.prompt.md`; editable later. |
| `--recursive` / `--no-recursive` | Include subdirectories as separate relative photo keys. Defaults to the current folder only. |

The agent contract is deliberately open-ended. For each photo, an agent reads `.picman-filters/<name>.json`, changes the record's `status` to `complete`, and writes a JSON object into `result`. It may use any fields, for example:

```json
{
  "schema": "picman.filter/v1",
  "filter": {
    "name": "landscapes",
    "description": "Select strong landscape photos",
    "prompt": "Favor a clear subject and usable tonal range.",
    "method": "agent",
    "recursive": false,
    "apply_defaults": {}
  },
  "photos": {
    "IMG_1001.JPG": {
      "status": "complete",
      "result": {
        "score": 92,
        "suggested_label": "Select",
        "tags": ["landscape", "sunset"],
        "comment": "Clear foreground and well-controlled highlights."
      },
      "updated_at": "2026-01-01T12:00:00+00:00"
    },
    "IMG_1002.CR3": {
      "status": "pending",
      "result": {},
      "updated_at": null
    }
  }
}
```

Paths are relative to the source folder and use `/`. Unprocessed records stay `pending`; failures use `error`. This makes long visual-review jobs resumable and lets multiple agents work on the same file without inventing a second metadata store.

### Apply Filter Results in Adobe Bridge

The same Startup Script provides both **Tools → PicMan: Import Stacks** and **Tools → PicMan: Apply Filter**. Choose a JSON file from `.picman-filters/`, then choose one mode in the Bridge prompt.

| Mode | Behavior |
|---|---|
| `label` | Writes a Bridge color label from `suggested_label`, `label`, `tag`, or the first value in `tags`. It also appends `tags` to XMP Keywords and stores `comment` as `picman:Comment`. |
| `threshold` | Writes a Bridge color label from the score threshold. Defaults are `Select` at or above the threshold and an empty label below it; both labels can be changed in the prompt. The initial threshold comes from `filter.apply_defaults.threshold.value`, which `pm select` sets to `50`. |
| `stars` | Sorts scored results from highest to lowest and maps them to Bridge's 1–5 star ratings, keeping ties together. |
| `rank` | Writes the descending ordinal position to `picman:Rank` metadata. |
| `selection` | Changes only Bridge's current thumbnail selection. Thumbnails with scores at or above the threshold are selected and the other current selections are cleared. |

Only records with `status: "complete"` are applied. Matching RAW and JPEG records are both processed when both are present and visible. Bridge selection itself is limited to thumbnails in the current content view; apply recursive filters one folder at a time when selection is required. Keyword writes require Bridge's bundled XMPScript library, and RAW keyword writes depend on the installed RAW handler supporting XMP updates. Missing files and write or selection failures appear in the completion summary.

Filter files and stack manifests are PicMan's portable metadata inside the photo folder. Bridge remains the tool that materializes native stacks and applies label, rating, keyword, or selection state to the images.

