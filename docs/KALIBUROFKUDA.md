# KaliburOfKuda on your stream

KaliburOfKuda 2D is an avatar engine of its own: a separate free program (MIT, by PostHawk's author) that you get on its own, from https://github.com/PostHawkDev-stack/KaliburOfKuda2d, and keep in its own folder (**KaliburOfKuda2d**, normally beside the PostHawk folder on your Desktop): no Live2D code, file format or editor, and no VTube Studio. You make an avatar with its maker, **KaliburForge**, and choose and try her out **in KaliburOfKuda**. PostHawk shows her on your stream and moves her with the show.

It works the way the VTube Studio layer works:
- **Her picture** comes over **Spout2**: KaliburOfKuda sends it (as "KaliburOfKuda" unless you change its Spout2 name), see-through parts and all, and a **KaliburOfKuda layer** in the Studio shows it, fitted into the layer's box and standing on its bottom edge.
- **Her motion** comes from the show, through KaliburOfKuda's **Other programs** control (on this computer only: 127.0.0.1, port 47821 unless changed; nothing goes to the internet): her mouth opens with the AI's voice (30 times a second, from the voice's real loudness), she gets the thinking look while the brain works on a reply, and a chat message sets off "curious" and a donation, sub, gifted sub or raid "flutter" (a reaction her rig does not have is skipped). Everything else (breathing, blinking, swaying, her liveliness) is KaliburOfKuda's own.

## Her own words move her

The AI sets off her emotes and her mood itself, from what it says (the Studio's settings on the Plugins page: **Her own words move her**, on at first):

- **Her mood** (cheerful, curious, shy, sleepy, excited or calm, as in KaliburOfKuda's own Mood buttons) leans with her words: a laugh or a thank-you towards cheerful, "I wonder" towards curious, "wow" towards excited, and so on. One sentence does not throw it about: a mood shows once she has kept at it, holds while she does, changes when another has clearly overtaken it, and fades to no mood by itself in a minute or two of plain talk. The Log page says when it changes ("Her words set her mood: shy.").
- **Her emotes** (blink, wink, twitch, curious, happy, flutter) go off as the sentence is spoken: now and then from her words alone (a laugh, a "wow"), and whenever she writes a **stage direction** between asterisks, such as `*flutters her wings*`, `*ear twitch*`, `*winks*` or `*tilts head*`. Stage directions are never said and never shown in the captions; they only move her. `*mood: shy*` names a mood outright.
- **Asking her to.** Some models (Mistral Nemo) write stage directions by themselves; others (Gemma) rarely do. On the Settings page, under the AI's own talk, **Let the AI move its avatar with short stage directions** tells the AI it may write one short one in a reply. It is off at first, because PostHawk's rules otherwise ask for plain sentences only.
- A mood you choose by hand in KaliburOfKuda is left alone until her own words give her one, and when hers fades she has no mood again.

It is plain word lists (`plugins/studio/feelings.py`): no second model, nothing learnt, nothing sent anywhere. Only a layer that talks with the AI's voice is moved this way.

## Showing her

1. Studio page: **Add: KaliburOfKuda**.
2. Press **Open KaliburOfKuda** (beside the Add buttons). PostHawk finds the KaliburOfKuda2d folder beside its own (or asks you for it once, and remembers it) and starts KaliburOfKuda with **Spout2** and **Other programs** switched on. If it is open and listening already, nothing new is started.
3. In KaliburOfKuda, choose her avatar (her rig folder), or leave the default character. She shows on the layer within a second or two.
4. Place and size the layer like any other (it keeps her shape).

Its settings:
- **Spout2 name:** the name KaliburOfKuda sends as (its control window, SPOUT2). "KaliburOfKuda" unless you changed it.
- **Other programs port:** the port KaliburOfKuda listens on (its control window, HOTKEYS AND OTHER PROGRAMS). 47821 unless you changed it.
- **Talks with:** the AI's voice (thinking, the reactions, her emotes and her mood come only with this one), your mic, desktop sound or a program.
- **Talks above (dB):** for a sound other than the AI's voice, how loud it must be to count as talking.
- **Looks left / right, up / down (-100 to 100):** where she looks. 0 and 0 leave it to KaliburOfKuda (its mouse following, its own drift).

If she does not show, the Studio page says why in plain words: KaliburOfKuda is not open, its Other programs control is off, or nothing comes over Spout2 yet (its Spout2 output is off, or SpoutGL is missing from the AI Python, as for VTube Studio).

Already had KaliburOfKuda open without Other programs? Switch **Other programs** on in its control window rather than pressing Open KaliburOfKuda again (a second copy would start).

## Making and changing avatars

All in KaliburOfKuda's folder: **KaliburForge** makes a rig from one drawing of a character (its README and `docs/FORGE.md` explain it). PostHawk has no rig builder and no avatar engine of its own: before KaliburOfKuda became its own program, a first version of it lived inside PostHawk (until 2026-11-26, see docs/BUILD_LOG.md), and the rigs made then are not opened by KaliburOfKuda 2D.

**Your art stays yours.** Rigs live in KaliburOfKuda's `rigs` folder; PostHawk never reads or copies them, and nothing of them goes into PostHawk's release.

## For other programs

KaliburOfKuda's control protocol (one JSON command per line) is written down in its own `docs/REMOTE_CONTROL.md`. PostHawk's side is `plugins/studio/kalibur_link.py` (the mouth, thinking, looks, reactions and mood; it never holds up the picture, and every dial it writes runs out by itself, so she is never left stuck if PostHawk stops), `plugins/studio/feelings.py` (her words read for emotes and mood) and `posthawk/kalibur_launch.py` (the Open KaliburOfKuda button).
