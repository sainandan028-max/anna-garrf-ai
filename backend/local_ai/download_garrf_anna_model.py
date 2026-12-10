"""Explicitly-approved Hugging Face model preparation script for all Anna GARRF AI profiles."""

import argparse
import shutil
import sys
from pathlib import Path

from .model_config import LOCAL_MODEL_PROFILES, check_local_weights_present, get_model_profile, resolve_weights_dir


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Manage and download approved Qwen/Qwen3.5 weights locally for Anna GARRF AI."
    )
    parser.add_argument(
        "--profile",
        default="garrf-anna-9b",
        help=f"Model profile ID ({', '.join(LOCAL_MODEL_PROFILES.keys())}).",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all supported profiles, Hugging Face IDs, disk requirements, and local install status.",
    )
    parser.add_argument(
        "--approve-download",
        action="store_true",
        help="Required explicit confirmation flag before downloading model weights.",
    )
    parser.add_argument(
        "--remove",
        action="store_true",
        help="Explicitly remove installed local weights for --profile (requires --approve-remove).",
    )
    parser.add_argument("--approve-remove", action="store_true", help="Confirm local model removal.")
    parser.add_argument("--model-dir", default="", help="Override local target directory.")
    parser.add_argument("--revision", default="", help="Pinned Hugging Face revision/commit hash.")
    args = parser.parse_args()

    if args.list:
        for pid, prof in LOCAL_MODEL_PROFILES.items():
            w_dir = resolve_weights_dir("", pid)
            ok, _ = check_local_weights_present(w_dir)
            print(f"{pid:26s} | {prof.base_model_id:24s} | ~{prof.estimated_disk_gb:4.1f} GB | {'INSTALLED' if ok else 'not installed'} | {w_dir}")
        return 0

    prof = get_model_profile(args.profile)
    target = resolve_weights_dir(args.model_dir, prof.profile_id)

    if args.remove:
        if not args.approve_remove:
            print(f"Removal aborted: pass --approve-remove explicitly to delete weights in '{target}'.")
            return 1
        if target.exists():
            shutil.rmtree(target)
            print(f"Removed local weights for '{prof.profile_id}' at '{target}'.")
        else:
            print(f"Nothing to remove: '{target}' does not exist.")
        return 0

    if not args.approve_download:
        print(
            f"Download aborted: pass --approve-download explicitly to download "
            f"{prof.base_model_id} (~{prof.estimated_disk_gb:.1f} GB) into '{target}'."
        )
        return 1

    target.mkdir(parents=True, exist_ok=True)
    free_gb = shutil.disk_usage(target).free / (1024**3)
    required_gb = prof.estimated_disk_gb + 2.0
    if free_gb < required_gb:
        print(
            f"Insufficient disk space at '{target}': {free_gb:.1f} GB free, "
            f"at least {required_gb:.1f} GB required for {prof.model_profile_name}."
        )
        return 2

    try:
        from huggingface_hub import snapshot_download  # type: ignore[import-not-found]
    except ImportError:
        print("Missing 'huggingface_hub'. Install with: pip install huggingface_hub")
        return 3

    rev = args.revision or prof.pinned_revision
    print(f"Downloading {prof.model_profile_name} ({prof.base_model_id}, rev={rev}) -> {target}")
    snapshot_download(
        repo_id=prof.base_model_id,
        revision=rev,
        local_dir=str(target),
        resume_download=True,
    )

    ok, missing = check_local_weights_present(target)
    if not ok:
        print(f"Integrity check warning — missing expected files: {missing}")
        return 4
    print(f"Success: {prof.model_profile_name} verified at '{target}'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
