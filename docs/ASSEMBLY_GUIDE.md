# Assembly guide: what to install and where to get it

PostHawk ships only its own code. Anything else it needs, you get from the official source yourself. This guide says what that is, where to get it, and how to recognize the real thing.

## What the base needs

**One thing: Python 3.11 or newer, with its window toolkit (tcl/tk).** (PostHawk is checked on 3.11 to 3.15.)

That is all. PostHawk installs no extra packages: there is nothing to `pip install` for the base.

PostHawk was built and tested with Python 3.11, 3.12, 3.13 and 3.14. On Windows, Python 3.12 is a good choice.

## Getting Python (Windows)

**Where:** the official Python website, https://www.python.org/downloads/ . It is run by the Python Software Foundation.

**How to recognize the real installer:**
- The address bar says `python.org`. Avoid download sites that repackage Python.
- After downloading, right-click the installer, choose Properties, and open the "Digital Signatures" tab. It should be signed by the Python Software Foundation. If that tab is missing, or names someone else, do not run it.

**Installing:**
1. Run the installer.
2. On the first screen, ticking "Add python.exe to PATH" is optional but helps other tools find Python.
3. "Install Now" is fine. It includes the two parts PostHawk uses: **tcl/tk** (the window toolkit) and the **py launcher** (which "Start PostHawk.bat" uses to find Python). If you choose "Customize installation" instead, keep "tcl/tk and IDLE" and "py launcher" ticked.

(These are the names used by recent Python installers. Older or newer ones may word them slightly differently.)

**Checking it:** double-click "Run the tests.bat" in the PostHawk folder. It says which Python it found and whether everything works.

## Already have Python for other projects?

PostHawk installs nothing into Python, so it can safely share one with your other projects.

If you have several versions, "Start PostHawk.bat" and "Run the tests.bat" use the newest one. To choose another, open the .bat file in Notepad and change the line `set "PICK=-3"`, for example to `set "PICK=-3.12"`.

## Mac and Linux

The core and its window are built to run there too, and the automatic checks pass on Linux. But PostHawk is made for Windows, and away from Windows much is missing:
- the internet funnel stays closed, because its outer wall is made of Windows' firewall rules (docs/NETWORK_FUNNEL.md). So there is no chat, no stream and no online voice;
- the Windows voice, the sound player the other voices use, the Studio's Spout2 picture, screen and window capture and per-program sound are Windows-only.

Mac and Linux have only been tried without a screen. To look around: install Python 3.11 or newer, with tkinter, from your system's usual source, then run `python3 run_tests.py` and `python3 start_posthawk.py` from the PostHawk folder.

## What the plugins that come with PostHawk need

| Plugin | Needs |
|---|---|
| Placeholder brain | Nothing. |
| Word filter | Nothing. |
| Practice chat | Nothing. |
| Windows built-in voice | Windows 10 or 11. It uses the speech engine that comes with Windows, so nothing is downloaded. |
| VTube Studio avatar | VTube Studio (below), running on the same computer. |
| Local AI brain (llama.cpp) | The AI Python with llama-cpp-python, a `.gguf` model such as Gemma 3 12B or Mistral Nemo 12B, and an NVIDIA graphics card. See "The local AI brain and the Kokoro voice" below. |
| Kokoro voice (local) | Windows, the AI Python with kokoro-onnx, and the two Kokoro files. Same section below. |
| Edge voice (online) | Windows, the AI Python with edge-tts, FFmpeg, and the funnel open to `speech.platform.bing.com`. Not official. See "The Edge voice" below. |
| Piper voice (local) | Windows, the AI Python with piper-tts, and a Piper voice (two files) in `models\piper`. See "The Piper voice" below. |
| ElevenLabs voice (online) | Windows, an ElevenLabs account with its API key, and the funnel open to `api.elevenlabs.io`. Nothing to install. Uses your ElevenLabs credits. See "The ElevenLabs voice" below. |
| YouTube live chat | A free YouTube API key, and the funnel open to `www.googleapis.com`. Nothing to install. See "YouTube live chat" below. |
| Twitch chat | Only your channel name, and the funnel open to `irc-ws.chat.twitch.tv`. Nothing to install, no account or key. See "Twitch chat" below. |
| Kick chat | Only your channel name, and the funnel open to `ws-us2.pusher.com`, `web.kick.com` and (once) `kick.com`. Nothing to install, no account or key. Not official. See "Kick chat" below. |
| Screen vision (local) | Windows, FFmpeg, the AI Python with llama-cpp-python 0.3.26 or newer and Pillow, and a small vision model with its projector (two .gguf files). See "Screen vision" below. |
| Hearing you (local) | A microphone, the AI Python with faster-whisper, numpy and soundcard (one command), and a speech model folder such as small.en (about half a gigabyte). Runs on the processor; a graphics card is optional. See "Hearing you" below. |
| Studio | Windows, VTube Studio with Spout2 switched on, and the AI Python with numpy, opencv-python-headless, Pillow, SpoutGL and soundcard (one command). For going live: FFmpeg, your stream keys, and the funnel open to each platform's server. See "The Studio" and "Going live" below. |

### VTube Studio
- Needed by:            the VTube Studio avatar plugin
- What it is for:       it draws and animates your Live2D avatar; PostHawk only tells it how to move
- Official source:      its Steam page, https://store.steampowered.com/app/1325860/ , made by DenchiSoft (https://denchisoft.com/)
- How to recognize it:  "VTube Studio" by DenchiSoft, installed through Steam
- License:              VTube Studio's own terms, on its Steam page and DenchiSoft's site. Its plugin API documentation (github.com/DenchiSoft/VTubeStudio) says no permission is needed and there are no fees or royalties for plugins.
- Size and hardware:    see its Steam page
- Where it goes:        installed by Steam. Your model is loaded in VTube Studio as usual. PostHawk does not need the model files.
- How to check:         on PostHawk's Plugins page the plugin says "connected: moving" and your model's name

### Why PostHawk does not draw Live2D models itself
Drawing Live2D models needs Live2D's Cubism SDK. Live2D's license treats an app that lets people load their own models, such as an avatar or VTuber app, as an "Expandable Application". Such an app needs Live2D's review and a signed publication agreement before release, and that includes individuals. Live2D says completely free apps are generally not eligible. PostHawk is free and open (MIT), so it leaves the drawing to VTube Studio, which has its own agreement with Live2D. Sources: live2d.com, "Cubism SDK release license" and "What is an Expandable Application?". Check them yourself before relying on this summary.

### Your avatar files
- Avatar models are artwork with their own license from whoever made or sold them. Read it, especially if it says anything about streaming or AI.
- Keep model files out of the PostHawk release: put them in a folder called `live2davatar` or `avatars`. `.gitignore` keeps both out, and a test fails if a Live2D model file turns up anywhere that would be shared.

## The local AI brain and the Kokoro voice

These two plugins run real AI models on your own computer. None of what they need comes with PostHawk:

1. **The AI Python** (the `ai_python` folder): a separate Python that has the outside packages the models run on.
2. **The models:** the brain's `.gguf` file goes in `models`, and the voice's two Kokoro files go in `models\kokoro`.
3. For the brain, an **NVIDIA graphics card** with enough free memory. Gemma 3 12B needs about 10 GB.

**Why a separate Python?** The packages that run AI models are built for particular Python versions, and PostHawk itself never installs anything into Python. So each model runs as a small helper program inside the AI Python, while PostHawk stays on plain Python. docs/HOW_IT_WORKS.md ("Helper programs") explains more.

**The outer wall and the AI Python.** Once you build the funnel's outer wall (Internet page), PostHawk starts its helper programs with its own copy of the AI Python's program file, kept in the `outer_wall` folder, and Windows' firewall blocks that copy from the internet. The AI Python itself is not changed, so installing packages with `ai_python\Scripts\python -m pip install ...` works as before. After you update the Python that the AI Python is built on, build the wall again. docs/NETWORK_FUNNEL.md, "The outer wall", explains.

### The one-click way: Install AI Python.bat

Close PostHawk, then double-click **Install AI Python.bat** in the PostHawk folder. It:
1. Looks for Python 3.12 (the version the AI packages are published for). If there is none, it offers to download the official installer from python.org (3.12.10, the last 3.12 with a Windows installer), checks the file against the SHA-256 sum python.org publishes for it, and installs it for your Windows user only. No Windows permission prompt is needed.
2. Makes the `ai_python` folder and installs every package the plugins that come with PostHawk use, at the versions tested on the PostHawk test PC: llama-cpp-python 0.3.36 (the graphics card build if it finds an NVIDIA card, otherwise the processor build), NVIDIA's runtime (with an NVIDIA card), kokoro-onnx, numpy, OpenCV, Pillow, SpoutGL, soundcard and faster-whisper. About 1.5 GB with an NVIDIA card, about 600 MB without.
3. If you already have an `ai_python` folder, it never replaces, moves or deletes it: it lists what is there, installs only what is missing, and leaves every package that is there as it is. If that folder is built on another Python than 3.12, it changes nothing and says so.
4. Runs each AI plugin's own check and says in plain words what works.

It asks before downloading anything, and writes what happened to `logs\install_ai_python.log`. The downloads come from python.org, pypi.org and llama-cpp-python's own page (abetlen.github.io). This is a setup step you choose to run, outside PostHawk: PostHawk itself never downloads anything.

The models are not part of it: the entries below say where to get each one. Afterwards, if you use the funnel's outer wall, press **Build the outer wall** on the Internet page (with the show off).

### The quick way: bring them in from another app

If another AI app on this computer already runs these models, it has the model files and a Python environment with llama-cpp-python and kokoro-onnx. In that case:
1. Double-click **Bring in AI files.bat**.
2. Drag that app's folder into the window and press Enter.

It shows what it found and how much space the copies need, and asks before copying. Afterwards it checks that the copied AI Python works. Nothing in the other app's folder is changed.

The copied AI Python still uses the Python installation it was built on (its `pyvenv.cfg` file says which one). Keep that Python installed.

To add or update a package in the copied AI Python later, use `ai_python\Scripts\python -m pip install ...`. Do not run `ai_python\Scripts\pip.exe` directly: in a copy, that file still points at the original app's Python.

### By hand: install them yourself

This is what Install AI Python.bat does, as commands, for anyone who prefers to type them.


1. Open a Command Prompt in the PostHawk folder and run these lines one at a time. They download from the official package index (pypi.org) and from llama-cpp-python's own download page. This is a setup step you choose to run: PostHawk itself never downloads anything.

```
py -3.12 -m venv ai_python
ai_python\Scripts\python -m pip install --upgrade pip
ai_python\Scripts\python -m pip install llama-cpp-python --only-binary=llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu124
ai_python\Scripts\python -m pip install "nvidia-cuda-runtime-cu12==12.4.*" "nvidia-cublas-cu12==12.4.*" kokoro-onnx
```

2. Put the model files in place (the entries below).
3. Check that both work:

```
ai_python\Scripts\python plugins\llama_brain\llama_worker.py --check
ai_python\Scripts\python plugins\kokoro_voice\kokoro_worker.py --check
```

Each prints one line:
- `"ok": true` means it works.
- For the brain, `"gpu": true` means it can use the graphics card.

Python 3.12 is a safe choice because these packages are published for it. The commands follow the setup of the AI Python on the PostHawk test PC (Windows, Python 3.12, an NVIDIA Quadro P6000). If the ready-made llama-cpp-python has no graphics card support for your card, its own documentation explains how to build it yourself.

### llama-cpp-python (`llama_cpp`)
- Needed by:            the Local AI brain plugin (its helper program, `llama_worker.py`)
- What it is for:       runs a `.gguf` language model, on the graphics card when it can
- Official source:      https://github.com/abetlen/llama-cpp-python , installed with pip. The graphics card (CUDA 12.4) versions come from its own page, https://abetlen.github.io/llama-cpp-python/whl/cu124
- How to recognize it:  the package `llama-cpp-python`. Version 0.3.36 was tested. `llama_worker.py --check` shows the version and whether it can use the graphics card.
- License:              MIT
- Size and hardware:    a few hundred MB with graphics card support; an NVIDIA graphics card
- Where it goes:        inside the AI Python (`ai_python`)
- How to check:         the `--check` line above. On the Plugins page the brain says which model is on which card.

### NVIDIA CUDA runtime (`nvidia-cuda-runtime-cu12`, `nvidia-cublas-cu12`)
- Needed by:            the graphics card version of llama-cpp-python, on Windows
- What it is for:       NVIDIA's own runtime files, which the graphics card version needs
- Official source:      NVIDIA's packages on pypi.org (installed by the commands above)
- How to recognize it:  published by NVIDIA; version 12.4 was tested
- License:              NVIDIA's own license, shown on those package pages
- Size and hardware:    several hundred MB
- Where it goes:        inside the AI Python
- How to check:         the brain's `--check` loads without a "DLL" error

### kokoro-onnx (`kokoro_onnx`) and the packages it uses
- Needed by:            the Kokoro voice plugin (its helper program, `kokoro_worker.py`)
- What it is for:       runs the Kokoro voice model
- Official source:      https://github.com/thewh1teagle/kokoro-onnx , installed with pip
- How to recognize it:  the package `kokoro-onnx`; version 0.6.1 was tested
- License:              MIT. It installs other packages with their own licenses:
  - onnxruntime (MIT);
  - numpy (BSD);
  - phonemizer (GPL-3.0 or later);
  - espeakng-loader, which brings the espeak-ng pronunciation engine (GPL).

  These live only in your own AI Python. PostHawk's MIT code talks to them from a separate program and never includes them. If you ever share an AI Python with others, the GPL's conditions apply to that sharing.
- Size and hardware:    roughly 100 MB with those packages; it runs on the processor
- Where it goes:        inside the AI Python
- How to check:         `kokoro_worker.py --check`

### Gemma 3 12B (the brain's model)
- Needed by:            the Local AI brain plugin. It can run other `.gguf` chat models too; this is the tested one.
- What it is for:       writes the replies
- Official source:      Google publishes its Gemma models on its Hugging Face page, https://huggingface.co/google , and on Kaggle. The plugin needs the `.gguf` format. Google publishes some Gemma 3 models in that format itself, and community members convert others. A community conversion is someone else's file and may add its own terms.
- How to recognize it:  the tested file is `google_gemma-3-12b-it-Q4_K_M.gguf`, 7,300,575,264 bytes. "it" means the instruction-tuned version, the one that chats. "Q4_K_M" says how strongly it is compressed.
- License:              the Gemma Terms of Use, https://ai.google.dev/gemma/terms , together with Google's Gemma Prohibited Use Policy. (Looked up again 2026-11-30: that page says it was last changed on 2026-04-01, and that the newer Gemma 4 models have a license of their own. Gemma 3 stays under these terms.)
  - The terms say Google claims no rights in what you generate with it.
  - Anyone who shares the model file must pass these terms on with it. PostHawk never ships it.
  - The terms also count giving people remote access to the model as sharing it. Viewers talking to it through chat may count. A line in your stream description, such as "AI powered by Gemma, provided under the Gemma Terms of Use", is a simple precaution.
  - This is a plain summary, not legal advice: read the terms yourself.
- Size and hardware:    a 6.8 GB file and about 10 GB of free graphics memory. The test PC measured 10.7 GB with a model memory of 8,192 tokens; PostHawk's default of 4,096 needs a little less.
- Where it goes:        the `models` folder in PostHawk. With several `.gguf` files there, the brain uses the biggest, unless its "Model file" setting names one.
- How to check:         the Plugins page shows the model's name and the graphics card it is on

### Mistral Nemo 12B (another tested brain model)
- Needed by:            the Local AI brain plugin, instead of Gemma 3 12B (use one or the other)
- What it is for:       writes the replies. Tested on the test PC overnight (2026-11-17) and on a 12-hour stream on all three platforms (2026-11-18).
- Official source:      Mistral AI's model page, https://huggingface.co/mistralai/Mistral-Nemo-Instruct-2407 . The tested `.gguf` file is a community conversion of it: https://huggingface.co/bartowski/Mistral-Nemo-Instruct-2407-GGUF . Check the file's SHA256 against that page after downloading (in PowerShell: `Get-FileHash <file>`).
- How to recognize it:  the tested file is `Mistral-Nemo-Instruct-2407-Q4_K_M.gguf`. Use the plain Instruct model: "abliterated" versions have their safety training taken out, which a stream with a live chat should not have.
- License:              Apache 2.0, as Mistral AI's model page says. This is a plain summary, not legal advice: read it yourself.
- Size and hardware:    a file of about 7.5 GB and about the same graphics card memory as Gemma 3 12B. Tested on a Quadro P6000.
- Settings that worked: "Liveliness" 0.3 in the brain's Settings for answers; for its own talk, keep "Liveliness when talking on its own" around 0.8 (at 0.3 it fell into the same openings, "As I watch the tavern's patrons...", for hours on stream #4). Nemo sometimes starts a reply with a speaker label ("Hana:") or quote marks; PostHawk takes those away (step 49), and its own talk never opens with "Oh, <name>!".
- Where it goes:        the `models` folder in PostHawk; with several `.gguf` files there, set the brain's "Model file" setting to the one you want.
- How to check:         the Plugins page shows the model's name and the graphics card it is on

### Kokoro-82M voice files
- Needed by:            the Kokoro voice plugin
- What it is for:       the voice model (`kokoro-v1.0.onnx`) and the voices to choose from (`voices-v1.0.bin`)
- Official source:      kokoro-onnx's releases page, https://github.com/thewh1teagle/kokoro-onnx/releases ("model-files-v1.1"), made from the Kokoro-82M model by hexgrad, https://huggingface.co/hexgrad/Kokoro-82M
- How to recognize it:  as tested, `kokoro-v1.0.onnx` is 325,505,369 bytes and `voices-v1.0.bin` is 28,214,398 bytes
- License:              Apache 2.0. Its author says it is already used in commercial products and welcomes real use.
- Size and hardware:    about 350 MB; it runs on the processor, so no graphics card is needed
- Where it goes:        `models\kokoro` in PostHawk
- How to check:         the Plugins page shows "ready:" and your voice

## YouTube live chat

The "YouTube live chat" plugin reads your stream's chat, Super Chats, Super Stickers, gifts and memberships with YouTube's own official way in, the YouTube Data API v3. It only reads: it never posts, deletes or changes anything. Nothing needs installing. It needs an **API key**, which Google gives for free.

An API key is not your Google password. It names your project when PostHawk asks YouTube for public things, such as the chat of a public stream. Google's documentation: "Use an API key for requests that only retrieve public data, such as public live chat messages." Still, treat it like a password: never show it on stream and never share it.

### Make your key (once, about 10 minutes)

Google renames its buttons now and then. If one is not where this says, look for the same words nearby.

1. Open the Google Cloud Console, https://console.cloud.google.com/, and sign in with your Google account.
2. **Make a project.** Click the project picker at the top, then "New project". Any name works, for example "PostHawk".
3. **Switch the API on.** Go to "APIs & Services", then "Library". Search for **YouTube Data API v3**, open it and press **Enable**.
4. **Make the key.** Go to "APIs & Services", then "Credentials". Press "Create credentials", then "API key", and copy the key.
5. **Restrict the key (recommended).** Edit the key:
   - under "API restrictions", choose "Restrict key" and tick only **YouTube Data API v3**;
   - leave "Application restrictions" on **None**: the other choices are for websites and phone apps, and would block PostHawk.
   - Save. A new key or a change can take a few minutes to start working.
6. **In PostHawk:** Plugins page, under Broadcast, YouTube: the Settings of "YouTube live chat". Paste the key into "YouTube API key".
   It is kept in `data/secrets.json`, never in `settings.json`, and never written to the log.
   **Then switch the plugin on** with its switch on the Plugins page (YouTube's Chat). It is off until you do, and while it is off nothing is read, even with the key and link filled in.
7. **Internet page:** under YouTube, switch on YouTube live chat (`www.googleapis.com`). Open the funnel when you go live.

### Every stream

- **Paste the stream's link** into "Live link (paste it for each stream)" each time you go live: this is the way that works reliably (seen on 2026-11-15: going live from PostHawk, YouTube chat was read once the link was pasted). Copy it from YouTube Studio (your stream, Share) or from the address bar of the stream's page. Any of these works:
  - `youtube.com/live/...`
  - `youtube.com/watch?v=...`
  - `youtu.be/...`
  - the Studio page `studio.youtube.com/video/.../livestreaming`

  Finding the chat this way costs 1 unit. Paste the new link for each stream.
- **Or, not recommended:** leave the live link empty and put your @handle (or your channel's link) in "Or your channel". PostHawk then looks for your live stream every 3 minutes. Each look costs 100 units, so it stops after 20 looks a day, and a new stream can take a long time to show up there, or not at all. If chat is not read, paste the link.
- **The stream must be Public or Unlisted.** A key only reads public things, so a Private stream's chat cannot be read. For a test, Unlisted is fine.
- Your own messages are left out, so the AI does not answer you. "Also answer my own chat messages" changes that.

### How long the free daily units last

From Google's documentation (checked 2026-11-14):
- each project gets 10,000 units a day;
- "Daily quotas reset at midnight Pacific Time (PT)";
- every request costs units, even one that is refused.

Reading the chat costs 5 units each time, so (worked out from those numbers):

| Seconds between chat checks | Units an hour | Hours of streaming a day |
|---|---|---|
| 12 (the default) | 1,500 | about 6.5 |
| 20 | 900 | about 11 |
| 30 | 600 | about 16 |

Those hours are the most it can use. Each check asks only for messages newer than the last one, but YouTube counts every check, even "nothing new". So while chat is quiet, checks slow down to at most twice the time and use fewer units ("Check less often while chat is quiet", on by default). They are back to normal as soon as anyone writes.

The plugin's line on the Plugins page shows the units used today and the hours left. It also warns on the Log page at 8,000. When the units run out, the chat stops until midnight Pacific time; PostHawk tries again every hour and carries on by itself. A longer wait between checks means viewers wait a little longer for an answer. Google has a form for asking for more units, but that is rarely needed for one stream.

### What goes over the internet

Everything goes through the funnel, encrypted, to `www.googleapis.com` (port 443) only.
- **Sent:** the key, your stream's video ID or your channel, and the chat's ID.
- **Received:** the chat messages with each viewer's display name, the Super Chat amounts, and the membership details.
- Profile pictures are not downloaded.

## Twitch chat

The "Twitch chat" plugin needs nothing but your channel name.
1. Plugins page, under Broadcast, Twitch: in the Settings of "Twitch chat", type your channel name (or paste your twitch.tv link), and switch its Chat on.
2. Internet page, under Twitch: switch on Twitch chat (`irc-ws.chat.twitch.tv`), and open the funnel when you go live.

**How it reads your chat.** It joins your chat read-only, the way a logged-out visitor watches it, through Twitch's chat server (`irc-ws.chat.twitch.tv`, port 443, encrypted).
- It sends: a made-up visitor name ("justinfan" and a number) and your channel's name. Nothing else, and it never posts.
- It receives: chat messages, cheers, subs, resubs, gifted subs and raids, with each viewer's display name.
- Twitch's chat documentation (checked 2026-11-14) describes this chat server and its messages. It also says to log in with a token, and it recommends Twitch's newer EventSub for new chat bots. The read-only visitor login is not in those docs. It has worked for many years and many chat tools use it, but Twitch could change it. If it ever stops working, the plugin says so in plain words, and a "log in with Twitch" option can be added.

**Good to know:**
- Follows are not part of Twitch's chat, so they do not come in this way.
- A big gift ("gifting 10 subs") arrives from Twitch as 10 single gifts. PostHawk joins them into one thank-you.
- Left out by default: your own messages, commands starting with `!`, and the chat bots Nightbot, StreamElements, Streamlabs, Moobot and Fossabot. The plugin's Settings change that.
- In a shared chat with another channel, that channel's chat comes in too, but its subs and raids do not: those were for them.

## Kick chat

The "Kick chat" plugin needs nothing but your channel name. **It is not official**: see "How it reads your chat" below.
1. Plugins page, under Broadcast, Kick: in the Settings of "Kick chat", type your channel name as in your channel's link (kick.com/yourname), or paste the link, and switch its Chat on.
2. Internet page, under Kick: switch on Kick chat, one switch for its three addresses (`ws-us2.pusher.com`, `kick.com` and `web.kick.com`), and open the funnel when you go live.
3. Press Start the show. When it works, the plugin's line on the Plugins page says "Reading yourname's Kick chat".

**If it asks for your chatroom number.** Kick's chat service knows your chat by a number. PostHawk looks it up on kick.com once, but Kick's website often turns programs away. Then:
1. Open `kick.com/api/v2/channels/yourname` in your web browser, with your own channel name at the end. It shows a page of text. If a "checking your browser" page comes first, wait a moment.
2. Press Ctrl+F and search for `chatroom`. Right after it comes `"id":` and a number, for example `"chatroom":{"id":668`. Copy the number (668 in that example).
3. Plugins page, "Kick chat", Settings: paste the number under "Chatroom number", press Save, and switch the plugin off and on.

The number does not change for your channel, so this is needed once. With the number typed in, `kick.com` is not used at all.

**How it reads your chat.** Kick's official API sends chat only as webhooks: Kick's servers call a public web address, which a computer at home does not have, and it needs a registered app and your Kick login. So the plugin reads the chat the way Kick's own website does: through the chat service Kick uses (`ws-us2.pusher.com`, run by a company called Pusher, port 443, encrypted), read-only, like a logged-out visitor.
- It sends: your channel's name to kick.com (only for the lookup), a made-up visitor ID to web.kick.com (to learn Kick's current chat key, the way Kick's own website does), and the chatroom number and "still there?" checks to the chat service. Nothing else, and it never posts.
- It receives: chat messages, subs, gifted subs and hosts, with each viewer's name.
- What this is based on (checked 2026-11-14): community tools that read Kick chat the same way (the kick-api library for Rust, a community list of Kick's chat events, and a browser script). It is not in Kick's documentation, and Kick can change it without notice. If it stops working, the plugin says so in plain words. The chat service itself follows the Pusher protocol, which Pusher documents.

**Good to know:**
- Kick changes its chat key now and then. It did in October 2026, and the old key stopped working. With `web.kick.com` approved, PostHawk asks Kick for the current key by itself. Without it, PostHawk uses the key it knows, and tells you if that stops working.
- Kicks (Kick's tips) and follows do not come in yet: nothing we could check describes how they arrive this way.
- A gift of 10 subs arrives as one event with 10 names, and is thanked once.
- Left out by default: your own messages, commands starting with `!`, and the chat bot BotRix. The plugin's Settings change that.

## The Edge voice

An online choice for the voice: Microsoft Edge's natural voices (the ones Edge's Read Aloud uses). Each sentence goes to Microsoft's speech service and the spoken sound comes back. It is the one voice that needs the internet, so:
- It speaks only while the funnel is open and **Edge voice (online)** is switched on under **Other** on the Internet page. Its helper program is behind the outer wall like the others; PostHawk gives it a door through the funnel (docs/NETWORK_FUNNEL.md, "Helper programs and the door"), so every connection is approved, logged in `logs/network.log` and cut when you close the funnel.
- It is **not an official Microsoft service** (edge-tts is a community package that talks to Edge's Read Aloud service), so it can stop working, or change, without warning. Keep the Kokoro voice ready as your offline choice.
- What it sends: each sentence the AI says, and the voice name. Microsoft's privacy statement applies to it.
- When the funnel is closed, sentences are skipped (the show goes on silently) and the Log page says why, once.
- **A known quirk: some voices drop many sentences.** With `ru-RU-SvetlanaNeural` saying mostly English (with a few Russian words), about 3 in 10 sentences came back with no sound. It is not the speed of the sentences (just as many fail after a long pause as straight after another one), and the same sentence fails each time it is tried, so it is the sentence and that voice together. It is not every voice made for another language: `uk-UA-PolinaNeural` (Ukrainian) said the same kind of English-with-a-few-Russian-words for a whole 12-hour stream and lost 3 sentences in 2,227 (about 1 in 700); the English voices lose about 2 in 100. So if a voice drops many sentences, try another one: the Log page names each skipped sentence. The ElevenLabs voice below also reads mixed sentences in one voice.

**Setting it up:**
1. Close PostHawk. Open a Command Prompt in the PostHawk folder and run (it downloads from pypi.org; your own setup step, PostHawk itself never downloads anything):
```
ai_python\Scripts\python -m pip install edge-tts
ai_python\Scripts\python plugins\edge_voice\edge_worker.py --check
```
   The second line prints `"ok": true` when edge-tts loads (it does not go online).
2. Start PostHawk. On the Plugins page, switch **off** the Kokoro voice and switch on **Edge voice (online)** (one voice at a time). Its Settings: the voice (for example `en-IE-EmilyNeural`, `en-US-AriaNeural`, `en-GB-SoniaNeural`), speed, pitch, volume, mouth timing, and FFmpeg (the same one as the Studio's).
3. On the Internet page, switch on **Edge voice (online)** under Other, and open the funnel.

### edge-tts (`edge_tts`)
- Needed by:            the Edge voice plugin (its helper program, `edge_worker.py`)
- What it is for:       sends a sentence to Microsoft Edge's online Read Aloud voices and gets the spoken sound back (as MP3; FFmpeg turns it into a WAV file)
- Official source:      https://github.com/rany2/edge-tts , installed with pip (the package `edge-tts` on pypi.org)
- How to recognize it:  the package `edge-tts`; version 7.3.1 was checked against PostHawk (its source, single-source; not yet run on the PC)
- License:              LGPL-3.0. It installs aiohttp and a few small packages, with their own licenses. They live only in your own AI Python; PostHawk's MIT code talks to them from a separate program and never includes them.
- Size and hardware:    a few MB; no graphics card; needs the internet through the funnel
- Where it goes:        inside the AI Python
- How to check:         `edge_worker.py --check`

## The Piper voice

Another voice made on your own computer: Piper. It is quick (a sentence takes a fraction of a second on the processor, so it leaves the graphics cards to the brain and vision), nothing goes online and nothing is counted, so it suits 12-hour streams. Many voices in many languages; each is two small files (about 20 to 120 MB together).

**Setting it up** (both downloads are your own setup steps; PostHawk itself never downloads anything):
1. Close PostHawk. Open a Command Prompt in the PostHawk folder and install Piper into the AI Python (from pypi.org):
```
ai_python\Scripts\python -m pip install piper-tts
```
2. Download a voice into `models\piper` (from Hugging Face). For example `en_US-lessac-medium`:
```
ai_python\Scripts\python -m piper.download_voices en_US-lessac-medium --data-dir models\piper
```
   **Japanese, Chinese and Thai voices** need one of Piper's extras as well (English, German and most others do not). For Japanese: `ai_python\Scripts\python -m pip install "piper-tts[ja]"` (it adds pyopenjtalk-plus, MIT, with its dictionary inside it: nothing more is downloaded later); `[zh]` for Chinese, `[th]` for Thai. Without it, the Plugins page says which one to install.
   To see the voices: run it without a name. To hear them first: the samples page, https://rhasspy.github.io/piper-samples/ . The name says the language, the voice and its quality (`x_low`, `low`, `medium`, `high`); `medium` is a good start.
3. Check it:
```
ai_python\Scripts\python plugins\piper_voice\piper_worker.py --check
```
4. Start PostHawk. On the Plugins page switch **off** the other voice and switch on **Piper voice (local)**. With one voice in `models\piper` it is used; with several, type its name under **Voice**. Some voices hold several speakers (`en_GB-vctk-medium` has over a hundred): type one under **Speaker**. Speed, liveliness, volume, speaker and mouth timing can be changed during a show.

### piper-tts (`piper`) and the packages it uses
- Needed by:            the Piper voice plugin (its helper program, `piper_worker.py`)
- What it is for:       runs Piper voices
- Official source:      https://github.com/OHF-Voice/piper1-gpl (the Open Home Foundation; it carries on from rhasspy/piper), installed with pip
- How to recognize it:  the package `piper-tts`; version 1.8.0 was current when this was written (not yet tested on the PostHawk test PC)
- License:              GPL-3.0 or later. It installs onnxruntime (MIT; the Kokoro voice already has it) and pathvalidate (MIT), and brings the espeak-ng pronunciation engine (GPL). As with Kokoro's GPL parts, these live only in your own AI Python; PostHawk's MIT code talks to them from a separate program and never includes them. If you ever share an AI Python with others, the GPL's conditions apply to that sharing.
- Size and hardware:    about 35 MB on Windows, plus onnxruntime (and about 26 MB more with the Japanese extra); it runs on the processor
- Where it goes:        inside the AI Python
- How to check:         `piper_worker.py --check`

### A Piper voice
- What it is for:       the voice itself: a `.onnx` file and its `.onnx.json` settings file, with the same name
- Official source:      https://huggingface.co/rhasspy/piper-voices (what `piper.download_voices` downloads from)
- License:              each voice has its own, on its page there (its MODEL_CARD): many are free to use, some only for non-commercial use, and some are trained on data with its own terms. Check yours before streaming for money.
- Where it goes:        `models\piper` in PostHawk (never shared)

## The ElevenLabs voice

An online choice for the voice: ElevenLabs' voices, made by ElevenLabs with your own account. Its multilingual models read a sentence that mixes languages (English with a few Russian words, say) in one voice. Nothing to install: PostHawk talks to ElevenLabs itself, through the funnel.
- It speaks only while the funnel is open and **ElevenLabs voice (online)** is switched on under **Other** on the Internet page. Every connection is approved, logged in `logs/network.log` and cut when you close the funnel.
- **It uses your ElevenLabs credits:** about one credit for each character spoken (half with the Flash model, by ElevenLabs' own page). A free account has a small monthly amount; when the credits run out, sentences are skipped and the Log page says so. When the plugin stops, the Log page says how many characters it sent that time.
- What it sends: each sentence the AI says, your API key (in a header, never in an address or a log), the voice and your voice settings, and, with **Smooth between sentences** on, the sentence before and the one after. ElevenLabs' privacy policy and terms apply to it.
- When the funnel is closed, sentences are skipped (the show goes on silently) and the Log page says why, once a minute at most.

**Setting it up:**
1. In ElevenLabs (elevenlabs.io), signed in: your profile, **API Keys**, **Create**. If it offers a choice of what the key may do, Text to Speech is all it needs. Copy the key.
2. In ElevenLabs: **My Voices** (or the Voice Library; add a voice to My Voices first), the voice's menu, **Copy voice ID** (about 20 letters and numbers).
3. Start PostHawk. On the Plugins page, switch **off** the other voice and switch on **ElevenLabs voice (online)** (one voice at a time). Its Settings: paste the API key and the Voice ID, and choose the model:
   - `eleven_flash_v2_5`: quick, 32 languages, half the credits (the first choice).
   - `eleven_multilingual_v2`: steadier, 29 languages.
   - `eleven_v3`: the most expressive, slower to answer.
   - `eleven_v4_turbo` and `eleven_v4`: the newest (quick, and best quality). Not every plan has every model.
   Then stability, likeness to the voice, style, speed, volume and mouth timing. All but the key can be changed during a show; the next sentence uses them.
4. On the Internet page, switch on **ElevenLabs voice (online)** under Other, and open the funnel.

## The Studio

The "Studio" plugin draws your stream's picture from the scenes on the Studio page, with a live preview on the Show and Studio pages. It needs three things:
1. **VTube Studio with Spout2 switched on.** Switch on Spout2 in VTube Studio's settings (a switch under "Spout2 Config"; it is not one of VTube Studio's plugins). VTube Studio then shares its picture as "VTubeStudioSpout". VTube Studio's own guide recommends Spout2 on Windows (its wiki, "Recording/Streaming with OBS").
2. **Four packages in the AI Python.** Close PostHawk, open a Command Prompt in the PostHawk folder, and run this once (it downloads from pypi.org, the official package index). If you already added the first three, run it again anyway: pip only adds what is missing.

   ```
   ai_python\Scripts\python -m pip install opencv-python-headless Pillow SpoutGL soundcard
   ```

   numpy is already in an AI Python that has kokoro-onnx (above). Then check:

   ```
   ai_python\Scripts\python plugins\studio\studio_worker.py --check
   ```

   It prints one line: `"ok": true`, `"spout": true` and `"soundcard": true` mean it is ready. The sound mixer has its own check:

   ```
   ai_python\Scripts\python plugins\studio\sound_worker.py --check
   ```

   It names your microphone and speakers, and says whether Windows' per-program sound "works" here (it needs Windows 11; see "The Studio's sound" below).
3. **The plugin switched on:** Plugins page, under Broadcast, "Studio". Then start the show. The preview appears within a few seconds.

### The Studio's sound

The Studio page's SOUND section is the stream's sound mixer. Each source has an ON/OFF switch, a slider (100 % is as it comes, up to 200 %) and a meter above it (keep the loudest moments out of the red); More shows its other settings.
- **Microphone:** Windows' default microphone, or the one whose name holds what you type under More. More also has a noise gate (it keeps the stream silent while your microphone only hears the room) and a delay.
- **The AI's voice:** with the Kokoro voice, each sentence goes into the stream straight from its sound file, on its own slider. The Windows built-in voice plays through Windows itself, so with it the AI's voice is part of desktop sound.
- **Desktop sound:** everything your speakers or headphones play. When the AI's voice comes in directly, desktop sound leaves PostHawk's own sound out (Windows' per-program sound), so the voice is never in the stream twice. On a Windows without per-program sound, desktop sound is recorded whole, the AI's voice stays inside it, and its own slider says so.
- **A program:** one program's sound only, for example your game, without notifications or a call. Switch it on, then choose its window (PostHawk's own window is not in the list: the AI's voice has its own slider). It works with desktop sound switched off (otherwise the game would be in the stream twice), and needs Windows' per-program sound.
- **Master:** the whole mix. A limiter keeps it from ever clipping.

The sound runs in a helper program of its own (`plugins/studio/sound_worker.py`), so drawing the picture never makes it stutter. Its messages go to `logs/studio_sound_helper.log`. Windows' per-program sound is in Microsoft's documentation from Windows 10 build 20348 on, which means Windows 11 for a home PC (`plugins/studio/loopback.py` uses it through ctypes, part of Python: nothing to install).

**If the preview shows no avatar:** the Studio's line on the Plugins page says why. If it has no line, and the Log page no lines from the Studio, the Studio plugin itself is not switched on (Plugins page, under Broadcast). "Waiting for its picture" means VTube Studio is not sending yet: check that it is running and that Spout2 is on in its settings. If your avatar is upside down, switch on "Turn VTube Studio's picture upside down" in the Studio's Settings.

**Your own background behind the avatar:** VTube Studio sends its own background too, unless it is see-through. Its wiki ("Recording/Streaming with OBS") says to set VTube Studio's background to transparent black when the picture is used this way. The layers under the VTube Studio layer then show through around your avatar.

### OpenCV (`cv2`)
- Needed by:            the Studio plugin (its helper program, `studio_worker.py`)
- What it is for:       fitting and blending the layers of a scene, fast
- Official source:      the package `opencv-python-headless` on pypi.org, installed with pip. "Headless" means it has no windows of its own, which the Studio does not need.
- License:              Apache 2.0 (OpenCV itself). The package's own build scripts are MIT, and its page says the ready-built files carry FFmpeg under the LGPL. It lives only in your own AI Python.
- Where it goes:        inside the AI Python
- How to check:         `studio_worker.py --check`

### Pillow (`PIL`)
- Needed by:            the Studio plugin
- What it is for:       drawing text, captions and the chat, and reading picture files
- Official source:      the package `Pillow` on pypi.org, installed with pip
- License:              MIT-CMU, a permissive license
- Where it goes:        inside the AI Python

### SpoutGL (`SpoutGL`)
- Needed by:            the Studio plugin (`spout_worker.py`)
- What it is for:       receiving VTube Studio's picture over Spout2
- Official source:      the package `SpoutGL` on pypi.org (its code: https://github.com/jlai/Python-SpoutGL), installed with pip. Version 0.1.1 (March 2025) has ready-made Windows versions for Python 3.8 to 3.13.
- License:              BSD. It wraps the Spout SDK, which is free and open too.
- Windows only.

### numpy (`numpy`)
- Needed by:            the Studio plugin and Hearing you (and kokoro-onnx, which installs it)
- Official source:      the package `numpy` on pypi.org
- License:              BSD

### soundcard (`soundcard`)
- Needed by:            the Studio plugin, for going live (`encoder_worker.py`), and Hearing you (`hearing_worker.py`)
- What it is for:       recording your microphone, and what your speakers play ("desktop sound", which Windows calls loopback), for the Studio's sound mixer (`sound_worker.py`), and your microphone for Hearing you
- Official source:      the package `SoundCard` on pypi.org (its code: https://github.com/bastibe/SoundCard), installed with pip. Version 0.4.6 was the newest when this was written; pip also adds `cffi`, which it uses.
- License:              BSD 3-clause
- Where it goes:        inside the AI Python
- How to check:         `studio_worker.py --check` says `"soundcard": true`, and `sound_worker.py --check` names your microphone and speakers

## Going live

The Studio sends your picture and sound to Kick, Twitch and YouTube at once. One encode feeds all of them, and each platform gets its own line through the funnel, so one that drops does not stop the others (it reconnects by itself).
1. **FFmpeg** (below): unzip it into a folder named `ffmpeg` inside PostHawk.
2. **The four packages** of "The Studio" (above), soundcard among them.
3. **Your stream keys:** Plugins page, under Broadcast. Switch on the Stream of each platform you want (Kick, Twitch and/or YouTube), and paste its stream key in the Settings under it. The keys are kept in `data/secrets.json` and are never shown or logged. Never show them on stream, and never send them to anyone: a key lets anyone stream on your channel.
   - Kick: dashboard.kick.com, Channel, then Stream URL and Key.
   - Twitch: Creator Dashboard, Settings, Stream, Primary Stream key. "Twitch test run" sends a bandwidth test that Twitch receives but does not show to anyone: a safe first try.
   - YouTube: YouTube Studio, Create, Go live, Stream. Use an Unlisted stream for a first try.
4. **The Internet page:** build the outer wall once if you have not yet (Build the outer wall, then Yes when Windows asks: see docs/NETWORK_FUNNEL.md), then under each platform you use, switch on its Stream, and open the funnel.
5. **Start the show**, with the Studio switched on, then press **Go live** on the Studio page. The line beside it shows each platform: "connecting", then "live" with its bitrate. **End stream** stops all of them.

What you hear in the stream is what the Studio page's SOUND mixer is set to (see "The Studio's sound" above): your microphone, the AI's voice, desktop sound and one program, each on its own slider. Use headphones, or your microphone hears the speakers too and the stream gets an echo.

**Encoder and bitrate:** the Settings start with "Processor (x264)" at 4000 kbps, the combination seen working on Kick, Twitch and YouTube at once (2026-11-15, on a 12th-generation Intel Core i5). It works on every computer. A graphics card's encoder (NVIDIA, AMD or Intel) takes that work off the processor, but needs a driver new enough for your FFmpeg (see "FFmpeg" below). Your upload speed must carry the bitrate once for every platform: three platforms at 4000 kbps need 12,000 kbps (12 Mbps), and some to spare.

**Servers:** the Settings come with these, and the funnel lists them:
- Kick: `rtmps://fa723fc1b171.global-contribute.live-video.net/app` (the address in Kick's help article "How to stream on KICK.com"; check it against your dashboard's Stream URL).
- Twitch: `rtmps://ingest.global-contribute.live-video.net/app` (Twitch's automatic "Default" server, from Twitch's developer documentation, "Ingest").
- YouTube: `rtmps://a.rtmps.youtube.com/live2` (YouTube's encrypted server; YouTube's documentation, "Delivering Live YouTube Content via RTMPS", requires RTMPS on port 443).
If your platform shows another server, the funnel refuses it until PostHawk lists it: tell whoever helps you with PostHawk.

**If it does not go live:** the line beside Go live says why, in plain words, and so does the Log page. FFmpeg's own messages are in `logs/studio_ffmpeg.log`. "The funnel refused..." means the funnel is closed or that server is not approved on the Internet page. If a graphics card's encoder cannot start, go back to "Processor (x264)" as the Encoder in the Settings.

### FFmpeg
- Needed by:            the Studio plugin, for going live and for "Screen or window" layers
- What it is for:       encoding (it turns the pictures and sound into H.264 and AAC), and capturing screens and windows. It only talks to PostHawk, on this computer; PostHawk sends the stream out through the funnel.
- Official source:      ffmpeg.org, "Download", which points Windows users to ready-made builds. One of them is gyan.dev's "release essentials" build (`ffmpeg-release-essentials.zip`; version 9.0.2 in September 2026). gyan.dev lists NVENC, AMF and Quick Sync (libvpl) support and libx264 in it.
- License:              GPLv3 (gyan.dev: "All builds are 64-bit, static and licensed as GPLv3"). PostHawk does not include FFmpeg and only runs it as a separate program.
- Where it goes:        unzip it into a folder named `ffmpeg` inside PostHawk. PostHawk finds `ffmpeg\...\bin\ffmpeg.exe` inside it by itself. It can live elsewhere: put its full path in the Studio's "FFmpeg" setting.
- How to check:         open the folder's `bin` and run `ffmpeg.exe -version` in a Command Prompt.
- The outer wall:       once you build the funnel's outer wall, Windows' firewall blocks this FFmpeg from the internet (it needs none). If FFmpeg is outside the PostHawk folder and other programs of yours use it, they are blocked too; the Internet page says so. Keeping it in PostHawk's `ffmpeg` folder avoids that.
- Screen and window capture: FFmpeg builds that have "gfxcapture" use Windows Graphics Capture (Windows 10 version 1903 or newer), which also captures windows drawn by the graphics card, like browsers and games. `ffmpeg.exe -hide_banner -filters` lists it if your build has it. Otherwise PostHawk uses "gdigrab", which every Windows build has; with it, such windows may come out black. FFmpeg's documentation describes both.
  - Without gfxcapture (for example FFmpeg 7.1, kept only for NVENC), capture falls back to the older way, gdigrab, which cannot see what the graphics card draws: a video player's picture (VLC, say), a browser playing video and many games show up blank. The line under the Studio's preview says so. So keep a FFmpeg with gfxcapture (9.0.2 is the tested one) as the Studio's "FFmpeg (folder or file)", and put an older one only under "FFmpeg for NVENC".
- NVIDIA graphics cards: each FFmpeg needs a recent enough NVIDIA driver for its NVIDIA encoder. FFmpeg 9 needs driver 610 or newer (its own message: "The minimum required Nvidia driver for nvenc is 610.00 or newer"). If your driver is older, and it may have to be: NVIDIA's newest drivers no longer cover older cards such as the Quadro P-series (*inferred from NVIDIA's announcement that its 580 drivers are the last for those cards; check for your card*), or choose "Processor (x264)" as the Encoder. The line beside Go live says so when it happens.
- **NVENC with an older driver (an FFmpeg only for encoding):** keep your FFmpeg 9 for everything else (its screen capture is the better one) and add an older FFmpeg just for NVENC:
  1. gyan.dev's builds page lists only the two newest releases. Older ones are in its complete archive (linked there as "mirror"), which is the release list of `GyanD/codexffmpeg` on github.com: open the release **7.1.1** ("Release ffmpeg 7.1.1 builds") and, under Assets, download `ffmpeg-7.1.1-essentials_build.zip`. Seen working with NVIDIA driver 580 on the test PC (2026-11-16).
  2. Unzip it next to the other one, inside PostHawk's `ffmpeg` folder.
  3. Studio's Settings: **Encoder** = "NVIDIA (NVENC)"; **FFmpeg for NVENC** = that folder (for example `ffmpeg\ffmpeg-7.1.1-essentials_build`); **Graphics card for NVENC** = part of the card's name (for example `3060`) or FFmpeg's number for it. PostHawk asks FFmpeg for its list of cards and uses that one. FFmpeg numbers the cards its own way, which can differ from Windows and from the AI brain (on the test PC FFmpeg calls the RTX 3060 #0 and the Quadro P6000 #1, while the brain calls the P6000 card 0): the line beside Go live shows FFmpeg's list.
  4. Go live: the line beside it says which card encodes, for example "NVENC on Quadro P6000 (#1)". Task Manager's "Video Encode" graph for that card shows it working.
  The FFmpeg for NVENC is blocked by the funnel's outer wall too: press Build the outer wall again after setting it, with the show off.
  - **If the platform never shows the stream** (YouTube rated the connection "Excellent" but stayed on "Preparing stream"), try the other card. On the test PC the Quadro P6000 (a Pascal card) encoded without an error, yet YouTube never played it; the RTX 3060 worked at once. Why is not known, and it is not being looked into: one card that works is enough.

## Screen vision

The "Screen vision (local)" plugin lets the AI see a screen or a window. It needs:
1. **FFmpeg**, as for the Studio ("FFmpeg" above). It takes the pictures.
2. **llama-cpp-python 0.3.26 or newer** in the AI Python, the version that reads pictures with any model llama.cpp can see with (its `MTMDChatHandler`). The test PC has 0.3.36. To check yours, run the `--check` line below. **Pillow** too, which the Studio's command above adds: with it, only a changed picture is described.
3. **A vision model and its projector**: two .gguf files, the model and the "mmproj" (projector) file made for it. Make a folder named `vision` inside `models` and put both there. PostHawk takes the .gguf with "mmproj" in its name as the projector, and the other as the model.
   - **Suggested: Gemma 3 4B**, from the `ggml-org/gemma-3-4b-it-GGUF` page on huggingface.co (one of the ready-made models in llama.cpp's own documentation, "Multimodal"): a Q4_K_M model file of about 2.5 GB and the mmproj file from the same page. It is the same family and license as the Gemma 3 12B brain (Google's Gemma Terms of Use). With both, it needs about 3.5 GB of graphics card memory.
   - **Smaller:** `ggml-org/SmolVLM-500M-Instruct-GGUF` (from the same documentation), about 1 GB in all, describes less well.
   - Any model whose page offers an mmproj file for llama.cpp should work. Check each model's license on its page before using it.
4. **Its Settings** (Plugins page, "Screen vision (local)"): what it looks at (a screen by its number, or a window by a part of its title), how often (10 seconds at first), and the **graphics card**. With two NVIDIA cards, put vision on the card the brain does not use; on the test PC the brain is on card 0 (the Quadro P6000) and vision can go on card 1 (the RTX 3060).
5. **Help it read the picture** (same Settings; used from the next look, even during a show): "What it is looking at" takes a sentence like "I'm playing Wuthering Waves, an open-world action game; my character is Rover" (it trusts this for names: no model knows every game by sight); "Tell it the window's title" (on at first) gives it the title of the window it looks at, or of the window you are using on that screen (never PostHawk's own); "Earlier looks it remembers" (2 at first) shows it its last notes, so it follows what is going on.
6. **A stronger model for games** (an option, not yet tried with PostHawk): Qwen3-VL-8B-Instruct, as GGUF from Qwen's own Hugging Face page (Qwen3VL-8B-Instruct-Q4_K_M.gguf, 5.03 GB, with mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf, 752 MB: *verified* on that page, 2026-11-21). Take the "Instruct", not the "Thinking" one (that writes out its reasoning first). That llama-cpp-python's picture reader (0.3.26 and newer) runs it is *inferred*: its changelog names Qwen2.5-VL, not Qwen3-VL. It needs about 2 to 3 GB more graphics card memory than Gemma 3 4B: watch the card that also encodes the stream.

Check it (in a Command Prompt in the PostHawk folder):

```
ai_python\Scripts\python plugins\screen_vision\vision_worker.py --check
```

`"ok": true` and `"pictures": true` mean llama-cpp-python can read pictures; `"pillow": true` that Pillow is there. If "pictures" is false, update llama-cpp-python the same way it was installed (the brain's section above), with a version of 0.3.26 or newer.

## Hearing you

The "Hearing you (local)" plugin lets the AI hear what you say on your microphone and answer you. Your words are turned into text on this computer by a speech model; nothing is sent anywhere. You are answered after donations, subs, gifted subs and raids, and before regular chat.

It needs three things:
1. **Three packages in the AI Python**, with one command (in a Command Prompt in the PostHawk folder, with PostHawk closed):

   ```
   ai_python\Scripts\python -m pip install faster-whisper soundcard
   ```

   soundcard and numpy may already be there from the Studio; pip skips what is there.
2. **A speech model.** Make a folder `whisper` inside `models`, and inside it a folder `small.en`. Put the model's files there (`model.bin`, `config.json`, `tokenizer.json` and `vocabulary.txt`).
   - **Suggested: small.en**, from the `Systran/faster-whisper-small.en` page on huggingface.co ("Files and versions"). English only, about half a gigabyte, MIT license. On the processor it usually turns a sentence into text in about a second (*not yet measured on the test PC*).
   - **Quicker, a little less accurate:** `Systran/faster-whisper-base.en`, in `models\whisper\base.en`.
   - **Other languages:** a model without `.en` (for example `Systran/faster-whisper-small`), and the plugin's "Language" setting set to your language's code, or left empty.
   - **Or let faster-whisper download it once**, with this command in the PostHawk folder (it uses the internet, outside PostHawk):

     ```
     ai_python\Scripts\python -c "from faster_whisper.utils import download_model; download_model('small.en', output_dir=r'models\whisper\small.en')"
     ```
3. **Its Settings** (Plugins page, "Hearing you (local)"):
   - **It answers:** "When you say its name" (the name on the Character page; add other spellings under "Other names it answers to", such as Hannah or Hanna), and then for 20 seconds after it answers you without the name; or "Everything you say"; or "While you hold a key" (push-to-talk, for example F8 or Mouse 4, which works while a game has the focus).
   - **Don't listen while the AI talks** (on at first): without headphones, your microphone hears the AI's voice from your speakers, and it would take that for you. With headphones you can switch it off and talk over it.
   - **Runs on:** the processor (enough for small.en), or a graphics card.

Check it (in a Command Prompt in the PostHawk folder):

```
ai_python\Scripts\python plugins\creator_mic\hearing_worker.py --check
```

`"ok": true` means the three packages are there, and "microphone" names Windows' default microphone.

### faster-whisper (`faster_whisper`)
- Needed by:            Hearing you (`hearing_worker.py`)
- What it is for:       turning what you say into words, on this computer
- Official source:      the package `faster-whisper` on pypi.org (its code: https://github.com/SYSTRAN/faster-whisper). Version 1.2.1 was the newest when this was written. pip also adds what it uses: `ctranslate2` (the engine that runs the model, MIT), `tokenizers` and `huggingface_hub` (Apache 2.0), `av` (PyAV, which reads sound files; PostHawk hands it sound directly) and `onnxruntime` (already there for Kokoro), which runs the small Silero model faster-whisper uses to leave out parts without speech.
- License:              MIT
- Where it goes:        inside the AI Python
- How to check:         `hearing_worker.py --check` says `"faster_whisper"` with a version number
- On a graphics card:   faster-whisper's own page says the newest `ctranslate2` needs NVIDIA's cuBLAS for CUDA 12 and **cuDNN 9 for CUDA 12**. The AI Python has cuBLAS already (`nvidia-cublas-cu12`, for the brain); cuDNN can be added the same way: `ai_python\Scripts\python -m pip install "nvidia-cudnn-cu12==9.*"` (*the pip way is what faster-whisper's page shows for Linux; that it works the same way on Windows is inferred*). If it does not, choose the processor: it is enough for small.en.

## For plugins added later

Every plugin says what it needs on the Plugins page ("Needs:"). When a plugin needs something from outside, an AI model, a voice, a package or a program, add an entry here using this template so anyone can assemble it safely:

```
### <Name of the thing>
- Needed by:            <which plugin>
- What it is for:       <one sentence, plain words>
- Official source:      <the maker's own site or official page, not a mirror>
- How to recognize it:  <exact file name, size, version, publisher or signature, checksum if the maker publishes one>
- License:              <its license, and anything it does not allow>
- Size and hardware:    <download size; memory or graphics card needed>
- Where it goes:        <the folder it must be put in>
- How to check:         <what the plugin shows on the Plugins page when it is found>
```

Rules for these entries:
- Link only the maker's own official source.
- Never put the downloaded thing in the PostHawk release itself: the release holds only PostHawk's own code.
- Downloads happen in a separate setup step the person chooses to run, never while the show is running (see docs/NETWORK_FUNNEL.md).

## What the release contains, and what it does not

**Contains:** PostHawk's own code (the `posthawk` folder), the demo plugins, the tests, these guides, and the MIT `LICENSE`.

**Does not contain:** Python, AI models, voices, or any other software. Nor does it contain your `data` folder (settings, your character, stream keys) or your `logs` folder.
- `.gitignore` keeps all of these out, and also your `models` and `ai_python` folders.
- A test fails if a model file (`.gguf`, `.onnx` and the like) is anywhere that would be shared.
