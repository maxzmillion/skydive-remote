"""Mocked toolbar and shortcut. No live input, Windows prompts or recording."""
import asyncio
import unittest
from unittest.mock import AsyncMock,Mock,patch

import voice_start as voice
from win_desktop import Toolbar,_classify

IDLE=Toolbar("idle",True,(781,-6,1139,97),21,42)
ACTIVE=Toolbar("active",True,(878,45,1042,138),21,53)
MAIN=(21,42,"Skydive",(0,-10,1920,291))
FULL=(21,51,"overlay",(0,0,1920,1080))
BAR=(21,52,"overlay",IDLE.rect)
TASK=(21,53,"Skydive task",(0,20,1920,390))
BADGE=(21,54,"overlay",ACTIVE.rect)

class WindowTests(unittest.TestCase):
    def test_setup_is_not_a_toolbar_or_a_launch_request(self):
        setup=(21,99,"Set Up Skydive",(310,170,850,660))
        for rows in ([setup],[MAIN,BAR,setup]):
            self.assertEqual(_classify(rows,99,1920,1080),Toolbar("setup",pid=21))

    def test_toolbar_first_or_last(self):
        for rows in ([MAIN,FULL,BAR],[BAR,FULL,MAIN]):
            self.assertEqual(_classify(rows,42,1920,1080),IDLE)
            self.assertFalse(_classify(rows,7,1920,1080).focused)
    def test_ambiguous(self):
        for rows in ([MAIN,FULL],[MAIN,BADGE,BAR],[MAIN,BAR,BAR],[BAR],[MAIN,BAR,(22,61,"overlay",IDLE.rect)]):
            self.assertEqual(_classify(rows,42,1920,1080).phase,"unknown")
    def test_active_task(self):
        for rows in ([MAIN,TASK,BADGE,FULL],[MAIN,TASK,BAR,BADGE,FULL]):
            self.assertEqual(_classify(rows,42,1920,1080),ACTIVE)
            self.assertEqual(_classify(rows,53,1920,1080),ACTIVE)
            self.assertFalse(_classify(rows,54,1920,1080).focused)
            self.assertEqual(_classify([*rows,TASK],42,1920,1080).phase,"unknown")

class AutomaticHelperTests(unittest.TestCase):
    def setUp(self):
        self.helper=voice.Bridge()
        self.desk=Mock()
        self.enterContext(patch.multiple(voice,desk=self.desk,INSTALLED=Mock()))
        self.thread=self.enterContext(patch.object(voice.threading,"Thread"))
        self.desk.desktop_ready.return_value=True
    def test_waits_for_passkey_and_desktop(self):
        self.helper.maintain(False)
        self.desk.desktop_ready.return_value=False
        self.helper.maintain(True)
        self.thread.assert_not_called()
    def test_automatic_start_is_single_and_noninteractive(self):
        self.helper.maintain(True)
        self.helper.maintain(True)
        self.thread.assert_called_once_with(target=self.helper._connect,args=(None,True),daemon=True)
        self.thread.return_value.start.assert_called_once()
    def test_helper_exit_logs_code_and_allows_recovery(self):
        self.helper.process=object()
        self.helper.pipe=object()
        with patch.object(self.helper,"_dispose"), patch.object(voice,"_exit_code",return_value=42), \
                patch.object(voice.crash_log,"record") as record:
            self.helper.maintain(True)
            record.assert_called_once_with("mic-exit",code=42)
        self.assertIsNone(self.helper.pipe)
        self.thread.return_value.start.assert_called_once()
    def test_local_disable_suppresses_repair(self):
        self.helper.pipe=object()
        with patch.object(self.helper,"_dispose"):
            self.helper.toggle_local(None)
        self.helper.maintain(True)
        self.thread.assert_not_called()
    def test_closed_or_backing_off_never_launches(self):
        self.helper.retry_at=voice.time.monotonic()+30
        self.helper.maintain(True)
        self.helper.close()
        self.helper.retry_at=0
        self.helper.maintain(True)
        self.thread.assert_not_called()
    def test_forget_drops_automatic_helper(self):
        self.helper.pipe=object()
        self.helper.automatic=True
        with patch.object(self.helper,"_dispose") as dispose:
            self.helper.maintain(False)
            dispose.assert_called_once()
        self.assertIsNone(self.helper.pipe)

class TriggerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.desk=Mock()
        self.desk.desktop_ready.return_value=True
        self.helper=Mock(press=AsyncMock(),starting_until=0.)
        self.helper.status.return_value="Ready"
        self.enterContext(patch.multiple(voice,desk=self.desk,bridge=self.helper))
        self.runner=Mock(sleep=AsyncMock(),to_thread=AsyncMock(return_value=False))
        self.enterContext(patch.object(voice,"asyncio",self.runner))
    async def test_already_running(self):
        self.desk.toolbar.return_value=ACTIVE
        self.runner.to_thread.return_value=True
        self.helper.status.return_value="Off"
        self.assertEqual(await voice.start(),"active")
        self.helper.press.assert_not_called()
        self.desk.open_skydive.assert_not_called()
    async def test_one_press_only(self):
        self.desk.toolbar.side_effect=[Toolbar(),Toolbar(),IDLE,IDLE,IDLE,ACTIVE,ACTIVE]
        self.runner.to_thread.side_effect=[False,False,True]
        self.assertEqual(await voice.start(),"started")
        self.helper.press.assert_awaited_once_with(IDLE)
        self.desk.open_skydive.assert_called_once_with()
    async def test_delayed_cold_start(self):
        self.desk.toolbar.side_effect=[Toolbar()]*70+[IDLE,IDLE,IDLE,ACTIVE,ACTIVE]
        self.runner.to_thread.side_effect=[False,False,True]
        self.assertEqual(await voice.start(),"started")
        self.helper.press.assert_awaited_once_with(IDLE)
        self.desk.open_skydive.assert_called_once_with()
    async def test_closed_times_out_without_press(self):
        self.desk.toolbar.return_value=Toolbar()
        with self.assertRaises(voice.StartError):await voice.start()
        self.helper.press.assert_not_called()
    async def test_no_retry(self):
        self.desk.toolbar.return_value=IDLE
        with self.assertRaises(voice.StartError):await voice.start()
        self.helper.press.assert_awaited_once_with(IDLE)
    async def test_never_focused(self):
        self.desk.toolbar.return_value=Toolbar("idle",False,IDLE.rect,21,42)
        with self.assertRaises(voice.StartError):await voice.start()
        self.helper.press.assert_not_called()
    async def test_cancel_while_focusing(self):
        self.desk.toolbar.return_value=IDLE
        voice.asyncio.sleep.side_effect=asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):await voice.start()
        self.helper.press.assert_not_called()
    async def test_other_task_starts(self):
        self.desk.toolbar.side_effect=[IDLE,IDLE,ACTIVE,ACTIVE]
        self.runner.to_thread.side_effect=[False,False,True]
        self.assertEqual(await voice.start(),"active")
        self.helper.press.assert_not_called()
    async def test_setup_blocks_start_and_relaunch(self):
        self.desk.toolbar.return_value=Toolbar("setup",pid=21)
        with self.assertRaisesRegex(voice.StartError,"Set Up Skydive"):await voice.start()
        self.helper.press.assert_not_called()
        self.desk.open_skydive.assert_not_called()
    async def test_retry_task_without_capture_never_opens_audio(self):
        self.desk.toolbar.return_value=ACTIVE
        for value in (False,None):
            self.runner.to_thread.return_value=value
            with self.assertRaisesRegex(voice.StartError,"not confirmed"):await voice.start()
        self.helper.press.assert_not_called()
    async def test_wait_for_late_task_capture(self):
        self.desk.toolbar.return_value=ACTIVE
        self.runner.to_thread.side_effect=[False,None,True]
        self.assertEqual(await voice.start(),"active")
        self.helper.press.assert_not_called()
    async def test_start_failed_after_shortcut_never_repeats_shortcut(self):
        self.desk.toolbar.side_effect=[IDLE]*3+[ACTIVE]*22
        with self.assertRaisesRegex(voice.StartError,"not confirmed"):await voice.start()
        self.helper.press.assert_awaited_once_with(IDLE)
    async def test_capture_cannot_confirm_a_different_task(self):
        self.desk.toolbar.side_effect=[ACTIVE,Toolbar("active",True,ACTIVE.rect,21,54)]
        self.runner.to_thread.return_value=True
        with self.assertRaisesRegex(voice.StartError,"changed tasks"):await voice.start()
        self.helper.press.assert_not_called()
    async def test_no_privilege_prompt_from_phone(self):
        self.helper.status.return_value="Off"
        self.desk.toolbar.return_value=IDLE
        with self.assertRaises(voice.StartError):await voice.start()
        self.helper.toggle_local.assert_not_called()
        self.helper.press.assert_not_called()
    async def test_locked(self):
        self.desk.desktop_ready.return_value=False
        with self.assertRaises(voice.StartError):await voice.start()
        self.helper.press.assert_not_called()
    async def test_stop_active(self):
        self.desk.toolbar.side_effect=[ACTIVE,ACTIVE,Toolbar("unknown")]+[IDLE]*6
        self.assertEqual(await voice.stop(),"stopped")
        self.helper.press.assert_awaited_once_with(ACTIVE,stopping=True)
    async def test_stop_idle(self):
        self.desk.toolbar.return_value=IDLE
        self.helper.status.return_value="Off"
        self.assertEqual(await voice.stop(),"idle")
        self.helper.press.assert_not_called()
        self.desk.open_skydive.assert_not_called()
    async def test_stop_square_does_not_steal_focus(self):
        other=Toolbar("active",False,ACTIVE.rect,21,53)
        self.desk.toolbar.side_effect=[other,other,ACTIVE]+[IDLE]*6
        self.assertEqual(await voice.stop(),"stopped")
        self.desk.open_skydive.assert_not_called()
        self.helper.press.assert_awaited_once_with(other,stopping=True)
    async def test_stop_rejected_if_no_square_or_focus(self):
        self.desk.toolbar.return_value=Toolbar("active",False,ACTIVE.rect,21,53)
        self.helper.press.side_effect=voice.StartError(voice.STOP_FOCUS)
        with self.assertRaises(voice.StartError):await voice.stop()
        self.helper.press.assert_awaited_once()
    async def test_stop_pending_start(self):
        self.helper.starting_until=float("inf")
        self.desk.toolbar.side_effect=[IDLE]*10+[ACTIVE]*2+[IDLE]*6
        self.assertEqual(await voice.stop(),"stopped")
        self.helper.press.assert_awaited_once_with(ACTIVE,stopping=True)
    async def test_stop_does_not_send_to_different_task(self):
        self.desk.toolbar.side_effect=[Toolbar("active",False,ACTIVE.rect,21,53),Toolbar("active",True,ACTIVE.rect,21,70)]
        with self.assertRaises(voice.StartError):await voice.stop()
        self.helper.press.assert_not_called()
    async def test_stop_no_false_confirmation(self):
        self.desk.toolbar.side_effect=[ACTIVE]*2+[IDLE]*3+[ACTIVE]*80
        with self.assertRaises(voice.StartError):await voice.stop()
        self.helper.press.assert_awaited_once()
    async def test_stop_missing_window(self):
        self.desk.toolbar.side_effect=[ACTIVE]+[Toolbar()]*80
        with self.assertRaises(voice.StartError):await voice.stop()
    async def test_stop_no_helper(self):
        self.desk.toolbar.return_value=ACTIVE
        self.helper.status.return_value="Off"
        with self.assertRaises(voice.StartError):await voice.stop()
        self.helper.press.assert_not_called()
    async def test_stop_locked(self):
        self.desk.desktop_ready.return_value=False
        with self.assertRaises(voice.StartError):await voice.stop()
        self.helper.press.assert_not_called()
    async def test_no_confirmation_on_capture_or_unavailable(self):
        self.desk.toolbar.return_value=IDLE
        for value in (True,None):
            self.runner.to_thread.return_value=value
            with self.assertRaises(voice.StartError):await voice.stop()
        self.helper.press.assert_awaited_once()
        self.assertEqual(self.helper.press.await_args.args[0].phase,"inline")
        self.assertTrue(self.helper.press.await_args.kwargs["stopping"])
    async def test_start_while_capturing_in_main_window(self):
        self.desk.toolbar.return_value=IDLE
        self.runner.to_thread.return_value=True
        self.assertEqual(await voice.start(),"active")
        self.helper.press.assert_not_called()
    async def test_inline_capture_after_start(self):
        self.desk.toolbar.return_value=IDLE
        self.runner.to_thread.side_effect=[False]*3+[True]
        self.assertEqual(await voice.start(),"started")
        self.helper.press.assert_awaited_once_with(IDLE)
    async def test_inline_capture_changes_to_task_on_focus(self):
        self.desk.toolbar.side_effect=[Toolbar("idle",False,IDLE.rect,21,42),ACTIVE]+[IDLE]*6
        self.runner.to_thread.side_effect=[True]+[False]*5
        self.assertEqual(await voice.stop(),"stopped")
        self.desk.open_skydive.assert_not_called()
        self.helper.press.assert_awaited_once_with(ACTIVE,stopping=True)
    async def test_waits_for_mic_release(self):
        self.desk.toolbar.return_value=IDLE
        self.runner.to_thread.side_effect=[True]*3+[False]*5
        self.assertEqual(await voice.stop(),"stopped")
        self.assertEqual(self.runner.to_thread.await_count,8)
        self.helper.press.assert_awaited_once()
