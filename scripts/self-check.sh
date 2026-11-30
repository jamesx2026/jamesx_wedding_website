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
HTTP=$(curl -sIL "https://jamesx-wedding-website.pages.dev/articles/jason-and-seikos-wedding.html?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  jason+seiko: $HTTP"
HTTP=$(curl -sIL "https://jamesx-wedding-website.pages.dev/articles/jordan-and-jennifers-engagement.html?v=$(date +%s)" 2>&1 | grep -iE "HTTP/" | tail -1)
echo "  jordan+jennifer: $HTTP"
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
# Culling projects are their own Cloudflare Pages projects and can reject a
# non-browser agent with a 403, so they are probed with a browser UA.
# A project whose DNS no longer resolves prints "no DNS" instead of a blank
# line, so a retired picker reads as retired rather than as a hang.
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
culling_probe() {
  local name="$1" code ec
  code=$(curl -sIL --max-time 15 -A "$UA" -o /dev/null -w '%{http_code}' "https://${name}.pages.dev/?v=$(date +%s)" 2>/dev/null)
  ec=$?
  if [ "$code" = "000" ]; then
    case "$ec" in
      6)  echo "  ${name}: no DNS record (project retired or never existed)" ;;
      28) echo "  ${name}: timed out after 15s" ;;
      *)  echo "  ${name}: unreachable (curl exit ${ec})" ;;
    esac
  else
    echo "  ${name}: HTTP $code"
  fi
}
culling_probe joe-annie-culling
culling_probe sacha-brandon-culling
culling_probe mj-and-antelito-culling
culling_probe marina-franco-culling
culling_probe james-juliana-culling
culling_probe ozzy-jessica-culling
culling_probe jason-seiko-culling
culling_probe jordan-and-jennifers-engagement-culling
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
