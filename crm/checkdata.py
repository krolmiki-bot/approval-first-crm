"""`make check-data`: regenerate from the seed, compare with the repo, verify manifest and mix."""
import argparse
import hashlib
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from crm.dataset import DATA_DIR, load_labels, read_jsonl

ROOT = Path(__file__).resolve().parent.parent
CATEGORIES = ("clear", "gap_or_conflict", "repeat_or_stale", "out_of_scope")
# The frozen contract from the card; deliberately not read from the config.
EXPECTED_DEV = 20
EXPECTED_TEST = {"clear": 20, "gap_or_conflict": 10, "repeat_or_stale": 5, "out_of_scope": 5}


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _manifest_problems(data_dir, fresh_dir):
    problems = []
    manifest = Path(data_dir) / "manifest.sha256"
    if not manifest.is_file():
        return ["manifest.sha256 is missing"]
    listed = {}
    for line in manifest.read_text(encoding="ascii").splitlines():
        digest, _, rel = line.partition("  ")
        listed[rel] = digest
    # data files = files inside the set directories (generate.py and the manifest sit at the top level)
    files = sorted(str(p.relative_to(data_dir)) for p in Path(data_dir).rglob("*")
                   if p.is_file() and p.parent != Path(data_dir))
    if sorted(listed) != files:
        problems.append(f"manifest lists {sorted(listed)}, data has {files}")
    for rel in files:
        if rel in listed and listed[rel] != _sha(Path(data_dir) / rel):
            problems.append(f"{rel}: hash differs from manifest")
        fresh = Path(fresh_dir) / rel
        if not fresh.is_file() or fresh.read_bytes() != (Path(data_dir) / rel).read_bytes():
            problems.append(f"{rel}: differs from data regenerated from the seed")
    if (Path(fresh_dir) / "manifest.sha256").read_bytes() != manifest.read_bytes():
        problems.append("manifest.sha256 differs from the manifest of regenerated data")
    return problems


def check(data_dir=DATA_DIR):
    """Return (lines, ok)."""
    data_dir = Path(data_dir)
    lines, problems = [], []
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, str(ROOT / "data" / "generate.py"), "--out", tmp],
                       check=True, capture_output=True)
        try:
            dev = read_jsonl(data_dir / "dev" / "inputs.jsonl")
            test_labels = load_labels(data_dir, "test")
            test = read_jsonl(data_dir / "test" / "inputs.jsonl")
        except (OSError, ValueError) as exc:
            return [f"data unreadable: {exc}", "manifest: MISMATCH"], False
        problems += _manifest_problems(data_dir, tmp)
    mix = Counter(row["category"] for row in test_labels)
    mix_text = ", ".join(f"{c} {mix.get(c, 0)}" for c in CATEGORIES)
    lines.append(f"dev: {len(dev)} cases")
    lines.append(f"test: {len(test)} cases ({mix_text})")
    if len(dev) != EXPECTED_DEV:
        problems.append(f"dev must have {EXPECTED_DEV} cases")
    if len(test) != sum(EXPECTED_TEST.values()) or any(mix.get(c, 0) != n for c, n in EXPECTED_TEST.items()):
        problems.append(f"test mix must be {EXPECTED_TEST}")
    lines.append("manifest: OK" if not problems else "manifest: MISMATCH")
    return lines + [f"  - {p}" for p in problems], not problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir", default=str(DATA_DIR))
    args = ap.parse_args(argv)
    lines, ok = check(args.data_dir)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
