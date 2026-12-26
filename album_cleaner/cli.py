"""Command line entry point."""
import argparse
from pathlib import Path

from . import __version__, config, label, library, photos, plan, similar, video, vision


def cmd_scan(cfg, args):
    assets = library.scan(cfg)
    videos = sum(d["kind"] == 1 for d in assets)
    print(f"{len(assets) - videos} photos, {videos} videos, "
          f"{sum(not d['previews'] for d in assets)} without a local preview")


def cmd_analyze(cfg, args):
    print(f"Analyzed {vision.analyze(cfg, args.limit)} new items on this Mac")
    groups = similar.find(cfg, vision.load(cfg))
    print(f"{len(groups)} groups of similar items, {sum(len(g['others']) for g in groups)} extra copies")


def cmd_label(cfg, args):
    jobs = list(label.batches(cfg.read("assets.json"), cfg.read("labels.json", {}), args.limit))
    print(f"{sum(len(items) for _, items in jobs)} items on {len(jobs)} contact sheets, one request each")
    if args.dry_run:
        folder = cfg.path("sheets")
        folder.mkdir(exist_ok=True)
        for n, (kind, items) in enumerate(jobs[:3], 1):
            (folder / f"{n}.jpg").write_bytes(label.make_sheet(items, kind))
        print(f"Nothing was sent. Sample sheets are in {folder}")
        return
    added, failed = label.run(cfg, args.limit, args.workers)
    print(f"Labeled {added} items" + (f"; {failed} sheets failed, run again to retry" if failed else ""))


def cmd_plan(cfg, args):
    result = plan.make(cfg, cfg.read("assets.json"), vision.load(cfg), cfg.read("labels.json", {}),
                       cfg.read("similar.json", []))
    cfg.write("plan.json", result)
    for name, ids in result.items():
        print(f"{len(ids):6}  {name}")


def cmd_apply(cfg, args):
    result = cfg.read("plan.json")
    if args.only:
        result = {k: v for k, v in result.items() if k.startswith(args.only)}
    print(f"{sum(map(len, result.values()))} items into {len(result)} albums under \"{cfg['root_folder']}\"")
    if not args.yes and input("Add them to Photos? [y/N] ").strip().lower() != "y":
        return
    problems = photos.apply(cfg, result)
    for name, problem in problems.items():
        print(f"Problem with {name}: {problem}")
    if problems:
        raise SystemExit(1)


def cmd_export(cfg, args):
    ids = cfg.read("plan.json").get(args.album)
    if ids is None:
        raise SystemExit(f"No album named {args.album} in the plan")
    failed = 0
    for n, uuid in enumerate(ids, 1):
        try:
            print(f"{n}/{len(ids)} {photos.export(uuid, args.output)}", flush=True)
        except photos.PhotosError as e:
            failed += 1
            print(f"{n}/{len(ids)} {uuid} failed: {e}", flush=True)
    if failed:
        raise SystemExit(1)


def cmd_trim(cfg, args):
    for path in args.files:
        try:
            total, found = video.suggest(path)
            if not found:
                print(f"{path}: nothing to trim")
            elif args.output:
                print(f"{path}: wrote {video.cut(path, *found, args.output)}")
            else:
                print(f"{path}: keep {found[0]:.1f}-{found[1]:.1f} of {total:.1f} s")
        except ValueError as e:
            print(f"{path}: {e}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="album-cleaner", description="Sort and tidy a macOS Photos library.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--config", help="settings file (default: config.json, if present)")
    p.add_argument("--workdir", default=".album-cleaner", help="where intermediate files go")
    sub = p.add_subparsers(dest="command", required=True)

    def command(name, func, text):
        s = sub.add_parser(name, help=text, description=text)
        s.set_defaults(func=func)
        return s

    command("scan", cmd_scan, "Read the library's metadata (read-only).")
    s = command("analyze", cmd_analyze, "Analyze previews on this Mac and group similar items.")
    s.add_argument("--limit", type=int, help="only this many new items")
    s = command("label", cmd_label, "Optional: label items with your own AI endpoint.")
    s.add_argument("--limit", type=int, help="only this many new items")
    s.add_argument("--workers", type=int, default=4, help="parallel requests (default: 4)")
    s.add_argument("--dry-run", action="store_true", help="save sample sheets and send nothing")
    command("plan", cmd_plan, "Decide which album each item belongs in. Changes nothing in Photos.")
    s = command("apply", cmd_apply, "Create the planned albums in Photos and fill them.")
    s.add_argument("--only", metavar="PREFIX", help="only albums starting with this, such as Review/")
    s.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    s = command("export", cmd_export, "Export the originals of one planned album, downloading as needed.")
    s.add_argument("album", help='such as "Review/Not Sure"')
    s.add_argument("-o", "--output", type=Path, required=True)
    s = command("trim", cmd_trim, "Find dark or blurred ends of video files, and optionally cut them off.")
    s.add_argument("files", nargs="+", type=Path)
    s.add_argument("-o", "--output", type=Path, help="write trimmed copies here")

    args = p.parse_args(argv)
    args.func(config.Config.load(args.config, args.workdir), args)


if __name__ == "__main__":
    main()
