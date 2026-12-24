// Offscreen document — holds the persistent MediaStreams, AudioContexts,
// and WebSockets. Survives popup close. Supports capturing multiple tabs
// at once: each capture is keyed by tabId and streams to its own port
// (one LiveTranslator instance per port).

// tabId -> { port, ws, mediaStream, audioContext, audioElement }
const captures = new Map();

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === 'offscreen-start') {
    startCapture(msg.streamId, msg.port, msg.tabId).then(sendResponse);
    return true;
  }
  if (msg.type === 'offscreen-stop') {
    stopCapture(msg.tabId);
    sendResponse({ ok: true });
    return false;
  }
  if (msg.type === 'offscreen-status') {
    sendResponse({ captures: capturesSnapshot() });
    return false;
  }
});

function capturesSnapshot() {
  const snapshot = {};
  for (const [tabId, entry] of captures) {
    snapshot[tabId] = { port: entry.port };
  }
  return snapshot;
}

async function startCapture(streamId, port, tabId) {
  if (captures.has(tabId)) {
    return { ok: false, error: 'This tab is already being captured' };
  }
  for (const entry of captures.values()) {
    if (entry.port === port) {
      return {
        ok: false,
        error: `Port ${port} is already streaming another tab. ` +
               'Each capture needs its own LiveTranslator instance/port.',
      };
    }
  }

  const entry = {
    port,
    ws: null,
    mediaStream: null,
    audioContext: null,
    audioElement: null,
  };

  // Connect WebSocket first
  try {
    const ws = new WebSocket(`ws://localhost:${port}`);
    ws.binaryType = 'arraybuffer';
    await new Promise((resolve, reject) => {
      ws.onopen = resolve;
      ws.onerror = () => reject(new Error('WebSocket connection failed'));
      setTimeout(() => reject(new Error('WebSocket connection timeout')), 5000);
    });
    entry.ws = ws;
  } catch (e) {
    return { ok: false, error: `${e.message}. Is LiveTranslator running with chrome_tab source on port ${port}?` };
  }

  entry.ws.onclose = () => {
    if (captures.get(tabId) === entry) {
      stopCapture(tabId);
    } else {
      // Closed while setup was still in flight — clean up directly
      cleanupEntry(entry);
    }
  };

  // Get media stream using the stream ID from the service worker
  try {
    entry.mediaStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        mandatory: {
          chromeMediaSource: 'tab',
          chromeMediaSourceId: streamId,
        },
      },
    });
  } catch (e) {
    entry.ws.onclose = null;
    entry.ws.close();
    return { ok: false, error: `Capture failed: ${e.message}` };
  }

  // Play the captured audio back so the user can still hear it.
  // tabCapture redirects audio away from the tab — this restores it.
  try {
    entry.audioElement = document.createElement('audio');
    entry.audioElement.srcObject = entry.mediaStream;
    entry.audioElement.play();
  } catch (e) {
    // Non-fatal — user just won't hear audio
  }

  // Set up AudioContext + AudioWorklet to send PCM to LiveTranslator.
  // Each capture gets its own AudioContext; the worklet module must be
  // registered per context.
  try {
    entry.audioContext = new AudioContext({ sampleRate: 48000 });
    const source = entry.audioContext.createMediaStreamSource(entry.mediaStream);

    await entry.audioContext.audioWorklet.addModule('processor.js');
    const worklet = new AudioWorkletNode(entry.audioContext, 'pcm-processor');

    // Buffer audio chunks and send in batches (~100ms)
    let sendBuffer = new Float32Array(0);
    const SEND_THRESHOLD = 48000 * 2 * 0.1; // 100ms of stereo samples

    worklet.port.onmessage = (e) => {
      if (!entry.ws || entry.ws.readyState !== WebSocket.OPEN) return;
      const chunk = new Float32Array(e.data);

      const combined = new Float32Array(sendBuffer.length + chunk.length);
      combined.set(sendBuffer);
      combined.set(chunk, sendBuffer.length);
      sendBuffer = combined;

      if (sendBuffer.length >= SEND_THRESHOLD) {
        entry.ws.send(sendBuffer.buffer);
        sendBuffer = new Float32Array(0);
      }
    };

    source.connect(worklet);
    // Don't connect worklet to destination — audio playback is handled
    // by the <audio> element above to avoid double audio.

    // The WebSocket may have dropped while getUserMedia/worklet setup was
    // in flight — don't register a dead capture.
    if (!entry.ws || entry.ws.readyState !== WebSocket.OPEN) {
      cleanupEntry(entry);
      return { ok: false, error: 'LiveTranslator disconnected during setup' };
    }

    captures.set(tabId, entry);
    notifyStatus();
    return { ok: true };
  } catch (e) {
    cleanupEntry(entry);
    return { ok: false, error: `Audio setup failed: ${e.message}` };
  }
}

function cleanupEntry(entry) {
  if (entry.audioElement) {
    entry.audioElement.pause();
    entry.audioElement.srcObject = null;
    entry.audioElement = null;
  }
  if (entry.mediaStream) {
    entry.mediaStream.getTracks().forEach(t => t.stop());
    entry.mediaStream = null;
  }
  if (entry.audioContext) {
    entry.audioContext.close().catch(() => {});
    entry.audioContext = null;
  }
  if (entry.ws) {
    entry.ws.onclose = null;
    entry.ws.close();
    entry.ws = null;
  }
}

function stopCapture(tabId) {
  const entry = captures.get(tabId);
  if (!entry) return;
  captures.delete(tabId);
  cleanupEntry(entry);
  notifyStatus();
}

function notifyStatus() {
  chrome.runtime.sendMessage({
    type: 'capture-status',
    captures: capturesSnapshot(),
  }).catch(() => {});
}
