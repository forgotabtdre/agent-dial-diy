# Agent Dial

> **AI-assisted, work in progress.** Expect rough edges and breaking changes, and read the code before you trust it, above
> all auto-approve.

An Elecrow CrowPanel 1.46" rotary display on your desk that shows what your coding agents are doing (Claude Code, Codex,
Herdr and T3 Code) and sends them voice prompts.

The goal is an open source agent controller, from off-the-shelf parts and a 3D printer, for less than a ready-made one costs.

## Hardware

| Part | Details |
| --- | --- |
| Board | [Elecrow CrowPanel 1.46" rotary display](https://www.elecrow.com/crowpanel-1-46inch-hmi-esp32-rotary-display-360-360-ips-round-touch-knob-screen.html) (DHR55146D) |
| Chip | [ESP32-S3](https://www.espressif.com/en/products/socs/esp32-s3), dual-core at up to 240 MHz, with 8 MB PSRAM and 16 MB flash |
| Screen | 1.46" round IPS touchscreen, 360 × 360 |
| Controls | A rotary dial with a touchscreen in the center that also presses like a button |
| Lighting | RGB light ring |
| Connection | USB, or 2.4 GHz Wi-Fi |

Elecrow's [schematics, 3D files and factory firmware](https://github.com/Elecrow-RD/CrowPanel-1.46inch-HMI-ESP32-Rotary-Display).

## Build your own

You need Windows 10 or 11, an Elecrow CrowPanel 1.46" ESP32-S3 rotary display and a USB data cable. The printed stand is
optional: the STL files and print settings are in [`stand/`](stand/README.md).

1. Install Python, Git and arduino-cli, then run `.\setup.ps1` once (about 6 GB of build tools).
2. Plug in the dial and run `.\build.ps1 -Flash`. This replaces Elecrow's firmware; see the end of this page to go back.
   If other ESP32 boards are plugged in, unplug them first, or put the dial's USB serial number in
   `dial_serial` in `config.json`.
3. Run `.\start.ps1`, or build an installer with `.\package.ps1`.

## Controls

Swipe to change page: Agents, Print (only during a print), Usage limits, Lights, Volume.
After 20 seconds untouched it returns to Agents, except from Print (`home_after_s`).
Settings, brightness and muting the microphone are on the PC, in the app or the menu by the clock.
Signs at the bottom say what works on each screen: a curved arrow for turning, a dot in a circle for pressing,
side arrows for swiping. They and the page dots show for five seconds after the screen changes or you touch it. On
Agents, the counts of agents that need you, are working or are done then take their place.

| Action | Agents page | Other pages |
| --- | --- | --- |
| Turn, or tap a side | Choose an agent, or "Focused window" on this PC | Change the value |
| Press the knob, or tap the middle | Show the agent's last reply; if it needs you, open its question | Mute or unmute; lights on or off; dismiss an ended print |
| Hold the knob | Record from the PC microphone; release to transcribe | Same |

- **Microphone muted:** holding opens it for as long as you hold, then mutes it again. Wait for the listening screen, as
  nothing before it is heard. This also works when the microphone is silent but Windows doesn't show it as muted, unless
  another program is recording from it. Other programs
  using that microphone, such as a call, hear you too while you hold.
- **Transcript showing:** press to send (a long press counts too), turn two clicks or swipe to cancel.
- **Reply showing:** turn to read on, press to open the agent's window, or hold the knob to answer it by voice.
  After the last page come these. The knob goes round, so turning one click back from the first page ("< done") lands on
  Mark done: press, one click back, press.
  - Quick prompts: choose one and press to send it. On "Focused window", a press opens these directly
    and types the one you pick.
  - Stop agent (Herdr, while it works): asks before it acts.
  - Close.
  - Mark done, unless it is working: settles a T3 Code thread, which needs Connect under Apps, T3 Code. Any other agent
    is only cleared from the dial, until it works or asks again or this program restarts.
- **Model, effort and auto-approve** are in the menu by the clock. A new model or effort is used from the thread's next turn.
- **Question showing:** turn to choose, press to pick, swipe to leave. It always starts on Cancel.
  "More on screen" means the dial isn't showing all of it. Only numbered questions work;
  the screen is checked again right before answering, so a changed question is never answered.

Agents are named after what they're working on, when the program gives its terminal a title (Claude Code does);
otherwise you see the terminal's or program's name. Beside the machine's name is "mic off" while the microphone is muted in Windows, how long the agent has been working or waiting, and in T3 Code how full
its context is once that reaches 70% ("ctx 82%"). The reply screen always shows it. For Herdr, time counts from the first change seen since this program started.

Ring and LED colours: blue is working, amber needs you, green is done, grey is idle, purple is the
keyboard target (the focused window). The look lives in `firmware/agent_dial/hud.h`; its Lato lettering is
generated by `firmware/make_fonts.py`.
"Focused window" types the text into whatever window is active and never presses Enter.

The mascot (`pet`, and `pet_style`: robot, cat, bunny or ghost) acts out what the chosen agent is doing: typing, waving when it needs you, happy when done,
asleep when idle, in sunglasses while auto-approved. The PC chimes when an agent needs you (rising)
or finishes (falling), except during `quiet_hours`. Both can be switched off in the app.

## Auto-approve

Off for every agent until you switch it on for one, in the menu by the clock, which asks first. It ends when you
switch it off, when that agent disappears or its connection drops, and whenever this program restarts.

While on, a Claude Code permission prompt is answered with a plain "Yes" (never "don't ask again") if
the whole request is visible on screen and nothing in it looks risky: deleting, `git push` or `reset`,
`sudo`, downloads, deploys, secrets, Claude's own settings and similar. Everything else still comes to
you. The list is `RISKY` in `bridge/approve.py`; check changes with `python bridge/test_approve.py`.

It is a word filter, not a sandbox: a harmless-looking script can still do harm. Each approval is
written to `agent-dial.log` with the start of the request.

## Herdr

Agents in the Herdr desktop app are labelled with the machine they run on. Herdr keeps terminals
running after its window closes, so with the app closed only agents that are working or need you are
shown; idle and finished ones come back when you open it. Agents on `remotes` are only ever shown while
they are working or need you.

## T3 Code

Each open thread in T3 Code on this PC is an entry labelled "T3 Code" (up to 8, busiest and newest
first). Threads in T3 Code on a machine in `remotes` are labelled with its name too, such as "T3 Code - bridge" (and "Herdr - bridge").
They are read over SSH, which needs `python3` and `t3` there.

Threads on any other machine linked to T3 Code on this PC show too, labelled the same way with the link's name. For that,
open the app, Apps, T3 Code, press Connect and approve Agent Dial in the browser (it may read threads, send to them and
settle them). These are checked every 3 seconds. Sending works only if the link's access is at least the thread's own,
and their model can't be changed from the dial. A machine that is also in `remotes` is read over SSH instead.

Settled, snoozed, archived and subagent threads are left out. Green clears once you open the
thread in T3 Code. Amber means it is asking something, or a run failed that you haven't looked at.

- A single multiple-choice question can be answered on the dial. Approvals, multi-select and several
  questions at once have to be answered in T3 Code.
- Opening a thread opens its project in T3 Code; its `t3` command can't open one thread, nor one on another machine.
- A prompt sent to a busy thread is queued as its next turn.

Status is read, never written, from T3 Code's database, whose layout an update can change. If threads
disappear after an update, look in `agent-dial.log`. Set `t3_code` to `false` to turn this off.

**Usage limits** shows how much of your plan is used and when it resets; turn for the next limit. The
figures are the last ones T3 Code fetched, so an older reading says its age. Only services that report limits
appear (Claude does), and the page is hidden when none do. The menu by the clock lists them too.
When a limit reaches 90%, the PC chimes, the dial nudges you and this page opens, once until it resets (`usage_warning`).

## Claude Code and Codex on their own

Sessions in the Claude desktop app, the Codex app or a plain terminal show too, unless Herdr or T3 Code already has
them. The dial shows their status and last reply; pressing brings the window forward. What you say is typed into that
window, never submitted, so check that the right chat is open. Their questions are answered on the PC.

- Claude Code needs no setup. Sessions come from `claude agents --json`; the last reply from the session's transcript.
  Sessions idle for 12 hours are left out.
- Codex: press Connect under Apps, Codex, then trust the new hooks in Codex (Settings, Hooks, or `/hooks`). This adds a
  marked block to `~/.codex/config.toml`, after copying it to `config.toml.before-agent-dial`. For each event
  `codex-hook.ps1` leaves a small file with the start of your prompt or the last reply, deleted once read. Disconnect
  removes the block.

## Home Assistant

`home_assistant` in `config.json` names one light (or light group) and one Bambu printer (its entity
prefix). Set it to `null` to turn this off. The access token is entered under
Apps, Home Assistant and kept in `secrets.json`, encrypted with your Windows account, or read from 1Password over SSH at start
(`token_host`, `token_vault`, `token_item`) and held only in memory. It is sent to Home
Assistant over plain HTTP on the local network, as `url` is `http://`.

The print view appears when a print starts and nudges you when it pauses, fails or finishes. It is
read-only. A finished print stays until you press the knob, or for 30 minutes.

## Wi-Fi

With the cable in, open the app, Dial, Wi-Fi and enter a 2.4 GHz network.
The PC and the dial must be on the same network. The cable is used whenever it's plugged in.

Traffic is encrypted with a pairing key made on this PC. The dial keeps the key and the Wi-Fi
password in its flash, unencrypted, so clear them (empty network name) before giving it away.
A flash backup taken after pairing would contain them too.

## Optional parts

Unplug the dial before wiring. Both side connectors supply 5 V.

**Presence sensor, HLK-LD2410C**, on the 4-pin UART connector:

| Sensor | Connector pin (schematic J34) |
| --- | --- |
| TX | 1, RXD |
| not connected | 2, TXD |
| VCC | 3, 5V |
| GND | 4, GND |

It is detected automatically. The screen sleeps after `sleep_after_absent_s` seconds with nobody there.

## Install

Run `Agent-Dial-Setup-<version>.exe` (Windows 10 or 11, 64-bit, no administrator needed). It adds
"Agent Dial" to the Start menu and, if ticked, starts it with Windows. Uninstall it from Windows
Settings; the settings folder stays behind. The installer is not signed, so Windows may warn about an
unknown publisher. The speech model is downloaded the first time (about 500 MB). The dial itself needs
this project's firmware (see Develop).

Open "Agent Dial" from the Start menu, or from the ring icon by the clock, for its window:

- Apps: whose agents show on the dial, other machines, Home Assistant, and setup steps for each.
- Dial, Voice and prompts, General: every setting, brightness, Wi-Fi, quick prompts, the log and restarting.

The window opens by itself the first time. It is a page served only to this PC (`bridge/window.html`), shown by
Edge without its toolbar; other programs can't use it without the key it is opened with.

The ring icon's menu has what you want at hand: choose the agent and page, send a quick prompt, change model,
auto-approve, lights, volume, mute and quit. Only one copy runs at a time.

Speech is transcribed on this PC. Audio is not saved, and transcripts are not logged: `agent-dial.log`
only notes that a prompt was recorded, sent or cancelled, and for which agent. Auto-approved requests
are the exception (see above).

## Settings

The app writes to `config.json` in `%LOCALAPPDATA%\Agent Dial`, next to the log and
`state.json` (the pairing key). The `config.json` in this folder is only copied there the first time.

- `remotes`: SSH hosts running Herdr or T3 Code. Each must work with `ssh <host>` without a password prompt.
- `local_herdr`: show agents from Herdr, here (the desktop app, or the `herdr` terminal version) and on `remotes`. With `t3_code`, `claude_code` and `codex` this is one setting, "Show agents from".
- `sounds`, `quiet_hours`: chimes, and when they stay silent. One setting, "Agent sounds". Restart Agent Dial after installing Herdr.
- `confirm_before_send`: set to `false` to send as soon as you release the knob.
- `sleep_after_absent_s`: see Optional parts.
- `home_after_s`: seconds before an untouched page returns to Agents; `0` for never.
- `rotation`: how far the dial's picture is turned clockwise: `0`, `90`, `180` or `270`.
- `usage_warning`: percent of a plan limit at which to warn you; `0` for never.
- `quiet_hours`: no chimes between these times, such as `["22:00", "08:00"]`; `null` for never quiet.
- `lights_off`: night mode. Between these times, such as `["22:00", "08:00"]`, the small lights are off and the screen is
  at 10%. `true` keeps just the lights off, always; `null` for never.
- `microphone`: part of the microphone's name.

## Develop

Install Python, Git and arduino-cli, then run `.\setup.ps1` once (about 6 GB of build tools).
`.\start.ps1` runs the program from source in a terminal; quit the installed copy first.
`.\package.ps1 -Version 1.19.0` builds the installer into `dist` (needs `winget install JRSoftware.InnoSetup`).

## Firmware

`.\build.ps1` compiles, `.\build.ps1 -Flash` also writes it. Quit it from the menu first.
The dial keeps its screen rotation in flash, so it is the right way up before the PC connects.

## Restore the factory firmware

Elecrow publishes the factory image in its [CrowPanel 1.46" repository](https://github.com/Elecrow-RD/CrowPanel-1.46inch-HMI-ESP32-Rotary-Display).
Quit Agent Dial from the menu, then use your dial's port:

```powershell
.\.venv\Scripts\python.exe -m esptool --port COM3 --baud 921600 write-flash 0 RotaryScreen_1_46_ESP32S3_16MB_merged.bin
```

## License

MIT, see `LICENSE`. Two exceptions keep their own: `firmware/lovyangfx-elecrow` is LovyanGFX as patched by Elecrow (see
its `license.txt`), and the lettering in `firmware/agent_dial/hud_fonts.h` is made from Lato (SIL Open Font License 1.1).
