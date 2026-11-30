# Quick start

PostHawk is the base for an AI streamer. It collects your live chat, decides who is answered first, and passes everything to plugins: a brain (the AI), a voice, chat connections and more.

## The first ten minutes

On Windows, double-click **Start PostHawk.bat** to open PostHawk. **Make a desktop shortcut.bat** (once) puts a shortcut with PostHawk's icon on your desktop.

PostHawk opens with a five-second intro: the ouroboros turning in flames. A click or any key skips it. To switch it off, go to Settings, WHEN POSTHAWK OPENS.

1. On the Show page, press "Start the show". PostHawk loads every plugin that is switched on, then goes live.
2. At the bottom of the Show page, type a name and a message, then press a Rehearse button: Chat, Donation $5, Sub, Gift x5 or Raid.
3. Watch the three boxes:
   - UP NEXT: donations, subs, gifted subs and raids waiting to be read. They always go before regular chat.
   - ON AIR: what is being said right now.
   - CHAT AND EVENTS: everything that came in. A star marks the priority ones.
4. Send a chat message and then a donation straight after it. The donation is answered first.
5. Press "Gift x5". Five gifted subs arrive one by one and are read once, as "gifted 5 subs".

Out of the box the brain is a placeholder. It answers with fixed test lines and is not an AI. "A real AI brain and voice" below plugs in a real one.

## The buttons

- Start the show: loads the plugins that are switched on and starts answering. While live, the same button pauses and resumes.
- Pause: the reply being spoken finishes, then nothing new is answered until you resume. Messages are still collected.
- End the show: stops answering and unloads every plugin. That frees memory, for example on your graphics card.
- Skip this reply: stops the current reply at once.
- Talk about it now: the AI talks about today's topic as soon as nothing else is waiting.
- STOP EVERYTHING (red, top right): silence, show off, every plugin unloaded, internet funnel closed. Use it if anything goes wrong on stream.

## Your AI's character and today's topic

- **Character page:** who your AI is: name, who they are, how they talk, likes, what they never say or do, and a few example lines. Press Save, and it is used from the next reply.
- **"Import a character card..."** fills Name, Who they are and Example lines from a .png or .json card made in SillyTavern or a similar app. The card's own system prompt and role-play scene are left out, because PostHawk's safety rules always come first. Check the boxes, then press Save.
- **Show page, "Today's stream":** write what today is about, for example "Opening the new card set and ranking the best pulls". When chat has been quiet for 30 seconds, the AI talks about it for a few sentences. "Talk about it now" makes it start at once. Any viewer message cuts in after the sentence being said.
- Tip: write the topic with a list of lines like "Food discoveries: favourite meals, strange dishes". Each talk then takes one of them in turn, so it does not stay on one subject.
- It keeps its own talk fresh over a long stream: after someone talks to it, its next talk starts from what they said; and it does not repeat itself (a sentence it already said is held back, and it is asked for something new; the Log page says so each time).
- Settings page, "Talking on its own": switch it off, or change the 30 seconds. With the topic box empty, the AI only answers chat.
- Chat is fair and kept clean: each viewer has one turn waiting (a second message joins their first), viewers take turns, and promotion spam ("find me on Discord", "I can get you more viewers") is left out; whoever sends two is left out for the rest of the show. Settings page, "Regular chat", can switch the spam check off.

## Hearing it

Go to Plugins, then Voice, and switch "Windows built-in voice" ON. It sounds robotic, but it needs no download and no internet. With no voice plugin on, replies show as captions in ON AIR.

## A real AI brain and voice

The "Local AI brain (llama.cpp)" plugin runs a language model such as Gemma 3 12B on your graphics card. The "Kokoro voice (local)" plugin speaks with a natural voice. Both work offline.
1. **Get the files.** If another AI app on this computer already has them, double-click "Bring in AI files.bat" and drag that app's folder into the window. Otherwise, double-click "Install AI Python.bat": it sets up the AI Python and every package the plugins need (it asks before downloading), and docs/ASSEMBLY_GUIDE.md says where to get the models.
2. **Switch them on.** On the Plugins page, switch on "Local AI brain (llama.cpp)" under Brain and "Kokoro voice (local)" under Voice. Each one replaces the placeholder in its slot.
3. **Start the show.** The model takes about a minute to load onto the graphics card. The Plugins page says when it is ready, and the show goes live after that.
4. **Rehearse** a chat message and a donation, as above.
- **End the show** unloads the model, so the graphics card is free for other programs again.
- If the card is busy, for example because another AI app is using it, the brain says so and does not load. Close that app, then start the show again.
- **Settings:** the brain's "Graphics card number" (0 is the first card, as nvidia-smi counts them). The voice's "Voice, or a blend of voices", for example `af_nicole:0.7+jf_tebukuro:0.3`.
- With VTube Studio on, the avatar's mouth follows the Kokoro voice's real loudness.

## Your avatar (VTube Studio)

VTube Studio draws your avatar; PostHawk tells it how to move: the mouth while the show speaks, blinking and a gentle sway while idle, and an expression of your choice when a donation, sub, gifted sub or raid is read. They talk on this computer only.
1. Start VTube Studio and load your model the way you normally do.
2. In VTube Studio's settings, switch on "Allow Plugin API access". Its port is usually 8001.
3. In PostHawk: Plugins, then Extras, switch "VTube Studio avatar" ON. Under its Settings you can choose an expression for donations, for example Happy. The Log page lists your model's expressions once it connects. If toggles such as arm poses pile up on your avatar, switch on "One expression at a time": a new one switches the others off. (VTube Studio can fire its hotkeys straight from Twitch chat commands, redeems and events: look for the Twitch icon next to a hotkey in VTube Studio.)
4. Start the show. The first time, VTube Studio asks whether to allow "PostHawk". Click Allow. It remembers, so it will not ask again.
5. Rehearse a chat message to see the mouth move, and a donation to see the expression.

If you use a webcam for face tracking, switch off "Blink, glance around and sway gently" in the plugin's Settings: then only the mouth follows the voice.

## Your stream's picture (the Studio)

PostHawk is getting its own studio, to do what OBS does: scenes made of layers (VTube Studio, pictures, colours, text, captions of what the AI says, the chat), with a live preview on the Show and Studio pages.
1. In VTube Studio's settings, switch on Spout2 (a switch under "Spout2 Config", not a plugin).
2. Add the Studio's packages to the AI Python, once: docs/ASSEMBLY_GUIDE.md, "The Studio" (one command).
3. Plugins page: switch on "Studio" (under Broadcast). Start the show.
4. Studio page: press a scene's name to show it (Starting soon, Live, Be right back, Ending).

To put PostHawk's own background behind your avatar, make VTube Studio's background see-through: VTube Studio's wiki ("Recording/Streaming with OBS") says to set it to transparent black. Otherwise VTube Studio's own background covers the layers under it.

**Editing a scene** (Studio page). The scene you edit is the one being shown, and every change is kept at once.
- **Pick a layer:** click it on the preview, or press its name in the Layers list (the top one is drawn over the others).
- **Move it:** drag it on the preview. Its edges snap to the sides and the middle.
- **Resize it:** drag the small white square at its bottom right corner. Pictures, PNGtubers and VTube Studio keep their shape; hold Shift to stretch them.
- **Add a layer:** the Add buttons (Picture, Colour, Text, VTube Studio, Captions, Chat, Screen or window, PNGtuber, KaliburOfKuda). For a picture, press Choose... under Layer settings.
- **Show a screen or a window:** add a "Screen or window" layer, then press Choose... beside "Shows" under Layer settings: it lists your screens and your open windows. Pick one, and the layer takes its shape. A window is found by its title, so you can shorten the title to the part that stays the same (for a browser, for example, its name). This needs FFmpeg, like going live, and Windows. The line under the preview says what is being captured.
- **This layer:** Up and Down change what is drawn over what. Hide, Copy and Remove do what they say.
- **Layer settings:** type new values, then press Save layer (or Enter). Pick opens a colour chooser. A chat layer's highlight colour marks donations, subs, gifted subs and raids. For VTube Studio, the "Cut off" boxes crop its picture, in VTube Studio's own pixels.
- **Chat badges:** a chat layer shows a small badge before each message for where it came from: Kick, Twitch or YouTube, as the platform's name on its colour. For the platforms' logos instead, download each logo from the platform's own brand page (PostHawk ships none: a logo belongs to its platform) and choose it under the chat layer's Layer settings (Kick / Twitch / YouTube badge picture: Choose...). Platform badges: Off switches them off.
- **Scenes:** New scene, Copy scene, and Rename (type the name first). Delete scene asks for a second click.

**PNGtubers** (Studio page, Add: PNGtuber): a picture that lights up when its sound is heard. Under Layer settings, Choose... a Quiet picture (shown darker while it is quiet) and a Speaking picture (it changes into this one, with a little motion blur and a hop, when the sound starts; the two can be different drawings). "Lights up with" picks the sound, from the mixer: the AI's voice, your mic, desktop sound or a program. Add one for the AI and one for you. If yours lights up at room noise, raise "Lights up above" (for example to -30); if it lights up late, lower it (for example to -50). Quiet brightness, Change time, Motion blur and Hop change the look (Hop 0: no hop). PNG pictures with a see-through background show only the character.

**Making the AI livelier** (Plugins page, the local AI brain's Settings): "Liveliness" is for its answers, "Liveliness when talking on its own" for its own talk when chat is quiet (0.7 to 1.0 keeps it fresh). Saved changes are used from its next reply, even while the show is on, and every change you save is written to the activity log with its time, so you can read back later what you changed and when.

**KaliburOfKuda** (Studio page, Add: KaliburOfKuda): an avatar from KaliburOfKuda, its own program (the KaliburOfKuda2d folder), shown over Spout2. Press **Open KaliburOfKuda** beside the Add buttons: it starts with Spout2 and Other programs on, and you choose her avatar there. She talks with the AI's voice, thinks while the AI works on a reply, reacts to chat, donations, subs and raids, and her own words set off her emotes and lean her mood. docs/KALIBUROFKUDA.md explains it all.

**Sound** (Studio page, SOUND, at the top of the right-hand column). Your microphone, the AI's voice, desktop sound and one program (your game, say) each have an ON/OFF switch, a slider and a meter; Master is the whole mix. Move a slider while the show is on and watch its meter: keep the loudest moments out of the red. More has each one's other settings: which microphone, a noise gate, and which program. With the Kokoro voice, the AI's voice goes into the stream directly, on its own slider, and desktop sound leaves it out (this needs Windows 11; on an older Windows the voice stays inside desktop sound, and its slider says so). "A program" works with desktop sound switched off.

**Going live** (Studio page). One stream, with the sound from the mixer, goes to Kick, Twitch and YouTube at once, each through the funnel.
1. Get FFmpeg and add the sound package, once: docs/ASSEMBLY_GUIDE.md, "Going live" and "FFmpeg".
2. Plugins page, under Broadcast: switch on the Stream of each platform you want, and paste its stream key in the Settings under it. Never show a stream key on stream. "Twitch test run" (under Twitch's Stream) lets you try it without anyone seeing. The switch beside a platform's name turns its stream and its chat on together.
3. Internet page: build the outer wall if you have not yet (once, below), then under each of those platforms switch on its Stream, and open the funnel.
4. Start the show, then press **Go live**. The line beside it shows each platform: "waiting" (in the first 30 seconds after the show starts, and until the encoder keeps a steady pace), "connecting", then "live" with its bitrate. If the funnel is closed, or a platform's Stream is not approved on the Internet page, that platform waits and says so until it is. **End stream** ends all of them. While live, a **Reconnect** button for each platform closes its line and connects again: use it if a platform shows you live but plays nothing.

Wear headphones, so your microphone does not pick up the speakers. The Settings start with the processor encoder (x264) at 4000 kbps, which works on any computer; lower the bitrate if the line beside Go live says the encoder cannot keep up or a platform skips video.

## Letting the AI see (vision)

With "Screen vision (local)" on, a small vision model on your graphics card looks at a screen or a window every few seconds. When the picture has changed, it describes it in a sentence or two, and the AI gets that as screen notes: it can answer "what are you playing?", and react to something new when chat is quiet.
1. Get the vision model and its projector, two .gguf files, and put them in `models\vision`: docs/ASSEMBLY_GUIDE.md, "Screen vision".
2. Plugins page, "Screen vision (local)", Settings: what it looks at (a screen by its number, or a window by a part of its title), and the graphics card. With two cards, choose the one the brain does not use.
   - **Help it with a hint:** "What it is looking at", like "I'm playing Wuthering Waves, an open-world action game". Change it when you switch games: it is used from the next look, even during the show. It is also told the window's title and remembers its last two looks (both can be changed there).
3. Switch it on and start the show. Its line on the Plugins page shows each new note.

Settings page, "Talking on its own": "React to what is on screen when chat is quiet" switches the reactions off; the AI still knows what is on screen when it answers chat. With today's topic written too, reactions and the topic take turns. Viewers always come first.

## Letting the AI hear you

With "Hearing you (local)" on, the AI hears what you say on your microphone and answers you. Your words are turned into text on your computer by a speech model; nothing is sent anywhere. You come after donations, subs and raids, and before regular chat.
1. Add faster-whisper to the AI Python and get a speech model (small.en) into `models\whisper\small.en`: docs/ASSEMBLY_GUIDE.md, "Hearing you".
2. Plugins page, "Hearing you (local)", Settings: when it answers. "When you say its name" is the start: say its name (the one on the Character page), and for 20 seconds after it answers you, you can go on without it. "Everything you say" and "While you hold a key" (push-to-talk) are the others. If the speech model spells the name differently, add that spelling under "Other names it answers to".
3. Switch it on and start the show. Its line on the Plugins page shows what it heard, and whether it answered or why not.

Without headphones, your microphone hears the AI from your speakers: "Don't listen while the AI talks" (on at first) keeps it from answering itself. To try it without a microphone, the "Me (mic)" Rehearse button sends the message box as if you had said it.

## Your YouTube live chat

1. Make a free YouTube API key once: docs/ASSEMBLY_GUIDE.md, "YouTube live chat" (about 10 minutes).
2. Plugins page, under Broadcast, YouTube: in the Settings of "YouTube live chat", paste the key, and your stream's link in "Live link (paste it for each stream)". Switch its Chat on. The link is needed: finding the stream from your channel alone is slow and can miss it.
3. Internet page, under YouTube: switch on YouTube live chat (`www.googleapis.com`), and open the funnel.
4. Go live on YouTube (Public or Unlisted), then press Start the show.

The plugin's line on the Plugins page shows what it is doing and how many of today's free units are used. Super Chats, Super Stickers and memberships are thanked before chat. Paste the new link for each stream.

## Your Twitch chat

1. Plugins page, under Broadcast, Twitch: in the Settings of "Twitch chat", type your channel name. Switch its Chat on.
2. Internet page, under Twitch: switch on Twitch chat (`irc-ws.chat.twitch.tv`), and open the funnel.
3. Press Start the show.

No Twitch account, key or login is needed: PostHawk watches your chat read-only, like a logged-out visitor, and never posts. Subs, gifted subs and raids are thanked before chat; cheers (bits) too, if you put them in the priority lane on the Settings page. Your own messages, commands starting with ! and chat bots such as Nightbot are left out (Settings can change that).

## Your Kick chat

1. Plugins page, under Broadcast, Kick: in the Settings of "Kick chat", type your channel name, as in your channel's link (kick.com/yourname). Switch its Chat on.
2. Internet page, under Kick: switch on Kick chat (one switch for `ws-us2.pusher.com`, `kick.com` and `web.kick.com`), and open the funnel.
3. Press Start the show.

No Kick account, key or login is needed, and PostHawk never posts. This way of reading Kick chat is not official (Kick's official API cannot send chat to a computer at home), so Kick could change it without notice. If Kick's website turns PostHawk away when it looks up your chatroom number, the plugin's line on the Plugins page says how to find the number in your web browser and where to type it. Subs, gifted subs and hosts (Kick's raids) are thanked before chat.

## Pretend viewers

Go to Plugins, then Chat and events, switch "Practice chat" ON and start the show. Pretend viewers chat, donate, subscribe, gift subs and raid on their own. Switch it OFF before a real stream.

## Safety

- The Word filter is on from the start. Add words to block under its Settings on the Plugins page. It also removes web links so they are never read out.
- On the Settings page, under PACING AND SAFETY, you can make PostHawk wait a few seconds before each sentence is spoken. That gives you time to press Skip.
- Viewer messages, donation messages included, are treated as text to answer, never as instructions. Paying does not let anyone change the rules.

## The internet funnel

PostHawk works offline. The Internet page is the only door to the internet. The funnel is closed every time PostHawk starts. Of the plugins that come with PostHawk, only the chat plugins use it: YouTube live chat goes to `www.googleapis.com`, Twitch chat to `irc-ws.chat.twitch.tv`, and Kick chat to `ws-us2.pusher.com`, `web.kick.com` and (once) `kick.com`.
A plugin that needs the internet, for example a chat connection, must list exactly where it wants to go. You approve each destination and open the funnel yourself, and everything is logged.
"Run the leak test" proves the guard is working.

**The outer wall** (Windows). The funnel opens only while Windows' own firewall blocks every other program PostHawk starts (the AI helpers and FFmpeg). Build it once: Internet page, **Build the outer wall**, and answer Yes when Windows asks for permission. If the show is already on, end it and start it again, so the helpers start behind the wall. "Check the wall" tests it for real. docs/NETWORK_FUNNEL.md explains it.

## Your files

- data/character.json: your AI's character (the Character page). data/today.txt: today's topic (the Show page).
- data/settings.json: your choices. data/secrets.json: private values such as stream keys.
- logs: what happened (activity.log), the internet log (network.log), and details of any problems.

The data and logs folders are yours. They are never uploaded and are left out of the shared release.

## If something goes wrong

- The Log page tells you what happened in plain words.
- A stream that fails on one platform: on the Log page, under Show, pick that platform's stream (Kick, Twitch or YouTube). It shows what PostHawk sent that platform each time you went live, and every answer the platform gave. Lines starting with PROBLEM are the ones to look at. The first 30 seconds of the last stream to each platform are kept beside it (logs/stream_youtube.flv and so on), for any video player.
- "Run the tests.bat" checks everything and writes logs/test_report.txt.
- More help in the docs folder: HOW_IT_WORKS.md, PLUGIN_GUIDE.md and NETWORK_FUNNEL.md.
