let selectedTabId = null;
let capturing = false;

const tabList = document.getElementById('tabList');
const actionBtn = document.getElementById('actionBtn');
const portInput = document.getElementById('port');
const statusEl = document.getElementById('status');

// Check if already capturing
chrome.runtime.sendMessage({ type: 'get-status' }, (resp) => {
  if (resp && resp.capturing) {
    capturing = true;
    actionBtn.textContent = 'Stop Capture';
    actionBtn.className = 'stop';
    actionBtn.disabled = false;
    portInput.disabled = true;
    setStatus('Capturing audio...', 'ok');
  }
});

// Load tabs on popup open
chrome.tabs.query({}, (tabs) => {
  tabs.forEach((tab) => {
    if (!tab.url || tab.url.startsWith('chrome://') || tab.url.startsWith('chrome-extension://')) return;
    const div = document.createElement('div');
    div.className = 'tab-item';
    div.textContent = tab.title || tab.url;
    div.title = tab.url;
    div.dataset.tabId = tab.id;
    div.addEventListener('click', () => selectTab(tab.id, div));
    tabList.appendChild(div);
  });
});

function selectTab(tabId, el) {
  if (capturing) return;
  document.querySelectorAll('.tab-item').forEach(e => e.classList.remove('selected'));
  el.classList.add('selected');
  selectedTabId = tabId;
  actionBtn.disabled = false;
}

actionBtn.addEventListener('click', () => {
  if (capturing) {
    stopCapture();
  } else {
    startCapture();
  }
});

async function startCapture() {
  if (!selectedTabId) return;
  const port = parseInt(portInput.value) || 8765;

  actionBtn.disabled = true;
  setStatus('Starting capture...', 'info');

  chrome.runtime.sendMessage(
    { type: 'start-capture', tabId: selectedTabId, port },
    (resp) => {
      if (resp && resp.ok) {
        capturing = true;
        actionBtn.textContent = 'Stop Capture';
        actionBtn.className = 'stop';
        actionBtn.disabled = false;
        portInput.disabled = true;
        setStatus('Capturing audio (you can close this popup)', 'ok');
      } else {
        actionBtn.disabled = false;
        setStatus(resp ? resp.error : 'Unknown error', 'error');
      }
    }
  );
}

function stopCapture() {
  actionBtn.disabled = true;
  chrome.runtime.sendMessage({ type: 'stop-capture' }, () => {
    capturing = false;
    actionBtn.textContent = 'Start Capture';
    actionBtn.className = 'start';
    actionBtn.disabled = false;
    portInput.disabled = false;
    setStatus('Stopped', 'info');
  });
}

function setStatus(msg, type) {
  statusEl.textContent = msg;
  statusEl.className = `status ${type}`;
}
