"""Explicitly-approved Hugging Face model preparation script for GARRF-Anna 9B (Qwen/Qwen3.5-9B)."""

import argparse
import shutil
import sys
from pathlib import Path

from .model_config import GARRF_ANNA_9B_PROFILE, check_local_weights_present


REQUIRED_MIN_DISK_GB = 22.0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download Qwen/Qwen3.5-9B weights locally for offline GARRF-Anna AI operation."
    )
    parser.add_argument(
        "--approve-download",
        action="store_true",
        help="Required explicit flag confirming you want to download ~18-20 GB of model weights.",
    )
    parser.add_argument(
        "--model-dir",
        default=GARRF_ANNA_9B_PROFILE.local_weights_path,
        help="Target local directory to store model weights outside Git tracking.",
    )
    parser.add_argument(
        "--revision",
        default=GARRF_ANNA_9B_PROFILE.pinned_revision,
        help="Pinned Hugging Face revision/commit hash.",
    )
    args = parser.parse_args()

    target = Path(args.model_dir).expanduser().resolve()
    if not args.approve_download:
        print(
            "Download aborted: pass --approve-download explicitly to download "
            f"{GARRF_ANNA_9B_PROFILE.base_model_id} (~18-20 GB) into '{target}'."
        )
        return 1

    target.mkdir(parents=True, exist_ok=True)
    free_gb = shutil.disk_usage(target).free / (1024**3)
    if free_gb < REQUIRED_MIN_DISK_GB:
        print(
            f"Insufficient disk space at '{target}': {free_gb:.1f} GB free, "
            f"at least {REQUIRED_MIN_DISK_GB:.0f} GB recommended."
        )
        return 2

    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        print("Missing 'huggingface_hub'. Install with: pip install huggingface_hub")
        return 3

    print(f"Downloading {GARRF_ANNA_9B_PROFILE.base_model_id} (rev={args.revision}) -> {target}")
    snapshot_download(
        repo_id=GARRF_ANNA_9B_PROFILE.base_model_id,
        revision=args.revision,
        local_dir=str(target),
        resume_download=True,
    )

    ok, missing = check_local_weights_present(target)
    if not ok:
        print(f"Integrity check warning — missing expected files: {missing}")
        return 4
    print(f"Success: GARRF-Anna 9B weights verified at '{target}'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
