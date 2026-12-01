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
pm group --source-dir "./photos" --seconds 20 --min-similarity 0.78 --recursive
```

PicMan uses EXIF capture time and the visual similarity of the previews to group nearby photos. The default limits are 12 seconds from the first to the last shot and 0.81 similarity between every pair of captures. Higher similarity values make the grouping stricter. Same-folder, same-stem RAW and JPEG files count as one capture and stay together, including when the capture time is missing. The other undated photos remain available to `pm select`. Both commands scan the immediate directory by default.

PicMan writes `.picman-stacks.txt` in each folder with proposed stacks. Adobe Bridge creates the native stacks when you import this plan.

1. Export the script once with `pm group --bridge-script PicMan.jsx`.
2. In Bridge, open **Preferences → Startup Scripts → Reveal My Startup Scripts**. Copy the exported script to that folder and restart Bridge. Enable the script if Bridge prompts you.
3. Open the photo folder in Bridge, clear any active filters, and run **Tools → PicMan: Import Stacks**. For a recursive scan, run it in each folder with a manifest. The importer preserves existing stacks and skips proposals that overlap them.

With `--select`, PicMan scores each capture within its stack, writes the Select label to the highest-scoring capture, and puts its preferred preview first in the import plan. The default preview for a RAW + JPEG pair is the JPEG.

### Automatically Select Photos

```bash
pm select --debug
pm select --source-dir "./photos" --method sharpness --top-percent 10 --min-score 50
pm select --source-dir "./photos" --method llm --min-score 75
```

`pm select` ranks the entire directory and labels the top 20% of scorable captures by default, rounded up. Adjust the proportion with `--top-percent` and set a minimum score between 0 and 100 with `--min-score`. `--dry-run` displays the selected filenames and scores before writing labels.

Both commands support the same `--method` options.

- `local` combines sharpness, composition heuristics, and tonal range.
- `sharpness` scores fine edge detail.
- `llm` sends resized JPEG previews to a vision model using an OpenAI-compatible Chat Completions endpoint. This also applies in dry-run mode.

The Select color label is stored as `XMP-xmp:Label`. PicMan embeds it in JPEG, HEIC, and other writable image formats. For proprietary RAW it uses an XMP sidecar. PicMan sets the label on both files of an accepted RAW + JPEG pair and preserves existing star ratings. RAW-only scoring requires an embedded preview that ExifTool can extract. Set the corresponding color label name to `Select` in Bridge's **Labels and Ratings** preferences if you use localized or customized label names.

#### Vision API configuration

The first run with `--method llm` creates a template and prints its location if configuration is missing. Fill in `[llm]` with your `endpoint`, `api_key`, and vision-capable `model`, then rerun the command. The endpoint accepts a base URL such as `https://api.openai.com/v1` or the full `/chat/completions` URL.

- Windows uses `%APPDATA%\PicMan\config.toml`.
- macOS uses `~/Library/Application Support/PicMan/config.toml`.
- Linux uses `$XDG_CONFIG_HOME/picman/config.toml` or `~/.config/picman/config.toml`.

