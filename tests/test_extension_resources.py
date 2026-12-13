from pathlib import Path
import tempfile
import unittest
from tools.extension_resources import inspect_extension


class ExtensionResourceTests(unittest.TestCase):
    def test_non_pe_data_is_rejected_without_loading_any_module(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'fake.mfx';path.write_bytes(b'not a module')
            with self.assertRaises(ValueError):inspect_extension(path)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/'Modules/Platform.mfx').exists(),'local immutable module absent')
    def test_original_platform_exports_and_parameter_names_are_read_as_data(self):
        report=inspect_extension(Path(__file__).resolve().parents[1]/'Modules/Platform.mfx')
        names={e['name'] for e in report['exports']};strings={s['id']:s['text'] for r in report['resources'] for s in r.get('strings',[])}
        self.assertIn('GetRunObjectInfos',names)
        self.assertEqual(strings[25130],'Set jump strength to %0')
        self.assertFalse(report['module_executed'])


if __name__=='__main__':unittest.main()
