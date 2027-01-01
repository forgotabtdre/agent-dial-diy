# Agent Dial

> **This project is AI-assisted and still a work in progress.** Expect rough edges and breaking changes. Read
> [how auto-approve works](#auto-approve) before you turn it on.

Agent Dial is a knob with a screen that sits on your desk and shows what your coding agents are doing. You can read their
replies, answer their questions and send them voice prompts from it. It works with Claude Code, Codex, Herdr and T3 Code.

It uses an off-the-shelf display and a stand you can 3D print, and it's meant to cost less than a ready-made controller.

Read [how it was built](https://amorphous.work/experiments/agent-dial/) on Amorphous Work, with a 3D model of each version of
the stand.

## What you need

- A computer with Windows 10 or 11 (64-bit), or a Mac with Apple silicon and macOS 14 or later
- An Elecrow CrowPanel 1.46" rotary display
- A USB data cable
- The [printed stand](stand/README.md), if you want one

| Part | Details |
| --- | --- |
| Board | [Elecrow CrowPanel 1.46" rotary display](https://www.elecrow.com/crowpanel-1-46inch-hmi-esp32-rotary-display-360-360-ips-round-touch-knob-screen.html) (DHR55146D) |
| Chip | [ESP32-S3](https://www.espressif.com/en/products/socs/esp32-s3), dual-core at up to 240 MHz, with 8 MB PSRAM and 16 MB flash |
| Screen | 1.46" round IPS touchscreen, 360 × 360 |
| Controls | A rotary dial with a touchscreen in the center that also presses like a button |
| Lighting | RGB light ring |
| Connection | USB, or 2.4 GHz Wi-Fi |

## Install

Download the installer from the [latest release](https://github.com/forgotabtdre/agent-dial-diy/releases). The dial's
firmware comes with it. You can also [build it yourself](#build-from-source).

**Windows:** run `Agent-Dial-Setup-<version>.exe`. It doesn't need administrator rights. The installer isn't signed, so
Windows may warn you about an unknown publisher.

**macOS:** open `Agent-Dial-<version>.dmg` and drag Agent Dial to Applications. The app isn't notarized by Apple, so macOS blocks
it the first time you open it. To allow it, go to System Settings, Privacy & Security, and click **Open Anyway**. Connecting
Codex isn't available on the Mac yet.

The first time it opens, a setup guide takes you through five steps:

1. **Dial:** puts the firmware on the dial when you press **Flash firmware**, and turns the picture the right way up.
2. **Agents:** finds Claude Code, Codex, T3 Code and Herdr on your computer, and tells you what each one needs.
3. **Voice:** lets you pick a microphone and test it. The speech model (about 500 MB) downloads in the background.
4. **Extras:** Home Assistant, Wi-Fi and other computers. These are optional.
5. **Practice:** the dial tells you what to try, then shows an example of what it does. You also see what the light colors
   mean. Nothing is recorded or sent.

You can skip it, or run it again from the General page. After that, open the app from the Start menu or the ring icon in the
system tray (Windows) or menu bar (macOS).

The firmware replaces Elecrow's, and you can [go back](#go-back-to-elecrows-firmware) later. If other ESP32 boards are plugged
in, unplug them or choose the dial by its serial number.

When a new version of the app comes with newer firmware, update the dial from the Dial page. It keeps its Wi-Fi.

To uninstall it, use Windows Settings, or move the app to the Trash on a Mac. Your settings folder stays behind:
`%LOCALAPPDATA%\Agent Dial` on Windows, `~/Library/Application Support/Agent Dial` on a Mac.

## Use the dial

| Action | On the Agents page | On other pages |
| --- | --- | --- |
| Turn, or tap a side | Choose an agent, or "Focused window" | Change the value |
| Press the knob, or tap the middle | Read the agent's last reply, or open its question if it needs you | Mute the computer, switch the lights, or dismiss a finished print |
| Hold the knob | Record a prompt, and release to transcribe it | Same |
| Swipe | Change page | Change page |

The pages are Agents, Print (only during a print), Usage limits, Lights and Volume. Pages you haven't set up are hidden.
After 20 seconds without a touch, the dial goes back to Agents, except from Print.

The screen shows the chosen agent in the color of its status. The light ring covers all your agents and shows whatever is
most urgent: needs you, then working, then done.

| Color | Meaning |
| --- | --- |
| Amber | Needs you |
| Blue | Working |
| Green | Done |
| Gray | Idle (screen only) |
| Purple | "Focused window" is chosen, or a prompt is ready to send |
| Red | Recording |

The computer also chimes when an agent needs you (rising) or finishes (falling), except during quiet hours.

Agents are named after what they're working on if their program sets a terminal title, as Claude Code does. Otherwise you
see the name of the terminal or program. The mascot acts out what the agent is doing, and you can change or hide it in the
app.

### Send a prompt

Hold the knob, wait for the listening screen, then talk. When you let go, the dial shows the text. Press to send it, or
swipe or turn two clicks to cancel.

If your microphone is muted, holding the knob unmutes it until you let go. Any other program using that microphone, such
as a call, hears you too.

"Focused window" types the text into whichever window is active on your computer. It never presses Enter.

### Read a reply

Turn to read on, press to open the agent's window, or hold the knob to answer by voice. After the last page you'll find:

- **Quick prompts:** saved prompts you can send with a press.
- **Stop agent:** for Herdr agents that are working. It asks first.
- **Close**
- **Mark done:** settles a T3 Code thread if you've [connected it](#t3-code). Other agents are only cleared from the dial,
  until they work or ask something again.

There's a shortcut for Mark done: from the first page, turn back one click and press.

### Answer a question

Turn to choose and press to pick. It always starts on Cancel. "More on screen" means the dial isn't showing the whole
question.

Only questions with numbered choices work. The dial checks the question again right before it answers, so if it has changed,
nothing is sent.

## Connect your agents

Choose which agents show up on the Apps page in the app. Most need no setup.

| | Status and replies | Sends prompts | Answers questions |
| --- | --- | --- | --- |
| Herdr | Yes | Yes | Yes |
| T3 Code | Yes | Yes | Single multiple-choice questions |
| Claude Code on its own | Yes | Types into its window | No |
| Codex on its own | Yes | Types into its window | No |

### Claude Code and Codex

These are sessions in the Claude desktop app, the Codex app or a terminal. Sessions running inside Herdr or T3 Code are
only listed there. Your prompt is typed into the session's window but not submitted, so check that the right chat is open.

- **Claude Code** needs no setup. Sessions that have been idle for 12 hours are left out.
- **Codex** support is experimental. Press Connect under Apps, Codex, then trust the new hooks in Codex under Settings,
  Hooks, or with `/hooks`. This adds a marked block to `~/.codex/config.toml` and saves a copy of the original as
  `config.toml.before-agent-dial`. Disconnect removes the block.

### Herdr

Agents are labeled with the computer they run on. If the Herdr window is closed, you only see agents that are working or
need you. The same goes for agents on other computers.

### T3 Code

Open threads on this computer show up on their own, up to eight, with the busiest and newest first. Settled, snoozed, archived
and subagent threads are left out. Amber means a thread is asking something, or that a run failed and you haven't looked
at it yet.

To settle threads from the dial, and to see threads from computers linked to T3 Code, press Connect under Apps, T3 Code.
Then approve Agent Dial in the browser. It can read threads, send to them and settle them.

Some things still have to be done in T3 Code itself: approvals, multi-select questions, and several questions at once.
Pressing the knob opens a thread's project, not the thread. A prompt sent to a busy thread waits for its next turn.

Agent Dial reads T3 Code's database, so a T3 Code update could break it. If threads disappear after an update, check the
log.

### Agents on other computers

This is optional. Agents on your own computer work without it, and keep working when another computer is off or unreachable.

You can add a computer, server or VM that runs Herdr or T3 Code under Apps, Other computers. Agent Dial reads them over SSH, so
`ssh <host>` has to work without asking for a password. For T3 Code, it also needs `python3` and `t3`.

## Usage limits

The Usage limits page shows how much of your plan you've used and when it resets. Turn the knob to see each limit. They're
also in the ring icon's menu.

When a limit reaches 90%, the computer chimes and the dial opens this page if it isn't in use. It warns you once until the
limit resets. You can change the percentage or turn the warning off in the app.

For now, the numbers come from T3 Code, so you need it installed and turned on in the app to see this page. They're from the
last time T3 Code checked, and the page tells you when they're old.

## Auto-approve

Auto-approve answers "Yes" to Claude Code's permission prompts for you. It only works for sessions
running in Herdr. **It's a word filter, not a sandbox. A harmless-looking script can still do harm.**

It's off for every agent. You turn it on for one agent at a time in the ring icon's menu, and it asks you to confirm. It
turns off again when you switch it off, when the agent disappears or loses its connection, and when Agent Dial restarts.

It only approves a request if all of it is visible on screen and nothing in it looks risky. Deleting, `git push`,
`git reset`, `sudo`, downloads, deploys, secrets and changes to Claude's settings are all left for you. It never picks
"don't ask again".

The full list is `RISKY` in [`bridge/approve.py`](bridge/approve.py). Each approval is written to `agent-dial.log` with the
start of the request.

## Home Assistant

Agent Dial can control one light, or light group, and follow one Bambu Lab printer. Set them up under Apps, Home Assistant,
where you also enter an access token.

There are two ways to give it the token:

- **Paste it into the app.** It's saved on your computer, encrypted with your Windows account or in your Mac's keychain.
- **Read it with the [1Password CLI](https://developer.1password.com/docs/cli/).** Install the CLI on your computer and connect it
  to the 1Password app. Then tick "Read the token with the 1Password CLI instead" and enter the vault and item. The token has
  to be in the item's `credential` field. Agent Dial only keeps it in memory, so 1Password may ask you to approve it each time
  Agent Dial starts. If you use the CLI on another computer, enter that computer too, and Agent Dial runs it there over SSH.

If your Home Assistant address starts with `http://`, the token crosses your network unencrypted either way.

The Print page appears when a print starts, and the dial nudges you when it pauses, fails or finishes. It can't control the
printer.

## Wi-Fi

With the dial plugged in, open Dial, Wi-Fi in the app and enter a 2.4 GHz network. The computer has to be on the same network.
When the cable is plugged in, the dial uses that instead.

Traffic between the dial and the computer is encrypted. The dial stores its key and your Wi-Fi password unencrypted, though, so
press Forget Wi-Fi before you give it away.

## Speech and privacy

Your voice is turned into text on your computer, not by a cloud service:

1. While you hold the knob, the app records from your computer's microphone into memory. The dial itself has no part in the audio.
2. When you let go, [faster-whisper](https://github.com/SYSTRAN/faster-whisper) transcribes the recording on your processor.
   It runs OpenAI's open source Whisper model, needs no account or API key, and doesn't use your graphics card.
3. The dial shows you the text. The recording is never written to disk.

You can pick the model in the app under Voice and prompts. All three are English only.

| Setting | Model |
| --- | --- |
| Fast | `base.en` |
| Standard (default) | `small.en`, about 500 MB |
| Accurate | `medium.en` |

### Check it yourself

1. Connect the dial by USB and send one prompt, so the speech model gets downloaded.
2. Turn off Wi-Fi and unplug the network cable on your computer.
3. Hold the knob, talk and let go. Your words still show up on the dial.

The code is the `Voice` class in [`bridge/agent_dial.py`](bridge/agent_dial.py).

### What does use the internet

- The model is downloaded from Hugging Face the first time, and the app may check there for a newer copy when it loads it.
  Neither sends any audio or text.
- Once you send a prompt, its text goes to your agent like anything you type, and from there to the service behind it.

The log says that a prompt was recorded, sent or canceled, and for which agent, but not what you said. Auto-approved
requests are the exception: the log includes the start of the request.

## Settings

Most settings are in the app. They're saved in `config.json` in `%LOCALAPPDATA%\Agent Dial`, next to the log and the
pairing key.

| Setting | What it does |
| --- | --- |
| `remotes` | SSH hosts running Herdr or T3 Code |
| `local_herdr`, `t3_code`, `claude_code`, `codex` | Which agents to show |
| `microphone` | Part of the microphone's name |
| `confirm_before_send` | `false` sends a prompt as soon as you let go of the knob |
| `sounds` | Chimes on or off |
| `quiet_hours` | No chimes between these times, such as `["22:00", "08:00"]`. `null` for never |
| `lights_off` | Night mode. Between these times, the small lights are off and the screen is at 10%. `true` keeps the lights off all the time, and `null` turns this off |
| `usage_warning` | The percentage of a plan limit that triggers a warning. `0` for never |
| `home_after_s` | Seconds before the dial goes back to Agents. `0` for never |
| `rotation` | Turns the picture clockwise: `0`, `90`, `180` or `270` |
| `pet`, `pet_style` | Shows the mascot, and which one: `robot`, `cat`, `bunny` or `ghost` |
| `sleep_after_absent_s` | Seconds before the screen sleeps when nobody is there. Needs the sensor below |
| `dial_serial` | The dial's USB serial number, if you have other ESP32 boards plugged in |

## Report a problem

On the General page, press **Create report**. It shows a report you can copy into a
[new issue](https://github.com/forgotabtdre/agent-dial-diy/issues/new), and saves it as `agent-dial-report.txt` in the
settings folder. It has your app, firmware and Windows versions, what's connected, and recent errors. It leaves out names,
addresses, prompts, replies and commands, but look it over before you post it, because issues are public.

## Optional presence sensor

An HLK-LD2410C sensor lets the screen sleep when nobody is there. It connects to the 4-pin UART connector and is detected
automatically. Unplug the dial before you wire it, because the connector supplies 5 V.

| Sensor | Connector pin (J34 in the schematic) |
| --- | --- |
| TX | 1, RXD |
| Not connected | 2, TXD |
| VCC | 3, 5V |
| GND | 4, GND |

## Build from source

You need Python, Git and arduino-cli (`winget install ArduinoSA.CLI`). To build the installer you also need Inno Setup
(`winget install JRSoftware.InnoSetup`).

```powershell
Set-ExecutionPolicy -Scope Process Bypass   # lets this terminal run the scripts
.\setup.ps1                      # once: build tools, about 8 GB on disk
.\build.ps1 -Flash               # builds the firmware and writes it to the dial
.\start.ps1                      # runs the app from source
.\package.ps1 -Version 0.3.4     # builds the installer into dist
```

- Quit Agent Dial from the ring icon's menu before you flash the dial or run `start.ps1`.
- Unplug other ESP32 boards before you flash, or set `dial_serial`, so you don't write to the wrong one.
- `.\build.ps1` without `-Flash` only compiles.
- After you change the auto-approve filter, run `python bridge/test_approve.py`.

### macOS

Install [uv](https://docs.astral.sh/uv/), then:

```sh
./start-mac.sh                   # runs the app from source
./package-mac.sh 0.3.4           # builds dist/Agent Dial.app and a .dmg, with the released firmware
```

Secrets are in the login keychain. `python bridge/test_dial_mac.py` runs the app without a dial.

The look of the dial is in `firmware/agent_dial/hud.h`. Its lettering is generated by `firmware/make_fonts.py`.

## Flash the firmware by hand

If the app can't write the firmware, you can do it yourself. This erases everything saved on the dial, including its Wi-Fi.

1. Download `agent-dial-firmware-<version>.bin` from the [latest release](https://github.com/forgotabtdre/agent-dial-diy/releases).
2. Install [Python](https://www.python.org/downloads/), then run `py -m pip install esptool` in a terminal.
3. Quit Agent Dial from the ring icon. Plug in the dial and find its port in Device Manager, under Ports. It
   looks like `COM3`.
4. Run this from the folder with the download, using your port and the file's version:

   ```powershell
   py -m esptool --port COM3 --baud 921600 write-flash 0 agent-dial-firmware-0.3.4.bin
   ```

## Go back to Elecrow's firmware

On the app's Dial page, press **Restore stock firmware**. The app downloads the factory firmware from Elecrow, checks it and writes
it to the dial. This also erases the dial's Wi-Fi. If you're done with Agent Dial, quit or uninstall it afterwards.

To do it by hand instead: Elecrow publishes the factory firmware, schematics and 3D files in its
[CrowPanel 1.46" repository](https://github.com/Elecrow-RD/CrowPanel-1.46inch-HMI-ESP32-Rotary-Display). Quit Agent Dial, then
run this with your port:

```powershell
py -m esptool --port COM3 --baud 921600 write-flash 0 RotaryScreen_1_46_ESP32S3_16MB_merged.bin
```

## License

MIT, see [`LICENSE`](LICENSE). These parts keep their own licenses:

- `firmware/lovyangfx-elecrow` is LovyanGFX with Elecrow's changes. See its `license.txt`.
- The lettering in `firmware/agent_dial/hud_fonts.h` is made from Lato, under the SIL Open Font License 1.1.
- The installer includes [esptool](https://github.com/espressif/esptool), which the app runs to write the firmware. It's under
  the GPL, version 2 or later. Its license and source are in the app's `_internal\flash` folder, or `Contents/Resources/flash` on a Mac.
