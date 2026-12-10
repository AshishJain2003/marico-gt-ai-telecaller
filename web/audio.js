// Push-to-talk capture (16 kHz mono PCM WAV encoded in the browser) and ordered playback.
window.Audio16k = (() => {
  let ctx, stream, source, proc, chunks = [], inRate = 48000;

  async function start() {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    inRate = ctx.sampleRate;
    source = ctx.createMediaStreamSource(stream);
    proc = ctx.createScriptProcessor(4096, 1, 1);
    chunks = [];
    proc.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    source.connect(proc); proc.connect(ctx.destination);
  }

  function downsample(buf, from, to) {
    if (from === to) return buf;
    const ratio = from / to, out = new Float32Array(Math.floor(buf.length / ratio));
    for (let i = 0; i < out.length; i++) {
      const s = Math.floor(i * ratio), e = Math.min(Math.floor((i + 1) * ratio), buf.length);
      let sum = 0; for (let j = s; j < e; j++) sum += buf[j];
      out[i] = sum / Math.max(1, e - s);
    }
    return out;
  }

  function encodeWav(samples, rate) {
    const b = new ArrayBuffer(44 + samples.length * 2), v = new DataView(b);
    const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    w(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); w(8, "WAVE"); w(12, "fmt ");
    v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true);
    v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data");
    v.setUint32(40, samples.length * 2, true);
    for (let i = 0; i < samples.length; i++) { const s = Math.max(-1, Math.min(1, samples[i])); v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true); }
    return new Blob([b], { type: "audio/wav" });
  }

  async function stop() {
    proc.disconnect(); source.disconnect(); stream.getTracks().forEach(t => t.stop()); await ctx.close();
    const len = chunks.reduce((a, c) => a + c.length, 0), all = new Float32Array(len);
    let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
    let peak = 0; for (let i = 0; i < all.length; i += 16) peak = Math.max(peak, Math.abs(all[i]));
    return { blob: encodeWav(downsample(all, inRate, 16000), 16000), seconds: len / inRate, peak };
  }

  // Ordered playback queue
  // One <audio> element, unlocked by a user click (Start call / mic), so later plays aren't blocked by autoplay rules.
  const player = new Audio(); player.preload = "auto";
  const SILENT = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQAAAAA=";
  const queue = []; let playing = false, onError = null, onState = null;
  function unlock() { if (playing) return; player.src = SILENT; player.play().catch(() => {}); }
  function enqueue(b64) { queue.push(b64); if (!playing) next(); }
  function next() {
    const b64 = queue.shift();
    if (!b64) { playing = false; onState && onState(false); return; }
    playing = true; onState && onState(true);
    player.onended = next;
    player.onerror = () => { onError && onError("Couldn't decode the agent's audio"); next(); };
    player.src = "data:audio/wav;base64," + b64;
    player.play().catch(err => { onError && onError(err.name === "NotAllowedError" ? "Browser blocked audio: click anywhere on the page, then it will play" : err.message); next(); });
  }
  function stopPlayback() { queue.length = 0; player.pause(); playing = false; onState && onState(false); }
  return { start, stop, enqueue, stopPlayback, unlock, set onError(f) { onError = f; }, set onState(f) { onState = f; } };
})();
