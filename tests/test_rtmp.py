"""Sending the stream (plugins/studio/rtmp.py): AMF0, FLV, server addresses, chunks, and publishing to a
pretend platform (tests/support/fake_rtmp.py): the stream, a wrong key, a dropped line and reconnecting,
a slow line, and the funnel saying no. Standard library only. One more check publishes to FFmpeg's own
RTMP server when FFmpeg is on this computer."""
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.helpers import ROOT                # noqa: E402
from support.fake_rtmp import Direct, FakeRtmpServer, find_ffmpeg    # noqa: E402

sys.path.insert(0, str(ROOT / "plugins" / "studio"))
import rtmp                                     # noqa: E402
import streamlog                                # noqa: E402

from posthawk.funnel import Blocked             # noqa: E402

AVC_HEADER = bytes([0x17, 0, 0, 0, 0, 1, 77, 0x40, 40]) + b"-rest-of-avcC"     # H.264 Main, level 4.0
AAC_HEADER = bytes([0xAF, 0]) + b"\x12\x10"                                     # AAC LC, 44100 Hz, stereo
META = rtmp.amf_encode("onMetaData", {"width": 1920.0, "height": 1080.0, "framerate": 30.0})


def keyframe(size=5000):
    return bytes([0x17, 1, 0, 0, 0]) + b"K" * size


def frame(size=1500):
    return bytes([0x27, 1, 0, 0, 0]) + b"P" * size


def sound(size=300):
    return bytes([0xAF, 1]) + b"S" * size


def flv(tags):
    out = bytearray(b"FLV\x01\x05" + struct.pack(">I", 9) + b"\x00\x00\x00\x00")
    for kind, ts, data in tags:
        tag = bytes([kind]) + len(data).to_bytes(3, "big") + (ts & 0xFFFFFF).to_bytes(3, "big") + bytes([ts >> 24])
        tag += b"\x00\x00\x00" + data
        out += tag + struct.pack(">I", len(tag))
    return bytes(out)


def wait_for(until, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if until():
            return True
        time.sleep(0.02)
    return bool(until())


class Amf(unittest.TestCase):
    def test_values_come_back_as_they_went(self):
        values = ["connect", 1.0, {"app": "app", "n": 2.5, "ok": True, "none": None}, None, [1.0, "x"], "Zaï 🦉"]
        self.assertEqual(rtmp.amf_decode(rtmp.amf_encode(*values)), values)

    def test_ecma_arrays_long_strings_and_dates(self):
        ecma = b"\x08" + struct.pack(">I", 1) + struct.pack(">H", 1) + b"w" + b"\x00" + struct.pack(">d", 640) + \
            b"\x00\x00\x09"
        long = "a" * 70000
        date = b"\x0b" + struct.pack(">d", 1000.0) + b"\x00\x00"
        self.assertEqual(rtmp.amf_decode(ecma + rtmp.amf_encode(long) + date), [{"w": 640.0}, long, 1000.0])

    def test_a_cut_message_keeps_what_came_before(self):
        whole = rtmp.amf_encode("onStatus", 0.0, {"code": "NetStream.Publish.Start"})
        self.assertEqual(rtmp.amf_decode(whole[:-5]), ["onStatus", 0.0])


class Flv(unittest.TestCase):
    def test_tags_arriving_in_small_pieces(self):
        tags = [(rtmp.DATA, 0, META), (rtmp.VIDEO, 0, AVC_HEADER), (rtmp.VIDEO, 0x01000005, keyframe(50))]
        data, reader, got = flv(tags), rtmp.FlvReader(), []
        for i in range(0, len(data), 7):
            got += reader.feed(data[i:i + 7])
        self.assertEqual(got, tags, "the fourth byte of a timestamp counts too")

    def test_not_flv(self):
        with self.assertRaises(ValueError):
            rtmp.FlvReader().feed(b"<html>not a stream</html>")

    def test_keyframes_and_sequence_headers(self):
        self.assertTrue(rtmp.is_keyframe(rtmp.VIDEO, keyframe(1)))
        self.assertFalse(rtmp.is_keyframe(rtmp.VIDEO, frame(1)))
        self.assertTrue(rtmp.is_header(rtmp.VIDEO, AVC_HEADER) and rtmp.is_header(rtmp.AUDIO, AAC_HEADER))
        self.assertFalse(rtmp.is_header(rtmp.VIDEO, keyframe(1)) or rtmp.is_header(rtmp.AUDIO, sound(1)))


class Servers(unittest.TestCase):
    def test_server_addresses(self):
        self.assertEqual(rtmp.parse_server("rtmps://a.rtmps.youtube.com/live2", "x"),
                         (True, "a.rtmps.youtube.com", 443, "live2"))
        self.assertEqual(rtmp.parse_server(" rtmps://FA723FC1B171.global-contribute.live-video.net:443/app/ ", "x"),
                         (True, "fa723fc1b171.global-contribute.live-video.net", 443, "app"))
        self.assertEqual(rtmp.parse_server("rtmp://127.0.0.1", "app"), (False, "127.0.0.1", 1935, "app"),
                         "no path: the platform's usual one")
        for bad in ("", "https://kick.com", "rtmps://", "rtmps://host:99999/app"):
            with self.assertRaises(ValueError, msg=bad):
                rtmp.parse_server(bad, "app")


class Chunking(unittest.TestCase):
    def test_messages_split_into_chunks_come_back_whole(self):
        sent = []
        writer, reader = rtmp.Chunks(sent.append), rtmp.Chunks(None)
        big = bytes(range(256)) * 4
        writer.write(6, 9, 1, 0x1234567, big)                      # a timestamp too big for 3 bytes
        writer.write(4, 8, 1, 40, b"")                              # an empty message
        writer.write(64 - 1, 20, 0, 7, b"x" * 200)
        stream = b"".join(sent)
        got = []
        for i in range(len(stream)):                                # one byte at a time
            got += reader.take(stream[i:i + 1])
        self.assertEqual(got, [(9, 1, 0x1234567, big), (8, 1, 40, b""), (20, 0, 7, b"x" * 200)])


class Publishing(unittest.TestCase):
    def setUp(self):
        self.server = FakeRtmpServer()

    def tearDown(self):
        self.server.stop()

    def test_publishing_and_streaming(self):
        conn = Direct("127.0.0.1", self.server.port)
        pub = rtmp.Publisher(conn, "127.0.0.1", self.server.port, "app", "live_abc123", False)
        pub.start()
        line = self.server.lines[0]
        self.assertEqual((line.app, line.tc_url, line.key), ("app", f"rtmp://127.0.0.1:{self.server.port}/app",
                                                             "live_abc123"))
        pub.send_meta(META)
        pub.send(rtmp.VIDEO, 0, AVC_HEADER)
        pub.send(rtmp.AUDIO, 0, AAC_HEADER)
        pub.send(rtmp.VIDEO, 0, keyframe(9000))                    # bigger than a chunk
        pub.send(rtmp.AUDIO, 21, sound())
        pub.send(rtmp.VIDEO, 33, frame())
        self.assertTrue(wait_for(lambda: len(line.media) == 5))
        self.assertEqual([(t, ts, n) for t, ts, n, _ in line.media],
                         [(9, 0, len(AVC_HEADER)), (8, 0, len(AAC_HEADER)), (9, 0, 9005), (8, 21, 302), (9, 33, 1505)])
        self.assertEqual(line.meta[:2], ["@setDataFrame", "onMetaData"])
        self.assertEqual(line.chunk_size, 4096, "PostHawk sends bigger chunks than RTMP's starting 128 bytes")
        self.assertTrue(wait_for(lambda: (pub.poll(conn.waiting), line.pongs)[1] == 1), "the server's ping is answered")
        pub.close()
        self.assertTrue(wait_for(lambda: line.ended), "it says goodbye properly")

    def test_a_wrong_stream_key(self):
        self.server.refuse = True
        pub = rtmp.Publisher(Direct("127.0.0.1", self.server.port), "127.0.0.1", self.server.port, "app", "live_abc123",
                             False)
        with self.assertRaises(rtmp.RtmpError) as caught:
            pub.start()
        self.assertIn("is not valid", str(caught.exception))

    def test_a_server_that_does_not_answer(self):
        self.server.no_answer = True
        pub = rtmp.Publisher(Direct("127.0.0.1", self.server.port), "127.0.0.1", self.server.port, "app", "k", False,
                             timeout=1)
        with self.assertRaises((rtmp.RtmpError, OSError)):
            pub.start()


class Sessions(unittest.TestCase):
    """The Fanout reading FLV like FFmpeg sends it, and a Session per platform."""

    def setUp(self):
        self.servers = []
        self.fan = rtmp.Fanout(lambda words: None)
        self.reports = []

    def tearDown(self):
        for s in self.fan.sessions:
            s.stop()
            s.join()
        self.fan.stop()
        for server in self.servers:
            server.stop()

    def session(self, name, key="live_abc123", logs=None, **server_options):
        server = FakeRtmpServer(**server_options)
        self.servers.append(server)
        s = rtmp.Session(name, f"rtmp://127.0.0.1:{server.port}", key, "app",
                         lambda host, port, tls: Direct(host, port), self.fan, lambda x: self.reports.append(x.words))
        if logs is not None:
            s.log = streamlog.StreamLog(logs, name, s.private, record_seconds=1.5)
            s.log.start("Asked for: a test.")
        self.fan.sessions.append(s)
        return s, server

    def encoder(self, seconds, fps=10):
        """Pretend FFmpeg: an FLV stream, a keyframe every second."""
        sock = socket.create_connection(("127.0.0.1", self.fan.port))
        sock.sendall(flv([(rtmp.DATA, 0, META), (rtmp.VIDEO, 0, AVC_HEADER), (rtmp.AUDIO, 0, AAC_HEADER)]))
        for n in range(int(seconds * fps)):
            ts = 1000 + n * 1000 // fps
            body = flv([(rtmp.VIDEO, ts, keyframe(2000) if n % fps == 0 else frame()), (rtmp.AUDIO, ts, sound())])
            sock.sendall(body[13:])                                 # without the FLV header again
            time.sleep(1 / fps)
        sock.close()

    def test_two_platforms_one_drops_and_comes_back(self):
        steady, a = self.session("Kick")
        dropping, b = self.session("Twitch", drop_after=6)
        self.fan.start()
        steady.start()
        dropping.start()
        self.encoder(5.5)
        self.assertTrue(wait_for(lambda: len(b.lines) == 2 and len(b.lines[1].media) > 4, 5), self.reports)
        first = a.lines[0].media
        self.assertEqual([m[0] for m in first[:3]], [9, 8, 9], "headers first, then from a keyframe")
        self.assertEqual(first[2][3], 0x17)
        self.assertEqual(first[2][1], 0, "each platform's stream starts at 0")
        self.assertEqual(len(a.lines), 1, "the other platform was not disturbed")
        again = b.lines[1]
        self.assertEqual(again.meta[1], "onMetaData", "after reconnecting: the metadata, ...")
        self.assertEqual([m[0] for m in again.media[:2]], [9, 8], "... the headers ...")
        self.assertEqual((again.media[2][3], again.media[2][1]), (0x17, 0), "... and a fresh keyframe at 0")
        self.assertTrue(any("not live" in r and "Trying again in 2 s" in r for r in self.reports), self.reports)

    def test_the_stream_key_never_shows(self):
        s, server = self.session("YouTube", key="live_abc123?bandwidthtest=true", refuse=True)
        self.fan.start()
        s.start()
        sock = socket.create_connection(("127.0.0.1", self.fan.port))
        sock.sendall(flv([(rtmp.VIDEO, 0, AVC_HEADER), (rtmp.AUDIO, 0, AAC_HEADER)]))
        self.assertTrue(wait_for(lambda: "not live" in s.words))
        sock.close()
        self.assertIn("is not valid", s.words)
        self.assertNotIn("live_abc123", " ".join(self.reports))
        self.assertIn("(your stream key)", s.words)

    def test_a_key_the_platform_sends_back_in_its_own_words_never_shows(self):
        """Seen on the test PC (2026-11-29): Twitch answered "Publishing <the key>." and it went into the stream's
        log, though the key as it was typed was being hidden. A made-up key stands in here."""
        key = "live_123456789_AbCdEfGhIjKlMnOpQrStUvWx"
        for given in (key, key + "?bandwidthtest=true"):
            for said in (f"onStatus NetStream.Publish.Start - Publishing {key}..",
                         "Publishing live_123456789_AbCdEfGhIjKlMn..",                  # cut short
                         f"Publishing {key.upper()}.", f"Publishing {key.lower()}.",    # other letters' case
                         "stream AbCdEfGhIjKlMnOpQrStUvWx is live",                     # the secret part alone
                         f"rtmp://ingest.example/app/{key}?bandwidthtest=true"):
                shown = rtmp.hide_key(said, given)
                for piece in ("AbCdEfGh", "abcdefgh", "ABCDEFGH", "123456789_", "OpQrStUv"):
                    self.assertNotIn(piece, shown, said)
                self.assertIn(rtmp.HIDDEN, shown)
        # a key that is not the one given still has a key's shape
        self.assertNotIn("zzzz", rtmp.hide_key("Publishing live_42_zzzzzzzzzzzz.", key))
        self.assertNotIn("9f8e", rtmp.hide_key("key sk_us_9f8e7d6c5b4a", "another-key"))
        self.assertNotIn("ab12", rtmp.hide_key("stream ab12-cd34-ef56-gh78-ij90 began", "another-key"))
        # and ordinary words are left as they are
        for plain in ("Twitch said: _result NetConnection.Connect.Success - Connection accepted..",
                      "Connecting to ingest.global-contribute.live-video.net:443 (RTMPS, encrypted), through the funnel.",
                      "Sent 4,092 kbps, 30.0 pictures/s, keyframes every 2.0 s, sound +23 ms from the pictures.",
                      "Sent the stream's description: 1920x1080, 30 fps, H.264, video 3,906 kbps, made by Lavf61.7.100."):
            self.assertEqual(rtmp.hide_key(plain, key), plain)
        self.assertEqual(rtmp.hide_key("nothing to hide", ""), "nothing to hide")
        s, _ = self.session("Twitch", key=key)
        self.assertEqual(s.private(f"Publishing {key}."), f"Publishing {rtmp.HIDDEN}.")

    def test_a_refused_key_is_described_without_being_shown(self):
        good = {"Twitch": "live_123456789_AbCdEfGhIjKlMnOpQrStUvWx", "Kick": "sk_us-west-2_AbCdEfGh1234_ijklMNOP5678",
                "YouTube": "ab12-cd34-ef56-gh78-ij90"}
        for platform, key in good.items():
            words = rtmp.key_words(platform, key + ("?bandwidthtest=true" if platform == "Twitch" else ""))
            self.assertIn(f"is {len(key)} characters long and has the shape of a {platform} key", words)
            self.assertEqual(rtmp.hide_key(words, key), words, "nothing of the key is in the words")
            self.assertEqual(rtmp.hide_key(f"Publishing {key}.", "some-other-key"), f"Publishing {rtmp.HIDDEN}.")
        for platform, bad in (("Twitch", '"live_123456789_AbCdEfGhIjKlMnOpQrStUvWx"'), ("Twitch", "123456789_AbCdEfGhIjKlMn"),
                              ("Kick", "live_123456789_AbCdEfGhIjKlMnOpQrStUvWx"), ("YouTube", "ab12cd34ef56")):
            self.assertIn(f"does NOT have the shape of a {platform} key", rtmp.key_words(platform, bad))
        self.assertIn("is 5 characters long.", rtmp.key_words("Somewhere", "abcde"))
        s, server = self.session("Twitch", key="live_123456789_wrongwrongwrongwrong", refuse=True)
        self.fan.start()
        s.start()
        sock = socket.create_connection(("127.0.0.1", self.fan.port))
        sock.sendall(flv([(rtmp.VIDEO, 0, AVC_HEADER), (rtmp.AUDIO, 0, AAC_HEADER)]))
        self.assertTrue(wait_for(lambda: "does not know the stream key" in s.words), s.words)
        sock.close()
        self.assertIn("has the shape of a Twitch key", s.words)
        self.assertNotIn("wrongwrong", s.words)

    def test_a_key_pasted_with_quotation_marks_is_tidied(self):
        key = "live_123456789_AbCdEfGhIjKlMnOpQrStUvWx"
        for pasted in (key, f"  {key}\n", f'"{key}"', f"'{key}'", f'"{key}",', f'"twitch_key": "{key}",',
                       f'"twitch_key": "{key}"', f"twitch_key = '{key}'", f'  "kick_key":"{key}" '):
            self.assertEqual(rtmp.tidy_key(pasted), key, pasted)
        self.assertEqual(rtmp.tidy_key(f'"{key}?bandwidthtest=true"'), key + "?bandwidthtest=true")
        self.assertEqual(rtmp.tidy_key("abcd-ef12-gh34-ij56"), "abcd-ef12-gh34-ij56", "a YouTube key is left as it is")
        self.assertEqual(rtmp.tidy_key(None), "")
        self.assertEqual(rtmp.tidy_key('""'), "")

    def test_a_slow_line_skips_to_the_next_keyframe(self):
        s, _ = self.session("Kick")
        s.ready = True
        old, rtmp.QUEUE_BYTES = rtmp.QUEUE_BYTES, 10000
        try:
            s.offer(rtmp.VIDEO, 500, frame(), False)
            self.assertEqual(len(s.queue), 0, "it starts at a keyframe")
            s.offer(rtmp.VIDEO, 1000, keyframe(), True)
            for i in range(10):
                s.offer(rtmp.VIDEO, 1033 + i, frame(), False)
            self.assertEqual((len(s.queue), s.skipped, s.need_key), (0, 1, True))
            s.offer(rtmp.VIDEO, 2000, keyframe(), True)
            self.assertEqual(s.queue[0][1], 1000, "the time goes on after a skip: it never goes back to 0 "
                                                  "(Twitch and Kick then buffered for hours, 2026-11-18)")
            s.offer(rtmp.AUDIO, 2010, sound(), False)
            self.assertEqual(s.queue[-1][1], 1010)
        finally:
            rtmp.QUEUE_BYTES = old

    def test_after_a_skip_the_platform_sees_time_going_on(self):
        s, server = self.session("Kick")
        self.fan.start()
        s.start()
        old, rtmp.QUEUE_BYTES = rtmp.QUEUE_BYTES, 10 ** 9
        sock = socket.create_connection(("127.0.0.1", self.fan.port))
        try:
            sock.sendall(flv([(rtmp.DATA, 0, META), (rtmp.VIDEO, 0, AVC_HEADER), (rtmp.AUDIO, 0, AAC_HEADER)]))
            self.assertTrue(wait_for(lambda: s.live))
            for n in range(12):
                sock.sendall(flv([(rtmp.VIDEO, 5000 + n * 100, keyframe(200) if n % 5 == 0 else frame(200))])[13:])
                if n == 6:
                    self.assertTrue(wait_for(lambda: server.lines and len(server.lines[0].media) >= 8))
                    # The line is too slow just now. Said by lowering the limit, not by raising s.queued: the
                    # session's own thread sets that number back to 0 every time it looks (at least every
                    # quarter second), and when it looked before the next picture came, nothing was skipped
                    # (once in 82 runs on the test PC, 2026-12-04: "skipped 0, 14 pieces reached the platform").
                    rtmp.QUEUE_BYTES = -1
                if n == 7:
                    self.assertTrue(wait_for(lambda: s.skipped == 1), f"skipped {s.skipped}")
                    rtmp.QUEUE_BYTES = 10 ** 9              # and the line is fine again
            self.assertTrue(wait_for(lambda: s.skipped == 1 and len(server.lines[0].media) >= 10),
                            f"after 8 seconds: skipped {s.skipped} (1 wanted), {len(server.lines[0].media)} pieces "
                            f"reached the platform (10 wanted), live {s.live}, waiting {s.queued} bytes")
        finally:
            rtmp.QUEUE_BYTES = old
            sock.close()
        times = [ts for kind, ts, _, _ in server.lines[0].media if kind == rtmp.VIDEO][1:]   # after the header
        self.assertEqual(times, sorted(times), f"never backwards: {times}")
        self.assertEqual(times[0], 0)
        self.assertIn(1000, times, "the keyframe after the skip keeps its place in time")
        self.assertEqual(len(server.lines), 1, "on the same line")

    def test_plain_words_for_network_errors(self):
        e = OSError("[WinError 10038] An operation was attempted on something that is not a socket")
        self.assertIn("closed on this computer", rtmp.plain(e))
        self.assertIn("funnel was closed", rtmp.plain(e))
        self.assertIn("(WinError 10038", rtmp.plain(e).replace("[", "("), "the computer's own words stay")
        self.assertIn("could not be looked up", rtmp.plain(OSError("[Errno 11001] getaddrinfo failed")))
        self.assertIn("platform closed the connection", rtmp.plain(ConnectionResetError("reset")))
        self.assertIn("timed out", rtmp.plain(TimeoutError("The write operation timed out")))
        self.assertEqual(rtmp.plain(ValueError("something else")), "something else")

    def test_reconnect_when_asked(self):
        logs = Path(tempfile.mkdtemp())
        s, server = self.session("Twitch", logs=logs)
        self.fan.start()
        s.start()
        sock = socket.create_connection(("127.0.0.1", self.fan.port))
        try:
            sock.sendall(flv([(rtmp.DATA, 0, META), (rtmp.VIDEO, 0, AVC_HEADER), (rtmp.AUDIO, 0, AAC_HEADER)]))
            self.assertTrue(wait_for(lambda: s.live and len(server.lines) == 1))
            s.reconnect()
            self.assertTrue(wait_for(lambda: len(server.lines) == 2 and s.live), self.reports)
            self.assertTrue(server.lines[0].ended, "it said goodbye to the platform first")
            self.assertIn("reconnecting, as you asked...", self.reports)
        finally:
            sock.close()
        text = (logs / "stream_twitch.log").read_text(encoding="utf-8")
        self.assertIn("you pressed Reconnect: connecting again.", text)
        self.assertNotIn("PROBLEM", text)

    def test_the_funnel_is_waited_for_without_a_time_limit(self):
        logs = Path(tempfile.mkdtemp())
        why = ["the funnel would refuse it: the funnel is closed. Open the funnel"]
        s, server = self.session("YouTube", logs=logs)
        s.hold = lambda: why[0]
        old, rtmp.HOLD_MAX = rtmp.HOLD_MAX, 0.2
        try:
            self.fan.start()
            s.start()
            sock = socket.create_connection(("127.0.0.1", self.fan.port))
            sock.sendall(flv([(rtmp.DATA, 0, META), (rtmp.VIDEO, 0, AVC_HEADER), (rtmp.AUDIO, 0, AAC_HEADER)]))
            self.assertTrue(wait_for(lambda: s.words.startswith("waiting: the funnel")))
            time.sleep(0.8)
            self.assertEqual(server.lines, [], "no tries while the funnel would refuse them")
            why[0] = ""
            self.assertTrue(wait_for(lambda: server.lines and s.live))
            sock.close()
        finally:
            rtmp.HOLD_MAX = old
        text = (logs / "stream_youtube.log").read_text(encoding="utf-8")
        self.assertIn("Waiting before connecting: the funnel would refuse it", text)
        self.assertNotIn("connecting anyway", text)

    def test_each_platform_has_its_own_log_and_recording(self):
        logs = Path(tempfile.mkdtemp())
        old, streamlog.EVERY = streamlog.EVERY, 1.0
        try:
            good, _ = self.session("Kick", logs=logs)
            bad, _ = self.session("YouTube", key="live_secret_999", logs=logs, refuse=True)
            self.fan.start()
            good.start()
            bad.start()
            self.encoder(3.2)
            self.assertTrue(wait_for(lambda: "not live" in bad.words))
            good.stop()
            good.join()
        finally:
            streamlog.EVERY = old
        kick = (logs / "stream_kick.log").read_text(encoding="utf-8")
        for words in ("going live on Kick", "Asked for: a test.", "Connecting to 127.0.0.1:",
                      "Kick said: _result", "Kick said: onStatus NetStream.Publish.Start",
                      "Kick accepted the stream", "Sent the stream's description: 1920x1080, 30 fps.",
                      "Sent the video decoder's settings: H.264 Main, level 4.0.",
                      "Sent the sound decoder's settings: AAC LC, 44100 Hz, stereo.",
                      "The first picture sent is a keyframe, at 0 ms.", "pictures/s", "keyframes every 1.0 s",
                      "Saved what was sent first (1 s at most", "stream_kick.flv",
                      "The line closed after", "you ended the stream."):
            self.assertIn(words, kick)
        self.assertNotIn("PROBLEM", kick)
        youtube = (logs / "stream_youtube.log").read_text(encoding="utf-8")
        self.assertIn("PROBLEM: YouTube said: onStatus NetStream.Publish.BadName - Stream key (your stream key) "
                      "is not valid.", youtube)                                   # the platform's own words
        self.assertIn("PROBLEM: the server stopped the stream: Stream key (your stream key) is not valid. "
                      "A platform does this when it does not know the stream key.", youtube)
        self.assertIn("Trying again in 2 s.", youtube)
        self.assertNotIn("live_secret_999", youtube)                              # never the key
        self.assertIn("(your stream key)", youtube)
        self.assertFalse((logs / "stream_youtube.flv").exists())                 # nothing was sent: nothing kept
        tags = rtmp.FlvReader().feed((logs / "stream_kick.flv").read_bytes())    # exactly what went out first
        self.assertEqual([(k, ts) for k, ts, _ in tags[:3]], [(rtmp.DATA, 0), (rtmp.VIDEO, 0), (rtmp.AUDIO, 0)])
        self.assertEqual((tags[1][2], tags[2][2]), (AVC_HEADER, AAC_HEADER))
        media = tags[3:]
        self.assertEqual((media[0][0], media[0][1], media[0][2][0]), (rtmp.VIDEO, 0, 0x17))
        self.assertTrue(all(ts < 1500 for _, ts, _ in media))
        self.assertGreater(max(ts for _, ts, _ in media), 1300)

    def test_a_platform_waits_until_the_encoder_is_steady(self):
        fan = self.fan
        self.assertFalse(fan.steady())                                  # nothing yet
        fan.first_at = 100.0
        fan.arrivals.extend((100.0 + i / 30, 1000 + i * 1000 // 30) for i in range(120))   # 4 s, on time
        self.assertTrue(fan.steady(now=104.0))
        self.assertFalse(fan.steady(now=102.0), "too soon after the first picture")
        fan.arrivals.clear()                                             # catching up: 3 s of pictures in 2 s
        fan.arrivals.extend((100.0 + i / 45, 1000 + i * 1000 // 30) for i in range(140))
        self.assertFalse(fan.steady(now=103.1))
        logs = Path(tempfile.mkdtemp())
        why = ["letting the encoder settle into a steady pace"]
        s, server = self.session("Kick", logs=logs)
        s.hold = lambda: why[0]
        self.fan.start()
        s.start()
        sock = socket.create_connection(("127.0.0.1", self.fan.port))
        sock.sendall(flv([(rtmp.DATA, 0, META), (rtmp.VIDEO, 0, AVC_HEADER), (rtmp.AUDIO, 0, AAC_HEADER)]))
        self.assertTrue(wait_for(lambda: s.words.startswith("waiting: letting the encoder settle")))
        time.sleep(0.5)
        self.assertEqual(server.lines, [], "nothing sent to the platform while waiting")
        why[0] = ""
        self.assertTrue(wait_for(lambda: server.lines and s.live))
        sock.close()
        text = (logs / "stream_kick.log").read_text(encoding="utf-8")
        self.assertIn("Waiting before connecting: letting the encoder settle into a steady pace.", text)
        self.assertIn("connecting now.", text)
        old, rtmp.HOLD_MAX = rtmp.HOLD_MAX, 0.3                         # it never waits for ever
        try:
            other, server2 = self.session("Twitch", logs=logs)
            other.hold = lambda: "letting the encoder settle into a steady pace"
            other.start()
            self.assertTrue(wait_for(lambda: server2.lines and other.live))
        finally:
            rtmp.HOLD_MAX = old
        self.assertIn("PROBLEM: still letting the encoder settle into a steady pace after 0 s: connecting anyway.",
                      (logs / "stream_twitch.log").read_text(encoding="utf-8"))

    def test_what_a_stream_log_notices(self):
        logs = Path(tempfile.mkdtemp())
        clock = [0.0]
        log = streamlog.StreamLog(logs, "Twitch", lambda text: text.replace("sk_1", "(your stream key)"),
                                  clock=lambda: clock[0])
        log.start("Asked for: rtmp://x/app/sk_1")
        log.connected(None, None, [(rtmp.VIDEO, AVC_HEADER)])
        log.packet(rtmp.VIDEO, 0, frame(), False)                     # starts without a keyframe
        log.packet(rtmp.AUDIO, 0, sound(), False)
        log.packet(rtmp.VIDEO, 40, frame(), False)
        log.packet(rtmp.VIDEO, 20, frame(), False)                    # backwards
        log.packet(rtmp.AUDIO, 2600, sound(), False)                  # a gap, and sound far ahead of the pictures
        clock[0] = 10.0
        log.tick(queued=300 * 1024, skipped=2)
        log.ended("PROBLEM: the server closed the line Trying again in 2 s.")
        text = (logs / "stream_twitch.log").read_text(encoding="utf-8")
        for words in ("No description of the stream (onMetaData) came from the encoder",
                      "PROBLEM: no sound decoder settings were sent",
                      "PROBLEM: the first picture sent is not a keyframe",
                      "PROBLEM: video time went backwards (40 -> 20 ms)",
                      "PROBLEM: a gap of 2600 ms in the sound (at 0 ms)",
                      "PROBLEM: no keyframe went out in this time", "sound and pictures are out of step",
                      "sound +2580 ms from the pictures", "300 KB waiting to go out", "video skipped 2 time(s)",
                      "The line closed after 0:10", "Asked for: rtmp://x/app/(your stream key)"):
            self.assertIn(words, text)
        self.assertNotIn("sk_1", text)
        big = logs / "stream_twitch.log"                              # a long log is set aside, not lost
        big.write_bytes(b"x" * (streamlog.LOG_LIMIT + 1))
        streamlog.StreamLog(logs, "Twitch").start("Again.")
        self.assertEqual((logs / "stream_twitch.old.log").stat().st_size, streamlog.LOG_LIMIT + 1)
        self.assertLess(big.stat().st_size, 1000)

    def test_the_funnel_saying_no(self):
        s, _ = self.session("Kick")

        def refuse(host, port, tls):
            raise Blocked("The funnel refused fa723fc1b171.global-contribute.live-video.net:443: the funnel is closed.")
        s.dial = refuse
        self.fan.headers = {rtmp.VIDEO: AVC_HEADER, rtmp.AUDIO: AAC_HEADER}
        s.start()
        self.assertTrue(wait_for(lambda: "funnel is closed" in s.words))
        self.assertIn("Trying again in 10 s", s.words)


@unittest.skipIf(find_ffmpeg() is None, "FFmpeg is not on this computer (only going live needs it)")
class WithFfmpeg(unittest.TestCase):
    def test_ffmpeg_receives_what_posthawk_sends(self):
        ffmpeg = find_ffmpeg()
        folder = Path(tempfile.mkdtemp())
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=size=320x240:rate=25", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                        "-t", "2", "-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-ac", "2", "-f", "flv", str(folder / "in.flv")], check=True, timeout=60)
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        server = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-listen", "1", "-i",
                                   f"rtmp://127.0.0.1:{port}/app/live_abc123", "-c", "copy", "-f", "flv",
                                   str(folder / "out.flv")], stderr=subprocess.DEVNULL)
        try:
            conn = None
            end = time.monotonic() + 10
            while conn is None and time.monotonic() < end:
                try:
                    conn = Direct("127.0.0.1", port)
                except OSError:
                    time.sleep(0.1)
            pub = rtmp.Publisher(conn, "127.0.0.1", port, "app", "live_abc123", False)
            pub.start()
            for kind, ts, data in rtmp.FlvReader().feed((folder / "in.flv").read_bytes()):
                if kind == rtmp.DATA:
                    pub.send_meta(data)
                else:
                    pub.send(kind, ts, data)
            pub.close()
            server.wait(20)
        finally:
            if server.poll() is None:
                server.kill()
        info = subprocess.run([ffmpeg, "-hide_banner", "-i", str(folder / "out.flv")], capture_output=True, text=True)
        self.assertIn("Video: h264", info.stderr)
        self.assertIn("Audio: aac", info.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
