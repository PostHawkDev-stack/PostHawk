# PostHawk

PostHawk is the base for an AI "just chatting" streamer that runs on your own computer.

It is the glue. It collects messages from your live chat, decides who is answered first
(donations, subs, gifted subs and raids go before regular chat), hands each message to an AI
"brain" and passes the reply to a voice. Each of those parts is a **plugin** that you slot in,
so you can swap the AI model, the voice or the chat connection without touching the base.

It is built to work **offline**. The only way anything in PostHawk can reach the internet is
through one door that you control, called the **funnel**, and everything that goes through it is logged.
On Windows, an **outer wall** in Windows' own firewall keeps every other program PostHawk starts off the
internet, and the funnel opens only while that wall is up.

**Status: version 0.1.0, the base.** It runs a complete rehearsal show. It can move your avatar in
VTube Studio, write replies with a local AI model (for example Gemma 3 12B) on your graphics card, and speak
them with the local Kokoro voice. It reads your YouTube, Twitch and Kick chat. You give the AI its own character (on the
Character page, or import a character card) and a topic for the day, which it talks about when chat is quiet.
A Studio is built in, to stand in for OBS: scenes made of layers (VTube Studio over Spout2, PNGtubers, KaliburOfKuda
avatars from its own program, over Spout2 (docs/KALIBUROFKUDA.md), pictures, colours, text,
captions, the chat), a live preview, an editor for them, screen and window capture as layers, a sound mixer (your
microphone, the AI's voice, desktop sound and one program, your game say, each with its own slider and meter), and Go
live: one stream sent to Kick, Twitch and YouTube at once through the funnel. With vision on, a small local model tells
the AI what is on a screen or a window, so it can talk about it. With hearing on, the AI hears you on your microphone
(turned into words on your computer) and answers you, after donations, subs and raids and before regular chat.

## See it running

These are recordings of live streams made with PostHawk while it was being built. They show the AI talking on
its own when chat is quiet, answering chat, and the avatar's mouth following the voice as it speaks. Each was
made with the build of its day, so some of what you see is older than this version.

1. https://www.youtube.com/watch?v=-z3aaGTv5TE
2. https://www.youtube.com/watch?v=OX41uDP20q8
3. https://www.youtube.com/watch?v=iPPaM78zTFk
4. https://www.youtube.com/watch?v=RI7daqhBhdE
5. https://www.youtube.com/watch?v=W1uLtsgiQfs

## Start it (Windows)

**Setting it up from nothing?** INSTALL.md walks through every part, from Python to going live.

1. You need Python 3.11 or newer, which is free. Not sure if you have it? Just try step 2: it tells you if
   Python is missing. docs/ASSEMBLY_GUIDE.md explains where to get it and how to recognize the real installer.
2. Double-click **Start PostHawk.bat**. PostHawk opens with a five-second intro (a click or any key skips it, and
   Settings has a switch for it). If you like, double-click **Make a desktop shortcut.bat** once: it puts a
   PostHawk shortcut with PostHawk's icon on your desktop.
3. Press **Start the show**, then try the **Rehearse** buttons at the bottom of the window
   (Chat, Donation $5, Sub, Gift x5, Raid).

To check that everything works on your computer, double-click **Run the tests.bat**.

On a Mac or Linux, run `python3 start_posthawk.py` and `python3 run_tests.py` from this folder. PostHawk is made
for Windows: away from it the internet funnel stays closed, so it works offline only there (docs/NETWORK_FUNNEL.md).

## What you see

The window has a black background and white text. You can change the text size on the Settings page.

| Page | What it is for |
|---|---|
| **Show** | Start, pause or end the show. Write today's topic. See what is up next, what is being said, and everything that came in, with a small preview of the stream. Rehearse with pretend messages. |
| **Studio** | Your stream's scenes (Starting soon, Live, Be right back, Ending), a live preview, and the editor: press a scene to show it, add pictures, colours, text, VTube Studio, PNGtubers, captions or chat, and drag them on the preview to move or resize them; a "Screen or window" layer shows a screen or an open window. **Go live** and **End stream**, with each platform's state. |
| **Character** | Who your AI is: name, personality, how they talk, what they never say, example lines. Fill it in, or import a character card (.png or .json). |
| **Plugins** | What is plugged into each slot (brain, voice, chat, hearing, vision, filters, broadcast, extras). Switch plugins on and off and change their settings. |
| **Internet** | The funnel: open or close it, build its outer wall in Windows' firewall, approve where each plugin may go, see open connections, run the leak test, read the network log. |
| **Settings** | Text size and the rules of the show: what counts as priority, interrupting, reading aloud, talking on its own, chat limits, safety delay. |
| **Log** | A plain-language diary of what happened. |
| **Help** | The quick start guide. |

The red **STOP EVERYTHING** button at the top right is always there. It silences PostHawk, ends the
show, unloads every plugin and closes the internet funnel.

## What is in the folder

| Item | What it is |
|---|---|
| `Start PostHawk.bat` | Double-click to open PostHawk (Windows). |
| `Run the tests.bat` | Double-click to check that PostHawk works on this computer. |
| `Run the tests in a loop.bat` | Runs the checks again and again until you press Ctrl+C, and keeps the report of every run that was not clean (`logs\test_loop`). For a fault that only shows now and then. |
| `Make a desktop shortcut.bat` | Puts a "PostHawk" shortcut with PostHawk's icon on your desktop (Windows). |
| `assets/` | PostHawk's icon (the ouroboros), for the window, the taskbar and the shortcut, and its intro (`intro.zip`: 120 pictures of the ouroboros turning in flames, which the window shows 24 a second). |
| `Make release zip.bat` | Packs only what may be shared into a zip beside the PostHawk folder; makes none if a stream key or a personal folder path would go in. |
| `Install AI Python.bat` | Sets up the AI Python the AI plugins run in: Python 3.12 if needed and every package, from python.org and pypi.org, asking first. An existing one only gets what is missing (docs/ASSEMBLY_GUIDE.md). |
| `Bring in AI files.bat` | Copies an AI model, the Kokoro voice files and an AI Python from another app's folder (docs/ASSEMBLY_GUIDE.md). |
| `start_posthawk.py`, `run_tests.py` | What the first two .bat files run. |
| `tools/` | What "Bring in AI files.bat" runs, and the part of the outer wall that asks Windows' permission (`outer_wall.py`). |
| `posthawk/` | The core: the base itself. Only our own code, on top of Python's standard library. |
| `plugins/` | Plugins, one folder each. Sixteen come with PostHawk. |
| `docs/` | The guides (below). |
| `tests/` | Automatic checks. |
| `data/` | Created on first start: your settings, private values (like stream keys), your AI's character and today's topic. |
| `logs/` | Created on first start: what happened, the network log, and problem details. |
| `live2davatar/`, `avatars/` | Optional: your own avatar files (for example a paid Live2D model). Never shared. |
| `models/` | Your AI models: the brain's `.gguf` file, and the Kokoro voice files in `models/kokoro`. Never shared. |
| `ai_python/` | The separate Python that runs the AI models (llama-cpp-python, kokoro-onnx). Never shared. |
| `outer_wall/` | Made when you build the funnel's outer wall: PostHawk's own copy of the AI Python's program, the one Windows blocks. Never shared. |

The `data` and `logs` folders are yours. PostHawk never uploads them, and they are left out of the
shared release (see `.gitignore`).

## Guides

- INSTALL.md: installing everything from scratch, part by part, with what you should see after each.
- docs/QUICK_START.md: the first ten minutes. The same text is on the Help page.
- docs/HOW_IT_WORKS.md: how PostHawk works, in plain words, with every setting explained.
- docs/PLUGIN_GUIDE.md: how to make a plugin, with examples for every slot.
- docs/NETWORK_FUNNEL.md: the internet funnel, what it blocks, and what it cannot block.
- docs/ASSEMBLY_GUIDE.md: what to install, where to get it, and how to recognize the real thing.
- docs/KALIBUROFKUDA.md: showing a KaliburOfKuda avatar (its own program, from
  https://github.com/PostHawkDev-stack/KaliburOfKuda2d) on your stream, and moving her with the show.
- docs/BUILD_LOG.md: every step of building PostHawk, and what has been checked and what has not.
- docs/DEV_NOTES.md: the research page. Every problem met while building PostHawk, its cause and its fix, sorted by
  subject, with what is still not explained and what PostHawk does not do.
- PROVENANCE.md: where every file comes from, what PostHawk uses that is someone else's (none of it is in this
  folder), what was read while it was written, and what nobody can prove.

## The plugins that come with it

| Plugin | Slot | On at first? | What it does |
|---|---|---|---|
| Placeholder brain | Brain | yes | Answers with fixed test lines. It is not an AI. |
| Word filter | Safety filters | yes | Holds back words you list and removes web links. The word list starts empty. |
| Practice chat | Chat and events | no | Pretend viewers who chat, donate, subscribe, gift subs and raid. For rehearsing only. |
| Windows built-in voice | Voice | no | Speaks with the voice built into Windows. Robotic, but needs no download and no internet. |
| VTube Studio avatar | Extras | no | Moves your avatar in VTube Studio: the mouth while talking, blinking and a gentle sway while idle, and an expression for donations. VTube Studio draws it. |
| Local AI brain (llama.cpp) | Brain | no | Writes the replies with a `.gguf` language model such as Gemma 3 12B, on your graphics card. Loads at Start, unloads at End. |
| Kokoro voice (local) | Voice | no | A natural voice made on your computer, with voice blends. The avatar's mouth follows its real loudness. |
| Piper voice (local) | Voice | no | A quick natural voice made on your computer by Piper, on the processor. Nothing is counted or sent anywhere, so it suits long streams. Many voices in many languages. The avatar's mouth follows its real loudness. |
| Edge voice (online) | Voice | no | Microsoft Edge's natural voices, online through the funnel (its own switch on the Internet page). Not official; Kokoro stays the offline choice. The avatar's mouth follows it too. |
| ElevenLabs voice (online) | Voice | no | ElevenLabs' voices with your own account and API key, online through the funnel (its own switch on the Internet page). Its multilingual models read a sentence that mixes languages in one voice. Uses your ElevenLabs credits. Nothing to install. The avatar's mouth follows it too. |
| YouTube live chat | Chat and events | no | Reads your YouTube live chat, Super Chats, Super Stickers, gifts and memberships with YouTube's official API and your free API key. It only reads; it never posts. |
| Twitch chat | Chat and events | no | Reads your Twitch chat, subs, gifted subs, raids and cheers, read-only like a logged-out visitor: no account, key or login. It never posts. |
| Kick chat | Chat and events | no | Reads your Kick chat, subs, gifted subs and hosts (Kick's raids), read-only with no account or login. Not official: it reads the chat the way Kick's own website does, which Kick can change. It never posts. |
| Hearing you (local) | Hearing | no | Lets the AI hear you: your microphone, turned into words on your computer by a speech model (faster-whisper). It answers you when you say its name (then for a while without it), to everything, or while you hold a key, after donations, subs and raids and before regular chat. It does not take its own voice from your speakers for yours. Nothing leaves your computer. |
| Screen vision (local) | Vision | no | Lets the AI see a screen or a window: a small vision model on your graphics card describes it when it changes, and the AI answers chat about it and reacts to something new when chat is quiet. Nothing leaves your computer. |
| Studio | Broadcast | no | Draws your stream from the scenes on the Studio page: VTube Studio's picture (over Spout2), PNGtubers that light up as they talk, KaliburOfKuda avatars (from its own program, over Spout2) that talk, think and react with the show, pictures, colours, text, captions and the chat, with a live preview. Its sound mixer gives your microphone, the AI's voice, desktop sound and one program each a slider and a meter. Go live encodes it all with FFmpeg and sends it to Kick, Twitch and YouTube at once, each through the funnel. |

Only the three chat plugins, the Studio's Go live and the two online voices (Edge and ElevenLabs) use the internet, all through the funnel. YouTube live chat goes to `www.googleapis.com`
(YouTube's official API), Twitch chat to `irc-ws.chat.twitch.tv` (Twitch's chat server), and Kick chat to
`ws-us2.pusher.com` (the chat service Kick uses), to `web.kick.com` (to ask for Kick's current chat key) and, once, to
`kick.com` (to look up your chatroom number). The Edge voice (off at first) sends each sentence to
`speech.platform.bing.com` (Microsoft's online voices), the ElevenLabs voice (off at first) sends each sentence
and your API key to `api.elevenlabs.io`, and Go live sends your stream to each platform you chose.
The avatar plugin talks to VTube Studio on this computer only. The AI brain and the Kokoro and Piper voices run their models in
helper programs on this computer, with the same internet guard on.
The models and the AI Python are not included; docs/ASSEMBLY_GUIDE.md says where to get them, with their licenses.

## What has been checked and what has not

**Checked:** 690 automatic checks pass in the build environment (Linux, Python 3.11, 3.12, 3.13 and 3.14). They cover:
- the show rules, plugins, the funnel and its guard, starting up, the license check and the window logic (with each
  platform's stream and chat side by side on the Plugins page, and the Internet page in groups);
- the WebSocket client, and the VTube Studio avatar (against a strict stand-in that follows VTube Studio's API documentation);
- the AI helper programs, the local brain and the Kokoro voice (against stand-ins for llama-cpp-python and kokoro-onnx);
- "Bring in AI files";
- web requests through the funnel, YouTube live chat, Twitch chat and Kick chat (against a strict pretend YouTube and
  a pretend Twitch that follow Google's and Twitch's documentation, and a pretend Kick built from the Pusher protocol and
  community descriptions of Kick);
- the character card (with cards in the formats SillyTavern uses) and talking on its own about today's topic (kept
  fresh: no repeats, picking up what chat said), fair chat turns and the promotion spam check;
- the Studio's scenes, the scene editor, its drawing and its helper program (against a stand-in for SpoutGL). The drawing checks need
  numpy, OpenCV and Pillow, so they run only on a Python that has them (3.13 in the build environment);
- going live: the RTMP sender against pretend platforms (a wrong key, a dropped line, a slow line, the funnel saying
  no) and against FFmpeg's own RTMP server, and the whole Studio going live on two pretend platforms at once with a
  pretend sound card, using the real FFmpeg (x264);
- screen and window capture: the FFmpeg commands, choosing a screen or a window, and pictures arriving (with FFmpeg's
  test picture standing in for a screen; the real capturing needs Windows);
- vision: finding the model and its projector, a picture described once until it changes (with a stand-in model), and
  the AI reacting to something new on screen when chat is quiet, taking turns with today's topic;
- hearing you: finding where you start and stop talking, push-to-talk keys, its name however it is spelled, its own
  voice coming back through the speakers, your place in line (after priority, before chat) and what you may cut
  short, and the helper program with stand-ins for the speech model and the sound card;
- the sound mixer: keeping each source smooth (a fast, slow or bunched-up sound card), the AI's voice from its files,
  the noise gate, the limiter, the meters, which source is recorded how (and the AI's voice never twice), and the
  stream getting the mix from the moment the pictures start (with a stand-in sound card and a stand-in for Windows'
  per-program sound);
- PNGtubers: lighting up with their sound and changing back, the motion blur and the hop halfway, and the
  whole Studio lighting one up with a pretend microphone and another while the AI says a sentence;
- KaliburOfKuda avatars (with a stand-in KaliburOfKuda): her Spout2 picture fitted into its layer, her mouth,
  thinking, looks, reactions and mood sent over her control, her own words setting off her emotes and her mood, starting her with Open KaliburOfKuda, and problems said in
  plain words;
- the funnel's outer wall: what it blocks, PostHawk's own copy of the AI Python (and a real copy of the Python that
  runs the checks, started the way the helpers are), building it and taking it down, and the funnel staying closed
  while it is down and closing when it goes down (with a stand-in that answers the way Windows' firewall does);
- the intro: its 120 pictures, playing over the window and leaving, a click or key ending it early, a late picture
  skipped so it keeps its length, and a missing or damaged file simply left out;
- each platform's stream log and recording: what was sent and what the platform answered, problems noticed, the
  stream key never written, and the recording readable by FFmpeg; and a platform waiting to connect until the show
  has settled and the encoder keeps a steady pace;
- the stream's sound coming back by itself after the mixer lets go of it while the encoder is behind;
- installing the AI Python: fresh, with and without an NVIDIA card, an existing one only completed, Python 3.12
  downloaded and checked against python.org's SHA-256 sum (with stand-ins: the checks never go online);
- the release zip: only what may be shared, and no zip when a stream key, a personal path or a Live2D file would go in;
- where every file comes from: PROVENANCE.md has a line for every shared file and for no other, the only shared files
  that are not text are the icon and the intro, and no code file carries anyone else's copyright line or licence
  heading.

**Seen working on Windows (Python 3.15):**
- every automatic check, with the real window toolkit (2026-12-05): 627 ran and passed (and on 2026-12-04, 190 runs in a row over eleven hours, each the same, with the 625 there were then); the other 63 need numpy, OpenCV and Pillow, which only the AI Python has, or another operating system, and are skipped, not failed;
- KaliburOfKuda 2D with PostHawk: her picture on a KaliburOfKuda layer over Spout2, opened with Open KaliburOfKuda, and the AI changing her mood by itself from what it said;
- the window itself (black background, white text, dark title bar), and a rehearsal donation answered first;
- the VTube Studio avatar with the real VTube Studio: it responded correctly to a chat message and a donation, and
  its mouth follows the Kokoro voice (2026-11-18);
- the Windows built-in voice, and the leak test on the Internet page;
- the local AI brain (Gemma 3 12B on an NVIDIA Quadro P6000) and the Kokoro voice. Both load within a minute, and a
  rehearsal donation was answered directly in the chosen voice;
- thank-yous: donations, subs, gifted subs and raids are each thanked for what they were, with their numbers;
- YouTube live chat: a real message in a YouTube stream's chat was read and answered on air;
- the character card, and the AI talking on its own about today's topic while answering chat in between;
- Twitch chat: in a test stream, a message from a second account was read and answered on air;
- Kick chat: tested with a real Kick channel, and it worked;
- going live: Kick, Twitch and YouTube at once from PostHawk (x264, 4000 kbps), each healthy on its own dashboard;
- screen and window capture: a game window, drawn by the graphics card, captured as a layer, with game sound, the AI
  and the microphone all heard;
- hearing you: faster-whisper (small.en) on the processor turned "can you hear me" into words, and the AI answered by
  the name it was given;
- the sound mixer: the microphone, the AI's voice and desktop sound on their own meters and sliders, with Windows'
  per-program sound keeping the AI's voice out of desktop sound (so it is never heard twice);
- screen vision: Gemma 3 4B on the second graphics card described a game window, the AI answered "what do you see?"
  with it, and said it could not see the screen when it had no notes;
- the Studio: your avatar from VTube Studio over Spout2 in the preview, the right way up, with the captions; and the
  scene editor (a see-through avatar over PostHawk's own background, a picture layer, layers in the right order);
- each platform's stream and chat side by side on the Plugins page, and the Internet page in groups;
- PNGtubers: the AI's lit up with its voice (Kokoro) and the streamer's with the microphone;
- the funnel's outer wall: built, then the funnel opened and a stream with chat went live;
- the NVIDIA encoder (NVENC) on a chosen card: an RTX 3060 encoding with FFmpeg 7.1.1 on NVIDIA driver 580, live on
  YouTube (docs/ASSEMBLY_GUIDE.md, "NVENC with an older driver");
- PostHawk's icon on the window, the taskbar and the desktop shortcut, and the intro when it opens.
- the other voices: the Edge voice through the funnel, the ElevenLabs voice, and the Piper voice with English, German
  and Japanese voices;
- each platform's own stream log and recording, a platform waiting for a steady start (YouTube showed the stream 3
  times of 3), and every page scrolling on a smaller screen.
- "Install AI Python.bat" for real (2026-11-29): from the release zip unzipped into a new folder, it made the AI
  Python from nothing with every package at its tested version, and every part's check said "works" (the brain
  with the graphics card). That PC already had Python 3.12.
- The whole of INSTALL.md followed in that new folder, to a live stream on Twitch (2026-11-29): 1080p, 30 fps,
  4,000 kbps, the Processor (x264) encoder.
- The stream's sound through the sound mixer, listened to on another device during gameplay: the microphone, the AI's
  voice and a game as "A program" (desktop sound off), smooth with the picture; 4500 kbps with everything running.

**Not checked yet:**
- Super Chats and memberships from the real YouTube (they work the same way in the tests).
- Gifted subs and hosts from the real Kick (they work the same way in the tests). Kick chat is built from community
  descriptions, not Kick's documentation, so Kick can change it without notice.
- "Install AI Python.bat" on a PC without Python 3.12: its offer to download Python 3.12 has not been tried for
  real. (The rest of it has: see "seen working" above.)
- docs/BUILD_LOG.md, "Still to check on the PC", lists what is left, step by step. docs/DEV_NOTES.md, "Still open",
  is the short list, with what was never explained.
- If you have several Pythons, "Start PostHawk.bat" uses the newest one (3.15 on the first test PC). The
  `set "PICK=-3"` line in both .bat files lets you choose another, for example `-3.12`.

## Where this is going

**Version 1 (live now).** The AI streamer as it is published here: chat from YouTube, Twitch and Kick, a local
AI brain, voices, the Studio, and an avatar through VTube Studio or KaliburOfKuda 2D.

**Version 2 (being worked on).** A memory for the AI, so that it can remember who was in chat and what was
said. This is what will make the AI streamer more solid, but it needs extensive testing before it is added,
and it is not in this release. What is here already is only the way in for it: a plugin can hand the brain a
note (`brain_note`, docs/PLUGIN_GUIDE.md). No memory plugin comes with PostHawk yet.

These are the next plugins, from the project plan:
- reading a popped-out chat with vision, for sites without a chat plugin.

Streamlabs is no longer planned: donations, subs and raids come in through each platform's own chat. Rumble is not
planned for the base version.

The avatar is drawn by VTube Studio rather than by PostHawk itself because of Live2D's license for apps that load
people's own models. docs/ASSEMBLY_GUIDE.md explains why.

## Who is responsible for what

In plain words, where PostHawk's part ends and yours begins.

- **PostHawk's part:** it runs your show on your own computer, keeps to the internet rules you set on the
  Internet page, and keeps your keys and your own folders out of anything it packs for sharing.
- **It shows the avatar it is given.** PostHawk does not make characters and does not judge them. A
  character made with KaliburForge was made under its rules (no minors, AI-made art says so); those are in
  the art rules guide that comes with KaliburOfKuda.
- **Yours:** the right to every avatar, picture, sound and AI model you use, and keeping to their licences;
  what your AI says and shows on your stream (the show rules help, they are not a promise); and the rules of
  each site you stream to.
- **A changed copy:** the licence lets anyone change this code. A changed copy is the work of whoever changed
  it.

This is plain words, not legal advice. The terms are in `LICENSE`.

## Credits

- **The icon** (the ouroboros): created with Grok, from a text request alone. It was cropped to its rounded
  square, with the corners made see-through. AI-generated artwork.
- **The intro**: an animation made from that same picture (it turns, with flames drawn by a program), built
  with Claude. AI-generated artwork.

Grok and Claude are named to say where the artwork came from. Neither xAI nor Anthropic endorses PostHawk.

## License

MIT, see `LICENSE`. PostHawk itself is only our own code. It runs on Python, which you install
separately and which comes with its own license. Plugins are separate pieces: one may need other
software with its own license, and it says so on the Plugins page ("Needs:"). AI models have their own licenses
too (Gemma: the Gemma Terms of Use; Kokoro: Apache 2.0), listed in docs/ASSEMBLY_GUIDE.md.
PROVENANCE.md says where every file comes from, and what was read while PostHawk was written.
