import unittest

from pick_button import pick


def dump(*buttons, extra=""):
    nodes = "".join(
        f'<node text="{t}" class="android.widget.{c}" clickable="true" bounds="[{x1},{y1}][{x2},{y2}]"/>'
        for t, c, x1, y1, x2, y2 in buttons
    )
    return f'<hierarchy>{extra}{nodes}</hierarchy>'


class PickButton(unittest.TestCase):
    def test_xiaomi_install_prompt_taps_install_not_deny(self):
        xml = dump(("Install", "Button", 100, 2400, 600, 2540), ("Deny (8)", "Button", 700, 2400, 1100, 2540))
        self.assertEqual(pick(xml), (350, 2470))

    def test_play_protect_prefers_install_anyway_over_everything(self):
        xml = dump(("OK", "Button", 0, 0, 100, 100), ("Install anyway", "Button", 200, 200, 400, 300),
                   ("Install", "Button", 500, 500, 700, 600))
        self.assertEqual(pick(xml), (300, 250))

    def test_install_anyway_is_matched_when_it_is_a_clickable_text_view(self):
        xml = dump(("Install anyway", "TextView", 10, 10, 110, 50), ("Got it", "Button", 0, 0, 5, 5))
        self.assertEqual(pick(xml), (60, 30))

    def test_scan_prompt_declines_sending_the_app_to_google(self):
        self.assertEqual(pick(dump(("Scan app", "Button", 0, 0, 10, 10), ("Don't send", "Button", 20, 0, 60, 10))), (40, 5))

    def test_never_picks_dangerous_or_unrelated_buttons(self):
        for label in ("Deny", "Cancel", "Uninstall", "Remember my choice", "Delete", "Reset"):
            self.assertIsNone(pick(dump((label, "Button", 0, 0, 10, 10))), label)

    def test_a_checkbox_is_never_ticked(self):
        xml = '<hierarchy><node text="Install" class="android.widget.CheckBox" clickable="true" bounds="[0,0][10,10]"/></hierarchy>'
        self.assertIsNone(pick(xml))

    def test_garbage_and_empty_input_pick_nothing(self):
        for bad in ("", "not xml", "<hierarchy/>"):
            self.assertIsNone(pick(bad))

    def test_unclickable_plain_text_is_ignored(self):
        xml = '<hierarchy><node text="Install anyway" class="android.widget.TextView" clickable="false" bounds="[0,0][10,10]"/></hierarchy>'
        self.assertIsNone(pick(xml))


if __name__ == "__main__":
    unittest.main()
