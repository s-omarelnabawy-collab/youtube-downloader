import unittest
from main import validate_url, download_options


class InputAndFormats(unittest.TestCase):
    def test_youtube_variants_normalize_to_one_video(self):
        for url in ('youtu.be/BaW_jenozKc?t=5',
                    'https://www.youtube.com/shorts/BaW_jenozKc',
                    'https://youtube.com/watch?v=BaW_jenozKc&list=anything'):
            self.assertEqual(validate_url(url), 'https://www.youtube.com/watch?v=BaW_jenozKc')

    def test_reject_unrelated_domains_and_non_video_links(self):
        for url in ('https://youtube.com.evil.test/watch?v=BaW_jenozKc',
                    'https://youtube.com/playlist?list=123', '',
                    'https://youtube.com/watch?v=123'):
            with self.assertRaises(ValueError):
                validate_url(url)

    def test_resolution_caps_combined_and_separate_fallbacks(self):
        opts = download_options({'folder': '.', 'mode': 'Video + audio', 'height': 720}, 'ffmpeg.exe')
        self.assertEqual(opts['format'], 'bv*[height<=720]+ba/b[height<=720]')
        self.assertFalse(opts['overwrites'])
        self.assertTrue(opts['noplaylist'])

    def test_original_audio_is_not_reencoded(self):
        opts = download_options({'folder': '.', 'mode': 'Audio only', 'audio': 'Original audio (best quality)'}, 'ffmpeg.exe')
        self.assertEqual(opts['format'], 'bestaudio/best')
        self.assertNotIn('postprocessors', opts)

    def test_mp3_conversion(self):
        opts = download_options({'folder': '.', 'mode': 'Audio only', 'audio': 'MP3 (320 kbps)'}, 'ffmpeg.exe')
        self.assertEqual(opts['postprocessors'][0]['preferredcodec'], 'mp3')


if __name__ == '__main__':
    unittest.main()
