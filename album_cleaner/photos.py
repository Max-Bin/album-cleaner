"""Talk to the Photos app through AppleScript. Nothing in this file deletes anything."""
import subprocess
from pathlib import Path

BATCH = 50  # larger batches can make Photos ask for confirmation

# Arguments: number of path parts, the path parts, then asset ids to add.
ADD = '''on run argv
  set depth to (item 1 of argv) as integer
  with timeout of 900 seconds
    tell application "Photos"
      set n to item 2 of argv
      if not (exists folder n) then make new folder named n
      set f to folder n
      repeat with i from 3 to depth
        set n to item i of argv
        if not (exists folder n of f) then make new folder named n at f
        set f to folder n of f
      end repeat
      set n to item (depth + 1) of argv
      if not (exists album n of f) then make new album named n at f
      set a to album n of f
      set found to {}
      repeat with i from (depth + 2) to (count of argv)
        set end of found to media item id ((item i of argv) & "/L0/001")
      end repeat
      if found is not {} then add found to a
      set AppleScript's text item delimiters to linefeed
      return (id of media items of a) as text
    end tell
  end timeout
end run'''

EXPORT = '''on run argv
  with timeout of 3600 seconds
    tell application "Photos"
      export {media item id ((item 1 of argv) & "/L0/001")} to (POSIX file (item 2 of argv)) with using originals
    end tell
  end timeout
end run'''


class PhotosError(RuntimeError):
    pass


def osascript(source, *args):
    r = subprocess.run(["osascript", "-e", source, *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise PhotosError(r.stderr.strip())
    return r.stdout


def add(path, ids=()):
    """Create the album if needed, add the items, and return the ids now in it."""
    out = osascript(ADD, len(path), *path, *ids)
    return {line.split("/")[0] for line in out.split() if line}


def apply(cfg, plan, call=add):
    """Write the plan to Photos. Safe to repeat: items already in an album are skipped."""
    problems = {}
    for name, ids in plan.items():
        path = [cfg["root_folder"], *name.split("/")]
        try:
            have = call(path)
        except PhotosError as e:
            problems[name] = str(e)
            continue
        todo = [u for u in ids if u not in have]
        for i in range(0, len(todo), BATCH):
            try:
                have = call(path, todo[i:i + BATCH])
            except PhotosError as e:
                problems[name] = str(e)
        missing = len(set(ids) - have)
        if missing:
            problems.setdefault(name, f"{missing} items were not added")
        print(f"  {name}: {len(ids) - missing}/{len(ids)}", flush=True)
    return problems


def export(uuid, folder):
    """Export one original, which downloads it from iCloud if it is not on this Mac."""
    target = Path(folder).resolve() / uuid
    if target.is_dir() and any(target.iterdir()):
        return target
    target.mkdir(parents=True, exist_ok=True)
    osascript(EXPORT, uuid, target)
    if not any(target.iterdir()):
        raise PhotosError(f"Photos exported nothing for {uuid}")
    return target
