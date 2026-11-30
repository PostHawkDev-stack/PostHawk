# Installing PostHawk from scratch (Windows)

This guide takes you from an empty computer to a live stream in nine parts.

- **Each part ends with "You should see".** If you do not see it, stop there. The part's own "If it does not"
  line, or docs/ASSEMBLY_GUIDE.md, says what to do.
- **You can stop after any part.** Part 1 alone gives you a working rehearsal show. The AI, the Studio, the
  avatar, chat and going live are each added by a later part.
- **Testing the install for someone else?** A notes sheet is at the end of this file: write down where you got
  stuck, what you had to guess, and how long each part took.

## What you need

| | |
|---|---|
| Windows | Windows 10 or 11. Two things in the sound mixer need Windows 11 (build 20348 or newer): the sound of one program by itself, and keeping the AI's voice out of desktop sound. |
| Python | 3.11 or newer to run PostHawk (free, from python.org; checked on 3.11 to 3.15). The AI parts use their own Python 3.12, which Part 2 sets up. |
| Graphics card | For the AI brain: an NVIDIA card with about 10 GB of free memory for Gemma 3 12B. Without one, PostHawk still runs, with the processor (much slower) or the placeholder brain. |
| Disk space | About 1.5 GB for the AI Python, about 7 GB for the brain model, 0.4 GB for the voice, 3.5 GB for vision and 0.5 GB for hearing (vision and hearing are optional). |
| Internet | Only for downloading, and later for chat and going live. PostHawk itself stays offline except through its funnel. |
| An avatar (optional) | KaliburOfKuda 2D (free, a separate program by PostHawk's author), VTube Studio with your own model, or PostHawk's own PNGtuber (two pictures). Part 6 covers all three. |
| Upload speed | To go live: your bitrate times the number of platforms, and some to spare (4000 kbps on three platforms is 12 Mbps). |

## Part 1. PostHawk itself (about 10 minutes)

1. **Unzip** the PostHawk zip somewhere you can find it, for example your Desktop. Keep the folder name `PostHawk`.
2. **Get Python** if you do not have it: https://www.python.org/downloads/ (the address bar must say python.org). Run
   the installer and press "Install Now". docs/ASSEMBLY_GUIDE.md, "Getting Python", shows how to check the
   installer is the real one.
3. In the PostHawk folder, double-click **Start PostHawk.bat**.
4. Optional: double-click **Make a desktop shortcut.bat** for a PostHawk shortcut with its icon on your desktop.

**You should see:** a five-second intro (the ouroboros in flames), then a black window with white text. Press
**Start the show**, then **Rehearse: Donation $5**. The donation is answered before anything else, with test
lines: until Part 4, the answers come from a placeholder, not an AI.

**If it does not:** "Python was not found" means step 2. To check the whole base, double-click **Run the tests.bat**:
it ends with "Everything passed" and writes `logs\test_report.txt`.

## Part 2. The AI Python (about 15 minutes, mostly downloading)

> "Install AI Python.bat" has been run for real once (2026-11-29): from the release zip in a new folder, on a PC
> with an NVIDIA card that already had Python 3.12. Every part worked. Its offer to download Python 3.12 for you
> has not been tried for real. If anything in this part goes wrong, keep `logs\install_ai_python.log` and report it.

The AI parts (brain, voice, Studio, vision, hearing) run in a separate Python with packages PostHawk itself never
installs. One double-click sets it up.

1. Close PostHawk.
2. Double-click **Install AI Python.bat**. It says whether it found an NVIDIA card, lists what it will install and
   how much it downloads (about 1.5 GB with an NVIDIA card), and asks before downloading anything.
   - If it says Python 3.12 is missing, it offers to download it from python.org and install it for your Windows
     user only. Say Y.
   - Already have another AI app with these files? **Bring in AI files.bat** copies its AI Python and models instead.

**You should see:** at the end, a check per part: "The brain (llama-cpp-python): works, graphics card: yes",
"The Kokoro voice: works", and so on. Lines saying NOT working name what is missing.

**If it does not:** the whole story is in `logs\install_ai_python.log`. Running it again carries on with what is
missing; it never replaces an `ai_python` folder that is already there.

## Part 3. The models (downloaded by hand)

Each model has its own license and is never shipped with PostHawk. docs/ASSEMBLY_GUIDE.md has each one's official
source, its exact file size (so you know you have the right file) and its license.

**The folders.** The models go in a folder named `models` inside the PostHawk folder. A fresh PostHawk has
none, because models are never shipped with it. "Install AI Python.bat" (Part 2) makes it for you, with the
empty folders inside it. If you set the AI Python up another way, make them yourself: in the PostHawk folder,
right-click, New, Folder, and name it `models`; then inside it make `kokoro`, `vision` and `whisper`, and inside
`whisper` make `small.en`.

| For | What to get | Where it goes |
|---|---|---|
| The brain | A `.gguf` chat model. Tested: Gemma 3 12B, `google_gemma-3-12b-it-Q4_K_M.gguf` (6.8 GB). Guide: "Gemma 3 12B (the brain's model)". | `models\` |
| The voice | `kokoro-v1.0.onnx` and `voices-v1.0.bin`, from kokoro-onnx's releases page ("model-files-v1.1"). Guide: "Kokoro-82M voice files". | `models\kokoro\` |
| Vision (optional) | A vision model and its "mmproj" file, for example from `ggml-org/gemma-3-4b-it-GGUF`. Guide: "Screen vision". | `models\vision\` |
| Hearing (optional) | The speech model small.en (`Systran/faster-whisper-small.en`), or the one-line download in the guide's "Hearing you". | `models\whisper\small.en\` |

When done, the folder looks like this:

```
PostHawk\
  models\
    google_gemma-3-12b-it-Q4_K_M.gguf
    kokoro\      kokoro-v1.0.onnx, voices-v1.0.bin
    vision\      the vision model .gguf and its mmproj .gguf
    whisper\
      small.en\  model.bin, config.json, tokenizer.json, vocabulary.txt
```

**You should see:** nothing new yet. Part 4 is where the models are tried.

## Part 4. The AI brain and voice (about 5 minutes)

1. Start PostHawk. **Plugins** page: switch on **Local AI brain (llama.cpp)** (under Brain) and **Kokoro voice
   (local)** (under Voice).
2. **Character** page: give your AI a name and who they are (or "Import a character card..."), and press Save.
3. Press **Start the show**. Loading the model takes up to a minute.

**You should see:** the Plugins page says which model is on which graphics card, and "ready" for the voice. Rehearse
a chat message: it is answered in the Kokoro voice. With two graphics cards, the brain's "Graphics card number"
setting chooses the card ("Check graphics memory", at the bottom of the Plugins page, shows what is free on each).

## Part 5. The Studio and FFmpeg (about 10 minutes)

The Studio does what OBS does: scenes made of layers, a preview, screen capture, the sound mixer, and going live.

1. **The folder.** FFmpeg goes in a folder named `ffmpeg` inside the PostHawk folder. "Install AI Python.bat"
   (Part 2) makes it for you, empty. If it is not there, make it: in the PostHawk folder, right-click, New,
   Folder, and name it `ffmpeg`.
2. **Get FFmpeg**: the **release** "essentials" build from gyan.dev (`ffmpeg-release-essentials.zip`, under
   "release builds"; not the "git master" builds listed above it). Unzip it into the `ffmpeg` folder.
   docs/ASSEMBLY_GUIDE.md, "FFmpeg", says how to check it.
3. **Only if you want the NVIDIA encoder (NVENC) and your NVIDIA driver is older than 610** (for example driver
   580): the newest FFmpeg cannot encode with your card, so add an older FFmpeg used only for encoding.
   - Get FFmpeg **7.1.1** from gyan.dev's own archive on GitHub:
     https://github.com/GyanD/codexffmpeg/releases/tag/7.1.1 (under Assets, the "essentials_build" zip).
   - Unzip it into the same `ffmpeg` folder, beside the other one.
   - After step 4, in the Studio's Settings on the Plugins page: **Encoder** = "NVIDIA (NVENC)", **FFmpeg for
     NVENC** = the 7.1.1 folder, and **Graphics card for NVENC** = part of your card's name (for example `3060`).
   Skip this step if you use the "Processor (x264)" encoder, which is the one PostHawk starts with.
4. **Plugins** page, under Broadcast: switch on **Studio**. Start the show.
5. **Studio** page: press a scene's name to show it (Starting soon, Live, Be right back, Ending). Add layers to
   it; a "Screen or window" layer shows a game.
6. **SOUND** (Studio page, top right): your microphone, the AI's voice, desktop sound and one program, each with a
   slider and a meter.

**You should see:** the scene in the preview with the captions on it, and each sound moving its own meter.

## Part 6. Your avatar (about 5 to 10 minutes)

There are three ways to have an avatar. All of them need the Studio from Part 5.

| Way | What it is | What you need |
|---|---|---|
| A. KaliburOfKuda 2D | A moving avatar from its own free program: she talks, blinks, sways and reacts. | The KaliburOfKuda2d folder. |
| B. VTube Studio | A Live2D model you already have. | VTube Studio and your model. |
| C. A PNGtuber | Built into PostHawk: two pictures, one quiet and one speaking. | Two pictures, nothing else. |

### Way A. KaliburOfKuda 2D

A free, separate program by PostHawk's author. It comes with a default character, and its maker, KaliburForge,
makes an avatar from one drawing.

1. Get **KaliburOfKuda 2D** from https://github.com/PostHawkDev-stack/KaliburOfKuda2d and put its folder,
   `KaliburOfKuda2d`, beside the PostHawk folder. Its own README says how to start it and check it.
2. PostHawk, **Studio** page: press **Add: KaliburOfKuda**, then **Open KaliburOfKuda**. PostHawk starts it with
   what it needs switched on. If it cannot find the folder, it asks you for it once and remembers.
3. In KaliburOfKuda, choose your avatar, or leave the default character.

**You should see:** her on the layer within a second or two, and her mouth moving while the AI speaks.
docs/KALIBUROFKUDA.md has the rest: her moods, her emotes, and what to do if she does not show.

### Way B. VTube Studio

For a Live2D model you already have.

1. Start VTube Studio with your model. In its settings, switch on **"Allow Plugin API access"** (port 8001) and
   **Spout2** (under "Spout2 Config").
2. PostHawk, **Plugins** page, under Extras: switch on **VTube Studio avatar**. Start the show, and click **Allow**
   when VTube Studio asks about "PostHawk".

**You should see:** your avatar in the Studio's preview, and her mouth moving while the AI speaks. To put
PostHawk's own background behind her, set VTube Studio's background to transparent black.

### Way C. A PNGtuber (built in)

The simplest avatar, with no other program: a picture that lights up when its sound is heard.

1. Have two pictures ready (PNG files with a see-through background work best): one **quiet**, one **speaking**.
   They can be the same drawing with the mouth closed and open, or two different drawings.
2. PostHawk, **Studio** page: press **Add: PNGtuber**.
3. Under Layer settings, press **Choose...** for the Quiet picture and for the Speaking picture.
4. **Lights up with** picks whose sound it follows: the AI's voice for your AI's avatar, or your mic for your own.

**You should see:** the quiet picture, shown a little darker; when the AI speaks it changes to the speaking
picture with a small hop. docs/QUICK_START.md, "Your stream's picture", has the rest of its settings.

## Part 7. The funnel and its outer wall (about 2 minutes)

Nothing in PostHawk reaches the internet except through the funnel, and only you can open it. Chat (Part 8) and
going live (Part 9) both need it.

1. **Internet** page, with the show off: press **Build the outer wall**, and **Yes** when Windows asks. The wall
   keeps every other program PostHawk starts off the internet. Build it again whenever you change an FFmpeg or
   the AI Python.
2. Under each platform you use, switch on what it needs (its chat in Part 8, its stream in Part 9), then press
   **open the funnel**.

**You should see:** "The outer wall is UP" and "Internet funnel: OPEN". docs/NETWORK_FUNNEL.md explains exactly what
goes through.

## Part 8. Your chat (about 15 minutes)

| Platform | What it needs | Guide |
|---|---|---|
| Twitch | Just your channel name: no account or key. | docs/QUICK_START.md, "Your Twitch chat" |
| Kick | Just your channel name. | docs/QUICK_START.md, "Your Kick chat" |
| YouTube | A free API key (about 10 minutes, once), and each stream's link. | docs/ASSEMBLY_GUIDE.md, "YouTube live chat" |

1. **Plugins** page, under Broadcast: each platform has its stream and its chat side by side. Fill in the chat's
   Settings and switch its Chat on.
2. **Internet** page: under that platform, switch on its chat, and open the funnel.
3. Start the show.

**You should see:** a message typed in your real chat answered by the AI. PostHawk only reads chat; it never
posts.

## Part 9. Going live

1. **Plugins** page, under Broadcast: switch on the Stream of each platform and paste its **stream key** in the
   Settings under it. Never show a key on stream or send it to anyone.
2. **Internet** page: under each platform, switch on its stream, and open the funnel.
3. **Start the show**, then press **Go live** on the Studio page.

For a safe first try, use Twitch's "test run" or an Unlisted YouTube stream.

**You should see:** each platform "waiting" for up to 30 seconds while everything settles, then "connecting", then
"live" with its bitrate. On the **Log** page, "Show:" lists each platform's own stream log: lines starting with
PROBLEM are the ones to look at. The first 30 seconds of what each platform was sent are kept in `logs\` as a video
file, for checking.

## If something goes wrong

- **STOP EVERYTHING** (red, top right) silences the show, unloads every plugin and closes the funnel.
- The **Log** page says what happened in plain words; the `logs` folder has the details.
- docs/QUICK_START.md is also on the **Help** page.

## Notes sheet for an install test

Copy this and fill it in as you go. "Stuck" means anything you had to guess, search for, or ask about.

```
Computer: Windows version / graphics card(s) / Python already installed?

Part 1 PostHawk itself    time: ____  stuck: ______________________________________
Part 2 AI Python          time: ____  stuck: ______________________________________
Part 3 Models             time: ____  stuck: ______________________________________
Part 4 Brain and voice    time: ____  stuck: ______________________________________
Part 5 Studio and FFmpeg  time: ____  stuck: ______________________________________
Part 6 Avatar (A, B or C) time: ____  stuck: ______________________________________
Part 7 Funnel and wall    time: ____  stuck: ______________________________________
Part 8 Chat               time: ____  stuck: ______________________________________
Part 9 Going live         time: ____  stuck: ______________________________________

Words on screen that were unclear:
Steps that were missing from this guide:
Anything that broke (and the file from logs\ that shows it):
```
