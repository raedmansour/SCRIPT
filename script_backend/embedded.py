"""Bounded, local probing and on-demand publication of embedded text subtitles."""
from collections import OrderedDict
from pathlib import Path
from threading import RLock
from time import monotonic
import json
import os
import re
import shutil
import subprocess
import tempfile

from script_engine.errors import EngineError
from script_engine.storage import fingerprint, _publish_no_replace
from script_engine.subtitles import read_srt, validate_language
from .files import checked_path, media_signature
from .media_client import safe_local

TEXT_CODECS = {'subrip', 'ass', 'ssa', 'mov_text', 'webvtt', 'text'}
IMAGE_CODECS = {'hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle', 'xsub'}
LANGUAGES = {'ar': 'ar', 'ara': 'ar', 'arabic': 'ar', 'en': 'en', 'eng': 'en', 'english': 'en'}
CONTAINERS = {'.mkv', '.mp4', '.m4v', '.mov', '.webm'}
MEDIA_FORMATS = 'matroska,webm,mov,mp4,m4a,3gp,3g2,mj2'
ARTIFACT = re.compile(r'\.script-embedded-([a-f0-9]{16})-(\d+)\.srt$', re.I)
LIMIT = 256


def media_tag(media):
    identity=media_signature(media)
    # Device numbers can change when the same filesystem is remounted.
    identity.pop('device')
    return fingerprint({'path': str(media), 'identity': identity})[:16]


def artifact_name(media, language, tag, index, *, sdh=False, default=False):
    flags=('.sdh' if sdh else '')+('.default' if default else '')
    return f'{media.stem}.{language}{flags}.script-embedded-{tag}-{index}.srt'


class EmbeddedSubtitles:
    def __init__(self, config):
        self.config = config
        self.lock = RLock()
        self.observations = OrderedDict()
        self.failures = OrderedDict()

    @staticmethod
    def remember(cache, key, value):
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > LIMIT:
            cache.popitem(last=False)

    def streams(self, media):
        media = safe_local(media, self.config.input_roots)
        if media.suffix.lower() not in CONTAINERS or not media.stat().st_size or not shutil.which('ffprobe'):
            return []
        tag = media_tag(media)
        with self.lock:
            if tag in self.observations:
                self.observations.move_to_end(tag)
                deadline, rows = self.observations[tag]
                if deadline is None or monotonic() < deadline:
                    return rows
            rows = []
            try:
                with tempfile.TemporaryFile() as output:
                    subprocess.run([
                        'ffprobe', '-v', 'error', '-protocol_whitelist', 'file',
                        '-format_whitelist', MEDIA_FORMATS, '-select_streams', 's',
                        '-show_entries', 'stream=index,codec_name:stream_tags=language,title:stream_disposition',
                        '-of', 'json', str(media)
                    ], stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                        timeout=10, check=True)
                    output.seek(0)
                    data = output.read(1_000_001)
                if len(data) > 1_000_000 or media_tag(media) != tag:
                    return []
                streams = json.loads(data).get('streams', [])
                if len(streams) > 100:
                    return []
                for stream in streams:
                    index, codec = stream.get('index'), stream.get('codec_name', '')
                    tags, disposition = stream.get('tags', {}), stream.get('disposition', {})
                    language_code = str(tags.get('language', '')).lower()
                    language = LANGUAGES.get(language_code)
                    if type(index) is not int or index < 0 or not language:
                        continue
                    title = str(tags.get('title', ''))[:120]
                    forced = bool(disposition.get('forced')) or bool(re.search(r'\bforced\b', title, re.I))
                    sdh = bool(disposition.get('hearing_impaired')) or bool(re.search(r'\b(?:sdh|hi|cc)\b', title, re.I))
                    supported = codec in TEXT_CODECS and not forced
                    default=bool(disposition.get('default'))
                    name = artifact_name(media, language, tag, index, sdh=sdh, default=default)
                    rows.append({'name': f'embedded:{index}', 'language': language, 'format': codec,
                                 'title': title, 'source': 'embedded', 'stream_index': index,
                                 'default': default, 'stream_language': language_code, 'forced': forced,
                                 'sdh': sdh, 'enhanced': False, 'valid': False,
                                 'digest': fingerprint({'media': tag, 'stream': index, 'language': language}),
                                 'extractable': supported, 'artifact': name,
                                 'reason': 'Forced' if forced else 'embedded_image_unsupported' if codec in IMAGE_CODECS else
                                           'embedded_extract_available' if supported else 'unsupported-format'})
            except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
                self.remember(self.observations, tag, (monotonic()+60, []))
                return []
            self.remember(self.observations, tag, (None, rows))
            return rows

    def extract(self, media, candidate, *, accept=None):
        """Publish a validated SRT without replacing any existing source."""
        with self.lock:
            media = safe_local(media, self.config.input_roots)
            tag = media_tag(media)
            match = next((row for row in self.streams(media) if row['digest'] == candidate['digest']
                          and row['name'] == candidate['name'] and row['extractable']), None)
            if not match or not shutil.which('ffmpeg'):
                raise EngineError('embedded_extract_failed', 'Embedded subtitle extraction is unavailable.')
            directory = checked_path(media.parent, self.config.output_roots, directory=True)
            target = directory / match['artifact']
            if len(target.name.encode('utf8')) > 255:
                raise EngineError('embedded_extract_failed', 'Embedded subtitle filename is too long.')
            def validated(path):
                parsed = read_srt(checked_path(path, self.config.input_roots))
                validate_language(parsed, match['language'])
                if accept:
                    accept(parsed)
                return parsed
            if os.path.lexists(target):
                return target, validated(target), False
            temp = None
            try:
                with tempfile.NamedTemporaryFile(dir=directory, prefix='.script-output-', suffix='.srt', delete=False) as f:
                    temp = Path(f.name)
                subprocess.run([
                    'ffmpeg', '-nostdin', '-v', 'error', '-protocol_whitelist', 'file',
                    '-format_whitelist', MEDIA_FORMATS, '-i', str(media),
                    '-map', f"0:{match['stream_index']}", '-c:s', 'srt', '-f', 'srt',
                    '-fs', '10000001', '-y', str(temp)
                ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=90, check=True)
                if temp.stat().st_size >= 10_000_000:
                    raise EngineError('embedded_extract_failed', 'Embedded subtitle exceeds the size limit.')
                parsed = validated(temp)
                if media_tag(media) != tag:
                    raise EngineError('source_changed', 'Media changed during embedded extraction.')
                with temp.open('rb+') as f:
                    os.fsync(f.fileno())
                try:
                    _publish_no_replace(temp, target)
                except FileExistsError:
                    return target, validated(target), False
                return target, parsed, True
            except (OSError, subprocess.SubprocessError) as exc:
                raise EngineError('embedded_extract_failed', 'Embedded subtitle extraction failed.') from exc
            finally:
                if temp:
                    temp.unlink(missing_ok=True)
