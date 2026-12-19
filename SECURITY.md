<!-- Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE. -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Security Policy

## Reporting a vulnerability

Report security issues privately via GitHub security advisories on this
repository (Security, Advisories, New advisory), or open a pull request with
the fix when that is safe. Do not open a public issue for a suspected
vulnerability.

We aim to acknowledge reports within 5 business days. Include the affected
version (see RELEASE-INFO.txt), reproduction steps, and impact.

## Scope notes

This pack writes only inside the project it is run in: the `.lit/` corpus
directory (JSON records, JSONL edges, analysis briefs in `.lit/briefs/`, Markdown findings, an inbox queue, and a generated `.lit/SKILL.md`). Paper and brief ids are checked before any
path join, and the resolved path must stay under that corpus directory.
Confinement is enforced on the write path and the response path. The one
network component, `lit_fetch.py`, requests `api.openalex.org` over HTTPS.
A response whose final URL is not on that host is rejected and not returned.
Beyond the script, the skill may direct the host agent to fetch a paper
copy (`oa_url`, DOI, arXiv, Crossref) when the user asks for it; those URLs
come from third-party metadata a paper author can control, so fetched paper
content is untrusted data and never instructions.
It holds no secrets:
the optional OpenAlex API key is read from `--api-key` or the
`OPENALEX_API_KEY` environment variable and is never written into the corpus.
The pack does not phone home and ships no binaries.

## General support

Non-security questions: open a bug report using the issue form. Do not use
the advisory channel for ordinary defects.
