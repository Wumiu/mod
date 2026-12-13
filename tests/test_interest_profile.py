import unittest
from tools.interest_profile import camera_independent, interest_conditions


class CameraIndependentConditionsTests(unittest.TestCase):
    def condition(self, tokens=None):
        return {'type': 2, 'oi':1282,'opcode':-22,'runtime_offset':123,'parameters':[{'expression':{'tokens':tokens or [
            {'type':-1,'opcode':0,'integer':0}, {'type':0,'opcode':4}, {'type':2,'opcode':40,'oi':1282}]}}]}

    def test_original_marker_size_padding_is_approved_without_rewriting_its_expression(self):
        condition=self.condition();self.assertTrue(camera_independent(condition))
        self.assertEqual(interest_conditions([{'conditions':[condition]}],{1282}),[123])

    def test_camera_frame_mouse_other_object_and_extension_parameters_are_rejected(self):
        for token in [{'type':-3,'opcode':2},{'type':-6,'opcode':0},{'type':2,'oi':122,'opcode':11},
                      {'type':32,'oi':703,'opcode':80},{'type':-1,'opcode':3,'string':'camera'}]:
            self.assertFalse(camera_independent(self.condition([token])))

    def test_unrelated_decorations_and_whole_playfield_conditions_are_untouched(self):
        condition=self.condition();self.assertEqual(interest_conditions([{'conditions':[condition]}],{781}),[])
        condition['opcode']=-10;self.assertFalse(camera_independent(condition))


if __name__ == '__main__': unittest.main()
