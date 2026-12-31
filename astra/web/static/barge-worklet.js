/* Reicht den Mikrofon-Ton in kleinen Stücken an barge.js weiter (läuft im Audio-Thread,
   also auch dann gleichmäßig, wenn das Fenster im Hintergrund ist). Gibt selbst nichts aus. */
class BargeTap extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(1024);
    this.n = 0;
  }
  process(inputs) {
    const ch = inputs[0]?.[0];
    if (!ch) return true;
    for (const v of ch) {
      this.buf[this.n++] = v;
      if (this.n === this.buf.length) {
        this.port.postMessage(this.buf, [this.buf.buffer]);
        this.buf = new Float32Array(1024);
        this.n = 0;
      }
    }
    return true;
  }
}
registerProcessor("barge-tap", BargeTap);
