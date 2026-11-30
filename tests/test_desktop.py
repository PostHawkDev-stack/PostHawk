"""What is on the screens (posthawk/desktop.py): finding a window by a part of its title, the words shown
for screens and windows, and, on Windows only, the real lists of screens and open windows."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support.helpers                          # noqa: E402,F401  (puts PostHawk itself on the path)

from posthawk import desktop                    # noqa: E402

WINDOWS = [desktop.Window(11, "Minecraft 1.21", "javaw.exe", 1600, 900),
           desktop.Window(12, "PostHawk", "python.exe", 1180, 780),
           desktop.Window(13, "Minecraft Launcher", "Launcher.exe", 1000, 600),
           desktop.Window(14, "Kick  -  Mozilla   Firefox", "firefox.exe", 1920, 1050)]


class Finding(unittest.TestCase):
    def test_a_part_of_the_title_case_does_not_matter(self):
        self.assertEqual(desktop.find_window(WINDOWS, "minecraft").handle, 11, "the first that holds the words")
        self.assertEqual(desktop.find_window(WINDOWS, "MINECRAFT LAUNCHER").handle, 13, "a whole title comes first")
        self.assertEqual(desktop.find_window(WINDOWS, "kick - mozilla firefox").handle, 14, "spaces do not matter")
        self.assertIsNone(desktop.find_window(WINDOWS, "Discord"))
        self.assertIsNone(desktop.find_window(WINDOWS, "   "))

    def test_the_words_shown(self):
        self.assertEqual(desktop.screen_label(desktop.Screen(1, 0, 0, 2560, 1440, True, 7)), "Screen 1: 2560x1440 (main)")
        self.assertEqual(desktop.screen_label(desktop.Screen(2, 2560, 0, 1920, 1080, False, 8)), "Screen 2: 1920x1080")
        self.assertEqual(desktop.window_label(WINDOWS[0]), "Minecraft 1.21   (javaw.exe)")
        long = desktop.Window(1, "x" * 100, "", 500, 500)
        self.assertEqual(desktop.window_label(long), "x" * 67 + "...")


@unittest.skipIf(desktop.available(), "this computer runs Windows")
class Elsewhere(unittest.TestCase):
    def test_nothing_to_list(self):
        self.assertEqual((desktop.screens(), desktop.windows(), desktop.in_front()), ([], [], ""))
        desktop.make_dpi_aware()                    # does nothing, and does not fail


@unittest.skipUnless(desktop.available(), "the real lists exist on Windows only")
class OnWindows(unittest.TestCase):
    def test_the_screens(self):
        found = desktop.screens()
        self.assertGreaterEqual(len(found), 1)
        self.assertEqual([s.number for s in found], list(range(1, len(found) + 1)))
        self.assertTrue(all(s.w > 0 and s.h > 0 and s.handle for s in found))
        self.assertEqual(sum(1 for s in found if s.main), 1, "one main screen")

    def test_the_windows(self):
        found = desktop.windows()
        self.assertTrue(all(w.title and w.handle and w.w >= desktop.SMALLEST and w.h >= desktop.SMALLEST
                            for w in found), found[:3])


if __name__ == "__main__":
    unittest.main(verbosity=2)
