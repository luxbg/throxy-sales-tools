# Writing a client script (DraftAId quality)

Goal: turn one client's original sheet into a call script a rep reads live, **at the quality of `clients/draftaid.js`**. Read that file first: it is the template and the quality bar.

Inputs per client `<slug>`:
- `src/<slug>.json` = the original sheet. **The only source of facts.**
- `clients-auto/<slug>.js` = a mechanical draft (parsed, correct structure, plain wording). Start from it, improve it.
- `clients/draftaid.js` = the hand-written template.

Output: write `clients/<slug>.js` (overwrite the auto file), same format as `clients/draftaid.js`: `window.CLIENTS = window.CLIENTS || {}; window.CLIENTS["<slug>"] = {...};` plus `slug: "<slug>"` inside.
Then run `node check.js <slug>` until it prints OK. Fix every error it reports.

## Facts rule (hard)
Every fact, number, customer name, product claim, price, region and rule comes from the sheet. Never invent. Numbers in your pitch/objection text must appear in the sheet (check.js enforces this). If the sheet lacks something (no customers, no results), leave that part out or say less. Never add a capability the sheet doesn't state.

## Video principles to apply (Glencoco "5 mistakes")
1. **Neediness**: calm peer tone, never eager. Opener = permission-based, with tactical empathy ("I know I'm catching you out of the blue... mind if I grab half a minute, tell you why I called, and you can tell me if it's even in your world?"). Keep the client's own name/intro wording. Tone lines: slow, slightly above monotone, no "how are you today?".
2. **Predictability**: the pitch is a short peer **story**, not features. Status alignment (1 sentence naming customers/peers from the sheet's references; if none, name the category) → the problem as the buyer lives it (use the sheet's market/persona text) → what changes (what the product does, in the sheet's words) → one proof point from the sheet if any → the sheet's purview/relevance question as the `ask`. Aim for 4–6 spoken lines, not a feature list.
3. **Sequencing**: questions are earned. Keep a `bridge` step (only if there are `must` questions) that justifies them. `must` questions come before booking (phase `fit`), `nice` after (phase `lock`). Keep ALL the sheet's questions, their `label` (Q1...), their wording (verbatim, only placeholders normalised), and all their continue/DQ logic.
4. **Overasking**: Book step = the sheet's close lines + soft ask. Never "are you interested?". Keep the sheet's coach rules (two sentences then ask back; book only a time they say; read back; work email) in the book `guard`.
5. **Consistency**: same script every call. The dashboard logs results.

## Schema (see draftaid.js for a full example)
```
{ name, slug, goal, phases:[{id,label}], steps:[...], objections:[...], dnc:{...}|null, exit:{must,late}, ref:[...] }
```
- `phases`: only those present, in order: open, pitch, fit, book, lock, wrap (labels Opener, Pitch, Fit check, Book, Lock in, Wrap).
- Steps in order: `open`, `pitch`, (`bridge` + must questions), `book`, (`lock` + nice questions), `wrap`. Question ids `q1`.. in step order.
- Non-question step: `{id, phase, title, tone, lines:[{k,t}], guard?, branches?}`. Line kinds: `say` (spoken), `ask` (the key question, highlighted), `cue` (small coaching label), `wait` (pause pill). Text may use `{name}` (prospect), `{me}` (caller), `**bold**`, and the literal placeholders `[Day]`, `[Time]`. `branches: [{when, say}]` or `{when, obj:"<objection id>"}` (opener: who-is-this/busy; pitch: top 2–3 likely replies).
- Question step: `{id, phase:"fit"|"lock", q:true, label:"Q1", must:bool, title:"Q1 · short topic", say, ok:[], dq:[], maybe?:[], unclear?:[{when,say}], note?}`. Keep each list item short (one line). `unclear` = brush-off → the follow-up question to ask; build these from the sheet's "real answer vs brush-off" notes when present.
- Lock step (only if there are `nice` questions): thank, "Looking forward to **[Day]**", "Last thing before I cut you loose..." ask. If the sheet describes buyer pains/personas, make the ask a 3-pain pick ("a lot of X tell us one or two things: A, B, C. For you, what's been the biggest lately?") using only sheet pains. Otherwise keep it simple.
- `objections`: keep **every** sheet objection, none dropped, but at most 10 (merge near-duplicates only if >10). Order = most likely first (use `vigil` counts in the sheet if present, else judgment: not interested, wrong person, competitor/other tool, send info, then the rest). Each: `{id (short slug), label, said:[quoted variants], freq?:number, say:[1-2 short sentences max], ask:"question back", note?, back:"which step to return to, e.g. Q2, then Book"}`. Calm, two sentences, then ask the question back. Don't fold on the first refusal. `freq` only from sheet `vigil` call counts.
- `dnc`: if the sheet has a take-me-off-the-list objection: `{id:"dnc", label, said:[], warn, script}` with `script` **verbatim** from the sheet. Else `null`.
- `ref`: array of tabs `{label, rows:[[k,v]]}` | `{label, list:[...]}`; add `cols:2` for jargon. Use: **Proof** (references with the exact results; flag "name only" where no result), **Who you call** (personas), **Real vs brush-off**, **Jargon**, **Careful** (do-not-confuse, never-say, numbers that conflict → quote none). Only tabs the sheet supports.
- `exit`: copy from draftaid.js.

## Length budgets (the screen must not scroll; check.js enforces)
- Pitch step: total text ≤ 1100 chars. Other line steps ≤ 900.
- Question step: say + all signal lists ≤ 900 chars.
- Objection: say + ask + note + back ≤ 650 chars.
Short, spoken sentences. Cut, don't cram.

## Process
Read `src/<slug>.json` fully. Read draftaid.js. Read the auto draft. Write the file. Run `node check.js <slug>`. Fix. Then reply with one line per client: slug, OK, and anything in the sheet that looked wrong or ambiguous (conflicting numbers, missing pitch). Do not touch any other client's file.
