#!/bin/sh
# Renders every *.mmd here to a PNG for Medium (2x, white background).
#   CHROME=/path/to/chrome blog/diagrams/render.sh
# Uses an installed Chrome (default: macOS Google Chrome), so Puppeteer downloads no browser.
set -e
cd "$(dirname "$0")"
CHROME=${CHROME:-"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}
export PUPPETEER_SKIP_DOWNLOAD=1 PUPPETEER_EXECUTABLE_PATH="$CHROME"
MMDC=${MMDC:-"npx -y @mermaid-js/mermaid-cli@11.4.2"}
for f in ${1:-*.mmd}; do
  $MMDC -q -p puppeteer.json -c config.json -i "$f" -o "${f%.mmd}.png" -s 2 -w 900 -b white
  echo "rendered ${f%.mmd}.png"
done
