import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SETS = ("dev", "test")

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\s-]?){9,}(?!\d)")
# Words that would indicate real people, firms or contact data. Whole words, case-insensitive.
FORBIDDEN_WORDS = ["gmail", "outlook", "linkedin", "facebook", "http", "https", "www", "ltd", "gmbh",
                   "inc", "corp", "llc", "john", "mary", "anna", "peter", "smith", "jones", "kowalski",
                   "nowak", "mr", "mrs", "ms"]
FORBIDDEN_FRAGMENTS = ["/" + "home" + "/", "/" + "Users" + "/", "C:" + "\\"]


def read(path):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def generate_into(directory):
    subprocess.run([sys.executable, str(ROOT / "data" / "generate.py"), "--out", str(directory)],
                   check=True, capture_output=True)


def tmpdir():
    return tempfile.TemporaryDirectory()
