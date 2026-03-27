// Offscreen document — holds the persistent MediaStream, AudioContext,
// and WebSocket. Survives popup close.

let audioContext = null;
let mediaStream = null;
let audioElement = null;
let ws = null;
let capturing = false;

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === 'offscreen-start') {
    startCapture(msg.streamId, msg.port).then(sendResponse);
    return true;
  }
  if (msg.type === 'offscreen-stop') {
    stopCapture();
    sendResponse({ ok: true });
    return false;
  }
});

async function startCapture(streamId, port) {
  // Connect WebSocket first
  try {
    ws = new WebSocket(`ws://localhost:${port}`);
    ws.binaryType = 'arraybuffer';
    await new Promise((resolve, reject) => {
      ws.onopen = resolve;
      ws.onerror = () => reject(new Error('WebSocket connection failed'));
      setTimeout(() => reject(new Error('WebSocket connection timeout')), 5000);
    });
  } catch (e) {
    ws = null;
    return { ok: false, error: `${e.message}. Is LiveTranslator running with chrome_tab source?` };
  }

  ws.onclose = () => {
    if (capturing) {
      notifyStatus(false);
      stopCapture();
    }
  };

  // Get media stream using the stream ID from the service worker
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        mandatory: {
          chromeMediaSource: 'tab',
          chromeMediaSourceId: streamId,
        },
      },
    });
  } catch (e) {
    ws.close();
    ws = null;
    return { ok: false, error: `Capture failed: ${e.message}` };
  }

  // Play the captured audio back so the user can still hear it.
  // tabCapture redirects audio away from the tab — this restores it.
  try {
    audioElement = document.createElement('audio');
    audioElement.srcObject = mediaStream;
    audioElement.play();
  } catch (e) {
    // Non-fatal — user just won't hear audio
  }

  // Set up AudioContext + AudioWorklet to send PCM to LiveTranslator
  try {
    audioContext = new AudioContext({ sampleRate: 48000 });
    const source = audioContext.createMediaStreamSource(mediaStream);

    await audioContext.audioWorklet.addModule('processor.js');
    const worklet = new AudioWorkletNode(audioContext, 'pcm-processor');

    // Buffer audio chunks and send in batches (~100ms)
    let sendBuffer = new Float32Array(0);
    const SEND_THRESHOLD = 48000 * 2 * 0.1; // 100ms of stereo samples

    worklet.port.onmessage = (e) => {
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      const chunk = new Float32Array(e.data);

      const combined = new Float32Array(sendBuffer.length + chunk.length);
      combined.set(sendBuffer);
      combined.set(chunk, sendBuffer.length);
      sendBuffer = combined;

      if (sendBuffer.length >= SEND_THRESHOLD) {
        ws.send(sendBuffer.buffer);
        sendBuffer = new Float32Array(0);
      }
    };

    source.connect(worklet);
    // Don't connect worklet to destination — audio playback is handled
    // by the <audio> element above to avoid double audio.

    capturing = true;
    notifyStatus(true);
    return { ok: true };
  } catch (e) {
    stopCapture();
    return { ok: false, error: `Audio setup failed: ${e.message}` };
  }
}

function stopCapture() {
  capturing = false;
  if (audioElement) {
    audioElement.pause();
    audioElement.srcObject = null;
    audioElement = null;
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach(t => t.stop());
    mediaStream = null;
  }
  if (audioContext) {
    audioContext.close().catch(() => {});
    audioContext = null;
  }
  if (ws) {
    ws.close();
    ws = null;
  }
  notifyStatus(false);
}

function notifyStatus(isCapturing) {
  chrome.runtime.sendMessage({ type: 'capture-status', capturing: isCapturing }).catch(() => {});
}
