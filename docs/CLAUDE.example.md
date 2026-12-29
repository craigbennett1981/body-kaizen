# Food and fitness log: instructions for the assistant

Copy this file into your data folder as `CLAUDE.md` (Claude Code reads it automatically; for other tools use
whatever file they read, such as `AGENTS.md`), or paste it into a Claude project's instructions. Edit
everything in <angle brackets>.

## Start here
- Code: `FT_CODE=<path to your Body Kaizen clone>`. Data: this folder (`FT_DATA=.`).
- Before your first log in a session, read `$FT_CODE/AI-GUIDE.md` (how to log, every kind of input, rules) and
  `$FT_CODE/SCHEMA.md` (file format). Then read `settings.yaml` and `targets.yaml` here.
- After every change, recompute: `cd $FT_CODE && FT_DATA=<this folder> python scripts/compute.py <date>`. It
  checks the day first; if it says `rejected`, fix exactly what each line says and run it again. Never commit a
  day it hasn't passed, and never use `--no-verify`.
- Anything below overrides the guide.

## About me
- <Training: e.g. gym Mon/Wed/Fri evenings, an easy run at the weekend>
- <Habits: e.g. tea is always English breakfast with low-fat milk; I weigh most food cooked>
- <Goal: e.g. lose fat slowly while keeping strength>

## How I want it
- Tone: <direct; push back when I'm off track, especially on saturated fat>.
- <Anything to push me on, or leave alone>
- Ask what training I'm doing today if I haven't said.
- <Push to my private remote after each commit: yes / no>
