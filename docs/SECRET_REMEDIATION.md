# MedRelay AI — Secret Remediation & Git History Analysis

## 1. Git History Inspection

Inspected all reachable commits on `main` (`git rev-list --all`):
- `8618238` (*Build MedRelay AI demo with recall-safe transfers and verified stock workflows*)
- `a5e5c59` (*Refine layout spacing across sidebar, Command Centre, and CrisisTwin War Room*)

> **Important Security Principle**: Deleting or replacing a secret in the current working tree (`HEAD`) **does not remove it from older Git commits**. Anyone cloning the public repository can still inspect `8618238` and `a5e5c59` via `git log -p` unless Git history is rewritten.

### Findings by Credential Category

| Category | Affected Commits | Active External Credential? | Still Accepted by New Production Runtime? | Required Action |
| :--- | :--- | :--- | :--- | :--- |
| **External API / Cloud Keys** (Google `AIza` / `AQ.` Gemini keys, GitHub PAT, GCP SA JSON, SSH/TLS Keys, DB URLs) | None in git history (`8618238`, `a5e5c59`) | Owner confirmation pending for any externally exposed key | `0` in working/staged/repo | **Owner confirmation pending** for external key revocation outside git; current scanner covers both `AIza` and `AQ.` prefixes |
| **Internal Development JWT Signing Secret** (`backend/app/config.py`, `.env.example`) | `8618238`, `a5e5c59` | No (internal dev placeholder only) | **No** — rejected at startup (`RuntimeError`) and rejected by JWT signature verification in `production` | **Rotated**: deploy with fresh 64-char `MEDRELAY_JWT_SECRET` generated at deploy time |
| **Internal Fictional Demo Passwords** (8 demo accounts in `auth.py`, `LoginPage.tsx`, docs, tests) | `8618238`, `a5e5c59` | No (fictional local accounts only) | **No** — removed from source/UI/docs; production build generates random unrecoverable `bcrypt` hashes and rotates unconfigured DB hashes | **Rotated / Replaced**: replaced by `POST /api/auth/demo-session` isolated sandbox |

---

## 2. Is Git History Cleanup Necessary?

- **Operational Risk**: Because **zero external API keys, cloud credentials, or production JWT secrets** exist in `8618238` or `a5e5c59`, and the new production runtime strictly rejects the legacy dev JWT secret and legacy demo passwords, those historical strings are **cryptographically unusable** against the deployed Cloud Run service.
- **Scanner Compliance**: However, automated repository scanners (such as GitHub Secret Scanning or external audit bots scanning full commit history) will continue flagging `8618238` and `a5e5c59` until history is rewritten or the repository commits are squashed/filtered.
- **Recommendation**: **Yes, clean Git history with `git-filter-repo` ONLY with explicit owner approval**, because rewriting history changes commit SHAs and requires a `--force-with-lease` push to `main`.

---

## 3. Safe Git History Cleanup Plan (Requires Explicit Approval — Not Executed)

> **Warning**: Do **not** create a public backup branch containing the exposed credentials. Back up locally outside the repo before running history rewrites.

1. Create an **offline local mirror backup** outside the repository directory:
   ```powershell
   git clone --mirror C:\Users\ramka\Desktop\Hack2Skill\MedRelay-AI C:\Users\ramka\Desktop\medrelay-offline-backup.git
   ```
2. Install [`git-filter-repo`](https://github.com/newren/git-filter-repo) (`pip install git-filter-repo`).
3. Create a temporary `replacements.txt` **outside the repo** mapping any legacy exposed strings to `***REMOVED***`, then run:
   ```bash
   git filter-repo --replace-text ../replacements.txt --force
   ```
4. Re-add the single `origin` remote (`git-filter-repo` removes remotes by safety default):
   ```bash
   git remote add origin https://github.com/karthikkanagala/MedRelay-AI.git
   ```
5. Verify with `python scripts/check_secrets.py` and `gitleaks detect --source . --redact` that **0 historical findings remain**.
6. Only after explicit approval, force-push `main`:
   ```bash
   git push --force-with-lease origin main
   ```

---

## 4. Enabling GitHub Secret Scanning & Push Protection

To block future credential leaks on `https://github.com/karthikkanagala/MedRelay-AI`:
1. Open the repository on GitHub &rarr; **Settings** &rarr; **Code security** (under *Security*).
2. Enable **Secret scanning** (free for public repositories).
3. Enable **Push protection** (free for public repositories) so GitHub blocks `git push` if a supported token/key pattern is detected.
4. Keep the included GitHub Actions workflow [`.github/workflows/security-scan.yml`](../.github/workflows/security-scan.yml) enabled for automated Gitleaks + custom pattern checks on every push and pull request.
