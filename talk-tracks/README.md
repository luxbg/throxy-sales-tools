# Call cockpit

Always on at http://localhost:8787 (login service `com.example.talktracks`, runs `serve.py`). Rebuild after editing `content/<slug>.json`:

    python3 build.py

Keys: `K` pick client, `C` next of today's clients, `/` search everything, `?` quick card, `1`-`7` script step, `O` `P` `J` `S` objections, proof, jargon, cheat sheet, `R` new call.

## Auto-select from the dialer extension (not built yet)

The page already accepts a client name or slug three ways:

- `http://localhost:8787/#draftaid` (also on change of the `#` part)
- `window.openClient('Conveo Retail')` returns `false` if unsure
- `window.postMessage({type: 'tt:client', client: 'DraftAid'}, '*')`

Still to do in the extension: read the client name on the Maestro dialer (it reads the prospect name and phone today, not the client) and send it to the cockpit tab.

## Files

- `build.py` copies questions, branches, objections, proof, jargon, cheat sheet and the do-not-call line from the export, merges in `content/`, and checks the result
- `content/<slug>.json` the rewritten voice, one per track
- `gen/` batch folders and logs from writing the tracks
