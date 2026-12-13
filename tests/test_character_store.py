from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from tools.avatar_state import capture_avatar
from tools.character_store import load_character,save_character,profile_path
from tests import test_avatar_state as avatars


class CharacterPersistenceTests(unittest.TestCase):
    def avatar(self):
        avatar=capture_avatar(avatars.AvatarContinuityTests().report())
        g=[0]*1500;g[3]=g[4]=100;g[62]=1;g[63:69]=[1]*6
        avatar['character']={'schema':'bloodroot.character.v1','frame_resource':9,'requests':[],
            'state':{'maximum_hp':311,'revision':0,'globals':g,'values':{'8':[0]},'flags':{'8':0}}}
        return avatar

    def test_private_progress_survives_a_new_session_and_keeps_the_previous_checkpoint(self):
        with tempfile.TemporaryDirectory()as folder:
            path=profile_path(folder,'2');self.assertIsNone(load_character(path))
            first=self.avatar();save_character(path,first)
            second=deepcopy(first);second['hp']=70;save_character(path,second)
            self.assertEqual(load_character(path),second)
            self.assertEqual(load_character(path.with_name(path.name+'.previous')),first)
            self.assertEqual(list(path.parent.glob('*.pending')),[])

    def test_corruption_never_silently_resets_a_character_or_overwrites_the_retained_file(self):
        with tempfile.TemporaryDirectory()as folder:
            path=profile_path(folder,'1');avatar=self.avatar();save_character(path,avatar)
            document=json.loads(path.read_text());document['avatar']['hp']=1;path.write_text(json.dumps(document));original=path.read_bytes()
            with self.assertRaises(ValueError):load_character(path)
            with self.assertRaises(ValueError):save_character(path,avatar)
            self.assertEqual(path.read_bytes(),original)

    def test_profiles_do_not_resolve_to_game_assets_or_accept_legacy_incomplete_checkpoints(self):
        for slot in ['../save','0','4',True]:
            with self.assertRaises(ValueError):profile_path('root',slot)
        with tempfile.TemporaryDirectory()as folder:
            with self.assertRaises(ValueError):save_character(profile_path(folder,'1'),capture_avatar(avatars.AvatarContinuityTests().report()))
            bad=self.avatar();bad['character']['state']['maximum_hp']=323
            with self.assertRaises(ValueError):save_character(profile_path(folder,'1'),bad)
