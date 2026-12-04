# Security Policy

## Privacy Boundary
TextTrace is designed as a **loopback-only local tool**:
- The HTTP server binds only to `127.0.0.1`, `localhost`, or `::1`.
- Cross-origin `POST` and `DELETE` requests to `/api/*` are rejected.
- Optional local LLM endpoints (`TEXTTRACE_LOCAL_LLM_URL`) are restricted to loopback addresses.

## Reporting a Vulnerability
Please **do not** open a public GitHub issue for security vulnerabilities.
Use GitHub's **Private Vulnerability Reporting** ("Report a vulnerability" in the repository Security tab) with:
- Steps to reproduce using synthetic non-sensitive text
- Affected version/commit and OS/Python version
- Expected vs. observed behavior
