# throxy-sales-tools

Tools I built for myself while working as an SDR (outbound cold caller) at Throxy. I made calls for B2B clients on the Maestro web dialer, and these tools made the job faster and less tedious. I've since left the company, so I'm putting it all here.

> **Not included:** call recordings, transcripts, prospect names and numbers, API keys, and the client call scripts and talk tracks. Those belong to the people on the calls and to Throxy's clients. The tools run on your own data.

## What's in here

| Folder | What it is |
| --- | --- |
| [`automute/`](automute) | The main project. A Chrome/Dia extension plus a local bridge (Python and a native Swift version) that keeps the dialer's audio muted until a real person answers. It hangs up on voicemail, call screeners and phone menus. It uses Silero VAD for timing, acoustic features sent to an LLM classifier for hang-up decisions, and a lot of research on speech recognition and answering-machine detection (`research/`). |
| [`dashboard/`](dashboard) | Call-script dashboard. One page per client with opener, pitch, fit-check questions, objections and booking lines, plus spoken-pause cues. Scripts are generated from each client's brief by `build_clients.py` and checked by `check.js`. The client scripts themselves are left out, so you add your own under `src/` and `clients/`. |
| [`talk-tracks/`](talk-tracks) | Earlier "call cockpit": a keyboard-driven page for jumping between clients and script steps. |
| [`call-helper/`](call-helper), [`coach-ideas/`](coach-ideas) | Small experiments for live call help and coaching. |
| [`callprep/`](callprep) | Builds restructured per-client call-prep data from source sheets. |
| [`shift-study/`](shift-study) | Scripts to record and analyse my own shifts (screen OCR plus audio) to find what wastes time. |

## How I used it

I dial from a browser-based dialer all day. Most calls end in voicemail, and the first seconds of each ring-through are a loss if you listen to them. `automute` mutes the call, decides within about 3 seconds whether it's a human, and unmutes or hangs up. The dashboard gave me the right script and objection answers for whichever client I was calling, without searching a doc mid-call.

All of this started as personal tooling for my own work. Other SDRs at Throxy later logged into the dashboard and used it. That version (Next.js, with live line suggestions) is not included here because it holds private client data. It is not an official Throxy or Maestro product.

## Running it

See [`automute/README.md`](automute/README.md) for setup. Everything runs locally on macOS. You need your own LLM API key in `automute/.env` (`TYPESAFE_API_KEY=...`) to use the hang-up classifier. Expect to adapt selectors in the extension to your dialer.

## License

MIT.
