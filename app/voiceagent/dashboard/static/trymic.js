// Test call: turns the microphone into what a phone line sends to the AI:
// 16 kHz, 16-bit, 20 ms frames (320 samples = 640 bytes). Runs in the audio thread.
"use strict";

class PhoneMic extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / 16000;   // input samples per output sample (3 at 48 kHz)
    this.pos = 0;
    this.sum = 0;
    this.count = 0;
    this.frame = new Int16Array(320);
    this.n = 0;
  }

  process(inputs) {
    const input = inputs[0] && inputs[0][0];
    if (!input) return true;
    for (let i = 0; i < input.length; i++) {
      // Average the input samples that make one output sample (a simple low-pass).
      this.sum += input[i];
      this.count += 1;
      this.pos += 1;
      if (this.pos < this.step) continue;
      this.pos -= this.step;
      const v = Math.max(-1, Math.min(1, this.sum / this.count));
      this.sum = 0;
      this.count = 0;
      this.frame[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
      if (this.n === this.frame.length) {
        this.port.postMessage(this.frame.buffer, [this.frame.buffer]);
        this.frame = new Int16Array(320);
        this.n = 0;
      }
    }
    return true;
  }
}

registerProcessor("phone-mic", PhoneMic);
