# Convenience wrapper: runs the acceptance tests, then starts the browser demo.
# Usage (PowerShell):  .\run_demo.ps1            or   .\run_demo.ps1 -Port 8080
param([int]$Port = 8765)
python -m unittest discover -s tests -p "test_*.py" -v
if ($LASTEXITCODE -ne 0) { Write-Error "Acceptance tests failed; not starting the demo."; exit 1 }
python demo.py --serve --host 127.0.0.1 --port $Port
