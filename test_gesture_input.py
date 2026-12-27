import unittest
from unittest.mock import patch
import win_desktop as desk
class GestureInputTests(unittest.TestCase):
    def test_wheel_axes_and_right_click(self):
        with patch.object(desk,'send') as send:
            desk.scroll(.2,.4,-2)
            m=send.call_args.args[0][-1].data.m
            self.assertEqual((m.flags,m.data),(0x800,(-240)&0xffffffff))
            desk.scroll(.2,.4,3,'horizontal')
            m=send.call_args.args[0][-1].data.m
            self.assertEqual((m.flags,m.data),(0x1000,360))
            desk.right_click(.2,.4)
            self.assertEqual([i.data.m.flags for i in send.call_args.args[0]],[0x8001,8,16])
            with self.assertRaises(ValueError):desk.scroll(.2,.4,7)
            with self.assertRaises(ValueError):desk.scroll(.2,.4,1,'diagonal')
    def test_drag_control(self):
        with patch.object(desk,'send') as send,patch.object(desk.u,'GetAsyncKeyState',return_value=0):
            desk.drag_start(.2,.4)
            self.assertEqual([i.data.m.flags for i in send.call_args.args[0]],[0x8001,2])
            desk.drag_move(.4,.5)
            self.assertEqual([i.data.m.flags for i in send.call_args.args[0]],[0x8001])
        with patch.object(desk,'guard'),patch.object(desk.u,'SendInput',return_value=1) as inject:
            desk.drag_release()
            self.assertEqual(inject.call_args.args[1][0].data.m.flags,4)
if __name__=='__main__':unittest.main()
