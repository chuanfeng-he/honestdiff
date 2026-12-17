# Security Policy

## Threat Model & Safety Guarantees

`honestdiff` is designed for untrusted pull request diffs and CI pipelines:

- **Never Executes Target Code**: All Python analysis uses `ast.parse` and `tokenize` purely statically. `honestdiff` never imports, executes, or evaluates repository code under audit.
- **Zero Outbound Network / Zero Telemetry**: `honestdiff` operates 100% offline using only local file I/O and safe `subprocess.run(["git", ...], shell=False)` argument vectors.
- **Zero External Supply-Chain Surface (Python 3.11+)**: `honestdiff` relies strictly on the Python standard library (`tomli` backport used solely on Python 3.10).

## Supported Versions

| Version | Supported |
| :--- | :---: |
| `0.1.x` | Yes |

## Reporting a Vulnerability

Please report security vulnerabilities privately via [GitHub Private Vulnerability Reporting](https://github.com/chuanfeng-he/honestdiff/security/advisories/new) rather than opening a public issue. We acknowledge reports within 48 hours and publish coordinated fixes promptly.
