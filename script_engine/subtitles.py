"""Strict UTF-8 SRT input, normalization, and deterministic serialization."""
from __future__ import annotations
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import re

from .errors import EngineError, ErrorCode

_TIMESTAMP = re.compile(r'(\d{2,}:[0-5]\d:[0-5]\d,\d{3})[ \t]*-->[ \t]*(\d{2,}:[0-5]\d:[0-5]\d,\d{3})')
_STYLE = re.compile(r'\{(?:Typesetting)?\\[^}]*\}|</?(?:i|b|u|s|font)(?:\s[^<>]*)?>|[\u202a-\u202e\u2066-\u2069\u200e\u200f]', re.I)
# Only recognizable sound descriptions are stripped; unknown bracketed speech is evidence.
_SOUND = r'(?:laugh(?:s|ing|ter)?|sighs?|music|doorbell|cry(?:ing|s)?|scream(?:ing|s)?|applause|footsteps|phone ringing|gunshot|cough(?:s|ing)?|sound of|صوت|يضحك|ضحك|موسيقى|تصفيق|رنين|صراخ|بكاء|تنهد)'
_SDH = re.compile(r'(?:\[\s*'+_SOUND+r'\b[^\]\n]*\]|\(\s*'+_SOUND+r'\b[^()\n]*\))',re.I)
_CAPTION = re.compile(r'[\[(]([^\]\)\n]+)[\])]',re.I)
_CAPTION_WORDS = re.compile(r'\b(?:music|song|singing|theme|applause|cheering|laughing|sighing|coughing|ringing|opening|closing|skipping|morphing|whispering|shouting|speaking|inaudible|indistinct|credits|subtitles|door opens|door closes|on screen|title card|sign reads)\b',re.I)
_NON_SPEECH_LABEL = re.compile(r'^\s*(?:on[- ]screen text|title card|sign reads|subtitles by|translated by|end credits|ترجمة|ترجمة وتوقيت|النص على الشاشة)\s*[:：]',re.I)
_SPEAKER_LABEL = re.compile(r'^(?:\[([A-Z][A-Z .\-]{1,35})\]|([A-Z][A-Z .\-]{1,35}):)\s*')
_ARABIC = re.compile(r'[\u0621-\u064a\u066e-\u06d3]')
_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_OUTPUT_MARKER = re.compile(r'^\s*(?:translation|note|explanation|الترجمة|ملاحظة|شرح)\s*:',re.I)
_DASH = re.compile(r'^\s*[-–—]\s*')


def timestamp_ms(value: str) -> int:
    hours,minutes,rest=value.split(':')
    seconds,millis=rest.split(',')
    return ((int(hours)*60+int(minutes))*60+int(seconds))*1000+int(millis)


def format_time(ms: int) -> str:
    if ms < 0:
        raise EngineError(ErrorCode.INVALID_SUBTITLE, 'Negative subtitle timestamp.')
    hours,ms=divmod(ms,3_600_000);minutes,ms=divmod(ms,60_000);seconds,ms=divmod(ms,1000)
    return f'{hours:02}:{minutes:02}:{seconds:02},{ms:03}'


def speaker_turns(text: str) -> int:
    return max(1,sum(bool(_DASH.match(line)) for line in text.splitlines()))


def strip_style(text: str) -> str:
    return _STYLE.sub('',text).strip()


def clean_dialogue(text: str) -> str:
    return '\n'.join(line.strip() for line in _SDH.sub('',strip_style(text)).splitlines() if line.strip(' \t-–—')).strip()


def spoken_dialogue(text: str) -> str:
    """Remove explicit non-speech evidence without guessing from quoted speech."""
    def caption(match):
        value=match.group(1).strip()
        if _CAPTION_WORDS.search(value) and re.search(r'[A-Za-z]',value):
            return ''
        if re.fullmatch(r'[A-Z][A-Z .’\-]* [A-Z][A-Z .’\-]*',value):
            return ''
        return match.group()
    lines=[]
    for line in _CAPTION.sub(caption,clean_dialogue(text)).splitlines():
        if _NON_SPEECH_LABEL.match(line):continue
        line=_SPEAKER_LABEL.sub('',line).strip()
        if line and not any(mark in line for mark in '♪♫♬') and line.strip(' -–—'):
            lines.append(line)
    return '\n'.join(lines)


@dataclass(frozen=True)
class Cue:
    id: str
    timestamp: str
    start_ms: int
    end_ms: int
    text: str = field(repr=False)

    @property
    def dialogue(self) -> str:
        return clean_dialogue(self.text)

    @property
    def turns(self) -> int:
        return speaker_turns(self.dialogue)

    @property
    def speech(self) -> str:
        return spoken_dialogue(self.text)

    @property
    def speech_turns(self) -> int:
        return speaker_turns(self.speech)


@dataclass(frozen=True)
class Subtitle:
    cues: tuple[Cue,...]
    sha256: str
    path: Path | None = field(default=None,repr=False)
    overlaps: int = 0


def parse_srt(data: bytes, *, max_bytes: int = 10_000_000) -> Subtitle:
    if not data or len(data)>max_bytes:
        raise EngineError(ErrorCode.INVALID_SUBTITLE,'Subtitle is empty or exceeds the input size limit.')
    try:
        text=data.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n')
    except UnicodeDecodeError:
        raise EngineError(ErrorCode.INVALID_SUBTITLE,'Subtitle must be UTF-8 encoded.') from None
    if _CONTROL.search(text):
        raise EngineError(ErrorCode.INVALID_SUBTITLE,'Subtitle contains invalid control characters.')
    cues=[]; ids=set(); overlaps=0
    for block in re.split(r'\n[ \t]*\n+',text.strip()):
        lines=block.split('\n')
        if len(lines)<3 or not re.fullmatch(r'[0-9]{1,12}',lines[0]) or not all(x.strip() for x in lines[2:]):
            raise EngineError(ErrorCode.INVALID_SUBTITLE,'Malformed subtitle cue or empty dialogue.')
        match=_TIMESTAMP.fullmatch(lines[1])
        if not match:
            raise EngineError(ErrorCode.INVALID_SUBTITLE,'Malformed SRT timing interval.')
        start,end=map(timestamp_ms,match.groups());identifier=lines[0]
        if int(identifier) in ids or end<=start or (cues and start<cues[-1].start_ms):
            raise EngineError(ErrorCode.INVALID_SUBTITLE,'Duplicate cue identifier or invalid timeline.')
        if cues and start<cues[-1].end_ms: overlaps+=1
        ids.add(int(identifier));cues.append(Cue(identifier,lines[1],start,end,'\n'.join(lines[2:])))
    if not cues:raise EngineError(ErrorCode.INVALID_SUBTITLE,'No SRT cues were found.')
    return Subtitle(tuple(cues),sha256(data).hexdigest(),overlaps=overlaps)


def read_srt(path: Path) -> Subtitle:
    try:
        path=Path(path).resolve(strict=True)
        if path.suffix.lower()!='.srt' or not path.is_file():
            raise EngineError(ErrorCode.INVALID_SUBTITLE,'Expected an existing SRT file.')
        with path.open('rb') as f:data=f.read(10_000_001)
    except OSError:
        raise EngineError(ErrorCode.INVALID_SUBTITLE,'Could not read source subtitle.') from None
    parsed=parse_srt(data)
    return Subtitle(parsed.cues,parsed.sha256,path,parsed.overlaps)


def validate_language(subtitle: Subtitle, language: str) -> None:
    dialogue=[cue.dialogue for cue in subtitle.cues if cue.dialogue]
    arabic=sum(bool(_ARABIC.search(text)) for text in dialogue)
    english=sum(bool(re.search(r'[A-Za-z]',text)) for text in dialogue)
    if not dialogue or (arabic/len(dialogue)<.65 if language=='ar' else english/len(dialogue)<.65 or arabic/len(dialogue)>.35):
        raise EngineError(ErrorCode.INCOMPATIBLE, 'Subtitle language does not match the selected category.')


def validate_languages(arabic: Subtitle, english: Subtitle) -> None:
    validate_language(arabic,'ar')
    validate_language(english,'en')


class LineOverflow(EngineError):
    """A valid dialogue candidate could not be fitted to the subtitle lines."""


def format_arabic(text: str, reference: str, *, line_limit: int = 48) -> str:
    """Preserve all words while normalizing visible line breaks; reject unsafe output."""
    if not isinstance(text,str) or not text.strip() or _CONTROL.search(text) or '\r' in text or '-->' in text or '<' in text or '>' in text or '{' in text or '}' in text or _SDH.search(text) or _OUTPUT_MARKER.search(text):
        raise EngineError(ErrorCode.INVALID_RESPONSE,'Candidate contains empty, formatted, or non-dialogue text.')
    text=strip_style(text.replace('\\n','\n'))
    lines=[' '.join(line.split()) for line in text.splitlines() if line.strip()]
    if not lines or not _ARABIC.search(text):
        raise EngineError(ErrorCode.INVALID_RESPONSE,'Candidate is missing Arabic dialogue.')
    expected=speaker_turns(reference)
    if expected>2:
        raise EngineError(ErrorCode.INVALID_SUBTITLE,'Source has more than two explicit speaker turns.')
    if expected==2:
        if len(lines)!=2 or any(not _DASH.match(line) for line in lines):
            raise EngineError(ErrorCode.INVALID_RESPONSE,'Two source speaker turns were not retained.')
        lines=['- '+_DASH.sub('',line,count=1) for line in lines]
    else:
        if speaker_turns(text)>1 or any(_DASH.match(line) for line in lines[1:]):
            raise EngineError(ErrorCode.INVALID_RESPONSE,'Unexpected speaker turn in candidate.')
        if not _DASH.match(reference):lines[0]=_DASH.sub('',lines[0],count=1)
        words=' '.join(lines).split()
        if len(' '.join(words))<=line_limit:lines=[' '.join(words)]
        else:
            fits=[(' '.join(words[:i]),' '.join(words[i:])) for i in range(1,len(words)) if len(' '.join(words[:i]))<=line_limit and len(' '.join(words[i:]))<=line_limit]
            if not fits:raise LineOverflow(ErrorCode.INVALID_RESPONSE,'Candidate cannot fit two subtitle lines.')
            lines=list(min(fits,key=lambda pair:max(map(len,pair))))
    if len(lines)>2 or any(not line.strip('- ') or len(line)>line_limit for line in lines):
        raise LineOverflow(ErrorCode.INVALID_RESPONSE,'Candidate exceeds subtitle line limits.')
    return '\n'.join(lines)


def serialize(cues: tuple[Cue,...]) -> bytes:
    if not cues:raise EngineError(ErrorCode.INVALID_SUBTITLE,'No dialogue cues to serialize.')
    data=('\n\n'.join(f'{c.id}\n{c.timestamp}\n{c.text}' for c in cues)+'\n').encode('utf-8')
    # Treat serializer output like external input, ensuring exact cue IDs/timestamps.
    if parse_srt(data).cues!=cues:
        raise EngineError(ErrorCode.INVALID_SUBTITLE,'Reconstructed SRT failed round-trip validation.')
    return data
