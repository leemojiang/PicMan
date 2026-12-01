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
- Supports common video formats (MP4, MOV, MKV)
- Preserves file relationships by moving files with the same base name

### Rating and Tag Management
- Organizes photos based on ratings 
- Automatically moves files with rating "-1" or tag "Reject" to a "delete" folder
- Automatically moves files without rating to a "pending" folder
- Supports reading metadata from both image EXIF and Adobe Bridge XML files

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

PicMan can be used with the `pm` command after installation, use `pm command --help` for more information.

### Organize Photos by Date

```bash
# Basic usage (uses current directory as source and parent directory as target)
pm date 

# Specify source and target directories
pm date /path/to/photos /path/to/destination

# Enable debug mode (shows operations without moving files)
pm date --debug
```

During execution, you'll be prompted to confirm the operation and optionally provide a camera model to include in the folder names.

### Organize Videos by File Type

```bash
# Move video files to a "Videos" subfolder in the current directory
pm type

# Enable debug mode
pm type --debug
```

This command will identify files with specified extensions (default: .mkv, .mp4, .mov) and move them, along with any related files sharing the same base name, to a "Videos" subfolder.

### Organize Photos by Rating

```bash
# Organize photos in the current directory based on ratings
pm rate

# Enable debug mode
pm rate --debug
```

This command reads EXIF data from images and Adobe Bridge XMP files to organize photos based on ratings:
- Files with rating "-1" or "Reject" are moved to a "delete" subfolder
- Files without rating are moved to a "pending" subfolder
- Other files remain in their original location

### Group Similar Photos in Adobe Bridge

```bash
pm group "/path/to/photos" --dry-run
pm group "/path/to/photos" --select
pm group "/path/to/photos" --seconds 20 --min-similarity 0.78 --recursive
```

PicMan uses EXIF capture time and the visual similarity of the previews to group nearby photos. The default limits are 12 seconds from the first to the last shot and 0.81 similarity between every pair of captures. Higher similarity values make the grouping stricter. Same-folder, same-stem RAW and JPEG files count as one capture and stay together, including when the capture time is missing. The other undated photos remain available to `pm select`. Both commands scan the immediate directory by default.

PicMan writes `.picman-stacks.txt` in each folder with proposed stacks. Adobe Bridge creates the native stacks when you import this plan.

1. Export the script once with `pm group --bridge-script PicMan.jsx`.
2. In Bridge, open **Preferences → Startup Scripts → Reveal My Startup Scripts**. Copy the exported script to that folder and restart Bridge. Enable the script if Bridge prompts you.
3. Open the photo folder in Bridge, clear any active filters, and run **Tools → PicMan: Import Stacks**. For a recursive scan, run it in each folder with a manifest. The importer preserves existing stacks and skips proposals that overlap them.

With `--select`, PicMan scores each capture within its stack, writes the Select label to the highest-scoring capture, and puts its preferred preview first in the import plan. The default preview for a RAW + JPEG pair is the JPEG.

### Automatically Select Photos

```bash
pm select "/path/to/photos" --dry-run
pm select "/path/to/photos" --method sharpness --top-percent 10 --min-score 50
pm select "/path/to/photos" --method llm --min-score 75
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

