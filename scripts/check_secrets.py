"""Lightweight zero-dependency redacted secret scanner for local pre-commit and CI checks."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

PATTERNS = [
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z\-_]{20,}")),
    ("google_aq_key", re.compile(r"\bAQ\.[0-9A-Za-z\-_]{16,}")),
    ("openai_or_sk_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("github_token", re.compile(r"\b(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|gho_[A-Za-z0-9]{20,})\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN (RSA|EC|OPENSSH|DSA|PRIVATE) KEY-----")),
    ("gcp_service_account_json", re.compile(r'"type"\s*:\s*"service_account"')),
    ("gemini_env_assignment", re.compile(r"MEDRELAY_GEMINI_API_KEY\s*[:=]\s*['\"]?[^\s'\"]{6,}")),
    ("admin_key_assignment", re.compile(r"MEDRELAY_ADMIN_KEY\s*[:=]\s*['\"]?[^\s'\"]{4,}")),
    (
        "jwt_secret_hardcoded",
        re.compile(
            r"(jwt_secret\s*(?::\s*\w+\s*)?=\s*['\"][^'\"]{4,}['\"]|MEDRELAY_JWT_SECRET\s*=\s*(?!\$\{MEDRELAY_JWT_SECRET\}|\$\(openssl)[^\s'\"]{3,})"
        ),
    ),
    ("hardcoded_demo_password", re.compile(r"MedRelay[A-Za-z0-9!@#$%^&*]{4,}")),
    ("db_password_url", re.compile(r"(postgres|mysql|mongodb)://[^:\s]+:[^@\s]+@")),
]

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "test-results"}
SCAN_EXTS = {".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".yml", ".yaml", ".md", ".txt", ".ps1", ".sh", ".example", ".env", ""}


def _tracked_or_unignored_local_env(rel: str) -> bool:
    """Return True if a .env* runtime file is verified gitignored and untracked (never commit, never read its secrets)."""
    if not (rel == ".env" or rel.startswith(".env.")) or rel == ".env.example":
        return False
    tracked = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "--", rel],
        capture_output=True,
        text=True,
        check=False,
    )
    ignored = subprocess.run(
        ["git", "-C", str(REPO), "check-ignore", "-q", rel],
        capture_output=True,
        text=True,
        check=False,
    )
    return (tracked.stdout.strip() == "") and (ignored.returncode == 0)


def main() -> int:
    findings = []
    for p in sorted(REPO.rglob("*")):
        if not p.is_file() or any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.name.endswith((".db", ".db-wal", ".db-shm", ".joblib", ".pkl", ".png", ".jpg", ".svg")):
            continue
        if p.suffix.lower() not in SCAN_EXTS and not p.name.startswith((".env", "Dockerfile", ".dockerignore", ".gitignore", ".gitleaks", ".gcloudignore")):
            continue
        rel = p.relative_to(REPO).as_posix()
        # Narrowly scoped exception: scanner/allowlist pattern definitions themselves,
        # and verified gitignored + untracked local runtime .env files.
        if rel in ("scripts/check_secrets.py", ".gitleaks.toml") or _tracked_or_unignored_local_env(rel):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for cat, rx in PATTERNS:
                m = rx.search(line)
                if m:
                    val = m.group(0)
                    findings.append((rel, lineno, cat, f"{val[:4]}***[REDACTED len={len(val)}]***"))

    for rel, lineno, cat, red in findings:
        print(f"FAIL {rel}:{lineno} [{cat}] {red}")
    print(f"Secret scan complete: {len(findings)} finding(s).")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
