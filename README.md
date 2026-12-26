# album-cleaner

Sort and tidy a macOS Photos library from the command line.

album-cleaner reads your library, finds near-identical shots, blurry photos, old screenshots and
leftover clips, and files everything into albums. You look through the `Review` albums and decide
what goes. **It never deletes anything.**

- **On-device analysis** with Apple's Vision framework: scene labels, sharpness, faces, text in screenshots
- **Bring your own AI** (optional): any OpenAI-compatible endpoint with image input, hosted or local
- **Works with iCloud Photos**: uses the previews already on your Mac, so originals need not be downloaded
- **Trip albums** from photo locations
- **Video trimming**: cuts dark or blurred ends without re-encoding

## Requirements

- macOS 15 or later, with Photos
- Python 3.9 or later
- Xcode Command Line Tools: `xcode-select --install`
- For `trim` only: `brew install ffmpeg`

Your terminal needs Full Disk Access to read the library (System Settings > Privacy & Security).
macOS also asks once for permission to control Photos.

## Install

```bash
git clone https://github.com/Max-Bin/album-cleaner.git
cd album-cleaner
python3 -m venv .venv && source .venv/bin/activate
pip install .
cp config.example.json config.json
```

## Use

```bash
album-cleaner scan                  # read metadata (read-only)
album-cleaner analyze               # analyze previews on this Mac, group similar items
album-cleaner label                 # optional: label items with your AI endpoint
album-cleaner plan                  # decide on albums and print the counts
album-cleaner apply --only Review/  # create the albums in Photos; leave out --only for all of them
```

`analyze` and `label` can be stopped and run again; they continue where they left off.
Use `--limit 200` with either one to try a small part first.

Then open Photos and go through `Album Cleaner > Review`. Select what you do not want and press
**Command-Delete** to delete it from the library. Plain Delete only takes it out of the album.

### Albums

| Folder | Contents |
| --- | --- |
| `Review` | Similar or duplicate, blurry or dark, old screenshots, saved from the web, probably outdated, very short clips, not sure |
| `Library` | People, food, scenery, plants, animals, events, documents and so on |
| `Trips` | One album per trip, if `home` is set |

Favorites, edited items, items in your own albums and the best shot of each similar group never go
into `Review`.

Running `apply` again only adds items. To start over, delete the `Album Cleaner` folder in Photos;
your photos stay in the library.

### Videos

```bash
album-cleaner export "Review/Not Sure" -o originals   # downloads from iCloud if needed
album-cleaner trim originals/*/*.mov                  # show what would be cut
album-cleaner trim originals/*/*.mov -o trimmed       # write trimmed copies
```

## Your own AI endpoint

Set the endpoint and model in `config.json`. The API must accept OpenAI-style
`POST {base_url}/chat/completions` requests with images, and the model must support image input.

```json
{
  "ai": {
    "base_url": "https://api.example.com/v1",
    "model": "your-vision-model"
  }
}
```

The key is read from an environment variable, never from the config file:

```bash
export ALBUM_CLEANER_API_KEY="..."
```

Local servers such as Ollama or LM Studio usually need no key. `ai.extra_body` is merged into each
request, for example `{"temperature": 0}`. `ALBUM_CLEANER_BASE_URL` and `ALBUM_CLEANER_MODEL`
override the file.

`label` sends numbered contact sheets of small previews to that endpoint, 48 photos or 16 videos per
request. Screenshots are not sent. Run `album-cleaner label --dry-run` to see the number of requests
and sample sheets without sending anything. Every other command works entirely on your Mac.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `library` | `~/Pictures/Photos Library.photoslibrary` | Library to read; `apply` and `export` use the one open in Photos |
| `root_folder` | `Album Cleaner` | Folder created in Photos |
| `exclude_albums` | `[]` | Skip everything in these albums |
| `ignore_albums` | `[]` | Albums or folders that should not protect their items from review, such as those made by apps |
| `ocr_languages` | `["en-US"]` | Languages of the text in your screenshots |
| `document_pattern` | receipts, tickets, bookings... | Screenshots matching this regular expression are filed as documents |
| `screenshot_days` | `180` | Older screenshots go to review |
| `short_clip_seconds` | `2` | Shorter videos go to review |
| `home` | `null` | `[latitude, longitude]`, enables trip albums |
| `home_radius_km` | `50` | Distance from home that counts as a trip |
| `trip_min_items` | `5` | Smallest trip that gets an album |

Intermediate files are kept in `.album-cleaner/`, which Git ignores, as it does `config.json`.

## Limitations

- The Photos database is not a public format. It is only ever opened read-only, but a macOS update can
  change it and break `scan`. Developed on macOS 27.
- Suggestions can be wrong. Look before you delete.

## Development

```bash
python3 -m unittest discover tests
```

## License

[MIT](LICENSE)
