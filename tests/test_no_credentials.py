"""The repository must contain no credentials (Submission Guide: any key, token or password
found is a serious finding, valid or not). Scans every file git tracks or would add."""
import re
import subprocess

from cloudserve.config import REPO_ROOT

PATTERNS = {
    "OpenRouter/OpenAI-style key": re.compile(r"\bsk-(?:or-)?[A-Za-z0-9_-]{8,}"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    "Bearer token": re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{16,}"),
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "key assignment": re.compile(r"(?m)^\s*OPENROUTER_API_KEY\s*=\s*(?!your_key_here\s*$)\S+"),
}
# Files that define detection patterns rather than contain secrets.
ALLOW = {"src/cloudserve/validate.py", "tests/test_no_credentials.py"}


def tracked_files():
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout
    return [f for f in out.splitlines() if f and f not in ALLOW]


def test_no_credentials_in_repository():
    hits = []
    for rel in tracked_files():
        path = REPO_ROOT / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for name, pattern in PATTERNS.items():
            for m in pattern.finditer(text):
                hits.append(f"{rel}: {name}: {m.group(0)[:12]}…")
    assert not hits, "credential-like strings found:\n" + "\n".join(hits)


def test_env_file_is_ignored():
    out = subprocess.run(["git", "check-ignore", ".env"], cwd=REPO_ROOT,
                         capture_output=True, text=True)
    assert out.returncode == 0
