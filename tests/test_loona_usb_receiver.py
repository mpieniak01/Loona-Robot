import time
import unittest
from collections import deque

from loona_usb_receiver import (
    CAMERA_ACTIVITY,
    CAMERA_SAMPLE_TIMEOUT,
    FrameSource,
    camera_layer,
    presentation_times,
)


class CameraPresentationTest(unittest.TestCase):
    def test_requires_focused_pilot_and_unambiguous_video_layer(self):
        pilot = f"topResumedActivity=ActivityRecord{{u0 {CAMERA_ACTIVITY} t35}}"
        focus = f"mCurrentFocus=Window{{u0 {CAMERA_ACTIVITY}}}"
        layer = f"abc SurfaceView[{CAMERA_ACTIVITY}](BLAST)#25"
        state = f"{pilot}\n{focus}\nRequestedLayerState{{{layer} parentId=24}}"
        self.assertEqual(camera_layer(state), (True, layer))
        self.assertEqual(camera_layer(f"{pilot}\n{focus}"), (True, None))
        self.assertEqual(camera_layer(state.replace(focus, "mCurrentFocus=Launcher")), (False, None))
        self.assertEqual(camera_layer(state + f"\n{layer[:-2]}26"), (True, None))

    def test_ignores_empty_and_pending_surface_presentations(self):
        output = "16666666\n1 0 2\n3 9223372036854775807 4\n5 9 10\n8 12 13\n9 12 13\n"
        self.assertEqual(presentation_times(output), {9, 12})

    def test_frozen_layer_and_replacement_invalidate_frame_and_old_stream(self):
        source = FrameSource([], "")
        source.observe_camera(True, "layer#1", {10, 11, 12})
        self.assertFalse(source.status()["camera_video_confirmed"])
        source.observe_camera(True, "layer#1", {13, 14, 15})
        self.assertTrue(source.status()["camera_video_confirmed"])

        source.frame, source.frames, source.last_frame = b"old frame", 1, time.monotonic()
        self.assertTrue(source.status()["ready"])
        old_epoch = source.get_frame()[2]

        source.observe_camera(True, "layer#1", {13, 14, 15})
        self.assertFalse(source.status()["camera_video_confirmed"])
        self.assertIsNone(source.get_frame()[0])
        source.observe_camera(True, "layer#2", {20, 21, 22})
        self.assertFalse(source.status()["camera_video_confirmed"])
        source.observe_camera(True, "layer#2", {23, 24, 25})
        self.assertTrue(source.status()["camera_video_confirmed"])
        self.assertFalse(source.status()["ready"])

        source.frame, source.frames, source.last_frame = b"new frame", 2, time.monotonic()
        self.assertIsNone(source.get_frame(after=1, epoch=old_epoch)[0])
        self.assertEqual(source.get_frame()[0], b"new frame")

    def test_old_frames_are_rejected_when_the_monitor_stops_reporting(self):
        source = FrameSource([], "")
        source.frame, source.frames, source.last_frame = b"old frame", 1, time.monotonic()
        source.video_confirmed_at = time.monotonic() - CAMERA_SAMPLE_TIMEOUT
        self.assertFalse(source.status()["ready"])
        self.assertIsNone(source.get_frame()[0])

    def test_decoded_frames_wait_for_a_later_camera_sample(self):
        source = FrameSource([], "")
        pending = deque()
        source.observe_camera(True, "layer", {1, 2, 3}, observed_at=10)
        source.observe_camera(True, "layer", {4, 5, 6}, observed_at=11)
        with source.condition:
            source.receive_frame(pending, b"unconfirmed", 11.1)
            source.receive_frame(pending, b"latest", 12.2)
        self.assertIsNone(source.frame)

        source.observe_camera(True, "layer", {7, 8, 9}, observed_at=12.3)
        with source.condition:
            source.receive_frame(pending, b"next", 12.4)
        self.assertEqual(source.frame, b"unconfirmed")
        self.assertEqual(len(pending), 2)


if __name__ == "__main__":
    unittest.main()
