// The intercom's tape: hands the microphone's samples to the page in batches, with how loud
// each batch was, so the page can draw the voice as it comes and keep the whole message.

const BATCH = 2048; // samples per message to the page (about 43 ms at 48 kHz)

class Recorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.batch = new Float32Array(BATCH);
    this.filled = 0;
  }

  process(inputs) {
    const input = inputs[0]?.[0];
    if (!input) return true;
    for (let i = 0; i < input.length; i++) {
      this.batch[this.filled++] = input[i];
      if (this.filled === BATCH) {
        let sum = 0;
        for (let j = 0; j < BATCH; j++) sum += this.batch[j] * this.batch[j];
        this.port.postMessage({ samples: this.batch, level: Math.sqrt(sum / BATCH) }, [this.batch.buffer]);
        this.batch = new Float32Array(BATCH);
        this.filled = 0;
      }
    }
    return true;
  }
}

registerProcessor("recorder", Recorder);
