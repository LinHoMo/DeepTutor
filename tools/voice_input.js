// Installed into DeepTutor 1.7.7's chat composer by apply_voice.py.
function useLocalVoice(React, request, apiUrl, onText) {
  const [state, setState] = React.useState('idle');
  const [error, setError] = React.useState(null);
  const active = React.useRef(null);
  const stream = React.useRef(null);
  const pending = React.useRef(false);
  const mounted = React.useRef(true);
  const receive = React.useRef(onText);
  receive.current = onText;

  function release() {
    stream.current?.getTracks().forEach(track => track.stop());
    stream.current = null;
    active.current = null;
  }

  React.useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (active.current) active.current.onstop = null;
      release();
    };
  }, []);

  async function transcribe(file) {
    if (!mounted.current || pending.current) return;
    setError(null);
    if (!file?.size) return setError('录音为空，请重试。');
    if (file.size > 25 * 1024 * 1024) return setError('音频超过 25 MB，请缩短录音。');
    pending.current = true;
    setState('transcribing');
    try {
      const form = new FormData();
      form.append('file', file, file.name);
      const response = await request(apiUrl('/api/voice/stt'), { method: 'POST', body: form });
      if (!response.ok) {
        const detail = response.status === 413 ? '请缩短录音。' : '请检查音频格式或本机语音服务。';
        throw new Error('转写失败，' + detail);
      }
      const text = (await response.json()).text?.trim();
      if (!text) throw new Error('没有听清，请靠近麦克风再试。');
      if (mounted.current) receive.current(text);
    } catch (err) {
      if (mounted.current) setError(err instanceof TypeError ? '无法连接语音服务。' : err.message);
    } finally {
      pending.current = false;
      if (mounted.current) setState('idle');
    }
  }

  // Open the picker during the click gesture, including on non-secure mobile origins.
  function chooseAudio() {
    const picker = document.createElement('input');
    picker.type = 'file';
    picker.accept = 'audio/*,.webm,.m4a,.mp4,.wav,.ogg,.mp3,.amr,.aac,.flac';
    picker.onchange = () => {
      if (picker.files?.length) transcribe(picker.files[0]);
    };
    picker.click();
  }

  const canRecord = typeof navigator !== 'undefined' && navigator.mediaDevices?.getUserMedia
    && typeof MediaRecorder !== 'undefined';
  async function start() {
    if (pending.current || active.current) return;
    setError(null);
    if (!canRecord) return chooseAudio();
    pending.current = true;
    try {
      const audio = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.current = audio;
      if (!mounted.current) return release();
      const recorder = new MediaRecorder(audio);
      active.current = recorder;
      const chunks = [];
      recorder.ondataavailable = event => {
        if (event.data.size) chunks.push(event.data);
      };
      recorder.onerror = () => {
        recorder.onstop = null;
        release();
        setState('idle');
        setError('录音中断，请重试或选择音频。');
      };
      recorder.onstop = () => {
        release();
        setState('idle');
        const type = (recorder.mimeType || chunks[0]?.type || 'audio/webm').split(';')[0];
        const extension = type.includes('mp4') ? 'm4a' : type.split('/')[1];
        transcribe(new File(chunks, 'recording.' + extension, { type }));
      };
      recorder.start();
      setState('recording');
    } catch (err) {
      release();
      setError(err.name === 'NotAllowedError' ? '请允许本站使用麦克风，或选择音频。'
        : '麦克风不可用，请检查录音设备或选择音频。');
    } finally {
      pending.current = false;
    }
  }
  function stop() {
    if (active.current?.state === 'recording') active.current.stop();
  }
  return { state, error, start, stop, toggle: state === 'recording' ? stop : start,
    chooseAudio, canRecord: Boolean(canRecord) };
}
