"""YouTube Downloader: Tk GUI with an isolated, cancellable download worker."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import tempfile
import time
from urllib.parse import urlparse, parse_qs

BASE = Path(__file__).resolve().parent
FROZEN = getattr(sys, 'frozen', False)
SETTINGS = (Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'YouTubeDownloader' / 'settings.json') if FROZEN else BASE / 'settings.json'
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


def validate_url(value: str) -> str:
    value = value.strip()
    if not value.startswith(('https://', 'http://')):
        value = 'https://' + value
    parsed = urlparse(value)
    host = (parsed.hostname or '').lower()
    if host not in {'youtube.com', 'www.youtube.com', 'm.youtube.com',
                    'music.youtube.com', 'youtu.be', 'www.youtu.be'}:
        raise ValueError('Please paste a YouTube video link.')
    video_id = None
    if host.endswith('youtu.be'):
        video_id = parsed.path.strip('/').split('/')[0]
    elif parsed.path == '/watch':
        video_id = parse_qs(parsed.query).get('v', [''])[0]
    elif parsed.path.startswith(('/shorts/', '/live/', '/embed/')):
        video_id = parsed.path.split('/')[2]
    import re
    if not video_id or not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
        raise ValueError('Use a video, Shorts, or live-video link, not a channel or playlist.')
    return 'https://www.youtube.com/watch?v=' + video_id


def read_settings():
    try:
        return json.loads(SETTINGS.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}


def worker_command(request):
    if FROZEN:
        return [sys.executable, '--worker', json.dumps(request)]
    return [sys.executable, '-u', str(BASE / 'main.py'), '--worker', json.dumps(request)]


def download_options(request, ffmpeg):
    opts = {
        'noplaylist': True, 'quiet': True, 'no_warnings': False,
        'socket_timeout': 25, 'retries': 3, 'fragment_retries': 3,
        'ffmpeg_location': ffmpeg, 'windowsfilenames': True,
        'outtmpl': str(Path(request['folder']) / '%(title).160B [%(id)s].%(ext)s'),
        'overwrites': False,
    }
    bundled_node = BASE / 'tools' / 'node.exe'
    runtime = str(bundled_node) if bundled_node.is_file() else (read_settings().get('node') or shutil.which('node'))
    if runtime and Path(runtime).is_file():
        opts['js_runtimes'] = {'node': {'path': runtime}}
    if request.get('mode') == 'Audio only':
        opts['format'] = 'bestaudio/best'
        if request.get('audio') == 'MP3 (320 kbps)':
            opts['postprocessors'] = [{'key': 'FFmpegExtractAudio',
                                      'preferredcodec': 'mp3', 'preferredquality': '320'}]
    else:
        height = request.get('height')
        limit = f'[height<={int(height)}]' if height else ''
        opts['format'] = f'bv*{limit}+ba/b{limit}'
        opts['merge_output_format'] = 'mkv'
    return opts


def worker(request):
    import imageio_ffmpeg
    import yt_dlp

    def emit(kind, **data):
        payload = json.dumps({'type': kind, **data})
        if request.get('_events_path'):
            with open(request['_events_path'], 'a', encoding='utf-8') as stream:
                stream.write(payload + '\n')
        else:
            print(payload, flush=True)

    class Logger:
        def debug(self, message):
            pass

        def warning(self, message):
            emit('log', text='Warning: ' + message)

        def error(self, message):
            emit('log', text=message)

    opts = download_options(request, imageio_ffmpeg.get_ffmpeg_exe())
    opts['logger'] = Logger()
    last = [0.0]

    def progress(data):
        import time
        if data['status'] == 'downloading':
            now = time.monotonic()
            if now - last[0] < 0.2:
                return
            last[0] = now
            total = data.get('total_bytes') or data.get('total_bytes_estimate')
            percent = data.get('downloaded_bytes', 0) * 100 / total if total else None
            emit('progress', percent=percent, speed=data.get('speed'), eta=data.get('eta'))
        elif data['status'] == 'finished':
            emit('status', text='Stream downloaded. Preparing your file...')

    def postprocess(data):
        if data.get('status') == 'started':
            emit('processing', text='Processing audio / video. Please wait...')

    opts['progress_hooks'] = [progress]
    opts['postprocessor_hooks'] = [postprocess]
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(request['url'], download=False)
            if not info or info.get('_type') == 'playlist':
                raise ValueError('Please use a single video link.')
            if info.get('is_live'):
                raise ValueError('This video is still live. Try again after the stream ends.')
            if request['action'] == 'inspect':
                heights = sorted({int(f['height']) for f in info.get('formats', [])
                                  if f.get('height') and f.get('vcodec') != 'none'}, reverse=True)
                emit('info', title=info.get('title', 'YouTube video'),
                     duration=info.get('duration'), heights=heights)
            else:
                emit('status', text='Downloading: ' + info.get('title', 'video'))
                # Download the metadata just resolved, avoiding a second extraction.
                ydl.process_ie_result(info, download=True)
                emit('done', folder=request['folder'])
        return 0
    except Exception as exc:
        emit('error', text=str(exc))
        return 1


def launch_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    if os.name == 'nt':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Omar.YouTubeDownloader.Desktop')

    class App(tk.Tk):
        def __init__(self):
            super().__init__()
            self.title('YouTube Downloader')
            if (BASE / 'app.ico').is_file():
                self.iconbitmap(str(BASE / 'app.ico'))
            self.geometry('800x740')
            self.minsize(720, 680)
            self.configure(bg='#f4f6fa')
            self.events = queue.Queue()
            self.process = None
            self.busy = False
            self.cancelled = threading.Event()
            self.checked_url = None
            self.heights = {'Best available': None}
            self.config_data = read_settings()
            self.url = tk.StringVar()
            self.mode = tk.StringVar(value='Video + audio')
            self.quality = tk.StringVar(value='Best available')
            self.audio = tk.StringVar(value='MP3 (320 kbps)')
            self.folder = tk.StringVar(value=self.config_data.get('folder', str(Path.home() / 'Downloads' / 'YouTube')))
            self.status = tk.StringVar(value='Paste a link to get started.')
            self.video_title = tk.StringVar(value='Your video details will appear here')
            style = ttk.Style(self)
            style.theme_use('clam')
            style.configure('.', font=('Segoe UI', 11), background='#f4f6fa', foreground='#18253b')
            style.configure('TButton', padding=(14, 10))
            style.configure('Accent.TButton', background='#2364e8', foreground='white')
            style.map('Accent.TButton', background=[('active', '#194dbb'), ('disabled', '#94b3ed')])
            style.configure('TEntry', padding=8, fieldbackground='white')
            style.configure('TCombobox', padding=7, fieldbackground='white')
            style.configure('Horizontal.TProgressbar', background='#2364e8', troughcolor='#e2e7f0')
            main = ttk.Frame(self, padding=28)
            main.pack(fill='both', expand=True)
            main.columnconfigure(0, weight=1)
            ttk.Label(main, text='YouTube Downloader', font=('Segoe UI', 25, 'bold')).grid(row=0, column=0, sticky='w')
            ttk.Label(main, text='One link. Video or audio. Saved to your computer.', foreground='#58667d').grid(row=1, column=0, sticky='w', pady=(4, 22))
            ttk.Label(main, text='1  Paste a video link', font=('Segoe UI', 11, 'bold')).grid(row=2, column=0, sticky='w')
            link = ttk.Frame(main)
            link.grid(row=3, column=0, sticky='ew', pady=(8, 10))
            link.columnconfigure(0, weight=1)
            self.entry = ttk.Entry(link, textvariable=self.url)
            self.entry.grid(row=0, column=0, sticky='ew', padx=(0, 10))
            self.inspect_button = ttk.Button(link, text='Check video', command=self.inspect)
            self.inspect_button.grid(row=0, column=1)
            self.entry.bind('<Return>', lambda e: self.inspect())
            ttk.Label(main, textvariable=self.video_title, wraplength=700, foreground='#58667d').grid(row=4, column=0, sticky='w', pady=(0, 18))
            ttk.Label(main, text='2  Choose your download', font=('Segoe UI', 11, 'bold')).grid(row=5, column=0, sticky='w')
            options = ttk.Frame(main)
            options.grid(row=6, column=0, sticky='ew', pady=(8, 8))
            options.columnconfigure(0, weight=1)
            options.columnconfigure(1, weight=1)
            self.mode_box = ttk.Combobox(options, textvariable=self.mode, values=['Video + audio', 'Audio only'], state='readonly')
            self.mode_box.grid(row=0, column=0, sticky='ew', padx=(0, 12))
            self.mode_box.bind('<<ComboboxSelected>>', self.change_mode)
            self.quality_box = ttk.Combobox(options, textvariable=self.quality, values=list(self.heights), state='readonly')
            self.quality_box.grid(row=0, column=1, sticky='ew')
            self.audio_box = ttk.Combobox(options, textvariable=self.audio, values=['MP3 (320 kbps)', 'Original audio (best quality)'], state='readonly')
            self.hint = ttk.Label(main, text='Check the video to see its available resolutions. Best available works immediately.', foreground='#58667d', wraplength=700)
            self.hint.grid(row=7, column=0, sticky='w', pady=(0, 18))
            ttk.Label(main, text='3  Save to', font=('Segoe UI', 11, 'bold')).grid(row=8, column=0, sticky='w')
            destination = ttk.Frame(main)
            destination.grid(row=9, column=0, sticky='ew', pady=(8, 18))
            destination.columnconfigure(0, weight=1)
            self.folder_entry = ttk.Entry(destination, textvariable=self.folder)
            self.folder_entry.grid(row=0, column=0, sticky='ew', padx=(0, 10))
            self.browse_button = ttk.Button(destination, text='Browse...', command=self.browse)
            self.browse_button.grid(row=0, column=1)
            actions = ttk.Frame(main)
            actions.grid(row=10, column=0, sticky='ew')
            self.download_button = ttk.Button(actions, text='Download', style='Accent.TButton', command=self.download)
            self.download_button.pack(side='left')
            self.cancel_button = ttk.Button(actions, text='Cancel', command=self.cancel, state='disabled')
            self.cancel_button.pack(side='left', padx=10)
            ttk.Button(actions, text='Open folder', command=self.open_folder).pack(side='right')
            self.progress = ttk.Progressbar(main, mode='determinate', maximum=100)
            self.progress.grid(row=11, column=0, sticky='ew', pady=(20, 8))
            ttk.Label(main, textvariable=self.status, wraplength=700).grid(row=12, column=0, sticky='w')
            self.log = tk.Text(main, height=4, wrap='word', font=('Consolas', 9), bg='#eaf0f8', fg='#42516a', relief='flat', padx=10, pady=8, state='disabled')
            self.log.grid(row=13, column=0, sticky='nsew', pady=(12, 8))
            main.rowconfigure(13, weight=1)
            ttk.Label(main, text='Video uses the original streams; merged files use MKV. Audio can be MP3 or original.', foreground='#58667d', font=('Segoe UI', 9), wraplength=700).grid(row=14, column=0, sticky='w')
            self.url.trace_add('write', self.url_changed)
            self.protocol('WM_DELETE_WINDOW', self.close)
            self.after(100, self.poll)
            self.entry.focus_set()

        def url_changed(self, *_):
            self.checked_url = None
            self.heights = {'Best available': None}
            self.quality.set('Best available')
            self.quality_box.configure(values=list(self.heights))
            self.video_title.set('Your video details will appear here')

        def change_mode(self, *_):
            audio = self.mode.get() == 'Audio only'
            self.quality_box.grid_remove() if audio else self.quality_box.grid()
            self.audio_box.grid(row=0, column=1, sticky='ew') if audio else self.audio_box.grid_remove()

        def browse(self):
            chosen = filedialog.askdirectory(initialdir=self.folder.get() if Path(self.folder.get()).is_dir() else str(Path.home()))
            if chosen:
                self.folder.set(chosen)

        def open_folder(self):
            try:
                folder = Path(self.folder.get()).expanduser()
                folder.mkdir(parents=True, exist_ok=True)
                os.startfile(str(folder))
            except OSError as exc:
                messagebox.showerror('Cannot open folder', str(exc))

        def inspect(self):
            self.start('inspect')

        def download(self):
            self.start('download')

        def set_busy(self, busy):
            self.busy = busy
            for widget in (self.entry, self.folder_entry, self.browse_button, self.inspect_button, self.download_button):
                widget.configure(state='disabled' if busy else 'normal')
            for widget in (self.mode_box, self.quality_box, self.audio_box):
                widget.configure(state='disabled' if busy else 'readonly')
            self.cancel_button.configure(state='normal' if busy else 'disabled')

        def start(self, action):
            if self.busy:
                return
            try:
                url = validate_url(self.url.get())
                if not self.folder.get().strip():
                    raise ValueError('Choose a destination folder.')
                folder = Path(self.folder.get()).expanduser().resolve()
                if action == 'download':
                    folder.mkdir(parents=True, exist_ok=True)
                request = {'action': action, 'url': url, 'folder': str(folder),
                           'mode': self.mode.get(), 'height': self.heights[self.quality.get()],
                           'audio': self.audio.get()}
                self.config_data['folder'] = str(folder)
                SETTINGS.parent.mkdir(parents=True, exist_ok=True)
                SETTINGS.write_text(json.dumps(self.config_data, indent=2), encoding='utf-8')
            except (ValueError, OSError) as exc:
                messagebox.showerror('Check your input', str(exc))
                return
            self.cancelled.clear()
            self.set_busy(True)
            self.progress.configure(mode='indeterminate', value=0)
            self.progress.start(12)
            self.status.set('Checking video...' if action == 'inspect' else 'Connecting to YouTube...')
            self.log.configure(state='normal')
            self.log.delete('1.0', 'end')
            self.log.configure(state='disabled')
            threading.Thread(target=self.run_process, args=(request,), daemon=True).start()

        def run_process(self, request):
            try:
                # A file event channel also works in Windows apps without a console.
                with tempfile.TemporaryDirectory(prefix='youtube-downloader-') as temporary:
                    events_path = Path(temporary) / 'events.jsonl'
                    log_path = Path(temporary) / 'worker.log'
                    events_path.touch()
                    request['_events_path'] = str(events_path)
                    with log_path.open('w', encoding='utf-8') as diagnostic:
                        process = subprocess.Popen(worker_command(request), stdout=diagnostic,
                                                   stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
                        self.process = process
                        if self.cancelled.is_set():
                            self.stop_process(process)
                        with events_path.open(encoding='utf-8') as stream:
                            while True:
                                position = stream.tell()
                                line = stream.readline()
                                if line.endswith('\n'):
                                    self.events.put(json.loads(line))
                                    continue
                                stream.seek(position)
                                if process.poll() is not None:
                                    # Drain final writes after the process closes its file handles.
                                    for remaining in stream:
                                        if remaining.strip():
                                            self.events.put(json.loads(remaining))
                                    break
                                time.sleep(0.1)
                        code = process.wait()
                    if code and not self.cancelled.is_set():
                        details = log_path.read_text(encoding='utf-8', errors='replace').strip()
                        if details:
                            self.events.put({'type': 'error', 'text': details[-4000:]})
                self.events.put({'type': 'exit', 'code': code})
            except Exception as exc:
                self.events.put({'type': 'error', 'text': str(exc)})
                self.events.put({'type': 'exit', 'code': 1})

        @staticmethod
        def stop_process(process):
            if process.poll() is None:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                                   creationflags=NO_WINDOW, capture_output=True)
                else:
                    process.terminate()

        def cancel(self):
            self.cancelled.set()
            self.status.set('Cancelling...')
            self.cancel_button.configure(state='disabled')
            if self.process:
                threading.Thread(target=self.stop_process, args=(self.process,), daemon=True).start()

        def poll(self):
            while not self.events.empty():
                event = self.events.get_nowait()
                kind = event.get('type')
                if self.cancelled.is_set() and kind != 'exit':
                    continue
                if kind == 'progress':
                    percent = event.get('percent')
                    if percent is not None:
                        self.progress.stop()
                        self.progress.configure(mode='determinate', value=percent)
                    speed = event.get('speed')
                    eta = event.get('eta')
                    self.status.set(f"Downloading stream: {percent:.1f}%" if percent is not None else 'Downloading...')
                    if speed:
                        self.status.set(self.status.get() + f'  |  {speed / 1048576:.1f} MB/s')
                    if eta is not None:
                        self.status.set(self.status.get() + f'  |  {eta}s remaining')
                elif kind in ('status', 'processing'):
                    self.status.set(event['text'])
                    if kind == 'processing':
                        self.progress.configure(mode='indeterminate')
                        self.progress.start(12)
                elif kind == 'info':
                    self.heights = {'Best available': None, **{f'{h}p': h for h in event['heights']}}
                    self.quality_box.configure(values=list(self.heights))
                    seconds = int(event.get('duration') or 0)
                    self.video_title.set(f"{event['title']}  |  {seconds // 60}:{seconds % 60:02d}")
                    self.status.set('Ready. Choose a quality and click Download.')
                elif kind == 'done':
                    self.status.set('Download complete. Click Open folder to find your file.')
                    self.progress.stop()
                    self.progress.configure(mode='determinate', value=100)
                elif kind in ('error', 'log'):
                    self.log.configure(state='normal')
                    self.log.insert('end', event['text'] + '\n')
                    self.log.see('end')
                    self.log.configure(state='disabled')
                    if kind == 'error':
                        self.status.set('Could not complete the request. See details below.')
                elif kind == 'exit':
                    self.progress.stop()
                    if self.cancelled.is_set():
                        self.status.set('Cancelled. Partial files can resume on your next download.')
                    elif event['code'] != 0:
                        self.status.set('Request failed. Check the details below and try again.')
                    self.process = None
                    self.set_busy(False)
            self.after(100, self.poll)

        def close(self):
            if self.busy:
                self.cancel()
                self.after(100, self.wait_close)
            else:
                self.destroy()

        def wait_close(self):
            if self.busy:
                self.after(100, self.wait_close)
            else:
                self.destroy()

    App().mainloop()


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--worker':
        sys.exit(worker(json.loads(sys.argv[2])))
    launch_gui()
