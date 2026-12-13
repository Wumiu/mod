from pathlib import Path
import json
import tempfile
import unittest

from tools.weapon_data_profile import (SCHEMA, WEAPON_DATA_ROOT, WEAPON_GROUP_COUNT,
                                       compile_manifest, load_scope, validate_manifest)

ROOT = Path(__file__).resolve().parents[1]
SCOPE = ROOT / '_dev/verification/role-data-scope-1513-20261028.json'
BOUNDARY = ROOT / '_dev/verification/native-weapon-constructor-boundary-20261028-v2.json'
DAT = ROOT / 'Blood root.dat'


class WeaponDataProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load_scope(SCOPE)
        cls.manifest = compile_manifest(SCOPE, BOUNDARY, DAT)

    def test_weapon_data_closure_has_335_unique_ordered_groups(self):
        self.assertEqual(len(self.rows), WEAPON_GROUP_COUNT)
        offsets = [row['runtime_offset'] for row in self.rows]
        self.assertEqual(offsets, sorted(set(offsets)))
        self.assertIn(WEAPON_DATA_ROOT, {row['group'] for row in self.rows})

    def test_manifest_requires_the_expanded_domain(self):
        manifest = self.manifest
        self.assertEqual(manifest['schema'], SCHEMA)
        self.assertEqual(manifest['group_count'], 335)
        self.assertEqual(manifest['domain'], {'members': 335, 'actors': 16, 'depth': 335,
                                              'limits': {'members': 512, 'actors': 64, 'depth': 512}})
        self.assertEqual(len(manifest['anchors']), 5)
        self.assertEqual(len(manifest['constructors']), 9)
        self.assertEqual(len(manifest['digest']), 64)

    def test_validator_rejects_tampered_or_truncated_manifests(self):
        self.assertIs(validate_manifest(self.manifest), self.manifest)
        for change in ({'group_count': 334}, {'runtime_offsets': self.manifest['runtime_offsets'][:-1]},
                       {'domain': {**self.manifest['domain'], 'actors': 65}},
                       {'anchors': self.manifest['anchors'][:-1]}):
            with self.assertRaises(ValueError):
                validate_manifest({**self.manifest, **change})

    def test_scope_loader_rejects_a_foreign_group_count(self):
        data = json.loads(SCOPE.read_text(encoding='utf-8-sig'))
        data['groups'].pop(next(iter(data['groups'])))
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as stream:
            json.dump(data, stream)
            path = stream.name
        try:
            with self.assertRaises(ValueError):
                load_scope(path)
        finally:
            Path(path).unlink()


if __name__ == '__main__':
    unittest.main()
