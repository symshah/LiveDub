// Pulls raw mono samples off the audio graph and ships them to the main thread
// in ~64ms chunks. Downsampling and speech detection happen on the other side.

class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._buf = new Float32Array(1024);
    this._n = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;

    const chL = input[0];
    const chR = input.length > 1 ? input[1] : null;
    if (!chL) return true;

    for (let i = 0; i < chL.length; i++) {
      const s = chR ? (chL[i] + chR[i]) * 0.5 : chL[i];
      this._buf[this._n++] = s;

      if (this._n === this._buf.length) {
        this.port.postMessage(this._buf.slice(0));
        this._n = 0;
      }
    }
    return true;
  }
}

registerProcessor('capture-processor', CaptureProcessor);
