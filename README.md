# Volleyball Stat Tracker (MVP)

A 100% client-side, single-page volleyball stat tracker for live matches or game film.

- **No backend, no remote storage.** Match state is auto-saved to `localStorage`.
- All libraries (React, Tailwind, html2canvas, jsPDF, jspdf-autotable, Babel) are stored locally in `vendor/`, so the app runs offline.
- A CSP (`connect-src 'none'`) blocks any fetch/XHR/WebSocket traffic. The only external resource is the optional YouTube embed.

## Run

Serve the folder over localhost (recommended, because YouTube embeds need an http origin):

```sh
python3 -m http.server 8000
# open http://localhost:8000
```

You can also just open `index.html` directly. Everything works except the YouTube embed, which may refuse to play from `file://`.

## Deploy

The live site is https://ericreinke.com/volleyballstats/. It's served from S3 bucket `ericreinke.com` (prefix `volleyballstats/`) through CloudFront distribution `E3C4SJEM6Z34FA`.

- **Automatic:** every push to `main` that changes `index.html` or `vendor/` runs [.github/workflows/deploy.yml](.github/workflows/deploy.yml). It signs in to AWS through GitHub OIDC (role `github-volleyballstats-deploy`) and runs `deploy/deploy.sh`.
- **Manual:** run `./deploy/deploy.sh` (needs local AWS credentials).
- **One-time setup (already done):** `deploy/setup-cloudfront-function.sh` (directory index + redirect) and `deploy/setup-github-oidc.sh` (IAM role for GitHub Actions).

## Usage

1. Open **Roster / Subs**, enter names (and optional positions), and make sure at least **6** players are `Active`.
2. Tap stat buttons in the Action Grid to queue actions for the current rally.
3. End the rally with **Point: Our Team** or **Point: Opponent**. This commits the rally and updates the Stats Table.
4. Use **Undo Last Action**, **Clear Rally**, or **Undo Last Rally** to fix mistakes.
5. Export the Stats Table as CSV, PNG, or PDF.

## Stat rules

| Stat | Formula |
| --- | --- |
| HIT% | (Kills − Attack Errors) / (Kills + In-Play + Errors) |
| AST | Credited to the player whose non-error touch immediately precedes an Attack Kill in the same rally (must be a different player) |
| BLK | Block Solo + 0.5 × Block Assist |
| TP | K + SA + BLK |
| Serve % | (Ace + Serve In) / (Ace + Serve In + Serve Out) |
| Pass Avg | (0·P0 + 1·P1 + 2·P2 + 3·P3) / Total Passes |

Error touches (which never earn an assist): Serve Out, Pass 0, Setting Error, Attack Error.
