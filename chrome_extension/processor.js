class PCMProcessor extends AudioWorkletProcessor {
  process(inputs, outputs, parameters) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;

    let interleaved;
    if (input.length >= 2) {
      // Stereo: interleave L/R channels
      const left = input[0];
      const right = input[1];
      interleaved = new Float32Array(left.length * 2);
      for (let i = 0; i < left.length; i++) {
        interleaved[i * 2] = left[i];
        interleaved[i * 2 + 1] = right[i];
      }
    } else {
      // Mono: duplicate to stereo for consistent downstream format
      const mono = input[0];
      interleaved = new Float32Array(mono.length * 2);
      for (let i = 0; i < mono.length; i++) {
        interleaved[i * 2] = mono[i];
        interleaved[i * 2 + 1] = mono[i];
      }
    }

    this.port.postMessage(interleaved.buffer, [interleaved.buffer]);
    return true;
  }
}

registerProcessor('pcm-processor', PCMProcessor);
