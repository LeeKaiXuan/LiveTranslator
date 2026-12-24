// Background service worker — bridges popup ↔ offscreen document.
// The popup sends commands; the offscreen document holds the persistent
// MediaStreams, AudioContexts, and WebSockets that survive popup close.
// Multiple tabs can be captured at once, each keyed by tabId.
//
// The offscreen document owns the capture state: this service worker can
// be killed and restarted by Chrome at any time, so status queries are
// forwarded to the offscreen document instead of being cached here.

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === 'start-capture') {
    handleStartCapture(msg.tabId, msg.port).then(sendResponse);
    return true; // async response
  }
  if (msg.type === 'stop-capture') {
    handleStopCapture(msg.tabId).then(sendResponse);
    return true;
  }
  if (msg.type === 'get-status') {
    handleGetStatus().then(sendResponse);
    return true;
  }
});

async function hasOffscreenDocument() {
  const existingContexts = await chrome.runtime.getContexts({
    contextTypes: ['OFFSCREEN_DOCUMENT'],
  });
  return existingContexts.length > 0;
}

async function ensureOffscreenDocument() {
  if (await hasOffscreenDocument()) return;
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
      tabId,
    });
    return response;
  } catch (e) {
    return { ok: false, error: e.message };
  }
}

async function handleStopCapture(tabId) {
  try {
    const response = await chrome.runtime.sendMessage({
      type: 'offscreen-stop',
      tabId,
    });
    return response || { ok: true };
  } catch (e) {
    return { ok: true };
  }
}

async function handleGetStatus() {
  try {
    if (!(await hasOffscreenDocument())) return { captures: {} };
    const response = await chrome.runtime.sendMessage({ type: 'offscreen-status' });
    return response && response.captures ? response : { captures: {} };
  } catch (e) {
    return { captures: {} };
  }
}
