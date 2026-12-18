class PCM extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = new Int16Array(1600);
    this.i = 0;
    this.power = 0;
  }
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (channel)
      for (const v of channel) {
        this.buffer[this.i++] = Math.min(1, Math.max(-1, v)) * 32767;
        this.power += v * v;
        if (this.i === this.buffer.length) {
          this.port.postMessage(
            { pcm: this.buffer.buffer, power: Math.sqrt(this.power / this.i) },
            [this.buffer.buffer],
          );
          this.i = 0;
          this.power = 0;
          this.buffer = new Int16Array(1600);
        }
      }
    return true;
  }
}
registerProcessor("pcm", PCM);
