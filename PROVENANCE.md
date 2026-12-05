# Where every file comes from

PostHawk is shared under the MIT licence (`LICENSE`). This page says where each file in it came from, what
PostHawk uses that is someone else's, what was read while it was written, and how far each of those statements
can be trusted. It was put together on 2026-11-29, before PostHawk was first made public (step 86 of
`docs/BUILD_LOG.md`). It is a record of facts, in plain words. It is not legal advice.

## On this page

1. [The short answer](#1-the-short-answer)
2. [Who wrote it, and how](#2-who-wrote-it-and-how)
3. [What is someone else's, and is not in this folder](#3-what-is-someone-elses-and-is-not-in-this-folder)
4. [What was read while writing it](#4-what-was-read-while-writing-it)
5. [What came from the owner's own streams and files](#5-what-came-from-the-owners-own-streams-and-files)
6. [The artwork](#6-the-artwork)
7. [Words that are quoted, and names that are not ours](#7-words-that-are-quoted-and-names-that-are-not-ours)
8. [What keeps this page true](#8-what-keeps-this-page-true)
9. [What was looked at for this page](#9-what-was-looked-at-for-this-page)
10. [What this page cannot prove](#10-what-this-page-cannot-prove)
11. [Every shared file](#11-every-shared-file)

## 1. The short answer

- **The code, the checks and the guides were all written for PostHawk**, between 2026-11-13 and 2026-11-29.
  No code was copied in from another program, a library, a website or a paste. The few words that are someone
  else's (the licence's own text, quotations, one test value from a standard) are named in sections 4 and 7.
- **They were written by an AI assistant (Claude), directed by PostHawk's owner.** Section 2 says what that
  means, and section 10 says what follows from it that nobody can prove.
- **Nothing of anyone else's is in this folder:** no package, no AI model, no voice, no FFmpeg, no avatar and
  no font. What PostHawk needs of other people's work is installed by the person using it (section 3).
- **Three files are artwork, not text:** the icon (`assets/posthawk.png` and `assets/posthawk.ico`) and the
  intro (`assets/intro.zip`). They are AI-generated, made from a picture the owner made with Grok (section 6).
- **Other people's programs were read for facts, never for code to take:** which fields a file has, which
  calls a package takes, in which order Windows wants its calls. Section 4 names every one that is on record.
- **Checks keep the list at the end of this page complete** (section 8).

## 2. Who wrote it, and how

- **Two builders.** PostHawk was built in sessions between its owner and an AI assistant, Claude. The assistant
  wrote the code, the checks and the guides. The owner asked for each part, made the choices, ran everything
  on her own Windows PC, streamed with it, and reported back with logs, screenshots and plain words.
  `docs/BUILD_LOG.md` has every step, with her requests in her own words. Claude is named to say how PostHawk
  was made. Its maker, Anthropic, does not endorse PostHawk.
- **Each file was written new for PostHawk.** Where another program's files or documents were read first,
  section 4 says which, and for what.
- **Python's standard library, and nothing else, in the main program.** The core (`posthawk/`), each plugin's
  own program, the tools and the checks import nothing but Python's own modules. Only a plugin's helper program
  (a `*_worker.py` file) may import outside packages, and only the ones its plugin's card lists. A helper runs
  in a separate Python that the user sets up, and those packages are never shared with PostHawk.
- **Its own code for the public protocols it speaks,** each written from the published description:
  - WebSocket (RFC 6455): `posthawk/websocket.py`;
  - plain web requests (HTTP/1.1): `posthawk/web.py`;
  - a proxy that takes CONNECT and nothing else: `posthawk/door.py`;
  - RTMP, with its AMF0 values (Adobe's RTMP specification), and reading FLV: `plugins/studio/rtmp.py`;
  - Twitch's chat lines (IRC with tags): `plugins/twitch_chat`;
  - the Pusher protocol: `plugins/kick_chat`.
- **The copyright line** in `LICENSE` reads "The PostHawk authors". This page does not say what writing with an
  AI model means for copyright in any one country. It records how the work was made, so that anyone who has
  to judge that can.

## 3. What is someone else's, and is not in this folder

None of these is part of PostHawk. Each is installed, downloaded or signed up for by the person using it, in a
step of their own. `docs/ASSEMBLY_GUIDE.md` gives each one's official source, how to recognise the real thing,
and its licence as it was looked up while PostHawk was built. Most were looked up again on 2026-11-30, and
were found as the guide has them; section 10 says which were not.

| What | Who needs it | Licence, as the assembly guide records it |
|---|---|---|
| Python 3.11 or newer, with its window toolkit (tkinter) | everything | Python's own (the guide names its source, python.org) |
| llama-cpp-python | Local AI brain, Screen vision | MIT |
| NVIDIA's CUDA runtime packages | llama-cpp-python's build for graphics cards | NVIDIA's own |
| kokoro-onnx | Kokoro voice | MIT. With it come onnxruntime (MIT), numpy (BSD), phonemizer (GPL-3.0 or later) and espeak-ng (GPL) |
| faster-whisper | Hearing you | MIT. The guide lists what comes with it |
| numpy | the Studio, Hearing you | BSD |
| OpenCV (opencv-python-headless) | the Studio | Apache 2.0 |
| Pillow | the Studio, Screen vision | MIT-CMU |
| SpoutGL, which wraps the Spout SDK | the Studio | BSD |
| soundcard | the Studio's sound, Hearing you | BSD 3-clause |
| edge-tts | Edge voice | LGPL-3.0 |
| piper-tts | Piper voice | GPL-3.0 or later. It brings espeak-ng (GPL) |
| FFmpeg | going live, screen and window layers, Screen vision, Edge voice | GPLv3, for the builds the guide names |
| AI models and voices | the brain, vision, hearing and the voices | each its own: Gemma (the Gemma Terms of Use), Mistral Nemo (Apache 2.0), Kokoro-82M (Apache 2.0), small.en (MIT), Piper voices (each its own; some are for non-commercial use only) |
| VTube Studio | VTube Studio avatar, and its picture in the Studio | VTube Studio's own terms |
| An avatar model | VTube Studio | whatever its maker or seller says |
| KaliburOfKuda 2D | KaliburOfKuda layers | MIT. The owner's other project, with its own page like this one |

- **The GPL and LGPL ones.** PostHawk stays apart from them. piper-tts, edge-tts and what comes with kokoro-onnx
  run only in a helper program, inside the user's own AI Python. FFmpeg runs as a separate program. PostHawk's
  code calls them through their public calls and never includes them. The assembly guide says the same under
  each.
- **Online services.** Each has terms of its own, and each is used with the user's own channel, account or key:
  - YouTube's Data API v3 (official), for chat;
  - Twitch's chat server (its address and messages are documented; the login without an account is not);
  - Kick's chat (not official: it is read the way Kick's own website reads it);
  - Kick's, Twitch's and YouTube's servers for going live;
  - Microsoft's speech service behind Edge's Read Aloud, through edge-tts (not an official service);
  - ElevenLabs.
- **Windows itself:** its speech engine, its firewall, its sound and its lists of screens and windows are used
  through Windows' own calls and tools.

## 4. What was read while writing it

Before each part was built, the documents for the thing it talks to were looked up. The build log records
them under "Checked first", with the date. They were read for facts: an address, the name of a field, the
order of calls. This is everything that is on record.

**Published documents and standards**

- The WebSocket standard (RFC 6455). Its own example of a handshake is one test value in
  `tests/test_websocket.py`.
- Adobe's RTMP specification and its AMF0 format.
- Twitch's chat documentation, the IRCv3 rule for escaping tag values, and Twitch's page on its ingest servers.
- Google's documentation of the YouTube Data API v3, and YouTube's page on delivering a stream over RTMPS.
- Pusher's documentation of its protocol, and Kick's help page on how to stream.
- VTube Studio's API documentation and its wiki, and the documentation of a community library for that API.
- Microsoft's documentation of recording one program's sound.
- FFmpeg's documentation of its two ways to capture a screen or a window on Windows.
- Python's documentation on installing without a window, the window toolkit's on PNG pictures, and
  python.org's page for Python 3.12.10.
- ElevenLabs' API reference.
- llama.cpp's documentation on models that see pictures, and llama-cpp-python's README and list of changes.
- aiohttp's documentation on proxies.
- The pages of the packages on pypi.org and of the models on huggingface.co: versions, licences, what each
  needs.
- Live2D's licence terms, read to decide that PostHawk would not draw Live2D models itself (step 14). Nothing
  of Live2D's software is used: PostHawk moves the model inside VTube Studio, through VTube Studio's public API.
- xAI's FAQ, brand guidelines and use policy, for the icon's credit (section 6).
- News reports on NVIDIA's drivers, other programs' bug reports about a change in FFmpeg 9.1, and people's
  reports on how Windows' firewall treats a blocked program.

**Other people's code and community tools that were opened**

This is the list that matters most on a page like this one. Each was opened for the facts named, and none of
it was copied into PostHawk.

| Whose | Step | What was taken from it | Where that shows |
|---|---|---|---|
| SillyTavern's card reader and card checker | 22 | which fields a character card has in its three versions, and the names of the chunks that hold a card inside a PNG picture | `posthawk/character.py` |
| Microsoft's "Application Loopback" sample | 32 | the order of Windows' calls for recording one program's sound | `plugins/studio/loopback.py` |
| The mingw-w64 copy of Windows' `mmdeviceapi.h` | 32 | the numbers of the interfaces (their IIDs) and the order of their methods | the same file |
| SoundCard, its Windows part | 32 | how long it makes the sound card's buffer, which was why sound was being lost | nowhere in the code: the sound mixer was built so that the loss cannot happen |
| faster-whisper | 31 | the names and arguments of its calls | `plugins/creator_mic/hearing_worker.py` and its stand-in |
| edge-tts 7.3.1 | 54 | that it takes a proxy, the address it connects to, and its error for "no sound came back" | `plugins/edge_voice/edge_worker.py` and its stand-in |
| piper-tts 1.8 | 62 | its Python calls, and which extra package a Japanese voice needs | `plugins/piper_voice/piper_worker.py` and its stand-in |
| Community tools that read Kick chat: the kick-api library for Rust, a community list of Kick's chat events and a browser script. For Kick's change of key in October 2026: several chat tools that had been fixed for it | 24, 25 | Kick's addresses, the name of a chat's channel, the events and their fields, and the two chat keys | `plugins/kick_chat/kick_api.py`, `tests/support/fake_kick.py` |

**Written from general knowledge, with no source on record**

An AI model writes much of its code from what it already knows. For these, the build log names no document:

- the address PostHawk uses for YouTube's RTMPS server. It is the one other streaming apps use, and the build
  log marks it as inferred;
- Twitch's read-only login without an account, which many chat tools use and Twitch's documentation does not
  describe;
- the short list of lines that speech models make up from silence (`plugins/creator_mic/listening.py`);
- the other Windows calls: the lists of screens and windows, the taskbar button, the firewall commands, and
  the PowerShell lines of the Windows voice and of the shortcut maker;
- reading FFmpeg's FLV output, and the plain web client;
- everything that is ordinary Python.

## 5. What came from the owner's own streams and files

- **Her logs, her chat and the AI's own talk** from six streams were read in the build environment to find
  faults and to tune. They are hers, and they are not shared (`logs/` and `data/` are kept out).
- **The promotion spam check** (`posthawk/spam.py`) was worked out from promotion messages that bots and
  promoters posted in her chat. Its patterns are our own. The example lines in the checks
  (`tests/test_core.py`, `tests/test_director.py`) are worded after those messages, some of them word for
  word, with every name, handle and site name replaced by a made-up one. The build log quotes three of them
  as they were.
- **The repeat check** (`posthawk/repeats.py`) was tuned on sentences the AI itself said on her streams. A few
  of those sentences, or lines like them, stand as examples in that file, in the same two check files and in
  the build log.
- **The show's rules for the AI** (`posthawk/context.py`) are our own words, changed several times after what
  happened on stream.
- **Viewers' names** got into shared files from those logs, and were taken out: steps 53 and 83 of the build
  log. Step 85 was a search for anything else that could name a person.
- **From her other app** (called Hana in the build log): which packages and versions it had, and its blend of
  Kokoro voices, which is what the Kokoro plugin starts with. Its avatar code was read for a first
  KaliburOfKuda engine that was inside PostHawk from step 55 to step 65. That engine is gone: KaliburOfKuda is
  a program of its own now. "Hana" is also the name of her own AI character, which is why many examples use it.
- **The package versions** that "Install AI Python.bat" asks for are the ones on her PC.
- **Two pictures of her own** were used to try out PNGtuber layers while they were built (step 33). They were
  never part of PostHawk. The checks draw their own test pictures and make their own test sounds.
- **Her character, scenes, settings and keys** live in `data/`, which is never shared.

## 6. The artwork

- **The icon.** The owner made a picture of an ouroboros with Grok (xAI), from a request in words alone, with
  no reference picture. In the build environment it was cut out and set on a new rounded square with
  see-through corners (step 36). That gave `assets/posthawk.ico`, in seven sizes, and `assets/posthawk.png`,
  at 256 pixels. It is AI-generated artwork, and the README says so under "Credits".
- **Grok's terms, as far as they were read** (2026-11-29, step 68). xAI's FAQ says the user owns what Grok
  makes and may use it. Its brand guidelines ask for "Created with Grok" to be shown where the work is
  published. Its use policy forbids taking off watermarks. The picture has no visible mark in any corner, so
  cutting it took none away. xAI's full consumer terms would not open in the build environment and were not
  read there.
- **A note inside one file.** `assets/posthawk.png` carries a signed Content Credentials note: "Claude provided
  this file at the request of a user and may have created or modified the file contents." It was attached as
  the file was copied to the owner's PC. It says who handed the file over. It does not say who made the
  picture: the picture is the Grok one, cut as described above. The `.ico` file and the intro's pictures carry
  no such note.
- **The intro.** `assets/intro.zip` holds 120 pictures of 480 by 480 pixels and a small note saying that 24
  are shown each second. They were drawn in the build environment by a program written for the purpose (with
  numpy, OpenCV and Pillow), from the same ouroboros: it turns, and the flames are a small simulation of heat
  that the program works out (step 37). AI-generated artwork, credited in the README. The program that drew
  them is not part of PostHawk and is not in this folder.
- **Nothing else.** No font, sound, photograph or other picture is shared. Text on the stream is drawn with a
  font that is already on the computer.
- **The names.** "PostHawk" and its ouroboros are the project's own. Whether anyone else holds a trade mark
  on a like name has not been looked into.

## 7. Words that are quoted, and names that are not ours

- **`LICENSE`** is the MIT licence's own text, with PostHawk's copyright line.
- **The build log and the research page** (`docs/BUILD_LOG.md`, `docs/DEV_NOTES.md`) quote:
  - the owner's messages, word for word;
  - single sentences from the documents that were checked, in quotation marks, each saying where it is from;
  - error messages, as programs and platforms gave them;
  - a few promotion messages from chat (section 5);
  - the points of a second opinion the owner got from another AI on 2026-11-17, each quoted and then checked.
- **The guides name other people's products** to say what PostHawk works with and what to install. Those names
  belong to their owners. None of them endorses PostHawk.
- **The stand-ins bear the names of the real things.** The folders in `tests/support/fake_ai` and
  `tests/support/fake_studio` are named after the real packages (`llama_cpp`, `kokoro_onnx`, `faster_whisper`,
  `piper`, `edge_tts`, `SpoutGL`, `soundcard`), and `tests/support/faketk` holds a `tkinter`. They must bear
  those names, and the names of the calls, for the plugin being checked to find them. What is inside each was
  written new for the checks.
- **Names of voices, models, settings and events** that belong to other people's services (a Kokoro voice, a
  Microsoft voice, an ElevenLabs model, a Twitch tag, a VTube Studio value) are used as those services use
  them, because that is how they are asked for.

## 8. What keeps this page true

These are checked every time the checks are run ("Run the tests.bat"), by `tests/test_release.py`:

- every shared file has its line in section 11, and no line is there without its file;
- the only shared files that are not text are the three artwork files;
- no code file carries another work's copyright line or licence heading, or says it was adapted or ported
  from somewhere;
- the core, each plugin's own program, the tools and the checks import nothing but Python's standard library;
- a helper program imports only the outside packages its plugin's card lists, and each of those is named in
  `docs/ASSEMBLY_GUIDE.md`;
- no AI model file and no avatar model file is anywhere that would be shared;
- no shared file holds a path into someone's own Windows user folder;
- `LICENSE` is the MIT text.

And outside the checks:

- `.gitignore` names what is never shared: the user's `data` and `logs`, avatars, models, the AI Python,
  FFmpeg, and PostHawk's copy of the AI Python's program for the outer wall;
- "Make release zip.bat" packs by the same rules, and makes no zip at all if one of the user's private values
  (a stream key, say) is found in a file that would go in.

What no check can do: tell whether a word is somebody's name (that is looked for by hand: steps 53, 83 and 85),
or whether a passage of code is like someone else's (section 10).

## 9. What was looked at for this page

On 2026-11-29, in the build environment:

- **Every shared file** (172 with this page) was gone through. Two more were added on 2026-12-01 (step 88: `posthawk/voice_base.py` and `posthawk/voice_sound.py`, both made from the voice plugins' own lines), and one on 2026-12-03 (step 96: `Run the tests in a loop.bat`), so there are 175 now.
- **Every text file was searched** for copyright lines and licence headings, for the names of licences, for
  phrases that say something was taken or adapted from elsewhere, and for every link. Found: the licence text
  in `LICENSE`; the names of other people's licences where the guides, `.gitignore` and two helper programs
  say what that software is under; and one sentence in the Kick plugin saying what its knowledge is based on
  (the community tools in section 4). No code file names another work as its source.
- **Every import in every code file was listed.** The result is what section 8 says the checks hold to.
- **The three artwork files were opened.** The PNG has one Content Credentials note and nothing else beside
  its picture. The seven pictures inside the `.ico` have no notes. The zip has 120 pictures and one small note
  file, with no comments and nothing but the picture inside each one.
- **The record of what was read** for each step, in the build log and in the builder's own notes on how each
  step was done, was gone through for section 4.
- **One thing was found and changed.** The description at the top of `posthawk/spam.py` still gave a promotion
  site's name the way the bots had written it. It is a made-up name now, as in the checks.

## 10. What this page cannot prove

- **That no line is like someone else's code.** The code was written by an AI model, and a model writes from
  what it has learned. Nothing was copied in from a file, and no code file carries anyone else's notice. But no
  comparison of PostHawk's code with other programs' code has been run, and the build environment cannot fetch
  them to run one.
- **What was known without being looked up.** Section 4 lists what is on record as read. What was written from
  general knowledge has no source to name.
- **That every licence in section 3 is still what the guide says.** They were looked up between 2026-11-14
  and 2026-11-22. On 2026-11-30 these were looked up again, on their makers' own pages or their pages on
  pypi.org and huggingface.co, and found the same: llama-cpp-python, kokoro-onnx and what it installs,
  faster-whisper and its engine, OpenCV, Pillow, SpoutGL, soundcard, edge-tts, piper-tts, the FFmpeg builds,
  the Gemma terms, Mistral Nemo, Kokoro-82M and Qwen3-VL. Not looked up again: NVIDIA's terms, VTube
  Studio's, Live2D's, ElevenLabs', each Piper voice's own, and the small packages the voices install beside
  themselves. Read each one yourself before you rely on it.
- **A mark hidden in the pixels of the Grok picture.** One that cannot be seen could not be looked for. And
  xAI's full consumer terms were not read here.
- **Patents and trade marks.** They were not looked into.
- **Earlier versions.** The repository's history begins on 2026-11-29 and keeps the files as they were at each
  commit since, among them the names that step 83 replaced. This page describes the files as they are now.
- **A second pair of eyes.** Apart from one review of a few files by another AI (2026-11-17, in the build
  log), nobody outside the project has gone over these files yet.

## 11. Every shared file

- **"Written for PostHawk"** means written new for this project, the way section 2 describes.
- **The step** is the one in `docs/BUILD_LOG.md` where the file, or the part of PostHawk it came with, is first
  described. That step has the owner's request, what was checked first, and the checks.
- **"Standard library only"** means the file imports nothing but Python's own modules and PostHawk's own files.
- **"Through their public calls"** means the package is asked to do its work the way its own documents show.
  Nothing of it is in the file.

| File | Where it comes from |
|---|---|
| `.gitattributes` | Written for PostHawk (step 80): one rule, which tells git to keep every file byte for byte. |
| `.gitignore` | Written for PostHawk (step 13). It names what is never shared; a line was added each time a new folder of the user's own turned up. |
| `Bring in AI files.bat` | Written for PostHawk (step 16). It starts `tools/bring_in_ai_files.py`. |
| `INSTALL.md` | Written for PostHawk (step 42), and put in a new order in step 70. |
| `Install AI Python.bat` | Written for PostHawk (step 41). It starts `tools/install_ai_python.py`. |
| `LICENSE` | The MIT licence's own text, with PostHawk's copyright line (step 13). |
| `Make a desktop shortcut.bat` | Written for PostHawk (step 36). It has Windows' own PowerShell make the shortcut. |
| `Make release zip.bat` | Written for PostHawk (step 42). It starts `tools/make_release_zip.py`. |
| `PROVENANCE.md` | This page. Written for PostHawk (step 86). |
| `README.md` | Written for PostHawk (step 13), and kept up to date with every step since. |
| `Run the tests.bat` | Written for PostHawk (step 13). It starts `run_tests.py`. |
| `Run the tests in a loop.bat` | Written for PostHawk (step 96). It starts `run_tests.py --loop`: the checks again and again, for a fault that only shows now and then. |
| `Start PostHawk.bat` | Written for PostHawk (step 12). It starts `start_posthawk.py`. |
| `assets/intro.zip` | Artwork, AI-generated (step 37): the intro's 120 pictures and a small note saying how fast they are shown. Drawn by a program written for the purpose, from the owner's Grok picture (section 6). |
| `assets/posthawk.ico` | Artwork, AI-generated (step 36): the icon in seven sizes, made from the owner's Grok picture (section 6). |
| `assets/posthawk.png` | Artwork, AI-generated (step 36): the same icon as one picture of 256 pixels. It carries the note described in section 6. |
| `docs/ASSEMBLY_GUIDE.md` | One of PostHawk's guides, written for it. It names other people's software, models and services and links to their makers. The words are our own. |
| `docs/BUILD_LOG.md` | Written for PostHawk, step by step, from the first step on. What it quotes is in section 7. |
| `docs/DEV_NOTES.md` | Written for PostHawk (step 83), from the build log. |
| `docs/HOW_IT_WORKS.md` | One of PostHawk's guides, written for it. |
| `docs/KALIBUROFKUDA.md` | Written for PostHawk (step 55), and written again in step 66 for KaliburOfKuda 2D. |
| `docs/NETWORK_FUNNEL.md` | One of PostHawk's guides, written for it. |
| `docs/PLUGIN_GUIDE.md` | One of PostHawk's guides, written for it. `tests/test_guide.py` runs its examples as real plugins. |
| `docs/QUICK_START.md` | One of PostHawk's guides, written for it. The Help page shows the same text. |
| `plugins/creator_mic/hearing_worker.py` | Written for PostHawk (step 31). Helper program (it runs in the AI Python). It calls faster-whisper, numpy and soundcard through their public calls. |
| `plugins/creator_mic/listening.py` | Written for PostHawk (step 31). Standard library only. Its short list of lines that speech models make up from silence was written from general knowledge; no source is on record. |
| `plugins/creator_mic/plugin.json` | Written for PostHawk (step 31): the plugin's card (its name, its settings and what it needs). |
| `plugins/creator_mic/plugin.py` | Written for PostHawk (step 31). Standard library only. |
| `plugins/edge_voice/edge_worker.py` | Written for PostHawk (step 54). Helper program (it runs in the AI Python). It calls edge-tts (what was read of it is in section 4) and runs FFmpeg as a separate program. |
| `plugins/edge_voice/plugin.json` | Written for PostHawk (step 54): the plugin's card (its name, its settings and what it needs). |
| `plugins/edge_voice/plugin.py` | Written for PostHawk (step 54). Standard library only. |
| `plugins/elevenlabs_voice/plugin.json` | Written for PostHawk (step 60): the plugin's card (its name, its settings and what it needs). |
| `plugins/elevenlabs_voice/plugin.py` | Written for PostHawk (step 60). Standard library only. It talks to ElevenLabs the way ElevenLabs' API reference describes, with PostHawk's own web client. |
| `plugins/kick_chat/kick_api.py` | Written for PostHawk (step 24; Kick's new chat key in step 25). Standard library only. Kick's addresses, event names and chat keys are facts taken from community tools and from Kick's own website (section 4). Not official, and the file says so. |
| `plugins/kick_chat/plugin.json` | Written for PostHawk (step 24): the plugin's card (its name, its settings and what it needs). |
| `plugins/kick_chat/plugin.py` | Written for PostHawk (step 24). Standard library only. It uses PostHawk's own WebSocket and web clients. |
| `plugins/kokoro_voice/kokoro_worker.py` | Written for PostHawk (step 16). Helper program (it runs in the AI Python). It calls kokoro-onnx through its public calls. |
| `plugins/kokoro_voice/plugin.json` | Written for PostHawk (step 16): the plugin's card (its name, its settings and what it needs). The blend of voices it starts with is the owner's own choice (section 5). |
| `plugins/kokoro_voice/plugin.py` | Written for PostHawk (step 16). Standard library only. |
| `plugins/llama_brain/llama_worker.py` | Written for PostHawk (step 16). Helper program (it runs in the AI Python). It calls llama-cpp-python through its public calls. |
| `plugins/llama_brain/plugin.json` | Written for PostHawk (step 16): the plugin's card (its name, its settings and what it needs). |
| `plugins/llama_brain/plugin.py` | Written for PostHawk (step 16). Standard library only. |
| `plugins/piper_voice/piper_worker.py` | Written for PostHawk (step 62). Helper program (it runs in the AI Python). It calls piper-tts (GPL-3.0 or later, never part of PostHawk) through its Python calls. |
| `plugins/piper_voice/plugin.json` | Written for PostHawk (step 62): the plugin's card (its name, its settings and what it needs). |
| `plugins/piper_voice/plugin.py` | Written for PostHawk (step 62). Standard library only. |
| `plugins/placeholder_brain/plugin.json` | Written for PostHawk (step 10): the card of an example plugin. |
| `plugins/placeholder_brain/plugin.py` | Written for PostHawk (step 10): an example plugin. Standard library only. |
| `plugins/practice_chat/plugin.json` | Written for PostHawk (step 10): the card of an example plugin. |
| `plugins/practice_chat/plugin.py` | Written for PostHawk (step 10): an example plugin. Standard library only. |
| `plugins/screen_vision/plugin.json` | Written for PostHawk (step 30): the plugin's card (its name, its settings and what it needs). |
| `plugins/screen_vision/plugin.py` | Written for PostHawk (step 30). Standard library only. |
| `plugins/screen_vision/vision_worker.py` | Written for PostHawk (step 30). Helper program (it runs in the AI Python). It calls llama-cpp-python and Pillow through their public calls and runs FFmpeg as a separate program. |
| `plugins/studio/capture_worker.py` | Written for PostHawk (step 29). Part of the Studio's helper program. It uses numpy and runs FFmpeg as a separate program. |
| `plugins/studio/compositor_worker.py` | Written for PostHawk (the Studio: step 26). Part of the Studio's helper program. It calls numpy, OpenCV and Pillow through their public calls. Text is drawn with a font already on the computer. |
| `plugins/studio/encoder_worker.py` | Written for PostHawk (step 28). Part of the Studio's helper program. Standard library only. It runs FFmpeg as a separate program. |
| `plugins/studio/feelings.py` | Written for PostHawk (step 66). Standard library only. Plain word lists of our own. |
| `plugins/studio/kalibur_link.py` | Written for PostHawk (step 65). Standard library only. It speaks the remote control of KaliburOfKuda, the owner's other project. |
| `plugins/studio/loopback.py` | Written for PostHawk (step 32). Standard library only. The order of its Windows calls follows a sample of Microsoft's, and the interfaces' numbers are Windows' own (section 4). Written new, in Python. |
| `plugins/studio/plugin.json` | Written for PostHawk (step 26): the plugin's card (its name, its settings and what it needs). |
| `plugins/studio/plugin.py` | Written for PostHawk (step 26). Standard library only. |
| `plugins/studio/rtmp.py` | Written for PostHawk (step 28). Standard library only. Our own RTMP sender, written from Adobe's RTMP specification. |
| `plugins/studio/sound_worker.py` | Written for PostHawk (step 32). Helper program (it runs in the AI Python). It calls numpy and soundcard through their public calls. |
| `plugins/studio/spout_worker.py` | Written for PostHawk (step 26). Part of the Studio's helper program. It calls SpoutGL and numpy through their public calls, and Windows' own opengl32. |
| `plugins/studio/streamlog.py` | Written for PostHawk (step 38). Standard library only. |
| `plugins/studio/studio_worker.py` | Written for PostHawk (step 26). Helper program (it runs in the AI Python). It puts the Studio's other files to work, and asks SpoutGL and soundcard whether they are there. |
| `plugins/twitch_chat/plugin.json` | Written for PostHawk (step 23): the plugin's card (its name, its settings and what it needs). |
| `plugins/twitch_chat/plugin.py` | Written for PostHawk (step 23). Standard library only. It reads chat as Twitch's chat documentation describes. The login without an account is not in that documentation, and the file says so. |
| `plugins/twitch_chat/twitch_irc.py` | Written for PostHawk (step 23). Standard library only. The names of Twitch's tags and notices are Twitch's, from its chat documentation. |
| `plugins/vtube_studio/plugin.json` | Written for PostHawk (step 14): the plugin's card (its name, its settings and what it needs). |
| `plugins/vtube_studio/plugin.py` | Written for PostHawk (step 14). Standard library only. |
| `plugins/vtube_studio/vtube_studio_api.py` | Written for PostHawk (step 14). Standard library only. The shape of the messages is VTube Studio's, from its API documentation. |
| `plugins/vtube_studio/vtube_studio_motion.py` | Written for PostHawk (step 14). Standard library only. Plain arithmetic of our own. The names of the values it sends are VTube Studio's. |
| `plugins/windows_voice/plugin.json` | Written for PostHawk (step 10): the card of an example plugin. |
| `plugins/windows_voice/plugin.py` | Written for PostHawk (step 10): an example plugin. Standard library only. It starts Windows' own PowerShell, which has Windows' speech engine say each sentence. |
| `plugins/word_filter/plugin.json` | Written for PostHawk (step 10): the card of an example plugin. |
| `plugins/word_filter/plugin.py` | Written for PostHawk (step 10): an example plugin. Standard library only. |
| `plugins/youtube_chat/plugin.json` | Written for PostHawk (step 20): the plugin's card (its name, its settings and what it needs). |
| `plugins/youtube_chat/plugin.py` | Written for PostHawk (step 20). Standard library only. It reads chat with YouTube's official API, through PostHawk's own web client. |
| `plugins/youtube_chat/youtube_chat_api.py` | Written for PostHawk (step 20). Standard library only. YouTube's names for things come from Google's documentation of the YouTube Data API v3. |
| `posthawk/__init__.py` | Written for PostHawk: the core's own description and its version number. |
| `posthawk/__main__.py` | Written for PostHawk: it lets `python -m posthawk` start PostHawk. |
| `posthawk/activity.py` | Written for PostHawk (step 8). Standard library only. |
| `posthawk/app.py` | Written for PostHawk (step 8). Standard library only. |
| `posthawk/bus.py` | Written for PostHawk (step 3). Standard library only. |
| `posthawk/character.py` | Written for PostHawk (step 22). Standard library only. It reads character cards in the formats SillyTavern and similar apps share. The reading code is our own (section 4 says what was checked). |
| `posthawk/context.py` | Written for PostHawk (step 5). Standard library only. The show's rules for the AI are our own words, changed several times after real streams. |
| `posthawk/desktop.py` | Written for PostHawk (step 29). Standard library only. It calls Windows' own user32 and dwmapi. |
| `posthawk/director.py` | Written for PostHawk (step 5). Standard library only. |
| `posthawk/door.py` | Written for PostHawk (step 54). Standard library only. Our own small proxy, which takes CONNECT and nothing else. |
| `posthawk/events.py` | Written for PostHawk (step 2). Standard library only. |
| `posthawk/funnel.py` | Written for PostHawk (step 7). Standard library only. |
| `posthawk/gpu.py` | Written for PostHawk (step 8). Standard library only. It runs NVIDIA's own nvidia-smi tool and reads its answer. |
| `posthawk/helper.py` | Written for PostHawk (step 16). Standard library only. |
| `posthawk/intro.py` | Written for PostHawk (step 37). Standard library only. |
| `posthawk/kalibur_launch.py` | Written for PostHawk (step 65). Standard library only. |
| `posthawk/lanes.py` | Written for PostHawk (step 4). Standard library only. |
| `posthawk/launch.py` | Written for PostHawk (step 12). Standard library only. |
| `posthawk/plugins.py` | Written for PostHawk (step 6). Standard library only. |
| `posthawk/repeats.py` | Written for PostHawk (step 45). Standard library only. Tuned on sentences the AI said on the owner's streams (section 5). |
| `posthawk/scenes.py` | Written for PostHawk (step 26). Standard library only. |
| `posthawk/screencap.py` | Written for PostHawk (step 30). Standard library only. It puts together the commands for FFmpeg's screen capture, as FFmpeg's documentation describes them. |
| `posthawk/settings.py` | Written for PostHawk (step 8). Standard library only. |
| `posthawk/spam.py` | Written for PostHawk (step 46). Standard library only. Our own patterns, worked out from promotion messages in the owner's chat (section 5). |
| `posthawk/studio_page.py` | Written for PostHawk (step 27). Standard library only. |
| `posthawk/textutil.py` | Written for PostHawk (step 5). Standard library only. |
| `posthawk/voice_base.py` | Written for PostHawk (step 88). Standard library only. What the four voice plugins had each for themselves (playing a sentence, the mouth, the next sentence made ahead), moved into one place; first written in steps 16, 54, 60 and 62. |
| `posthawk/voice_sound.py` | Written for PostHawk (step 88). Standard library only. The mouth's measure and the 16-bit sound, moved here from the voices' helper programs (first written in step 16). |
| `posthawk/wall.py` | Written for PostHawk (step 34). Standard library only. It asks Windows' own firewall through PowerShell. |
| `posthawk/web.py` | Written for PostHawk (step 20). Standard library only. Our own small web client (HTTP/1.1), on top of the funnel. |
| `posthawk/websocket.py` | Written for PostHawk (step 14). Standard library only. Our own WebSocket client, written from the standard (RFC 6455). |
| `posthawk/widgets.py` | Written for PostHawk (step 9). Standard library only. Drawn with tkinter, the window toolkit that comes with Python. |
| `posthawk/window.py` | Written for PostHawk (step 9). Standard library only. Drawn with tkinter, the window toolkit that comes with Python. |
| `run_tests.py` | Written for PostHawk (step 13). Standard library only. |
| `start_posthawk.py` | Written for PostHawk (step 12). Standard library only. |
| `tests/support/__init__.py` | An empty file. It lets the checks find the files beside it. |
| `tests/support/echo_worker.py` | Written for PostHawk's checks of helper programs (step 16). |
| `tests/support/fake_ai/edge_tts/__init__.py` | Our own stand-in for edge-tts (step 54), written new. It bears that package's name and the names of its calls (section 7). |
| `tests/support/fake_ai/edge_tts/exceptions.py` | Part of the same stand-in (step 54): the names of two of edge-tts's errors. |
| `tests/support/fake_ai/faster_whisper/__init__.py` | Our own stand-in for faster-whisper (step 31), written new. It bears that package's name and the names of its calls. |
| `tests/support/fake_ai/kokoro_onnx/__init__.py` | Our own stand-in for kokoro-onnx (step 16), written new. It bears that package's name and the names of its calls. |
| `tests/support/fake_ai/llama_cpp/__init__.py` | Our own stand-in for llama-cpp-python (step 16), written new. It bears that package's name and the names of its calls. |
| `tests/support/fake_ai/llama_cpp/llama_chat_format.py` | Part of the same stand-in (step 30): the name of its picture reader. |
| `tests/support/fake_ai/piper/__init__.py` | Our own stand-in for piper-tts (step 62), written new from its Python calls. It bears that package's name and the names of its calls. |
| `tests/support/fake_elevenlabs.py` | Our own pretend ElevenLabs (step 60), written new. It answers the way ElevenLabs' API reference describes. |
| `tests/support/fake_kick.py` | Our own pretend Kick (step 24), written new. Its addresses and events are the ones the Kick plugin uses: from community tools, not official. |
| `tests/support/fake_rtmp.py` | Our own pretend streaming platform (step 28), written new. It does what Adobe's RTMP specification describes. |
| `tests/support/fake_studio/SpoutGL/__init__.py` | Our own stand-in for SpoutGL (step 26), written new. It bears that package's name and the names of its calls. |
| `tests/support/fake_studio/SpoutGL/enums.py` | Part of the same stand-in (step 26): four picture formats, by their numbers in the OpenGL headers. |
| `tests/support/fake_studio/SpoutGL/helpers.py` | Part of the same stand-in (step 26). |
| `tests/support/fake_studio/soundcard/__init__.py` | Our own stand-in for the soundcard package (step 28), written new. It bears that package's name and the names of its calls. |
| `tests/support/fake_twitch.py` | Our own pretend Twitch chat server (step 23), written new. It follows Twitch's chat documentation. |
| `tests/support/fake_vts.py` | Our own stand-in for VTube Studio (step 14), written new. It follows VTube Studio's API documentation. |
| `tests/support/fake_youtube.py` | Our own pretend YouTube Data API (step 20), written new. It follows Google's documentation. |
| `tests/support/faketk/tkinter/__init__.py` | Our own stand-in for tkinter (step 9), written new, so the window can be checked on a computer with no screen. It has tkinter's names for things, as it must. |
| `tests/support/helpers.py` | Written for PostHawk's checks: a clock moved by hand, a stand-in stage and a test bench for the director. |
| `tests/support/plugin_bench.py` | Written for PostHawk's checks: it loads one plugin on its own. |
| `tests/support/wsserver.py` | Written for PostHawk's checks of the WebSocket client (step 14): a tiny WebSocket server. |
| `tests/test_app.py` | Written for PostHawk's checks (step 8). |
| `tests/test_bring_in.py` | Written for PostHawk's checks (step 16). |
| `tests/test_character.py` | Written for PostHawk's checks (step 22). Its character cards are made up. |
| `tests/test_core.py` | Written for PostHawk's checks (step 2). Its examples of promotion spam and of repeats come from the owner's streams, or are lines like them, with every name replaced (section 5). |
| `tests/test_desktop.py` | Written for PostHawk's checks (step 29). |
| `tests/test_director.py` | Written for PostHawk's checks (step 5). Some of its example lines come from the owner's streams, or are lines like them, with every name replaced (section 5). |
| `tests/test_door.py` | Written for PostHawk's checks (step 54). |
| `tests/test_edge_voice.py` | Written for PostHawk's checks (step 54). |
| `tests/test_elevenlabs_voice.py` | Written for PostHawk's checks (step 60). |
| `tests/test_funnel.py` | Written for PostHawk's checks (step 7). |
| `tests/test_guide.py` | Written for PostHawk's checks (step 13). It runs the examples in `docs/PLUGIN_GUIDE.md`. |
| `tests/test_hearing.py` | Written for PostHawk's checks (step 31). |
| `tests/test_helper.py` | Written for PostHawk's checks (step 16). |
| `tests/test_install.py` | Written for PostHawk's checks (step 41). It holds python.org's own address for Python's installer. |
| `tests/test_kalibur.py` | Written for PostHawk's checks (step 55), and written again in step 65. |
| `tests/test_kick_chat.py` | Written for PostHawk's checks (step 24). |
| `tests/test_kokoro_voice.py` | Written for PostHawk's checks (step 16). |
| `tests/test_launch.py` | Written for PostHawk's checks (step 12). |
| `tests/test_llama_brain.py` | Written for PostHawk's checks (step 16). |
| `tests/test_piper_voice.py` | Written for PostHawk's checks (step 62). |
| `tests/test_plugins.py` | Written for PostHawk's checks (step 6). |
| `tests/test_release.py` | Written for PostHawk's checks (step 13). It keeps this page's list true (section 8). |
| `tests/test_rtmp.py` | Written for PostHawk's checks (step 28). |
| `tests/test_scenes.py` | Written for PostHawk's checks (step 26). |
| `tests/test_screen_vision.py` | Written for PostHawk's checks (step 30). |
| `tests/test_sound.py` | Written for PostHawk's checks (step 32). |
| `tests/test_studio.py` | Written for PostHawk's checks (step 26). |
| `tests/test_twitch_chat.py` | Written for PostHawk's checks (step 23). |
| `tests/test_vtube_studio.py` | Written for PostHawk's checks (step 14). |
| `tests/test_wall.py` | Written for PostHawk's checks (step 34). |
| `tests/test_web.py` | Written for PostHawk's checks (step 20). |
| `tests/test_websocket.py` | Written for PostHawk's checks (step 14). One of its test values is the example printed in the WebSocket standard itself. |
| `tests/test_window.py` | Written for PostHawk's checks (step 9). |
| `tests/test_youtube_chat.py` | Written for PostHawk's checks (step 20). |
| `tools/bring_in_ai_files.py` | Written for PostHawk (step 16). Standard library only. |
| `tools/install_ai_python.py` | Written for PostHawk (step 41). Standard library only. The versions it asks for are the ones on the test PC; the address and SHA-256 sum of Python's installer are python.org's own (the sum from the installer's parts list there, step 91). |
| `tools/make_release_zip.py` | Written for PostHawk (step 42). Standard library only. |
| `tools/outer_wall.py` | Written for PostHawk (step 34). Standard library only. It runs netsh, Windows' own tool for firewall rules. |
