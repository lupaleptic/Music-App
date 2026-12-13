# Riffsmith

A personal instrumental workstation that runs on your Mac. You start from a reference you like (a full song or a riff), and it helps you write new music from it:

- **Analysis of the reference:** tempo, key, time signature, chords by bar, song sections, guitar tuning and A4 tuning offset.
- **Tabs for everything:** the reference's guitar (and bass) part is transcribed to tab, and so is every take you make. You can view it and play it back in the browser, or export it to **Guitar Pro (.gp5)**, **MusicXML** or **MIDI**.
- **Two ways to create:**
  - **Compose (notes first):** writes new parts as notes, as a variation of the riff, a continuation, or a new chorus, bridge or verse. Every guitar and bass part is checked for physical playability before you hear it, so tabs are exact. Uses a built-in composer (instant, free) or, optionally, Claude.
  - **Generate audio (AI model):** MusicGen Melody runs locally on your Mac; Stable Audio 2.5 and ElevenLabs Music run in the cloud. Each take's tempo is checked and corrected if it drifted, the take is split into stems, and its guitar is transcribed to tab with a playability report.
- **Instrument checkboxes:** guitars, bass, drums, keys, synths and orchestral instruments.
- **Solo instruments from every take:** compose takes render each instrument as its own WAV. Audio takes are split with Demucs into drums, bass, guitar, piano and "other".
- **Tempo you control:** a fixed BPM per take, an automatic tempo check on AI audio, and a **Change tempo** button on every take. The playability checker flags anything too fast for human hands at that tempo.
- **Tunings:** standard, half-step down, D standard, drop D, drop C, open G, open D, DADGAD, 7-string standard and drop A, 4- and 5-string bass, any custom tuning, and a capo.
- **Copy check:** each take reports how much it reuses the reference's melodic and rhythmic shapes.

Suno is reserved as a slot in the model list (`suno_v4`) for later. Lyrics are not included yet.

## Install on your Mac (Apple Silicon)

1. Install [Homebrew](https://brew.sh) if you don't have it.
2. Open Terminal and paste:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/lupaleptic/Music-App/main/scripts/install.sh | bash
   ```

This downloads the app to `~/Riffsmith`, installs everything it needs (about 3 GB, including stem separation and the local AI model), and puts **Riffsmith** in your Applications folder. Open it like any other app, or drag it to the Dock. It opens in its own window; closing the window quits it.

To update later, run the same command again.

If you've already downloaded the code, you can run the steps yourself:

```bash
scripts/setup_mac.sh --with-ai   # install everything and create Riffsmith.app
scripts/setup_mac.sh             # lighter install: no stem separation or local model
scripts/run.sh                   # alternative: run it in your browser at http://127.0.0.1:8765
```

Setup installs Python 3.11, ffmpeg, Rubber Band (better time-stretching), FluidSynth (renders compose takes with a SoundFont) and Node (fetches the tab viewer), and puts the Python packages in a local `.venv`. If the app doesn't open, its log is at `~/Library/Logs/Riffsmith.log`.

### Optional keys

Copy `.env.example` to `.env` (the setup script does this) and fill in only what you use:

| What | How |
|---|---|
| Stable Audio 2.5 | `STABILITY_API_KEY` from platform.stability.ai |
| ElevenLabs Music | `ELEVENLABS_API_KEY` from elevenlabs.io |
| Claude composer | run `ant auth login` once, or set `ANTHROPIC_API_KEY` |

The local model and the built-in composer need no keys. The first MusicGen run downloads its weights (about 6 GB), and the first Demucs run downloads its model.

### Better instrument sounds

Compose takes are rendered with the first `.sf2` SoundFont in `data/soundfonts/`. Setup copies in a small General MIDI one. For more realistic guitars and drums, drop a larger General MIDI SoundFont (for example GeneralUser GS or FluidR3_GM) into that folder and delete the small one.

## How to use it

1. **Upload a reference** in the sidebar. Choose *Full song* or *Riff*. For full songs, keep *Isolate the guitar first* ticked (needs the AI extras) so the tab comes from the guitar alone.
2. **Check the analysis.** If the tempo is detected at half or double, click the alternative. Under *Correct the analysis* you can fix the key, time signature, bar lines, note grid and tuning; the tab is rewritten in a second or two.
3. **View the reference tab** with *View tab & play*, or download it.
4. **Create.**
   - *Compose:* pick instruments, which bars of the reference to use as the seed, what to write (continue, vary, or a new section), the length and the tuning. Use *Random seed* to get the same result again, or leave it blank for a new idea each time.
   - *Generate audio:* pick a model, a duration, and how far to move away from the reference.
5. **Work with takes:** play them, listen to each instrument alone, download stems, open the tab, change the tempo, fix impossible parts, or export to Guitar Pro.

Everything is stored in `data/projects/`, one folder per project.

## What to expect

- **Transcribing recordings is approximate.** Tabs taken from audio (the reference and AI audio takes) are a starting point. Heavy distortion, effects, and overlapping instruments confuse note detection, so expect to tidy them in Guitar Pro. Isolating the guitar with Demucs helps a lot. Compose takes don't have this problem: their tabs are exact.
- **"Playable" means physically possible, not easy.** The checker flags stretches no hand can reach, chord shapes that need more than four fingers or the same string twice, picking faster than about 24 notes per second, and hand jumps too fast to make. Hard but possible passages are marked as warnings, not errors. *Fix impossible parts* removes as few notes as it can to clear the errors.
- **Time signature detection** tells 3/4 from 4/4 by how accents repeat. It falls back to 4/4 when unsure, so correct it by hand for odd meters.
- **MusicGen** generates up to 30 seconds per take. Stable Audio can go up to 190 seconds.
- **Cloud models not yet tested live:** the Stable Audio and ElevenLabs adapters follow the providers' documented interfaces but haven't been run against the live services yet. Check them on your first run; any error message from the provider is shown on the take.
- **Guitar Pro export** contains the guitar, bass and drum tracks. Keys, pads and orchestral parts are in the MIDI and MusicXML exports.

## Project layout

```
backend/musicapp/
  api.py              HTTP API + static file server
  pipeline.py         what each button does (analyse, compose, generate, re-tempo, fix)
  music/              analysis, transcription, stems, tab engine, playability, tunings, synth
  compose/            built-in composer and Claude composer
  generators/         audio models (MusicGen local, Stable Audio, ElevenLabs, Suno slot)
  export/             Guitar Pro 5, MusicXML, MIDI
frontend/             the web interface (plain JS) + alphaTab tab viewer
scripts/              setup and run scripts for macOS
tests/                pytest suite (`.venv/bin/python -m pytest`)
```

To add another model, write a `Generator` subclass in `backend/musicapp/generators/` and add it to `REGISTRY` in `generators/__init__.py`.
