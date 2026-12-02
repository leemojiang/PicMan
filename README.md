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

`date`, `type`, and `group` display the resolved source directory and ask before processing. `--debug` previews the operation without asking, moving photos, or writing metadata. `group` also accepts `--dry-run` for previews and `--yes` to confirm the displayed source in scripts.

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

The RAW/JPEG pair and its sidecars follow the same decision. If a stack splits across folders, each destination keeps a stack only when at least two distinct captures remain together. Open the destination folder in Bridge and import its updated manifest to recreate native stacks after moving files.

### Group Similar Photos in Adobe Bridge

```bash
pm group --debug
pm group --source-dir "./photos" --select
pm group --select --method local --debug
pm group --source-dir "./photos" --seconds 20 --min-similarity 0.78 --recursive
```

PicMan uses EXIF capture time and preview similarity to group nearby photos. Each stack requires at least two distinct captures. Same-folder, same-stem RAW and JPEG files count as one capture. When that capture joins a stack, both files are included.

With **`--select`**, PicMan scores the captures in each stack and writes a filter at `.picman-filters/group-<method>-YYYYMMDD-HHMMSS.json` using UTC. If that file already exists, PicMan appends `-2`, `-3`, and so on. It tags the highest-scoring capture in each stack `Select` in XMP and puts it first in the Bridge import plan. The JPEG is the preferred preview for a RAW/JPEG pair, and both assets receive the winner's label. The default scoring method is **`sharpness`**.

| Option | Effect |
|---|---|
| `[SOURCE]` or `--source-dir DIR` | Choose the source directory. Defaults to the current directory. |
| `--seconds N` | Maximum span in seconds between the earliest and latest capture in a stack. Default `12`. |
| `--min-similarity N` | Minimum preview similarity for every pair in a stack. Default `0.81`. Higher values make grouping stricter. |
| `--select` / `--no-select` | Score each stack, write a dated group filter, and tag one XMP winner per stack with `--select`. Defaults to grouping only. |
| `--method METHOD` | Scoring method for `--select`. Choose `sharpness` or `local`. Defaults to `sharpness`. The time and similarity options set group membership. |
| `--recursive` / `--no-recursive` | Include subdirectories and build separate stacks in each directory. Defaults to scanning the source directory only. |
| `--debug` / `--dry-run` | Preview stacks and winners without writing the stack manifest, filter JSON, or XMP labels. |
| `--yes` / `-y` | Skip the source-directory confirmation and apply the operation. |
| `--bridge-script FILE.jsx` | Export the Bridge import script to the given file as a standalone action. |
| `--help` | Show command usage. |

Outside debug mode, PicMan writes `.picman-stacks.txt` in each folder with proposed stacks. Adobe Bridge creates the native stacks when you import this plan.

1. Export the script once with `pm group --bridge-script PicMan.jsx`.
2. In Bridge, open **Preferences → Startup Scripts → Reveal My Startup Scripts**. Install the exported file directly. When updating, replace the previous PicMan script so the folder has one active PicMan `.jsx` file. Restart Bridge and enable the script if prompted.
3. Open the photo folder in Bridge, clear any active filters, and run **Tools → PicMan: Import Stacks**. For a recursive scan, run it in each folder with a manifest. The importer preserves existing stacks and skips proposals that overlap them.

### Agent-Editable Filters

Custom filters for tasks such as finding landscapes, portraits, or photos with a specific expression are created by agents. PicMan deliberately exposes no filter creation command. The CLI provides read-only inspection.

- [PicMan filter skill](skills/picman-filter/SKILL.md) explains how an agent should name, write, and fill a filter.
- [Versioned JSON Schema](skills/picman-filter/references/picman-filter-v1.schema.json) describes the `picman.filter/v1` contract.
- [Copyable JSON template](skills/picman-filter/assets/picman-filter-v1.json) is a complete example that passes PicMan's validator and can be adapted for Bridge.

Create each standalone filter as `.picman-filters/task-YYYYMMDD-HHMMSS.json`, replacing the placeholders with the current timestamp. Set `filter.name` to the filename stem, for example `task-20261202-153045`. If that file already exists, append `-2`, then `-3`, and so on. Never replace an existing filter.

```bash
# Read-only inspection
pm filter list --source-dir "./photos"
pm filter status --name task-20261202-153045 --source-dir "./photos"
```

Photo paths are relative to the source folder and use `/`. Mark each record `complete` after writing its `result` object. Use `pending` for unprocessed assets and `error` for failures. The result object accepts task-specific fields and defines `score`, `suggested_label`/`label`, `tags`, and `comment` for Bridge.

Store task instructions in `filter.prompt` inside the JSON. For existing work, `pm filter status` also shows the path of any legacy `.prompt.md` file.

### Apply Filter Results in Adobe Bridge

Open the source photo folder in Bridge and run **Tools → PicMan: Apply Filter**. Choose a JSON file from that folder's `.picman-filters/`, then choose a mode.

| Mode | Behavior |
|---|---|
| `label` | Writes the color label from `suggested_label`, `label`, or the legacy alias `tag`. Appends `tags` to XMP Keywords and stores `comment` as `picman:Comment`. |
| `threshold` | Applies color labels to numeric scores. `filter.apply_defaults.threshold` supplies optional threshold and label defaults. The Bridge prompt lets you choose all three. |
| `stars` | Sorts scored results from highest to lowest and maps them to Bridge's 1–5 star ratings, keeping ties together. |
| `rank` | Writes the descending ordinal position to `picman:Rank` metadata. |
| `selection` | Resets Bridge's current thumbnail selection. Honors an explicit `select: true` or `select: false` and otherwise selects scores at or above the threshold. |

Only records with `status: "complete"` are applied. Matching RAW and JPEG records are both processed when both are present and visible. Bridge selection itself is limited to thumbnails in the current content view; apply recursive filters one folder at a time when selection is required. Keyword writes require Bridge's bundled XMPScript library, and RAW keyword writes depend on the installed RAW handler supporting XMP updates. Missing files and write or selection failures appear in the completion summary.

Filter files and stack manifests are PicMan's portable metadata inside the photo folder. Bridge remains the tool that materializes native stacks and applies label, rating, keyword, or selection state to the images.

