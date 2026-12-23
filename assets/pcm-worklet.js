// 把麥克風聲音轉成 16 kHz，再切成 0.2 秒的 16-bit PCM 片段。
class PcmWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.chunk = new Int16Array(3200); // 16 kHz × 0.2 秒
    this.used = 0;
    this.ratio = sampleRate / 16000; // 幾個輸入樣本合成一個輸出樣本，通常是 1
    this.position = this.sum = this.count = 0;
  }

  process(inputs) {
    const input = inputs[0][0];
    if (!input) return true;
    for (const sample of input) {
      this.sum += sample;
      this.count++;
      if (++this.position < this.ratio) continue;
      this.position -= this.ratio;
      this.chunk[this.used++] = Math.max(-1, Math.min(1, this.sum / this.count)) * 32767;
      this.sum = this.count = 0;
      if (this.used === this.chunk.length) {
        this.port.postMessage(this.chunk.slice().buffer);
        this.used = 0;
      }
    }
    return true;
  }
}

registerProcessor("pcm-worklet", PcmWorklet);
