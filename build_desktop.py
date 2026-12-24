"""Build the desktop app. Run with the project's virtual environment."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
from PIL import Image, ImageDraw

BASE = Path(__file__).resolve().parent


def make_icon():
    scale = 4
    image = Image.new('RGBA', (256 * scale, 256 * scale))
    draw = ImageDraw.Draw(image)
    def box(values):
        return tuple(int(v * scale) for v in values)
    draw.rounded_rectangle(box((8, 8, 248, 248)), radius=52 * scale, fill='#e53935')
    draw.polygon([box(p) for p in [(104, 44), (104, 115), (164, 80)]], fill='white')
    draw.rounded_rectangle(box((117, 128, 139, 174)), radius=5 * scale, fill='white')
    draw.polygon([box(p) for p in [(96, 161), (160, 161), (128, 192)]], fill='white')
    draw.line([box(p) for p in [(74, 184), (74, 210), (182, 210), (182, 184)]], fill='white', width=13 * scale, joint='curve')
    image = image.resize((256, 256), Image.Resampling.LANCZOS)
    image.save(BASE / 'app.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
    image.save(BASE / 'app-icon.png')


def find_node():
    """Use the Node path in settings.json when present, otherwise the one on PATH."""
    settings = BASE / 'settings.json'
    configured = json.loads(settings.read_text(encoding='utf-8-sig')).get('node') if settings.is_file() else None
    node = configured or shutil.which('node')
    if not node or not Path(node).is_file():
        raise SystemExit('Node runtime not found. Install Node.js or set "node" in settings.json.')
    return Path(node)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--work', required=True)
    args = parser.parse_args()
    make_icon()
    node = find_node()
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed',
               '--name', 'YouTube Downloader', '--icon', str(BASE / 'app.ico'),
               '--add-data', f'{BASE / "app.ico"};.',
               '--add-binary', f'{node};tools',
               '--collect-all', 'yt_dlp', '--collect-all', 'yt_dlp_ejs',
               '--collect-all', 'imageio_ffmpeg', '--distpath', args.output,
               '--workpath', str(Path(args.work) / 'build'),
               '--specpath', args.work, str(BASE / 'main.py')]
    subprocess.run(command, cwd=BASE, check=True)
