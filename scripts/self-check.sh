#!/bin/bash
# self-check.sh — quick state check for recent jobs.
# Run this when an exec was killed mid-way to see what was completed and what wasn't.
# Designed to be fast (<5s) and not get OOM-killed.

echo "=== SELF-CHECK: Recent state ==="
echo ""

# 1. Check for active processes
echo "[processes]"
ps -ef | grep -E "download-|score-|wrangler|playwright" | grep -v grep | head -5 || echo "  no active job processes"
echo ""

# 2. Check recent git commits
echo "[git: last 5 commits]"
cd /home/jamesx/.openclaw/workspace/jamesx_wedding_website 2>/dev/null && git log --oneline -5 || echo "  repo not accessible"
echo ""

# 3. Check for uncommitted changes
echo "[git: uncommitted changes]"
cd /home/jamesx/.openclaw/workspace/jamesx_wedding_website 2>/dev/null && git status -s | head -5 || echo "  repo not accessible"
echo ""

# 4. Check wedding site live status
echo "[wedding site: live check]"
HTTP=$(curl -sIL "https://jamesx-wedding-website.pages.dev/?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  blog.html: $HTTP"
HTTP=$(curl -sIL "https://jamesx-wedding-website.pages.dev/articles/sacha-brandons-wedding.html?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  sacha+brandon: $HTTP"
HTTP=$(curl -sIL "https://jamesx-wedding-website.pages.dev/articles/mj-and-antelitos-engagement.html?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  mj+antelito: $HTTP"
HTTP=$(curl -sIL "https://jamesx-wedding-website.pages.dev/articles/marina-and-francos-wedding.html?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  marina+franco: $HTTP"
HTTP=$(curl -sIL "https://jamesx-wedding-website.pages.dev/articles/james-and-julianas-pre-wedding.html?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  james+juliana: $HTTP"
echo ""

# 5. Check for recent download/processing state
echo "[downloads: recent galleries]"
for d in /home/jamesx/.openclaw/workspace/photos/incoming/*/; do
  if [ -d "$d" ]; then
    name=$(basename "$d")
    count=$(ls "$d" 2>/dev/null | wc -l)
    if [ "$count" -gt 0 ]; then
      echo "  $name: $count photos"
    fi
  fi
done
echo ""

# 6. Check culling page live status
echo "[culling pages: live check]"
HTTP=$(curl -sIL "https://joe-annie-culling.pages.dev/?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  joe-annie-culling: $HTTP"
HTTP=$(curl -sIL "https://sacha-brandon-culling.pages.dev/?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  sacha-brandon-culling: $HTTP"
HTTP=$(curl -sIL "https://mj-and-antelito-culling.pages.dev/?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  mj-and-antelito-culling: $HTTP"
HTTP=$(curl -sIL "https://marina-franco-culling.pages.dev/?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  marina-franco-culling: $HTTP"
HTTP=$(curl -sIL "https://james-juliana-culling.pages.dev/?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  james-juliana-culling: $HTTP"
HTTP=$(curl -sIL "https://ozzy-jessica-culling.pages.dev/?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  ozzy-jessica-culling: $HTTP"
echo ""

# 7. Memory check
echo "[memory: MEMORY.md exists?]"
if [ -f /home/jamesx/.openclaw/workspace/MEMORY.md ]; then
  lines=$(wc -l < /home/jamesx/.openclaw/workspace/MEMORY.md)
  echo "  MEMORY.md: $lines lines"
else
  echo "  MEMORY.md: NOT FOUND"
fi
echo ""

# 8. Hermes health
echo "[hermes: process running?]"
ps -ef | grep "hermes_cli.main" | grep -v grep | head -1 || echo "  hermes NOT running"
echo ""

echo "=== END SELF-CHECK ==="
