"""Round-trip original FFV1 pixels and reject stale video references."""
import hashlib
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from resource_provenance import Inputs
from resource_video import FRAME_BYTES,video_frames,rgb_frames
from resource_windows import WindowError


class VideoChecks(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg'),'Run the actual codec roundtrip in the existing Dolphin image')
    def test_original_ffv1_frames_match_every_debugger_digest(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            frames=[bytes([i])*FRAME_BYTES for i in (0,32,128,255)]
            source=root/'pixels.rgb'
            source.write_bytes(b''.join(frames))
            video=root/'original.avi'
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','rawvideo','-pixel_format','rgb24',
                            '-video_size','640x480','-framerate','60','-i',str(source),
                            '-c:v','ffv1','-pix_fmt','bgr0','-an',str(video)],check=True,timeout=60)
            receipt={'file':video.name,'bytes':video.stat().st_size,'sha256':hashlib.sha256(video.read_bytes()).hexdigest()}
            actual=video_frames(Inputs(root),[receipt])
            self.assertEqual(actual['rgb_sha256'],[hashlib.sha256(frame).hexdigest() for frame in frames])
            self.assertEqual(len(actual['locations']),len(frames))
            with self.assertRaises(WindowError):video_frames(Inputs(root),[dict(receipt,sha256='0'*64)])
            with self.assertRaises(WindowError):video_frames(Inputs(root),[receipt,receipt])

    def test_rejected_decoder_cannot_produce_a_receipt(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'invalid.avi';path.write_bytes(b'not video')
            with self.assertRaises(WindowError):list(rgb_frames(path,decoder=sys.executable,timeout_seconds=2))


if __name__=='__main__':unittest.main()
