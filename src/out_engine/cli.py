"""Command line entry point: `uv run out-engine --help`."""

import argparse
import json
import sys
import time
from pathlib import Path

from out_engine.settings import get_settings


def _cmd_download(args: argparse.Namespace) -> None:
    from out_engine.pipeline.download import download_dataset, download_names_register, download_people_register

    settings = get_settings()
    for key in args.dataset:
        entry = download_dataset(key, settings.raw_data_dir)
        print(f"downloaded {key}: {entry['json_files']} files, sha256 {entry['sha256'][:12]}…")
    entry = download_people_register(settings.raw_data_dir)
    print(f"downloaded people register, sha256 {entry['sha256'][:12]}…")
    entry = download_names_register(settings.raw_data_dir)
    print(f"downloaded names register, sha256 {entry['sha256'][:12]}…")


def _cmd_ingest(args: argparse.Namespace) -> None:
    from out_engine.db import session_scope
    from out_engine.pipeline.download import latest_download
    from out_engine.pipeline.ingest import ingest_archive
    from out_engine.pipeline.sources import DATASETS

    settings = get_settings()
    for key in args.dataset:
        entry = latest_download(settings.raw_data_dir, key)
        if entry is None:
            sys.exit(f"no download found for {key}; run `out-engine data download` first")
        started = time.perf_counter()
        with session_scope(settings.database_url) as session:
            run = ingest_archive(session, Path(entry["path"]), key, DATASETS[key].match_type, entry["sha256"])
            print(
                f"{key}: seen={run.files_seen} inserted={run.inserted} replaced={run.replaced} "
                f"unchanged={run.unchanged} skipped={run.skipped} failed={run.failed} "
                f"({time.perf_counter() - started:.1f}s) {json.dumps(run.summary)}"
            )


def _cmd_stats(args: argparse.Namespace) -> None:
    from out_engine.db import session_scope
    from out_engine.pipeline.download import latest_download
    from out_engine.pipeline.ingest import apply_people_register, rebuild_player_match_stats, refresh_player_names

    settings = get_settings()
    with session_scope(settings.database_url) as session:
        refresh_player_names(session)
        people = latest_download(settings.raw_data_dir, "people")
        if people:
            print(f"people register applied to {apply_people_register(session, Path(people['path']))} players")
        print(f"player_match_stats rows: {rebuild_player_match_stats(session)}")


def _cmd_validate(args: argparse.Namespace) -> None:
    from out_engine.db import session_scope
    from out_engine.pipeline.validate import run_validation

    settings = get_settings()
    with session_scope(settings.database_url) as session:
        report = run_validation(session, settings.raw_data_dir, sample=args.sample)
    print(json.dumps(report, indent=2, default=str))
    if not report["ok"]:
        sys.exit(1)


def _cmd_bundle(args: argparse.Namespace) -> None:
    from out_engine.db import session_scope
    from out_engine.pipeline.bundle import build_bundle

    settings = get_settings()
    with session_scope(settings.database_url) as session:
        summary = build_bundle(session, settings.bundle_path, settings.curation_dir)
    print(json.dumps(summary, indent=2))


def _cmd_refresh(args: argparse.Namespace) -> None:
    """Whole pipeline in order; stops if validation fails so a bad bundle is never written."""
    keys = list(args.dataset)
    if not args.skip_download:
        _cmd_download(argparse.Namespace(dataset=keys))
    _cmd_ingest(argparse.Namespace(dataset=keys))
    _cmd_stats(argparse.Namespace())
    _cmd_validate(argparse.Namespace(sample=0))
    _cmd_bundle(argparse.Namespace())


def _cmd_openapi(args: argparse.Namespace) -> None:
    from out_engine.api.app import create_app

    schema = create_app().openapi()
    Path(args.out).write_text(json.dumps(schema, indent=2))
    print(f"wrote {args.out} ({len(schema['paths'])} paths)")


def _cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("out_engine.api.app:create_app", factory=True, host=args.host, port=args.port, reload=args.reload)


def main(argv: list[str] | None = None) -> None:
    from out_engine.pipeline.sources import DATASETS

    parser = argparse.ArgumentParser(prog="out-engine")
    sub = parser.add_subparsers(dest="group", required=True)

    data = sub.add_parser("data", help="offline data pipeline").add_subparsers(dest="cmd", required=True)
    all_keys = list(DATASETS)
    p = data.add_parser("download", help="download Cricsheet archives + people register into data/raw")
    p.add_argument("--dataset", nargs="+", default=all_keys, choices=all_keys)
    p.set_defaults(func=_cmd_download)
    p = data.add_parser("ingest", help="normalize the latest downloads into the warehouse (idempotent)")
    p.add_argument("--dataset", nargs="+", default=all_keys, choices=all_keys)
    p.set_defaults(func=_cmd_ingest)
    p = data.add_parser("stats", help="refresh player names/register and rebuild player_match_stats")
    p.set_defaults(func=_cmd_stats)
    p = data.add_parser("validate", help="reconcile warehouse against source files and run integrity checks")
    p.add_argument("--sample", type=int, default=200, help="matches to reconcile against source JSON")
    p.set_defaults(func=_cmd_validate)
    p = data.add_parser("build-bundle", help="compute baselines + historical profiles + ratings into the bundle")
    p.set_defaults(func=_cmd_bundle)

    p = data.add_parser("refresh", help="download → ingest → stats → validate → build-bundle")
    p.add_argument("--dataset", nargs="+", default=all_keys, choices=all_keys)
    p.add_argument("--skip-download", action="store_true", help="reuse the newest downloads")
    p.set_defaults(func=_cmd_refresh)

    p = sub.add_parser("openapi", help="write the API's OpenAPI schema (for client code generation)")
    p.add_argument("--out", default="artifacts/openapi.json")
    p.set_defaults(func=_cmd_openapi)

    p = sub.add_parser("serve", help="run the simulation API")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--reload", action="store_true")
    p.set_defaults(func=_cmd_serve)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
