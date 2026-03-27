// Background service worker — bridges popup ↔ offscreen document.
// The popup sends commands; the offscreen document holds the persistent
// MediaStream, AudioContext, and WebSocket that survive popup close.

let capturing = false;

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === 'start-capture') {
    handleStartCapture(msg.tabId, msg.port).then(sendResponse);
    return true; // async response
  }
  if (msg.type === 'stop-capture') {
    handleStopCapture().then(sendResponse);
    return true;
  }
  if (msg.type === 'get-status') {
    sendResponse({ capturing });
    return false;
  }
  // Forward status updates from offscreen to any open popup
  if (msg.type === 'capture-status') {
    capturing = msg.capturing;
    return false;
  }
});

async function ensureOffscreenDocument() {
  const existingContexts = await chrome.runtime.getContexts({
    contextTypes: ['OFFSCREEN_DOCUMENT'],
  });
  if (existingContexts.length > 0) return;
  await chrome.offscreen.createDocument({
    url: 'offscreen.html',
    reasons: ['USER_MEDIA', 'AUDIO_PLAYBACK'],
    justification: 'Tab audio capture and playback for LiveTranslator',
  });
}

async function handleStartCapture(tabId, port) {
  try {
    // Get the media stream ID from the service worker (required by Chrome)
    const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
    // Create offscreen document to hold the persistent capture
    await ensureOffscreenDocument();
    // Send start command to offscreen document
    const response = await chrome.runtime.sendMessage({
      type: 'offscreen-start',
      streamId,
      port,
    });
    if (response && response.ok) {
      capturing = true;
    }
    return response;
  } catch (e) {
    return { ok: false, error: e.message };
  }
}

async function handleStopCapture() {
  try {
    const response = await chrome.runtime.sendMessage({ type: 'offscreen-stop' });
    capturing = false;
    return response || { ok: true };
  } catch (e) {
    capturing = false;
    return { ok: true };
  }
}
