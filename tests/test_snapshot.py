from hashlib import sha256
import json
import unittest

from coop.snapshot import CHUNK_SIZE, MAX_ENTITIES, chunks


class SnapshotChunkTests(unittest.TestCase):
    def command(self, count):
        body = {'session_id': 'session', 'host_epoch': 2, 'client_epoch': 3,
                'resource': 9, 'world_revision': 7, 'population_epoch': 1,
                'generation': 4, 'entities': [{'id': 'enemy:%d' % i, 'hp': 10} for i in range(count)],
                'attacks': [], 'receipts': []}
        checksum = sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        return {**body, 'checksum': checksum}

    def test_crosses_old_64_boundary_without_partial_complete_page(self):
        rows = chunks(self.command(130))
        self.assertEqual([len(row['entities']) for row in rows], [32, 32, 32, 32, 2])
        self.assertEqual({row['chunk_count'] for row in rows}, {5})
        self.assertEqual({row['total_entities'] for row in rows}, {130})
        restored = [entity for row in rows for entity in row['entities']]
        self.assertEqual(restored, self.command(130)['entities'])

    def test_empty_snapshot_still_has_one_explicit_page(self):
        rows = chunks(self.command(0))
        self.assertEqual((len(rows), rows[0]['chunk_count'], rows[0]['total_entities']), (1, 1, 0))

    def test_checksum_duplicate_and_resource_bounds_are_enforced(self):
        broken = self.command(1); broken['checksum'] = '0' * 64
        with self.assertRaises(ValueError): chunks(broken)
        duplicate = self.command(2); duplicate['entities'][1]['id'] = duplicate['entities'][0]['id']
        duplicate['checksum'] = sha256(json.dumps({k: v for k, v in duplicate.items() if k != 'checksum'},
            sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        with self.assertRaises(ValueError): chunks(duplicate)
        with self.assertRaises(ValueError): chunks(self.command(MAX_ENTITIES + 1))
        with self.assertRaises(ValueError): chunks(self.command(CHUNK_SIZE + 1), CHUNK_SIZE + 1)


if __name__ == '__main__':
    unittest.main()
