from pathlib import Path
import tempfile
import unittest

from tools.local_player_probe import check_keyboard_bindings


class KeyboardBindingTests(unittest.TestCase):
    def check(self, text, combat):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'config.ini'
            path.write_text(text, encoding='utf-8')
            check_keyboard_bindings(path, combat)

    def test_actual_original_k_binding_leaves_u_available(self):
        self.check('[key]\nb7=75\nb1=90\nwscl=4 numeric\n', True)

    def test_movement_keys_must_be_free_even_without_combat(self):
        with self.assertRaisesRegex(ValueError, 'P2 key J'):
            self.check('[key]\nb1=74\n', False)

    def test_attack_conflict_is_checked_for_combat_only(self):
        self.check('[key]\nb1=85\n', False)
        with self.assertRaisesRegex(ValueError, 'P2 key U'):
            self.check('[key]\nb1=85\n', True)


if __name__ == '__main__': unittest.main()
