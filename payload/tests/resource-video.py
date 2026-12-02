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
from profile_wire import crc
from resource_provenance import Inputs
from resource_video import FRAME_BYTES,BAND_TOP,BAND_BYTES,telemetry_band,video_packets,rgb_frames
from resource_windows import WindowError

spec=importlib.util.spec_from_file_location('window_fixtures',Path(__file__).with_name('resource-windows.py'))
FIX=importlib.util.module_from_spec(spec);spec.loader.exec_module(FIX)


def pixels(words):
    frame=bytearray(FRAME_BYTES)
    for bit in range(256):
        if words[bit//16]&(1<<(bit%16)):
            at=((370+bit//64*4)*640+bit%64*10+5)*3;frame[at:at+3]=b'\xff'*3
    return frame


class VideoChecks(unittest.TestCase):
    def test_pixel_band_and_short_frame(self):
        words=[(index*53)&65535 for index in range(16)]
        frame=pixels(words)
        self.assertEqual(telemetry_band(frame),words)
        self.assertEqual(telemetry_band(frame[BAND_TOP*640*3:BAND_TOP*640*3+BAND_BYTES]),words)
        with self.assertRaises(WindowError):telemetry_band(b'partial')

    @unittest.skipUnless(shutil.which('ffmpeg'),'Run the actual codec roundtrip in the existing Dolphin image')
    def test_original_ffv1_frames_match_frozen_records_and_live_positions(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);q,records,_,_=FIX.sample()
            frozen=FIX.FIX.QUAL.packets(records)
            for packet in frozen:
                packet[4]=q['last_sequence']&65535;packet[5]=q['last_sequence']>>16;packet[15]=crc(packet[:15])
            raw=[(0x9f<<16)|(7<<10)|(6<<13),int(36.5*65536),int(30.5*65536)]
            live=FIX.FIX.QUAL.packet(0x90,0,raw);live[0]=0x4152;live[4]=q['last_sequence'];live[15]=crc(live[:15])
            values=[live,live]+frozen
            source=root/'pixels.rgb'
            with source.open('wb') as stream:
                for value in values:stream.write(pixels(value))
            video=root/'original.avi'
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','rawvideo','-pixel_format','rgb24',
                            '-video_size','640x480','-framerate','60','-i',str(source),
                            '-c:v','ffv1','-pix_fmt','bgr0','-an',str(video)],check=True,timeout=60)
            bands=list(rgb_frames(video,telemetry_only=True))
            self.assertEqual(len(bands),len(values))
            self.assertTrue(all(len(band)==BAND_BYTES for band in bands))
            self.assertEqual([telemetry_band(band) for band in bands],values)
            # The verifier must not search for other candidate recordings.
            (root/'unlisted.avi').write_bytes(b'Not a recording')
            receipt={'file':video.name,'bytes':video.stat().st_size,'sha256':hashlib.sha256(video.read_bytes()).hexdigest()}
            actual=video_packets(Inputs(root),[receipt])
            self.assertFalse(actual['invalid']);self.assertEqual(len(actual['locations']),len(values))
            assembled=actual['frozen'][(q['session'],q['last_sequence'])]['assembler'].records()
            self.assertEqual(assembled,records)
            observed=actual['live'][(q['session'],q['last_sequence'],'world')]
            self.assertEqual(observed['decoded']['player_x'],36.5)
            self.assertEqual([item['file_presentation'] for item in observed['locations']],[1,2])
            self.assertTrue(all(item['file']==video.name for item in actual['locations']))
            with self.assertRaises(WindowError):video_packets(Inputs(root),[dict(receipt,sha256='0'*64)])
            with self.assertRaises(WindowError):video_packets(Inputs(root),[receipt,receipt])

    def test_rejected_decoder_cannot_produce_a_receipt(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'invalid.avi';path.write_bytes(b'not video')
            with self.assertRaises(WindowError):list(rgb_frames(path,decoder=sys.executable,timeout_seconds=2))


if __name__=='__main__':unittest.main()
