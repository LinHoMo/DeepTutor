"""Local SenseVoice speech recognition for the DeepTutor STT adapter."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
import uvicorn

if __package__:
    from .idle_worker import IdleWorker
else:
    from idle_worker import IdleWorker

MODEL = 'sensevoice-small'
DATA = Path(__file__).resolve().parents[1] / 'models' / 'sensevoice'
RATE = 16000
MAX_BYTES = 25 * 1024 * 1024
MAX_SECONDS = 600
app = FastAPI(docs_url=None, redoc_url=None)
_recognizer = None
recognition_lock = Lock()


def decode(data: bytes):
    """Decode an in-memory recording without opening linked playlists."""
    import av
    import numpy as np

    resampler = av.AudioResampler(format='flt', layout='mono', rate=RATE)
    samples = []
    length = 0
    opts = {'format_whitelist': 'matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,wav,mp3,ogg,flac,aac,amr',
            'protocol_whitelist': 'pipe'}
    with av.open(BytesIO(data), options=opts) as clip:
        if not clip.streams.audio:
            raise ValueError('Missing audio stream')
        for frame in clip.decode(audio=0):
            for output in resampler.resample(frame):
                length += output.samples
                if length > RATE * MAX_SECONDS:
                    raise OverflowError('每次录音请控制在 10 分钟内。')
                samples.append(output.to_ndarray().ravel())
        samples.extend(b.to_ndarray().ravel() for b in resampler.resample(None))
    if not samples:
        raise ValueError('Empty recording')
    return np.concatenate(samples)


def segments(audio, recognizer):
    import numpy as np

    # Split long recordings at the quietest 100 ms in a six-second window.
    start = 0
    while start < len(audio):
        end = len(audio)
        if end - start > 28 * RATE:
            left = start + 21 * RATE
            frames = audio[left:left + 6 * RATE].reshape(60, RATE // 10)
            quietest = int(np.argmin(np.mean(frames * frames, axis=1)))
            end = left + quietest * (RATE // 10) + RATE // 20
        chunk = audio[start:end]
        if np.max(np.abs(chunk)) > 0.002:
            stream = recognizer.create_stream()
            stream.accept_waveform(RATE, chunk)
            recognizer.decode_stream(stream)
            text = stream.result.text.strip()
            if text:
                yield {'start': start / RATE, 'end': end / RATE, 'text': text}
        start = end


def _recognize(data: bytes):
    import av

    global _recognizer
    try:
        audio = decode(data)
    except (av.error.FFmpegError, ValueError, EOFError, IndexError):
        return 400, []
    except OverflowError:
        return 413, []
    if _recognizer is None:
        import sherpa_onnx

        _recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(DATA / 'model.int8.onnx'), tokens=str(DATA / 'tokens.txt'),
            provider='cpu', num_threads=3, use_itn=True, language='auto',
        )
    return 200, list(segments(audio, _recognizer))


_worker = IdleWorker(_recognize, idle_seconds=180)


@app.get('/health')
def health():
    return {'status': 'ok', 'model': MODEL, 'worker_active': _worker.active}


@app.get('/v1/models')
def models():
    return {'object': 'list', 'data': [{'id': MODEL, 'object': 'model', 'owned_by': 'local'}]}


@app.post('/v1/audio/transcriptions')
def transcribe(file: UploadFile = File(...), model: str = Form(MODEL),
               response_format: str = Form('json')):
    if model != MODEL:
        raise HTTPException(400, 'Unknown transcription model')
    if file.size and file.size > MAX_BYTES:
        raise HTTPException(413, '音频超过 25 MB。')
    with recognition_lock:
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, '音频超过 25 MB。')
        status, parts = _worker.run(data)
        if status == 413:
            raise HTTPException(413, '每次录音请控制在 10 分钟内。')
        if status == 400:
            raise HTTPException(400, '音频无法解码，请改用 WAV、WebM、M4A 或 MP3。')
    result = {'text': ''.join(part['text'] for part in parts)}
    if response_format == 'verbose_json':
        result['segments'] = parts
    return result


if __name__ == '__main__':
    uvicorn.run(app, host='127.0.0.1', port=8791, log_config=None, access_log=False)
