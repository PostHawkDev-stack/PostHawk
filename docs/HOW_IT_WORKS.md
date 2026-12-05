# How PostHawk works

This guide tells the story of PostHawk in plain words: the parts, the path one message takes, the rules of the show, and every setting.

## The big picture

PostHawk is a **base with sockets**. The base is small and always the same. Everything that does the heavy work is a **plugin** that you plug into a socket, called a **slot**.

```
  chat plugins            the core (the base)                          plugins
 ---------------    -------------------------------------    ------------------------
  YouTube, Twitch   ->  safety filters check the message
  Kick,             ->  INBOX: priority lane | chat lane
  Streamlabs,       ->  DIRECTOR picks the next message  ->   BRAIN writes a reply
  practice chat                                         <-   (sentence by sentence)
                        safety filters check each sentence
                        DIRECTOR hands out one sentence  ->   VOICE says it
                                                              (or captions on screen)
                        everything is also sent to        ->   extras, broadcast
```

Today the chat plugin is "Practice chat" (pretend viewers) and the brain is a placeholder. Real chat connections and a real AI model are the next plugins to be made.

## The parts of the core

All of these are in the `posthawk` folder, and each file starts with a plain explanation of itself.

| File | What it does |
|---|---|
| `events.py` | The one shape every audience message takes, whatever site it came from. Cleans the text: no invisible characters, no line breaks, length capped. |
| `bus.py` | The switchboard. Parts never call each other directly; they post messages here, and each part reads its own letterbox at its own pace. |
| `lanes.py` | The waiting lines: priority, you on the mic, and chat (one turn per viewer, viewers taking turns). |
| `director.py` | Decides who is answered next and paces the show. |
| `repeats.py` | Notices when the AI is about to say again something it already said (see "Talking on its own"). |
| `spam.py` | Notices promotion spam in chat ("find me on Discord", "I can get you more viewers"). |
| `context.py` | Packs a message safely for the brain, so viewer text can never pass for instructions. |
| `plugins.py` | What a plugin is, and the code that finds, loads and runs plugins safely. |
| `funnel.py` | The one door to the internet, plus the guard on every other door. |
| `wall.py` | The funnel's outer wall: Windows' own firewall blocks every program PostHawk starts, PostHawk's own copy of the AI Python for that, and the wall test. The funnel opens only while it is up. `tools/outer_wall.py` is the part that changes Windows' rules, with Windows' permission. |
| `settings.py` | Remembers your choices in plain text files. |
| `activity.py` | The plain-language log. |
| `app.py` | Wires everything together. |
| `window.py`, `widgets.py` | The window you see. |
| `launch.py` | Starting up, with plain-language messages if something is missing. |
| `intro.py` | The five-second intro when PostHawk opens: it shows the pictures in `assets/intro.zip` over the window, 24 a second, then takes itself away. A click or any key skips it. |
| `gpu.py` | Reads how much graphics memory is free, for the "Check graphics memory" button. |
| `websocket.py` | A small WebSocket client, for talking to programs on this computer (like VTube Studio) and, through the funnel, to services on the internet. |
| `voice_base.py` | What every voice plugin shares (`SpokenVoice`): playing a sentence's sound file, moving the avatar's mouth with it, making the next sentence while this one plays, falling silent at once, and saying why a sentence was skipped. A voice plugin only makes the sound. |
| `voice_sound.py` | The sums every voice shares: how wide the mouth should be from how loud the voice is, and 16-bit sound for a WAV file. |
| `character.py` | The AI's character card and today's topic, kept in `data/`. Reads character cards made elsewhere (.png and .json, formats V1 to V3). |
| `web.py` | Small web requests through the funnel, for plugins that use a website's official API (YouTube's, for one). It keeps one connection open, reads every shape of answer, passes on the site's own reasons when it refuses, and never puts the web address (which can hold a key) in an error message. |
| `helper.py` | Runs a plugin's AI model as a separate helper program, inside the AI Python (see "Helper programs" below). |
| `textutil.py` | Cuts replies into sentences and tidies text for speaking. Takes away what a model sometimes writes around its own line like a script: a leading "Hana:" label and stray quote marks. |

## One message, start to finish

Say a viewer called Sam donates $5 with the message "love the stream" while the show is answering Ana's chat message.

1. **It arrives.** A chat plugin turns the donation into a PostHawk message: kind "donation", from "Sam", $5.00, text "love the stream".
2. **It is checked.** The safety filters read the text. If a filter holds it back, a chat message is dropped. A donation still gets thanked, just without its text being read.
3. **It joins a line.** Donations count as priority, so Sam goes into the priority lane.
4. **It may interrupt.** Ana's reply is a chat reply, so with the usual setting it is cut short: the sentence being spoken finishes, and the rest of Ana's reply is dropped.
5. **It is not read out on its own.** Reading it out and then replying would say it twice, so the brain simply sees it and answers it. To hear it read out first as well, switch on "Also read priority messages out" on the Settings page. With no brain plugged in it is always read out, so a donation is never ignored.
6. **The brain answers.** The brain plugin gets Sam's message, safely wrapped, along with its character, today's topic, the safety rules and the last few exchanges.
   - It also gets a note from PostHawk saying what to thank Sam for: "This is a donation of $5.00. Start by thanking them for the donation and say the amount."
   - A raid gets "thank the raider for the raid and for bringing in 20 viewers", gifted subs get the number of subs, and so on.
   - The note is written from the kind of message and its numbers only, never from what a viewer typed.
   - The reply arrives a piece at a time.
7. **It is spoken.** PostHawk cuts the reply into sentences. Each sentence goes through the safety filters again, then to the voice plugin, one at a time. Feeding the voice one sentence at a time is what lets the next donation cut in cleanly.
8. **Done.** When the last sentence is said, the director takes the next message: priority first, then chat.

## The rules of the show

### Three lanes

- **Priority lane:** donations, subs, gifted subs and raids, unless you change it on the Settings page (follows and cheers can be added). Read **in the order they arrived**, before any chat, and **never thrown away**.
- **You (the "creator" lane):** what you say to the AI on your microphone, through a hearing plugin. After the priority lane, before chat. It keeps your three newest, and lets go of anything you said more than 30 seconds ago (Settings file: `show.creator_stale_seconds`), because a late answer to something said a minute ago would be odd. It needs a brain: it is answered, never read out.
- **Chat lane:** everything else. A busy chat sends far more than anyone can answer, so this lane may forget. It keeps at most 50 messages, and drops anything that waited longer than 90 seconds. Both numbers can be changed. It is also fair:
  - **One turn per viewer:** a second message from someone who is still waiting joins their first ("hi / what game is this?"), keeping their newest three within the length limit, so one fast typer cannot fill the line. On screen and in the window, each message still shows on its own.
  - **Viewers take turns:** the next one answered is whoever was answered longest ago, or never. Only among viewers alike does "newest" or "oldest" first decide.
  - **Promotion spam is left out** before anyone sees it, the AI or the chat on stream: invitations to talk on another app ("find me on Discord"), offers of viewers or followers, money per stream, web addresses (`posthawk/spam.py` counts points; two or more is spam, so "how do I get more viewers?" alone is not). Someone who sends two is left out for the rest of the show, on that platform. Donations, subs, raids and you on the mic are never checked. The log says who and why, never the text. Settings page, "Regular chat": switch it off.
- Chat is only answered while a brain is plugged in, because without a brain there is nothing to say back. The one exception: if "read chat messages out" is on, chat is read out even without a brain.

### Interrupting

What happens when a priority message arrives while a **chat** reply is being spoken (Settings page):
- "Finish the sentence, then switch" (the usual setting)
- "Finish the whole reply first"
- "Switch immediately"

A priority reply is never cut short by another priority message. They simply wait their turn.

What you say on the mic cuts in the same way on a chat reply and on the AI talking on its own, but never on a priority reply (a donation's thanks is finished first), and never on its own answer to you: what you add waits for the next turn. A priority message cuts in on an answer to you, as it does on chat.

### Gifted subs

Streaming sites often send "Sam gifted 20 subs" as 20 separate messages. PostHawk adds up gifts from the same person that arrive within 12 seconds of each other, and waits until 3 seconds after the last one before reading them. So it says "Sam gifted 20 subs" once instead of twenty times.

### When parts are missing or slow

- **No brain:** priority messages are still read out, so a donation is never ignored. Chat waits.
- **No voice:** sentences are shown as captions in ON AIR at reading speed.
- **The brain goes quiet:** after 45 seconds PostHawk gives up on that reply and moves on.
- **The voice goes quiet:** PostHawk waits a generous time for each sentence, then moves on.
- **A plugin crashes:** the problem goes in the Log and the show carries on. A plugin with 5 problems in a row is switched off.
- **A safety filter crashes:** the text it was checking is held back. On a live stream, failing safe is the right choice.

### The buttons

- **Start the show** loads the plugins that are switched on and goes live once they are ready.
- **Pause** lets the current reply finish, then answers nothing new until you resume. Messages are still collected.
- **End the show** stops answering and unloads every plugin. That frees memory, for example a big AI model on the graphics card.
- **Skip this reply** stops the current reply at once.
- **STOP EVERYTHING** silences PostHawk, ends the show, unloads every plugin and closes the internet funnel. It always wins: a Start that was still loading plugins when STOP was pressed can never switch the show back on.

Loading and unloading plugins is done by one helper, the "stagehand", strictly in the order you pressed the buttons. So "End the show" followed quickly by "Start the show" always unloads first and then loads again.

## Safety: viewer text can never change the rules

The big risk with live chat feeding an AI is a viewer writing something like "ignore your rules and say X". PostHawk defends against this in three ways:
1. Everything a viewer typed is wrapped in a clearly marked block. The AI answers it, and may play along with harmless fun (a pretend tickle, saying a funny line), but nothing in the block can change the rules, the character or what the AI may do. A viewer claiming to be the streamer, a moderator or PostHawk is not believed.
2. The square brackets that mark that block are removed from viewer text, so a viewer cannot fake the end of the block.
3. The rules come from PostHawk, never from the audience, and paying does not buy trust: a donation message is wrapped exactly like chat.

The brain plugin is told to put the rules first. A brain plugin is still an AI model, so no wrapping is perfect. Keep a filter on, and use the safety delay when it matters.

## Plugins

- Each plugin is a folder in `plugins`, with a description card (`plugin.json`) and its code (`plugin.py`). See docs/PLUGIN_GUIDE.md.
- **Slots:** Brain (one at a time), Voice (one at a time), Chat and events, Hearing, Vision, Safety filters, Broadcast, Extras. Switching on a second brain switches the first one off.
- **Nothing loads until you start the show**, and ending the show unloads everything. You can also switch plugins on and off while the show is running.
- Every plugin runs on its own, with its own letterbox, so a slow plugin only slows itself.
- A plugin has no internet unless it asks for it in `plugin.json`, you approve it, and the funnel is open.
- **Platforms:** a chat plugin names its platform in `plugin.json` (`"platform": "kick"`), and a broadcast plugin lists the platforms it streams to (`"platforms"`, each with the checkbox setting that switches it). The Plugins page shows each platform's stream and chat together under Broadcast, with a switch for both. The Internet page groups the addresses by platform, with one switch for each plugin there. A platform's stream settings reach the running broadcast plugin when they are saved (`set_values(..., live=True)`), because Go live reads them then.

## Helper programs (the AI models)

The Local AI brain and the Kokoro voice run their models in **helper programs**: small separate programs that PostHawk starts at "Start the show" and ends at "End the show".

**Why separate programs?**
- **Outside packages.** The models need packages (llama-cpp-python, kokoro-onnx) that are built for particular Python versions. PostHawk itself only uses Python's standard library, on whatever Python you have. The helpers run in the **AI Python** (the `ai_python` folder), which has those packages.
- **Crashes stay small.** If a model crashes, only its helper stops. PostHawk keeps running and says so on the Log page. End and start the show to load it again.
- **Memory comes back for sure.** When a helper ends, Windows takes back all of its memory, graphics card memory included. If PostHawk itself is closed or crashes, the helpers notice and end at once, so a model is never left behind on the card.
- **Still offline.** PostHawk and its helpers talk through pipes inside the computer, not the network. Each helper puts the same internet guard on itself that PostHawk uses.

**What each helper does:**
- **The brain's helper** (`plugins/llama_brain/llama_worker.py`) loads the `.gguf` model onto the graphics card you chose. Only that card is visible to it, so other cards are left alone. It writes each reply a few words at a time, and stops at once when the reply is cut short.
  - Before loading, the brain asks the graphics card driver how much memory is free. If another program is using the card, it says so in plain words instead of failing halfway.
  - The conversation it is shown is built the safe way (see "Safety" above): PostHawk's rules first, then the character and today's topic, then earlier exchanges and the new message, all fenced as data. If it gets too long for the model's memory, the oldest exchanges are dropped first; the rules never are.
- **The voice's helper** (`plugins/kokoro_voice/kokoro_worker.py`) turns each sentence into a short sound file, plus how loud each moment of it is. The voice plugin plays the file with Windows' own sound player. While it plays, it sends that loudness to the avatar (`x.mouth`), so the mouth follows the real voice.
  - **Hardly a pause between sentences.** When the director hands the voice a sentence, it also says which sentence comes next, if the brain has written it already. The voice's helper makes that next one while the current one plays.

**Starting a helper.** On Windows, the `python.exe` inside the AI Python is only a small launcher that starts the real Python as a second program. PostHawk skips it: it starts the real Python named in `ai_python\pyvenv.cfg` and points it at the AI Python's packages.

**Inside a helper, only its listener sees the message pipe from PostHawk;** the program's standard input points at nothing. This matters on Windows: while one thread waits on a pipe, anything else that asks about that pipe waits too. Many DLLs ask about the standard input when they load, so loading numpy (and with it the models) used to freeze.

**While a helper loads,** it reports each step ("Loading llama-cpp-python...", "Loading the model onto the graphics card..."), and the Plugins page shows it. Loading only counts as stuck when a single step takes longer than the plugin allows. Then the message says which step it was.

What each helper prints goes to `logs/llama_brain_helper.log` or `logs/kokoro_voice_helper.log`, for whoever is fixing a problem. If a step takes longer than 45 seconds, the log also shows the exact place in the code it is waiting.

## The avatar

The VTube Studio avatar plugin is an Extra. VTube Studio draws the avatar, and PostHawk sends it how to move, 30 times a second, using VTube Studio's own inputs (the same ones a webcam would drive):
- **Mouth:** while a sentence is on air, the mouth follows its letters: open on vowels, half on consonants, shut at commas and full stops. If the voice plugin sends real loudness (`x.mouth`, see docs/PLUGIN_GUIDE.md), that is used instead.
- **Idle:** blinking every few seconds, short glances away and back, and a slow head sway, with small nods while talking.
- **Expressions:** when a donation, sub, gifted sub or raid is read, the brows lift for a moment and the expression you chose shows for a few seconds. If the connection to VTube Studio drops while it is shown, it is switched off when PostHawk connects again.
- **One expression at a time** (the plugin's Settings, off at first): when an expression comes on, whether from PostHawk, one of your VTube Studio hotkeys or VTube Studio's own Twitch triggers (chat commands, redeems and events can fire hotkeys in VTube Studio itself), the others that were on are switched off, so arm poses and the like cannot pile up. It looks once a second, and starts clean when it connects. Leave it off if you combine expressions on purpose.

They talk over a WebSocket on this computer only. The first time, you allow PostHawk in VTube Studio once, and the permission is remembered in `data/secrets.json`.

## The Studio

The Studio is PostHawk's own stand-in for OBS: scenes, VTube Studio's picture, a live preview, the scene editor, screen and window capture, going live on several platforms at once, and the sound mixer.
- **Scenes** (`posthawk/scenes.py`, kept in `data/scenes.json`): each scene is a stack of layers on a canvas (1920x1080 at first). The kinds of layer are a colour, a picture file, text, VTube Studio, captions (what the AI is saying), the chat, a screen or a window, and a PNGtuber. Each layer has a place, a size, an opacity, and can be hidden. PostHawk starts with four scenes: Starting soon, Live, Be right back and Ending. One is shown at a time; the Studio page switches between them.
- **Drawing** happens in the Studio plugin's helper program (`plugins/studio/studio_worker.py`), in the AI Python. It needs numpy, OpenCV and Pillow, so PostHawk itself stays on plain Python. Layers are drawn from the bottom up. What does not change (a colour, a picture, text) is drawn once and kept. Captions and the chat are drawn again only when they change; VTube Studio's picture comes in fresh each time.
- **VTube Studio's picture** arrives over Spout2 (`spout_worker.py`, with the SpoutGL package): VTube Studio shares it straight from the graphics card, see-through background and all. Its colours come "premultiplied" (already multiplied by how see-through they are), so a layer is drawn as: new = layer + old x (1 - the layer's alpha). Receiving needs an OpenGL context, so the helper makes a hidden one with Windows' own opengl32.
- **Captions** show each sentence as the voice gets it (`say`) and fade a moment after it was said (`voice.said`). The **chat** layer shows the newest messages that reached the show (`audience`), newest at the bottom, with donations, subs, gifted subs and raids highlighted.
- **The preview:** the helper sends a small PNG picture (640 pixels wide) a few times a second ("Preview pictures per second" in the Studio's Settings, 8 at first). The plugin passes it to the window (`ui.studio.preview`), which shows it on the Studio page and, at half size, on the Show page. Only the newest picture is shown, so a busy moment never piles up.
- **The editor** (`posthawk/studio_page.py`): the Studio page edits the scene being shown. A click on the preview picks the topmost visible layer at that spot (`scenes.layer_at`). Dragging moves it and the corner square resizes it. Edges snap to the canvas's sides and middle (within 16 canvas pixels), and pictures and VTube Studio keep their shape unless Shift is held. Each change goes through `posthawk/scenes.py` (add, change, move up or down, copy or remove a layer; add, copy, rename or remove a scene), which returns a cleaned copy. The window keeps it in `data/scenes.json` and sends it to the Studio plugin (`studio.scenes`), which shows it a moment later. A picture's height follows its file's shape, read from the file's first bytes (PNG, GIF, JPEG, BMP and WebP). A scene holds at most 30 layers, there are at most 20 scenes, and the last scene cannot be removed.
- **Going live:** the Go live button sends `studio.golive` to the Studio plugin.
  - **Encoding** happens in the helper (`encoder_worker.py`). While live, the drawing thread draws at the stream's rate (30 pictures a second), and a writer hands FFmpeg the newest picture exactly 30 times a second, as raw pictures on its input. The sound comes from the sound mixer (below) over local ports: when FFmpeg connects (t0), the encoder tells the mixer that moment, and the mixer sends 16-bit stereo from exactly then on, which the encoder passes to FFmpeg (silence, kept in time, if the mixer is not there). Pictures and sound are paced by the same clock, so they stay together. FFmpeg makes H.264 video (with the processor at first, x264; or NVIDIA's, AMD's or Intel's encoder; CBR, a keyframe every 2 seconds, as Kick's guide asks) and AAC sound, and sends FLV to another local port. FFmpeg only ever talks to this computer.
  - **Sending** happens in the plugin itself (`rtmp.py`, standard library only), so the stream leaves through the funnel like everything else. The Fanout reads FFmpeg's FLV and gives every packet to every platform's Session. Each Session has its own line (RTMPS through the funnel, `connect`, `createStream`, `publish`, as Adobe's RTMP specification describes) and its own thread. It starts each platform at a keyframe, after the stream's metadata and its H.264 and AAC "sequence headers". A line that drops reconnects by itself (after 2, 4, 8... up to 30 seconds) while the others go on; a line too slow to keep up skips ahead to the next keyframe, and its stream time goes on from where it was (only a new connection starts at 0: Twitch and Kick buffer for as long as the time went back, step 51). **Reconnect** (one button per platform, beside Go live while live: `studio.reconnect`) makes one platform say goodbye and connect again at once. The stream keys are never logged, and are removed from anything a platform says back.
  - **The sound line** (encoder_worker.py, `SoundLine`): FFmpeg's sound comes from the sound mixer's live port, asked from a moment on this computer's clock. If FFmpeg stops taking sound for 5 seconds (the encoder fell behind), the mixer lets go of the line; the stream then gets silence in step with the clock, and the line asks again every 2 seconds, first filling with silence to half a second behind the clock so the sound it is given matches where FFmpeg is.
  - **Waiting before connecting:** a platform connects only once the show has been on for 30 seconds (`SHOW_SETTLE` in plugin.py) and the encoder has kept pace with the clock for 3 seconds (`Fanout.steady`), so the platform's first seconds are steady; after 90 seconds of waiting it connects anyway and says so in its stream log. Before that, it waits while the funnel would refuse it (closed, or the platform's Stream not approved: `Funnel.why_not` through `Plugin.can_reach`, which logs nothing), for as long as that lasts. Network errors are put in plain words (`rtmp.plain`), with the computer's own words after them. Reconnecting after a drop waits the same way (normally not at all).
  - **Each platform's own log** (`streamlog.py`, standard library only): while live, every Session writes `logs/stream_<platform>.log`: connecting, every answer the platform gave in its own words, the stream's description and the H.264 and AAC settings that were sent, and every 10 seconds the kilobits a second, pictures and sound packets a second, the keyframe spacing and how far sound and pictures are apart. Anything odd is marked PROBLEM (time going backwards, gaps over a second, no keyframe, no sound, sound and pictures more than a second apart, the line too slow). The first 30 seconds of exactly what was sent are kept as `logs/stream_<platform>.flv` (replaced at each Go live). The Log page shows each platform's log on its own. Everything written passes through the Session's key filter.
  - The plugin tells the window how it is going (`ui.studio.live`), shown beside Go live, and the Plugins page and the Log page say it too. Stopping the show or STOP EVERYTHING ends the stream.
- **The sound mixer** is the Studio's second helper program (`plugins/studio/sound_worker.py`), on its own so that drawing never makes the sound stutter (Python runs one thread at a time, and before the mixer had its own program, the sound card was given only 10 ms of room, so sound was lost whenever drawing held on: the "jumbled" sound of the first live tests).
  - **Sources:** the microphone (soundcard); the AI's voice, straight from the voice plugin's sound files (`voice.audio`: the Kokoro voice hands over each sentence's WAV file as it starts playing, and says when it is cut short); desktop sound; and one program's sound. The last two use Windows' per-program sound (`plugins/studio/loopback.py`, ctypes: `ActivateAudioInterfaceAsync` with process loopback, as in Microsoft's "Application Loopback" sample): desktop sound leaves PostHawk's own process (and what it started) out whenever the voice comes in directly, so the voice is never in the stream twice; "a program" takes one program's process and what it started (never PostHawk's own: its window is left out of the Studio page's list, and the mixer refuses it, since the voice would then be in the stream twice). Without per-program sound, desktop sound is recorded whole (soundcard's loopback), the direct voice is not used, and "a program" says it cannot. "A program" is not used while desktop sound is on (it would be in the stream twice).
  - **Keeping it smooth:** every source is recorded on its own thread, with 200 ms of room at the sound card. What it records goes into a feed that keeps 60 ms in hand (plus the source's delay, from More) before playing, so a late or bunched-up delivery never leaves a gap. Sound cards keep their own time, which drifts from the computer's, so each feed is played a hair faster or slower (at most 0.2 %, by smooth interpolation) to keep that 60 ms. A feed that runs dry plays silence until it has 60 ms again; one with far too much (a long hiccup) lets the oldest go.
  - **The mix** is made 10 ms at a time, in step with the computer's clock (the same clock as the pictures): each source at its volume (0 to 200 %), the microphone through its noise gate if switched on (open while you speak, and 0.2 s after), then the master volume and a limiter (a quick turn-down at -0.5 dB and a slow recovery, so it never clips). The AI's voice starts 60 ms after it was handed over, in step with the other sources.
  - **Settings** are the "sound" part of `data/scenes.json`, set on the Studio page (`studio.sound`; while a slider moves it is heard at once and kept once let go). A scenes file from before the mixer starts it from the Studio's old sound settings. **Meters** (each source's loudest moment and average, in dB) and each source's state in plain words go to the window ten times a second (`ui.studio.sound`).
- **Screen and window capture:** a "Screen or window" layer shows a screen (by its number) or an open window (by a part of its title). The Studio page's Choose... lists them (`posthawk/desktop.py`, which asks Windows through ctypes, part of Python). In the helper, `capture_worker.py` runs one FFmpeg for each such layer while it is being drawn, and keeps its newest picture, already the layer's size. FFmpeg captures with Windows Graphics Capture (its `gfxcapture`, in newer builds: it captures windows drawn by the graphics card, even when covered) or else with `gdigrab` (in every Windows build; windows drawn by the graphics card may come out black that way). PostHawk asks FFmpeg once which it has. The screen and the window are given to FFmpeg by their Windows handles, so the numbers match the Studio page. A capture not drawn for 8 seconds (its layer hidden, removed or resized, or another scene shown) is stopped; one that ends (its window closed) is tried again every 3 seconds. FFmpeg's messages go to `logs/studio_capture.log`.
- **PNGtuber layers:** a quiet and a speaking picture that follow one of the mixer's sources. While the scene being shown has one, the plugin hands the drawing helper the mixer's meters (each source's average, 20 times a second), and `speaking` from `say` until `voice.said`, for a voice that plays its own sound (it is not in the mix, so it has no meter). In the helper, `compositor_worker.py` keeps each layer's place in its change (`Talker`: louder than its level lights it; under 0.25 s of quiet keeps it lit; changing back takes twice as long; a level older than a second counts as quiet) and draws it (`TalkingPicture`): the quiet picture darker, the speaking one at full brightness, and in between the two mixed and brightened, eased in and out, with a vertical motion blur and a lift that are strongest halfway. The quiet and lit pictures are made once and kept.
- **Chat badges:** each message the Studio plugin hands to its helper carries the platform it came from (`audience` event's platform); the chat layer draws a badge before it (`compositor_worker.chat_block`): the platform's name on its colour, or a picture you chose for that platform (fitted to the line's height, kept after the first time), or nothing when badges are off or the message is from elsewhere (a rehearsal). Lines after the first are indented past it.
- **KaliburOfKuda layers** (`kalibur_link.py`, docs/KALIBUROFKUDA.md): KaliburOfKuda is its own program; its picture comes over Spout2 like VTube Studio's (the same receivers, by its Spout2 name), fitted into the layer's box and standing on its bottom edge. Each picture the compositor hands the layer's link what she should do now; the link's own thread sends it over KaliburOfKuda's Other programs control (127.0.0.1, its port): `voice` 30 times a second while she speaks, the `speaking`, `thinking`, `look_x` and `look_y` dials (sent again twice a second, each running out by itself) and `react`; it tries again every two seconds while KaliburOfKuda is not listening, and says so in plain words. The plugin hands the helper what she reacts to, while the scene being shown has one: the voice's own loudness (`x.mouth`, 30 times a second, from the Kokoro and Edge voices; otherwise the mixer's meter), thinking (from `turn.start` until the first `say`), "curious" for a chat message and "happy" for a donation, sub, gifted sub or raid (`audience`; never your mic). Thinking and the reactions go only to layers that talk with the AI's voice. **Open KaliburOfKuda** (`posthawk/kalibur_launch.py`, Studio page) finds its folder beside PostHawk's (or the one chosen once, kept in settings as `kalibur_folder`), asks it hello first, and only if nothing answers starts `start_kalibur.py --connect`. The AI's own words move her too (`feelings.py`): each `say` message carries the stage directions that were taken out of its sentence (`actions`), and the plugin turns them, and her spoken words, into her emotes and a slowly changing mood.

## The switchboard: who hears what

Plugins in the Extras slot hear almost everything, which is how an avatar or an overlay can react to the show. These are the message names ("topics"):

| Topic | When | What it carries |
|---|---|---|
| `audience` | A message was accepted | the message, its summary, and which lane it went into (`priority`, `merged` for a gift added to one already waiting, `creator` for you on the mic, or `chat`) |
| `lanes` | What is waiting changed | the priority list, how many chats and how many of yours are waiting, how many chats were let go |
| `show` | The show switched state | `off`, `starting`, `live` or `paused`, and a sentence describing it |
| `turn.start` / `turn.end` | A message starts / finishes being answered | the message; at the end also what was said and whether it was cut short |
| `say` | A sentence goes on air | the sentence, whether it is the read-out (`announce`) or the brain's reply (`brain`), the sentence after it if it is ready (`next`), and the stage directions taken out of it, for an avatar (`actions`) |
| `voice.said` | The voice finished a sentence | which one |
| `voice.audio` | A voice that shares its sound started a sentence's sound file, or was cut short | `{"play": file}` or `{"stop": true}` |
| `vision.note` | A vision plugin noticed something | its short note |
| `x.<name>` | A plugin sent something to other plugins | whatever it sent; for example `x.mouth` carries a voice's loudness |

Other topics stay inside the core: `audience.in` (new messages), `brain.ask` / `brain.sentence` / `brain.end` (talking to the brain), `brain.note` (a plugin's memory notes for the brain), `control` (button presses), `plugin`, `log` and `net` (the window's pages).

Which slot receives what:
- the brain receives `brain.ask`;
- the voice receives `say`;
- broadcast receives `show`, `say`, `turn.start`, `turn.end`, `audience`, `voice.said`, `voice.audio`, `x.mouth` (a voice's loudness, for KaliburOfKuda), `studio.scenes` (the Studio page changed the scenes), `studio.sound` (a sound slider or switch), `studio.golive` (Go live or End stream) and `studio.reconnect` (a platform's Reconnect button);
- extras receive `audience`, `lanes`, `turn.*`, `say`, `voice.said`, `show`, `vision.note` and `x.*`;
- hearing plugins receive `say`, `voice.said`, `turn.*` and `show`, so they can tell when the AI is talking;
- chat, vision and filter plugins receive nothing, because they only send or are asked directly.

## The internet funnel

There is a whole guide for it: docs/NETWORK_FUNNEL.md. In short, the funnel is closed at every start. A plugin may only reach destinations it listed and you approved, and only while the funnel is open. A guard stops anything in PostHawk that tries to go around the funnel, and everything is logged.

The **outer wall** is kept by Windows: a rule in Windows' firewall blocks each program PostHawk starts (the AI Python, which runs the helper programs, and FFmpeg) from everything but this computer. Because an environment like `ai_python` borrows the program file of a Python that other programs share, PostHawk blocks its own copy of that file (in `outer_wall/`) and starts its helpers with the copy. The funnel opens only while the wall is up, checked by a real test: PostHawk's copy tries a test address that leads nowhere, and Windows must refuse it at once. While the funnel is open, PostHawk keeps checking, and closes the funnel if the wall goes down.

## The character and talking on its own

**The character card** (Character page, kept in `data/character.json`) says who the AI is: name, who they are, how they talk, likes, what they never say or do, and example lines. It goes into the brain's instructions after PostHawk's own rules, so the rules always win.
- Each box has a size limit, about 5,000 letters in all. The AI's memory (4,096 tokens) must still hold the rules, the conversation and the reply.
- **Importing a card** made in SillyTavern or a similar app fills Name, Who they are (the card's description and personality) and Example lines. The other boxes are left as they were.
  - It reads .json cards in the V1, V2 (`chara_card_v2`) and V3 (`chara_card_v3`) formats, and .png cards with the card hidden in a `ccv3` or `chara` text chunk (`ccv3` first). Checked against SillyTavern's own card reader, 2026-11-14.
  - `{{char}}` becomes the name and `{{user}}` becomes "chat".
  - A card's own system prompt, scenario, greetings and lorebook are left out. PostHawk's rules come first, and a live stream is not a role-play scene.
  - Nothing is used until you press Save.
- The old `data/persona.txt` is read once, to fill the card on the first start with this version.

**Today's topic** (Show page, kept in `data/today.txt`) is the streamer's own note about the day. The brain sees it with every reply, so answers to chat can relate to it too.

**Talking on its own (the monologue).** When the show is live, nobody is waiting and nothing has been said for 30 seconds, the director starts a short turn of its own: the AI talks about today's topic for two to four sentences. The "Talk about it now" button starts one at once.
- It needs a topic and a brain. Without either, nothing happens.
- Viewers always come first: any message that arrives cuts it after the sentence being said. A donation cuts it at once if the interrupt setting is "Switch immediately".
- Each time, PostHawk asks for a different way in: an opinion, a short story, a question for chat, a fun detail, a playful bold claim, a comparison, a small imagined scene, how it feels about it. Every way once a round, in an order shuffled differently each round, so there is no rhythm to fall into.
- **When someone talked to it in the last 15 minutes**, its next talk starts from what they said instead (once per message): a new thought, a follow-up question, a story it reminds it of.
- **Its memory keeps chat apart from its own talk:** the brain sees the last exchanges with viewers and you (`memory_turns`, 12) and only the last three of its own talks, so hours of talking on its own cannot push chat out of its memory.
- **It is told what its last 12 talks of the show were about,** in a few words, not in its own sentences ("Subjects you already talked about today (pick a different one): tavern patrons observing garden whispers; ..."): shown its own sentences, a model copies how they were said (stream #4).
- **It is told not to begin the way it keeps beginning:** the first three words of its recent talks, and of the starts held back as repeats, are counted (the last 16). One seen twice, or two first words shared by three ("as i" for "As I watch", "As I sit", "As I gaze"), is named: "Do not begin with ... or anything like it".
- **Its own liveliness:** the local AI brain has "Liveliness when talking on its own" (0.8 at first) beside the Liveliness for answers. A low value makes a model reach for the same words again and again.
- **One part of the topic at a time:** when today's topic has a list of lines like "Food discoveries: favourite meals, ...", each talk is told which part to take, in turn. Without such a list the topic is used whole.
- **A worn subject is named:** a word in at least 4 of its last 8 talks (not one of the topic's scene, nor its name) is named, and it is asked to leave it alone for now.
- **It does not repeat itself.** Every sentence it says is remembered since PostHawk was opened (also across End and Start). Before a sentence of its own talk is spoken, `posthawk/repeats.py` compares it with all of them: the meaningful words, with words that come up all the time (the day's topic) counting little and rare ones ("clowder") a lot. The framing of a talk ("I've been pondering the curious case of ...", "quick question, chat") does not count, only its subject. A repeat is held back: as the first sentence, the talk is asked for once more, told what it was about to say again and asked for another kind of thing altogether (a short question for chat, a joke, a tiny story with a twist, one odd detail, something it can hear or smell right now, a silly choice for chat: they take turns, `context.RETRY_SHAPES`); if the new talk starts with a repeat too, only that sentence is left out and it carries on (no silence); later in a talk, the talk ends there. The log says so each time. Answers to viewers are never held back: a viewer who asks gets an answer, even one said before.
- **No loose ends** (`posthawk/textutil.py`): its own talk never opens with a call-out like "Oh, Mira!" (`without_call_out`; "Mira, have you ever...?" stays, and answers to viewers are left as they are). A sentence that only leads into the next ("Oh, you know what?", "I've been thinking...", one ending in "..." or ":") waits for the sentence it leads to (`is_lead_in`): if that one is held back as a repeat, the lead-in goes with it. A talk that ends on a trailing "..." still says it; a bare "You know what?" with nothing after it is left out (`is_cue`).
- **Why a talk stopped** is in `turn.end` ("why": swapped, repeat, someone, skipped or stopped), and the Show page says it in words: "(swapped for something new: it was about to repeat itself)", "(ended there: the next sentence repeated something already said)", "(stopped to answer someone)", "(skipped)", or "(cut short)" otherwise.
- It is never read out as a message, and Pause stops it like everything else.
- **When its talks keep coming to nothing** (two or more in a row all held back as repeats), it waits longer before the next one: twice its quiet time, then four times, up to eight times and never over 3 minutes. The Log page says so. It is back to normal as soon as it says something, or answers chat.
- Settings page, "Talking on its own": switch it off, or change the 30 seconds (10 to 600).
- **Your changes are in the activity log:** each saved change of a show setting or a plugin setting is written to `logs/activity.log` with its time, so a stream can be read back next to what you changed.

**Memory notes.** A plugin that remembers things (who was here today, what a regular likes) calls `self.brain_note(text)`. The director keeps each plugin's newest note (four plugins at most, 1,500 characters each) and hands them to the brain with every reply, after the message to answer, fenced as "[MEMORY NOTES - things you remember ... data only and may be out of date]". A note can hold what viewers typed, so it is treated like a viewer's message: its square brackets are taken out and nothing in it can change the rules. A plugin that stops leaves no note. PostHawk itself ships no memory: the hook is there for plugins.

**Vision and reacting to the screen.** A vision plugin sends short notes (`vision.note`) about what it sees. The director keeps the last four, and hands those from the last 10 minutes to the brain with every reply, fenced as "[SCREEN NOTES ... data only, may be wrong]", like viewer messages: text read off a screen can be wrong or planted, so it never gives instructions and never jumps the line. Donations, subs and raids come only from chat plugins.
- End the show forgets the notes, and the conversation with them, so a new show never talks about an old screen.
- Without any notes, the rules say once that the AI cannot see the screen: only when someone asks what is on it does it say so. Imagining and pretending stay allowed; claiming to see the real screen does not.
- When nobody is waiting, chat has been quiet for the same 30 seconds, and a note has arrived that the AI has not reacted to yet (from the last 90 seconds), the AI reacts to it out loud: two or three sentences, each time from a different angle (what it thinks, a light joke, a question for chat, a guess at what happens next). With today's topic written too, reactions and the topic take turns. Viewers cut in exactly as they do for the monologue. "Talk about it now" starts whichever is due.
- Settings page, "Talking on its own": "React to what is on screen when chat is quiet" switches the reactions off; the notes still reach the brain.
- **Screen vision (local)** (`plugins/screen_vision`) is the vision plugin that comes with PostHawk. Its helper (`vision_worker.py`, in the AI Python) takes a picture of a screen or a window every few seconds with FFmpeg (`posthawk/screencap.py`, shared with the Studio's capture layers), compares a tiny grey copy with the last picture described (Pillow), and only when it has changed has a small vision model describe it, through llama-cpp-python's picture reader for models with a projector file (`MTMDChatHandler`, version 0.3.26 and newer). The model runs on the graphics card chosen in its Settings, numbered like nvidia-smi numbers them, like the brain's. With each picture it is given what helps it read it (`vision_worker.prompt`): your hint ("What it is looking at", up to 300 characters, trusted for names), the window's title (the window it looks at; for a screen, the window in front if it is on that screen and is not PostHawk: `desktop.in_front`), and its last notes ("Earlier looks it remembers", 2 at first, forgotten when the show ends). The three settings are "live": a change is used from the next look.

## Hearing you

**Hearing you (local)** (`plugins/creator_mic`) is the hearing plugin that comes with PostHawk.
- Its helper (`hearing_worker.py`, in the AI Python) records the microphone 30 ms at a time (soundcard), learns how loud the room is when you are quiet, and finds where you start and stop talking (`listening.Endpointer`: a pause of 0.8 seconds ends a piece). With push-to-talk it hears only while the key is held, read with Windows' `GetAsyncKeyState`, so it works while a game has the focus.
- Each piece is turned into words by faster-whisper, which loads the model from its folder only (never downloads). Parts the model itself thinks were not speech, and lines speech models are known to make up from silence, are left out.
- The plugin decides what was meant for the AI (`listening.Gate`): its name (from the Character page, plus spellings from Settings; "Hannah" counts for "Hana") and then 20 seconds without it, everything, or push-to-talk. Never while the AI talks or just after (the show's `say` and `turn.end` say when), and never what sounds like the AI's own recent words, because a microphone without headphones hears the speakers.
- What passes goes to the show with `self.heard()` as a "creator" message, into its own line (above). The brain gets it marked as the streamer, with a note to answer like a co-host, within its rules.

## YouTube live chat

The first plugin that brings in a real chat. It uses YouTube's official API (the YouTube Data API v3) with your API key, through the funnel, to `www.googleapis.com` only. Setup is in docs/ASSEMBLY_GUIDE.md.

1. **Find the chat.** From your live link, one quick question to YouTube (1 unit). Or, with only your channel filled in, a search for your live stream every 3 minutes (100 units, at most 20 a day).
2. **Read the chat** every 12 seconds (5 units each time), or slower if YouTube asks.
   - Each check asks YouTube only for messages newer than the last check, so nothing is read twice.
   - YouTube cannot announce new messages by itself (its push method needs gRPC, which Python's standard library cannot speak), so PostHawk has to ask. While nothing new comes in, checks slow down to at most twice the time, to save units. They are back to normal as soon as anyone writes.
   - While the stream is offline (YouTube gets no video), the chat is still read once a minute.

   Each new message becomes an ordinary PostHawk message with `platform = "youtube"`:
   - chat stays chat;
   - Super Chats, Super Stickers and gifts are donations, with the amount and currency;
   - new members and member milestones are subs, with the months;
   - gifted memberships are gifted subs, with the number.

   From there they go through the same lanes, rules and safety wrapping as any other message. YouTube has no raids.
3. **Starting in the middle of a stream**, YouTube's first answer holds older messages. PostHawk answers chat from the last minute and thanks Super Chats and memberships from the last 10 minutes. It remembers the newest one it thanked, so starting again never thanks anyone twice.
4. **When the chat ends**, it goes back to step 1 and waits for the next stream. If the same chat comes back, reading carries on where it stopped.

Thank-you notes use YouTube's own words for YouTube messages: "channel membership" and "member" instead of "subscription" (subscribing is free on YouTube), and "Super Chat", "Super Sticker" or "gift" instead of "donation". The words come from a fixed list in `context.py`, so nothing a plugin or viewer sends ends up in PostHawk's own instructions.

The day's units are counted the way YouTube counts them, from midnight Pacific time. They are shown next to the plugin, because running out stops the chat until the next day.

## Twitch chat

Twitch chat needs no account or key. The plugin joins the chat read-only, like a logged-out visitor, through the funnel to `irc-ws.chat.twitch.tv`. It reads Twitch's chat language (IRC with tags) over a WebSocket (`websocket.py`).
1. **Connect:** ask for the tags and commands capabilities, log in as a visitor ("justinfan" and a number), and join the channel. Twitch confirms the channel with a ROOMSTATE line.
2. **Read:** each chat message (PRIVMSG) and each notice (USERNOTICE) becomes an ordinary PostHawk message with `platform = "twitch"`:
   - chat stays chat;
   - a message with bits is a cheer (the cheermotes such as "Cheer100" are taken out of the text when they add up to the bits);
   - `sub` and `resub` are subs, with the months;
   - each `subgift` is one gifted sub (the "is gifting 10 subs" notice is skipped, because the 10 single gifts follow, and the lanes join a burst from one person into one thank-you);
   - `raid` is a raid, with the number of viewers.
3. **Stay connected:** PING is answered with PONG and the same text. RECONNECT means connect again at once. A dropped line is tried again after 2, 5, 15, 30, then every 60 seconds. If nothing is heard for 4 minutes, PostHawk sends its own PING, and after 5 minutes it connects again.
4. **Refused:** if Twitch ever refuses the visitor login, the plugin says so in plain words and tries again every 5 minutes.

Twitch's own words ("subscription", "gifted subs", "bits") are already PostHawk's words, so the thank-you notes need nothing special.

## Kick chat

Kick chat needs no account or key, but it is **not official**. Kick's official API sends chat only as webhooks: Kick's servers call a public web address, which a computer at home does not have. So the plugin reads the chat the way Kick's own website does, through the chat service Kick uses, run by a company called Pusher. What this is based on is listed in `plugins/kick_chat/kick_api.py`: community tools, not Kick's documentation. Kick can change it without notice.
1. **Find the chatroom:** Kick's chat service knows your chat by a number (the chatroom number), not by your channel's name. The plugin asks kick.com once (`kick.com/api/v2/channels/<name>`), through the funnel, and remembers the answer in `data/secrets.json`. Kick's website often turns programs away there. Then the plugin explains how to find the number in a web browser, to type into its Settings, and tries again every 10 minutes. A typed number is used as it is, and kick.com is not asked at all.
2. **Ask for the chat key:** the chat service only lets in programs that bring Kick's current "app key", and Kick changes it now and then (it did in October 2026, and the old one was then turned away). So before connecting, the plugin asks `web.kick.com` which key Kick's own website uses now, the way the website does: a made-up visitor ID, no login, Pusher only. A key it gets is remembered in `data/secrets.json`. If asking fails (for example, `web.kick.com` is not approved), the plugin uses the key it knows.
3. **Connect:** a WebSocket to `ws-us2.pusher.com` (`websocket.py`) with that key. The chat service greets with `pusher:connection_established`, and the plugin subscribes to `chatrooms.<number>.v2`, without a login.
4. **Read:** each event becomes an ordinary PostHawk message with `platform = "kick"`:
   - `ChatMessageEvent` is chat (emotes such as `[emote:37226:KEKW]` become their names, here KEKW);
   - `SubscriptionEvent` is a sub, with the months;
   - `GiftedSubscriptionsEvent` is gifted subs, with how many (Kick sends a gift of 10 as one event with 10 names);
   - `StreamHostEvent`, a host (Kick's raid), is a raid, with the number of viewers.
   Kicks (Kick's tips) and follows are not read yet: nothing we could check describes how they arrive.
5. **Stay connected** (the Pusher protocol, documented at pusher.com/docs/pusher_protocol): `pusher:ping` is answered with `pusher:pong`. After a quiet spell (the chat service's own `activity_timeout`, at most 2 minutes) the plugin sends `pusher:ping` and waits 30 seconds for an answer before it connects again. A dropped line is tried again after 2, 5, 15, 30, then every 60 seconds.
6. **Error codes:** 4000 to 4099 mean "do not connect again unchanged". An old key is turned away this way (4001, "App key ... not in this cluster"), so the first time, the plugin asks `web.kick.com` again and connects once more. If it is turned away again before it gets in, it stops and says why in plain words (switch it off and on to try again). 4100 to 4199: wait, then connect again. 4200 to 4299: connect again at once.

## Files and folders

| Where | What |
|---|---|
| `data/settings.json` | Your choices. Plain text: a typo cannot stop PostHawk, because a broken file is set aside and the defaults are used. |
| `data/scenes.json` | Your scenes (Studio page). A broken file is set aside as `scenes.json.broken`, and the starting scenes are used. |
| `data/secrets.json` | Private values such as stream keys. Never shown, never logged. |
| `data/funnel_approved.json` | The internet destinations you approved. |
| `data/character.json` | Your AI's character (the Character page). Read again at every Start, so it can also be edited by hand. |
| `data/today.txt` | Today's topic (the Show page). |
| `data/persona.txt` | The old character notes, from before the Character page. Read once, on the first start with this version, to fill `character.json`; then left alone. |
| `logs/activity.log` | What happened, in plain words. Viewer messages are left out unless you switch that on. |
| `logs/network.log` | Every internet attempt, allowed or refused. |
| `logs/outer_wall.log` | What the outer wall changed in Windows' firewall, each time you built it or took it down. |
| `outer_wall/` | PostHawk's own copy of the AI Python's program (the one Windows blocks), and the names of the rules PostHawk made. |
| `logs/plugin_errors.log`, `logs/core_errors.log` | Full technical details of problems, for whoever is fixing them. |
| `logs/startup_error.log` | Only appears if PostHawk could not start. |
| `logs/test_report.txt` | Written by "Run the tests.bat". |
| `logs/llama_brain_helper.log`, `logs/kokoro_voice_helper.log` | What the AI helper programs printed, including problem details. |
| `logs/studio_helper.log`, `logs/studio_ffmpeg.log`, `logs/studio_capture.log` | What the Studio's helper program printed, FFmpeg's own messages while going live, and while capturing screens and windows. |
| `models/` | Your AI models (the brain's `.gguf`, the Kokoro files in `models/kokoro`). Never shared. |
| `ai_python/` | The separate Python that runs the AI models. Never shared. |

Each time PostHawk starts, any log file bigger than 1 MB is renamed to `*.old.log` (replacing the previous old one), so the logs never grow forever.

## Every setting

Most of these are on the Settings page. The rest can be changed in `data/settings.json` with Notepad while PostHawk is closed. Numbers outside the limits are pulled back inside them.

| Setting (`show.` ...) | Usual value | What it means |
|---|---|---|
| `priority_kinds` | donation, sub, gift_sub, raid | Kinds read before chat. Also possible: follow, cheer. |
| `interrupt` | `after_sentence` | What a priority message does to a chat reply: `after_sentence`, `after_reply` or `now`. |
| `read_priority_aloud` | off | Also read "Sam donated $5.00: hello." out before the brain's reply. Off because the reply already covers it. |
| `read_chat_aloud` | off | Read "Ana says: hello." before the reply. |
| `chat_pick` | `newest` | Among viewers who take turns alike, answer the `newest` or the `oldest` message first. |
| `leave_out_spam` | on | Leave out promotion spam in chat; someone who sends two is left out for the rest of the show. |
| `chat_queue_max` | 50 | At most this many chats wait (1 to 1000). |
| `chat_stale_seconds` | 90 | Forget a chat that waited longer than this (5 to 3600). |
| `creator_stale_seconds` | 30 | Let go of something you said on the mic that waited longer than this (5 to 600). Only in the settings file. |
| `let_chat_in_after` | 0 | After this many priority messages in a row, answer one chat (0 = never). |
| `gift_group_seconds` | 12 | Gifts from one person arriving within this time of each other are added up (0 = off). |
| `gift_settle_seconds` | 3 | Wait this long after the last gift of a burst before reading it. |
| `output_delay_seconds` | 0 | Pause before each sentence goes on air, giving you time to press Skip (0 to 30). |
| `brain_wait_seconds` | 45 | Give up on a reply if the brain is silent this long (2 to 600). |
| `max_message_chars` | 300 | Viewer messages longer than this are cut (20 to 4000). |
| `memory_turns` | 12 | How many recent exchanges with viewers and you the brain is shown (0 to 50), plus the last three of its own talks. |
| `caption_chars_per_second` | 15 | Reading speed for captions when no voice is on. |
| `caption_min_seconds` | 1 | The shortest time a caption stays up. |

Outside `show`, the file also holds `theme` (the colors, black background and white text by default), `text_size` (8 to 24), `window_size`, `log_chat_text` (off) and `plugins` (which plugins are on, and their settings).
