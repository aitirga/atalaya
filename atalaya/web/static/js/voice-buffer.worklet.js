// The microphone's waiting room: it records from the first instant while the voice call
// connects, then lets the recording through and catches up by skipping quiet moments, so
// nothing said while connecting is lost and the delay is gone after the first pause.

const QUIET = 0.008; // RMS below this (about -42 dBFS, after the browser's noise suppression) is a pause

function loudness(chunk) {
  let sum = 0;
  for (let i = 0; i < chunk.length; i++) sum += chunk[i] * chunk[i];
  return Math.sqrt(sum / chunk.length);
}

class VoiceBuffer extends AudioWorkletProcessor {
  constructor({ processorOptions = {} }) {
    super();
    this.limit = Math.round(((processorOptions.maxSeconds || 30) * sampleRate) / 128); // in render quanta
    this.queue = []; // chunks of one render quantum, oldest first
    this.head = 0;
    this.holding = true;
    this.port.onmessage = (event) => {
      if (event.data === "release") this.holding = false;
    };
  }

  process(inputs, outputs) {
    const input = inputs[0]?.[0];
    const output = outputs[0][0];
    const chunk = new Float32Array(output.length);
    if (input) chunk.set(input);
    this.queue.push(chunk);

    if (this.holding) {
      if (this.queue.length - this.head > this.limit) this.head++; // keep the most recent seconds
      output.fill(0);
    } else {
      // Behind real time: drop pauses (never speech) until the backlog is gone.
      while (this.queue.length - this.head > 1 && loudness(this.queue[this.head]) < QUIET) this.head++;
      output.set(this.queue[this.head++]);
    }
    if (this.head > 512) {
      this.queue = this.queue.slice(this.head);
      this.head = 0;
    }
    return true;
  }
}

registerProcessor("voice-buffer", VoiceBuffer);
