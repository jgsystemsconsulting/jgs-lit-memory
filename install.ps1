<#
Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE.
SPDX-License-Identifier: MPL-2.0
Thin wrapper around install.py.
#>
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
# Prefer python: on Windows python3 commonly resolves to the Microsoft Store
# App Execution Alias stub, which fails with "Python was not found" (9009)
# even when a real Python is installed.
$py = if (Get-Command python -ErrorAction SilentlyContinue) { 'python' } else { 'python3' }
& $py (Join-Path $dir 'install.py') @args
exit $LASTEXITCODE
