// Test call in the browser (page /try). The microphone goes to the dashboard over a
// WebSocket (/try/ws), which passes it to the AI like a phone line; the AI's voice comes back
// as 16 kHz 16-bit audio and is played in order. Also measures how fast the AI answers.
"use strict";
(() => {
  const root = document.getElementById("try");
  if (!root) return;
  const $ = (id) => document.getElementById(id);
  const startBtn = $("try-start"), endBtn = $("try-end"), keys = $("try-keys");
  const state = $("try-state"), note = $("try-note"), clock = $("try-clock");
  const done = $("try-done"), result = $("try-result"), link = $("try-link");
  const times = $("try-times"), avg = $("try-avg");

  const LOUD = 700;          // mic level (RMS of 16-bit samples) that counts as talking
  let ws = null, ctx = null, stream = null, mic = null, live = false, ended = false;
  let nextAt = 0, sources = new Set(), tick = null, connectedAt = 0;
  let lastVoice = 0, spoke = false, greeted = false, waits = [];

  const show = (title, text) => { state.textContent = title; note.textContent = text || ""; };
  const playing = () => ctx && nextAt > ctx.currentTime + 0.02;

  function addTime(label, secs) {
    const li = document.createElement("li");
    li.textContent = `${label}: ${secs.toFixed(1)} s`;
    times.appendChild(li);
  }

  function heard(buffer) {
    // Track when the caller last talked (ignored while the AI is speaking: that is echo).
    const pcm = new Int16Array(buffer);
    let sum = 0;
    for (let i = 0; i < pcm.length; i++) sum += pcm[i] * pcm[i];
    if (Math.sqrt(sum / pcm.length) > LOUD && !playing()) {
      lastVoice = performance.now();
      spoke = true;
    }
  }

  function play(data) {
    const pcm = new Int16Array(data, 0, Math.floor(data.byteLength / 2));
    if (!pcm.length || !ctx) return;
    if (!playing()) {
      // The AI starts a new answer.
      const now = performance.now();
      if (!greeted) {
        greeted = true;
        addTime("Picked up", (now - connectedAt) / 1000);
      } else if (spoke) {
        const wait = (now - lastVoice) / 1000;
        waits.push(wait);
        addTime(`Answer ${waits.length}`, wait);
        const mean = waits.reduce((a, b) => a + b, 0) / waits.length;
        avg.textContent = `Average answer: ${mean.toFixed(1)} s`;
      }
      spoke = false;
      nextAt = ctx.currentTime + 0.03;
    }
    const audio = ctx.createBuffer(1, pcm.length, 16000);
    const out = audio.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) out[i] = pcm[i] / 32768;
    const src = ctx.createBufferSource();
    src.buffer = audio;
    src.connect(ctx.destination);
    src.start(nextAt);
    nextAt += audio.duration;
    sources.add(src);
    src.onended = () => sources.delete(src);
  }

  function flush() {
    // The caller cut in: stop the AI's voice at once.
    sources.forEach((s) => { try { s.stop(); } catch (e) { /* already stopped */ } });
    sources.clear();
    nextAt = 0;
  }

  function stopMic() {
    live = false;
    if (tick) { clearInterval(tick); tick = null; }
    if (stream) stream.getTracks().forEach((t) => t.stop());
    if (mic) mic.disconnect();
    stream = null; mic = null;
    keys.hidden = true;
    endBtn.hidden = true;
  }

  function finish(title, text, call) {
    if (ended) return;
    ended = true;
    stopMic();
    show(title, "");
    result.textContent = text;
    link.hidden = !call;
    if (call) link.href = call;
    done.hidden = false;
    startBtn.hidden = false;
    startBtn.disabled = false;
    startBtn.lastChild.textContent = " Call again";
    // Let the AI finish its last words, then free the speakers.
    const c = ctx;
    const left = c ? Math.max(0, nextAt - c.currentTime) : 0;
    setTimeout(() => { if (c) c.close(); }, left * 1000 + 300);
    ctx = null;
  }

  function onEvent(msg) {
    if (msg.event === "connected") {
      live = true;
      connectedAt = performance.now();
      show("On the call", "Wait for the AI to greet you, then talk. Use the keypad if the AI asks you to press a key.");
      keys.hidden = false;
      endBtn.hidden = false;
      endBtn.disabled = false;
      tick = setInterval(() => {
        const s = Math.floor((performance.now() - connectedAt) / 1000);
        clock.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      }, 500);
    } else if (msg.event === "flush") {
      flush();
    } else if (msg.event === "error") {
      finish("Could not call", msg.text);
    } else if (msg.event === "end") {
      let text = { ai: "The AI ended the call.", caller: "You hung up.",
                   time: "The call reached the time limit." }[msg.by] || "The call ended.";
      if (msg.transfer) text += ` On a real phone call it would now ring ${msg.transfer}.`;
      finish("Call ended", text, msg.call);
    }
  }

  async function start() {
    startBtn.disabled = true;
    done.hidden = true;
    ended = false; greeted = false; spoke = false; nextAt = 0;
    waits = []; times.textContent = ""; avg.textContent = ""; clock.textContent = "0:00";
    show("Starting…", "Allow the microphone if the browser asks.");
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
    } catch (e) {
      ended = true;
      startBtn.disabled = false;
      show("No microphone", "Allow the microphone for this site in the browser, then press Start call again.");
      return;
    }
    ctx = new AudioContext();
    await ctx.audioWorklet.addModule("/static/trymic.js");
    mic = new AudioWorkletNode(ctx, "phone-mic", { numberOfInputs: 1, numberOfOutputs: 1 });
    const silent = ctx.createGain();
    silent.gain.value = 0;
    ctx.createMediaStreamSource(stream).connect(mic);
    mic.connect(silent).connect(ctx.destination);     // keeps the mic worker running
    mic.port.onmessage = (e) => {
      if (!live || !ws || ws.readyState !== WebSocket.OPEN) return;
      heard(e.data);
      ws.send(e.data);
    };

    startBtn.hidden = true;
    show("Calling…", "Connecting to your AI receptionist.");
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/try/ws`);
    ws.binaryType = "arraybuffer";
    ws.onopen = () => ws.send(JSON.stringify({ csrf: root.dataset.csrf }));
    ws.onmessage = (e) => {
      if (typeof e.data === "string") onEvent(JSON.parse(e.data));
      else play(e.data);
    };
    ws.onclose = (e) => {
      if (e.code === 4401) finish("Logged out", "Your login ended. Reload the page and log in again.");
      else finish("Call ended", "The connection closed.");
    };
  }

  startBtn.addEventListener("click", () => {
    start().catch(() => finish("Could not call", "This browser could not start the microphone. Try Chrome or Edge."));
  });
  endBtn.addEventListener("click", () => {
    endBtn.disabled = true;
    stopMic();
    show("Hanging up…", "");
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ hangup: true }));
  });
  keys.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-key]");
    if (b && live && ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ key: b.dataset.key }));
  });
})();
