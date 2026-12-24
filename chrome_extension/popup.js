let selectedTabId = null;
let captures = {}; // tabId (string) -> { port }

const tabList = document.getElementById('tabList');
const actionBtn = document.getElementById('actionBtn');
const portInput = document.getElementById('port');
const statusEl = document.getElementById('status');

refresh();

// Live-refresh when the offscreen document broadcasts capture changes
// (e.g. a WebSocket drops because a LiveTranslator instance was closed).
chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === 'capture-status') {
    captures = msg.captures || {};
    renderTabs();
    updateControls();
  }
});

function refresh() {
  chrome.runtime.sendMessage({ type: 'get-status' }, (resp) => {
    captures = (resp && resp.captures) || {};
    renderTabs();
    updateControls();
  });
}

function isCaptured(tabId) {
  return Object.prototype.hasOwnProperty.call(captures, String(tabId));
}

function nextFreePort() {
  const used = new Set(Object.values(captures).map(c => c.port));
  let port = 8765;
  while (used.has(port)) port++;
  return port;
}

function renderTabs() {
  chrome.tabs.query({}, (tabs) => {
    tabList.innerHTML = '';
    tabs.forEach((tab) => {
      if (!tab.url || tab.url.startsWith('chrome://') || tab.url.startsWith('chrome-extension://')) return;
      const div = document.createElement('div');
      div.className = 'tab-item';
      if (tab.id === selectedTabId) div.classList.add('selected');

      const label = document.createElement('span');
      label.className = 'tab-title';
      label.textContent = tab.title || tab.url;
      div.appendChild(label);

      if (isCaptured(tab.id)) {
        div.classList.add('capturing');
        const badge = document.createElement('span');
        badge.className = 'badge';
        badge.textContent = `● :${captures[String(tab.id)].port}`;
        div.appendChild(badge);
      }

      div.title = tab.url;
      div.addEventListener('click', () => selectTab(tab.id, div));
      tabList.appendChild(div);
    });
  });
}

function selectTab(tabId, el) {
  document.querySelectorAll('.tab-item').forEach(e => e.classList.remove('selected'));
  el.classList.add('selected');
  selectedTabId = tabId;
  updateControls();
}

function updateControls() {
  if (selectedTabId !== null && isCaptured(selectedTabId)) {
    actionBtn.textContent = `Stop Capture (:${captures[String(selectedTabId)].port})`;
    actionBtn.className = 'stop';
    actionBtn.disabled = false;
    portInput.disabled = true;
  } else {
    actionBtn.textContent = 'Start Capture';
    actionBtn.className = 'start';
    actionBtn.disabled = selectedTabId === null;
    portInput.disabled = false;
    // Suggest the next free port (one LiveTranslator instance per port),
    // unless the user is editing the field.
    if (document.activeElement !== portInput) {
      portInput.value = nextFreePort();
    }
  }

  const count = Object.keys(captures).length;
  if (count > 0) {
    setStatus(`${count} tab${count > 1 ? 's' : ''} capturing (you can close this popup)`, 'ok');
  } else {
    setStatus('Select a tab to capture', 'info');
  }
}

actionBtn.addEventListener('click', () => {
  if (selectedTabId === null) return;
  if (isCaptured(selectedTabId)) {
    stopCapture(selectedTabId);
  } else {
    startCapture(selectedTabId);
  }
});

function startCapture(tabId) {
  const port = parseInt(portInput.value) || nextFreePort();
  actionBtn.disabled = true;
  setStatus(`Starting capture on port ${port}...`, 'info');

  chrome.runtime.sendMessage({ type: 'start-capture', tabId, port }, (resp) => {
    if (resp && resp.ok) {
      refresh();
    } else {
      actionBtn.disabled = false;
      setStatus(resp ? resp.error : 'Unknown error', 'error');
    }
  });
}

function stopCapture(tabId) {
  actionBtn.disabled = true;
  chrome.runtime.sendMessage({ type: 'stop-capture', tabId }, () => {
    refresh();
  });
}

function setStatus(msg, type) {
  statusEl.textContent = msg;
  statusEl.className = `status ${type}`;
}
