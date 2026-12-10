#!/usr/bin/env bash
# Lighthouse (mobile + desktop) against a local server. Usage: tools/web/lighthouse.sh [url] [outdir]
#   node tools/web/serve.mjs 8765 --gzip &   # first
# Needs: npm i lighthouse (e.g. in /tmp/kd-test) and Chrome in ~/.cache/puppeteer.
set -euo pipefail
URL="${1:-http://localhost:8765/}"; OUT="${2:-/tmp/kd-lh}"; mkdir -p "$OUT"
export CHROME_PATH="${CHROME_PATH:-$(ls -d ~/.cache/puppeteer/chrome/*/chrome-linux64/chrome | sort | tail -1)}"
LH="${LH:-/tmp/kd-test/node_modules/.bin/lighthouse}"
for preset in mobile desktop; do
  args=(--quiet --chrome-flags="--headless=new --no-sandbox" --output=json --output=html --output-path="$OUT/$preset")
  [ "$preset" = desktop ] && args+=(--preset=desktop)
  # Optional calibration for slow/oversubscribed hosts (Lighthouse docs: lower the multiplier when benchmarkIndex is low).
  [ "$preset" = mobile ] && [ -n "${CPU_MULT:-}" ] && args+=(--throttling.cpuSlowdownMultiplier="$CPU_MULT")
  "$LH" "$URL" "${args[@]}" >/dev/null 2>&1 || echo "lighthouse $preset failed"
  node -e '
    const r = JSON.parse(require("fs").readFileSync(process.argv[1]));
    const c = r.categories, s = (k) => Math.round(c[k].score * 100);
    console.log(process.argv[2].padEnd(8), "perf", s("performance"), "a11y", s("accessibility"), "bp", s("best-practices"), "seo", s("seo"),
      "| FCP", r.audits["first-contentful-paint"].displayValue, "LCP", r.audits["largest-contentful-paint"].displayValue,
      "TBT", r.audits["total-blocking-time"].displayValue, "CLS", r.audits["cumulative-layout-shift"].displayValue, "SI", r.audits["speed-index"].displayValue,
      "| hostBenchmarkIndex", r.environment.benchmarkIndex, "cpuMult", r.configSettings.throttling.cpuSlowdownMultiplier);
    for (const k of Object.keys(c)) for (const ref of c[k].auditRefs) {
      const a = r.audits[ref.id];
      if (a.score !== null && a.score < 1 && ref.weight > 0) console.log("   ✗", k, a.id, a.score, (a.displayValue || ""), JSON.stringify((a.details?.items || []).slice(0, 3)).slice(0, 400));
    }
    const lcp = r.audits["largest-contentful-paint-element"]?.details?.items?.[0]?.items?.[0]?.node?.snippet || r.audits["lcp-breakdown-insight"]?.details?.items?.find?.((i) => i.type === "node")?.snippet;
    if (lcp) console.log("   LCP element:", lcp.slice(0, 120));
  ' "$OUT/$preset.report.json" "$preset"
done
