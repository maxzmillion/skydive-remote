// Call start() from a gesture. A stopped or superseded request cannot transmit.
(() => {
  "use strict";

  // Self-contained so the exact same encoder also runs in the audio worklet.
  class PCMEncoder {
    constructor(rate, send) {
      this.rate = rate;
      this.send = send;
      this.count = this.energy = this.phase = this.head = 0;
      this.frame = new DataView(new ArrayBuffer(1920)); // 960 samples, 40 ms
      if (rate === 24000) return;

      // A fractional-delay Blackman-windowed sinc filter. Its bandwidth follows
      // the lower Nyquist frequency so downsampling doesn't alias high frequencies.
      const ratio = Math.max(1, rate / 24000);
      const radius = Math.ceil(16 * ratio);
      const cutoff = 0.425 / ratio;
      this.taps = 2 * radius;
      this.samples = new Float32Array(2 * this.taps);
      this.filters = Array.from({ length: 65 }, (_, phase) => {
        const f = new Float32Array(this.taps);
        let gain = 0;
        for (let i = 0; i < f.length; i++) {
          const x = i - radius + 1 - phase / 64;
          const a = Math.PI * x / radius;
          const win = 0.42 + 0.5 * Math.cos(a) + 0.08 * Math.cos(2 * a);
          const sinc = x ? Math.sin(2 * Math.PI * cutoff * x) / (Math.PI * x) : 2 * cutoff;
          gain += f[i] = win * sinc;
        }
        for (let i = 0; i < f.length; i++) f[i] /= gain;
        return f;
      });
    }

    push(input) {
      if (this.rate === 24000) {
        for (let i = 0; i < input.length; i++) this.put(input[i]);
        return;
      }
      const n = this.taps, samples = this.samples;
      for (let i = 0; i < input.length; i++) {
        samples[this.head] = samples[this.head + n] = input[i];
        if (++this.head === n) this.head = 0;
        // Advance by source-rate units per output and 24000 per input.
        // Keep phase across blocks, including fractional ratios such as 44100.
        while (this.phase < 24000) {
          const coeff = this.filters[Math.round(this.phase * 64 / 24000)];
          let v = 0;
          for (let j = 0; j < n; j++) v += samples[this.head + j] * coeff[j];
          this.put(v);
          this.phase += this.rate;
        }
        this.phase -= 24000;
      }
    }

    put(value) {
      const v = Math.min(1, Math.max(-1, value));
      this.energy += v * v;
      this.frame.setInt16(this.count++ * 2, Math.round(v * (v < 0 ? 32768 : 32767)), true);
      if (this.count !== 960) return;
      const bytes = this.frame.buffer;
      const db = 10 * Math.log10(this.energy / 960 + 1e-12);
      this.count = this.energy = 0;
      this.frame = new DataView(new ArrayBuffer(1920));
      this.send(bytes, Math.max(0, Math.min(1, (db + 58) / 52)));
    }
  }

  const workletCode = PCMEncoder.toString() + `
    class PhoneProcessor extends AudioWorkletProcessor {
      constructor() {
        super();
        this.encoder = new PCMEncoder(sampleRate, (pcm, level) => {
          this.port.postMessage({pcm, level, at: currentTime}, [pcm]);
        });
      }
      process(inputs, outputs) {
        outputs[0][0].fill(0);
        const mono = inputs[0][0];
        if (mono) this.encoder.push(mono);
        return true;
      }
    }
    registerProcessor("phone-mic", PhoneProcessor);
  `;

  const silence = () => {};
  const drop = stream => stream?.getTracks().forEach(track => track.stop());
  const friendly = err => {
    const messages = {
      NotAllowedError: "Allow microphone access for this site in Safari or your browser, then try again.",
      SecurityError: "This site needs permission to use your microphone.",
      NotFoundError: "No microphone is available on this device.",
      NotReadableError: "The microphone is busy. Close other apps using it and try again.",
      OverconstrainedError: "This microphone does not support the requested audio settings."
    };
    if (!messages[err?.name]) return err instanceof Error ? err : new Error("Could not start the microphone.");
    return Object.assign(new Error(messages[err.name]), { name: err.name });
  };

  class PhoneMic {
    constructor({onPCM = silence, onLevel = silence, onError = silence} = {}) {
      this.onPCM = onPCM;
      this.onLevel = onLevel;
      this.onError = onError;
      this.session = null;
    }

    start() {
      if (this.session) return this.session.promise;
      const s = this.session = { running: false };
      s.promise = new Promise((resolve, reject) => {
        s.resolve = resolve;
        s.reject = reject;
      });
      this.open(s).catch(err => this.finish(s, friendly(err)));
      return s.promise;
    }

    stop() {
      this.finish(this.session);
    }

    finish(s, err) {
      if (!s || s !== this.session) return;
      this.session = null;
      clearTimeout(s.startTimer);
      clearInterval(s.watchdog);
      if (s.hide) {
        document.removeEventListener("visibilitychange", s.hide);
        window.removeEventListener("pagehide", s.hide);
      }
      if (s.track) s.track.onended = null;
      drop(s.stream);
      if (s.node?.port) {
        s.node.port.onmessage = null;
        s.node.onprocessorerror = null;
        s.node.port.close();
      } else if (s.node) {
        s.node.onaudioprocess = null;
      }
      for (const node of [s.source, s.node, s.sink]) {
        try { node?.disconnect(); } catch { /* already detached */ }
      }
      if (s.ctx && s.ctx.state !== "closed") s.ctx.close().catch(silence);
      if (s.url) URL.revokeObjectURL(s.url);
      if (!s.running) s.reject(err || new DOMException("Microphone start cancelled.", "AbortError"));
      try { this.onLevel(0); } catch { /* capture is already stopped */ }
      if (s.running && err) this.onError(err.message);
    }

    async open(s) {
      if (!window.isSecureContext) throw new Error("Open the private HTTPS link to use your microphone.");
      const Context = window.AudioContext || window.webkitAudioContext;
      if (!Context || !navigator.mediaDevices?.getUserMedia) throw new Error("Open this page in Safari or a browser supporting microphone capture.");
      if (document.hidden) throw new Error("Bring this page to the foreground before speaking.");
      const fail = msg => this.finish(s, new Error(msg));
      s.hide = event => {
        if (event.type === "pagehide" || document.hidden) fail("Microphone stopped when you left the page. Tap to start again.");
      };
      document.addEventListener("visibilitychange", s.hide);
      window.addEventListener("pagehide", s.hide);
      s.startTimer = setTimeout(() => fail("Microphone timed out. Check site permissions and try again."), 45000);

      // Both calls must start inside the original gesture, before any await.
      const ctx = s.ctx = new Context();
      const resume = ctx.resume();
      const stream = navigator.mediaDevices.getUserMedia({
        audio: { channelCount: {ideal: 1}, autoGainControl: true, echoCancellation: true, noiseSuppression: true },
        video: false
      }).then(media => {
        if (s !== this.session) return drop(media);
        s.stream = media;
        s.track = media.getAudioTracks()[0];
        if (!s.track || s.track.readyState === "ended") throw new Error("Microphone unavailable. Try again.");
        s.track.onended = () => fail("Microphone disconnected. Tap to start again.");
      });
      await Promise.all([resume, stream]);
      if (s !== this.session) return;

      const deliver = (pcm, level, at) => {
        if (s !== this.session || !s.running || s.track.muted || ctx.state !== "running") return;
        if (ctx.currentTime - at > 0.25 || pcm.byteLength !== 1920) return;
        s.last = performance.now();
        try {
          this.onPCM(pcm);
          if (s === this.session) this.onLevel(level);
        } catch {
          fail("Microphone transmission failed. Reconnect and try again.");
        }
      };

      if (ctx.audioWorklet?.addModule && window.AudioWorkletNode) {
        try {
          s.url = URL.createObjectURL(new Blob([workletCode], {type: "text/javascript"}));
          await ctx.audioWorklet.addModule(s.url);
          if (s !== this.session) return;
          s.node = new AudioWorkletNode(ctx, "phone-mic", {
            channelCount: 1, channelCountMode: "explicit", outputChannelCount: [1]
          });
          s.node.port.onmessage = ({data}) => deliver(data.pcm, data.level, data.at);
          s.node.onprocessorerror = () => fail("Microphone processing interrupted. Tap to start again.");
        } catch {
          // Older browsers and restrictive CSPs may not support blob modules.
          if (s !== this.session) return;
        } finally {
          if (s.url) URL.revokeObjectURL(s.url);
          s.url = null;
        }
      }
      if (!s.node) {
        if (!ctx.createScriptProcessor) throw new Error("Audio processing is unavailable in this browser.");
        const encoder = new PCMEncoder(ctx.sampleRate, (pcm, level) => deliver(pcm, level, ctx.currentTime));
        s.node = ctx.createScriptProcessor(1024, 1, 1);
        s.node.onaudioprocess = event => {
          event.outputBuffer.getChannelData(0).fill(0);
          encoder.push(event.inputBuffer.getChannelData(0));
        };
      }
      // The destination keeps the graph running. Both processors output zeros,
      // and a separate zero gain prevents the microphone from reaching speakers.
      s.sink = ctx.createGain();
      s.sink.gain.value = 0;
      s.source = ctx.createMediaStreamSource(s.stream);
      s.source.connect(s.node);
      s.node.connect(s.sink);
      s.sink.connect(ctx.destination);
      clearTimeout(s.startTimer);
      s.running = true;
      s.last = performance.now();
      s.watchdog = setInterval(() => {
        if (performance.now() - s.last > 2000) fail("Microphone interrupted. Return to this page and tap to start again.");
      }, 400);
      s.resolve();
    }
  }

  window.PhoneMic = PhoneMic;
})();
