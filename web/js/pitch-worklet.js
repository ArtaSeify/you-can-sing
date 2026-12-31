import { blockSize, detect } from "./pitch.js";

const HOP = 512;

// Normally sends the pitch of the one person singing. With the option "samples"
// it sends the sound itself, twice as far apart, to be searched for several voices.
class PitchProcessor extends AudioWorkletProcessor {
  constructor({ processorOptions: { samples = 0 } = {} }) {
    super();
    this.samples = samples;
    this.hop = samples ? HOP * 2 : HOP;
    this.block = new Float32Array(samples || blockSize(sampleRate));
    this.fresh = 0;
    this.peak = 0;
  }

  process([input]) {
    const samples = input[0];
    if (!samples) return true;
    this.block.copyWithin(0, samples.length);
    this.block.set(samples, this.block.length - samples.length);
    this.fresh += samples.length;
    for (const s of samples) if (Math.abs(s) > this.peak) this.peak = Math.abs(s);
    if (this.fresh >= this.hop) {
      this.fresh -= this.hop;
      const end = currentTime + samples.length / sampleRate;
      const heard = this.samples ? { block: this.block.slice() } : detect(this.block, sampleRate);
      // Stamp with the middle of the block: that's when the pitch was sung.
      this.port.postMessage({ time: end - this.block.length / sampleRate / 2, ...heard, end, peak: this.peak });
      this.peak = 0;
    }
    return true;
  }
}

registerProcessor("pitch", PitchProcessor);
