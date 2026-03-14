const state = {
  providers: [],
  provider: null,
  model: null,
  conversationId: null,
  enableContext: true,
  systemPrompt: "",
  messages: [],
};

const els = {
  providerSelect: document.getElementById("provider-select"),
  modelSelect: document.getElementById("model-select"),
  contextToggle: document.getElementById("context-toggle"),
  newConversationBtn: document.getElementById("new-conversation-btn"),
  refreshConversations: document.getElementById("refresh-conversations"),
  conversationList: document.getElementById("conversation-list"),
  systemPromptInput: document.getElementById("system-prompt-input"),
  chatForm: document.getElementById("chat-form"),
  chatInput: document.getElementById("chat-input"),
  chatSend: document.getElementById("chat-send"),
  messageLog: document.getElementById("message-log"),
  modeTabs: Array.from(document.querySelectorAll(".mode-tab")),
  chatMode: document.getElementById("chat-mode"),
  canvasMode: document.getElementById("canvas-mode"),
  canvas: document.getElementById("drawing-canvas"),
  canvasColor: document.getElementById("canvas-color"),
  canvasSize: document.getElementById("canvas-size"),
  canvasClear: document.getElementById("canvas-clear"),
  canvasSend: document.getElementById("canvas-send"),
  canvasCaption: document.getElementById("canvas-caption"),
  summary: document.getElementById("conversation-summary"),
  messageTemplate: document.getElementById("message-template"),
  voiceTab: document.getElementById("voice-tab"),
  voiceMode: document.getElementById("voice-mode"),
  voiceToggle: document.getElementById("voice-toggle"),
  voiceStatus: document.getElementById("voice-status"),
  voiceTranscript: document.getElementById("voice-transcript"),
  voiceSelect: document.getElementById("voice-select"),
};

async function init() {
  bindEvents();
  await loadProviders();
  await refreshConversationList();
  await initVoice();
}

function bindEvents() {
  els.providerSelect.addEventListener("change", (event) => {
    const provider = event.target.value;
    state.provider = provider;
    state.conversationId = null;
    state.messages = [];
    state.model = null;
    renderMessages([]);
    populateModels(provider);
  });

  els.modelSelect.addEventListener("change", (event) => {
    state.model = event.target.value;
  });

  els.contextToggle.addEventListener("change", (event) => {
    state.enableContext = event.target.checked;
  });

  els.newConversationBtn.addEventListener("click", () => {
    resetConversationState();
  });

  els.refreshConversations.addEventListener("click", () => {
    refreshConversationList();
  });

  els.systemPromptInput.addEventListener("input", (event) => {
    state.systemPrompt = event.target.value;
  });

  els.chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = els.chatInput.value.trim();
    if (!text) {
      return;
    }
    await sendMessage({
      prompt: text,
      message_type: "text",
    });
    els.chatInput.value = "";
    els.chatInput.focus();
  });

  els.modeTabs.forEach((tab) => {
    tab.addEventListener("click", () => switchMode(tab.dataset.mode));
  });

  initCanvas();
}

function resetConversationState() {
  state.conversationId = null;
  state.messages = [];
  renderMessages([]);
  updateSummary(null);
}

function switchMode(modeName) {
  els.modeTabs.forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.mode === modeName);
  });
  els.chatMode.classList.toggle("active", modeName === "chat");
  els.canvasMode.classList.toggle("active", modeName === "canvas");
  if (els.voiceMode) els.voiceMode.classList.toggle("active", modeName === "voice");
}

async function loadProviders() {
  try {
    const data = await fetchJSON("/api/providers");
    state.providers = data;
    populateProviders();
  } catch (error) {
    console.error("Failed to load providers", error);
    alert("Unable to load provider catalog. Check backend logs.");
  }
}

function populateProviders() {
  els.providerSelect.innerHTML = "";
  state.providers.forEach((provider, index) => {
    const option = document.createElement("option");
    option.value = provider.name;
    option.textContent = `${provider.label}${provider.enabled ? "" : " (API key missing)"}`;
    option.disabled = !provider.enabled;
    if (index === 0 && provider.enabled) {
      option.selected = true;
      state.provider = provider.name;
    }
    els.providerSelect.appendChild(option);
  });
  if (state.provider) {
    populateModels(state.provider);
  }
}

function populateModels(providerName) {
  const provider = state.providers.find((item) => item.name === providerName);
  els.modelSelect.innerHTML = "";
  if (!provider) {
    return;
  }
  provider.models.forEach((model) => {
    const option = document.createElement("option");
    option.value = model.id;
    option.textContent = model.recommended ? `${model.label} (recommended)` : model.label;
    if (model.id === provider.default_model) {
      option.selected = true;
      state.model = model.id;
    }
    els.modelSelect.appendChild(option);
  });
}

async function refreshConversationList() {
  try {
    const conversations = await fetchJSON("/api/conversations");
    renderConversationList(conversations);
  } catch (error) {
    console.error("Failed to load conversations", error);
  }
}

function renderConversationList(items) {
  els.conversationList.innerHTML = "";
  if (!items.length) {
    const empty = document.createElement("li");
    empty.textContent = "No conversations yet.";
    empty.classList.add("empty");
    els.conversationList.appendChild(empty);
    return;
  }
  items.forEach((item) => {
    const li = document.createElement("li");
    li.dataset.conversationId = item.id;
    li.classList.toggle("active", item.id === state.conversationId);
    li.innerHTML = `
      <span class="conversation-title">${escapeHtml(item.summary_preview || "Untitled")}</span>
      <span class="conversation-meta">${escapeHtml(item.provider)} • ${escapeHtml(item.model)}</span>
    `;
    li.addEventListener("click", () => loadConversation(item.id));
    els.conversationList.appendChild(li);
  });
}

async function loadConversation(conversationId) {
  try {
    const data = await fetchJSON(`/api/conversations/${conversationId}`);
    state.conversationId = data.id;
    state.provider = data.provider;
    state.model = data.model;
    updateSummary(data.summary);
    populateProviders(); // ensures select reflects provider availability
    const providerOption = Array.from(els.providerSelect.options).find(
      (opt) => opt.value === data.provider
    );
    if (providerOption) {
      providerOption.selected = true;
    }
    populateModels(data.provider);
    const modelOption = Array.from(els.modelSelect.options).find((opt) => opt.value === data.model);
    if (modelOption) {
      modelOption.selected = true;
    }
    state.messages = data.messages;
    renderMessages(data.messages, data.id);
    refreshConversationList();
  } catch (error) {
    console.error("Failed to load conversation", error);
    alert("Unable to load conversation.");
  }
}

async function sendMessage({ prompt, message_type, canvas_image_base64, canvas_caption }) {
  if (!state.provider || !state.model) {
    alert("Select a provider and model first.");
    return;
  }

  const payload = {
    provider: state.provider,
    model: state.model,
    prompt,
    conversation_id: state.conversationId,
    system_prompt: state.systemPrompt || undefined,
    message_type,
    canvas_image_base64,
    canvas_caption,
    enable_context: state.enableContext,
  };

  try {
    toggleInputs(true);
    const response = await fetchJSON("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    state.conversationId = response.conversation_id;
    state.messages = response.messages;
    updateSummary(response.summary);
    renderMessages(response.messages, response.conversation_id);
    refreshConversationList();
  } catch (error) {
    console.error("Chat request failed", error);
    alert(error.message || "Chat request failed.");
  } finally {
    toggleInputs(false);
  }
}

function renderMessages(messages, conversationId = state.conversationId) {
  els.messageLog.innerHTML = "";
  messages.forEach((message) => {
    const node = composeMessageNode(message, conversationId);
    els.messageLog.appendChild(node);
  });
  els.messageLog.scrollTop = els.messageLog.scrollHeight;
}

function composeMessageNode(message, conversationId) {
  const template = els.messageTemplate.content.cloneNode(true);
  const article = template.querySelector(".message");
  const roleLabel = template.querySelector(".message-role");
  const timeLabel = template.querySelector(".message-time");
  const contentNode = template.querySelector(".message-content");

  roleLabel.textContent = message.role.toUpperCase();
  timeLabel.textContent = formatTimestamp(message.created_at);
  contentNode.innerHTML = renderText(message.content);

  article.classList.add(message.role);
  if (message.message_type === "canvas" && message.metadata?.canvas_image) {
    const img = document.createElement("img");
    img.alt = message.metadata.canvas_caption || "Canvas attachment";
    img.src = `/api/conversations/${conversationId}/assets/${message.metadata.canvas_image}`;
    img.loading = "lazy";
    img.classList.add("message-canvas");
    contentNode.appendChild(img);
    if (message.metadata.canvas_caption) {
      const caption = document.createElement("p");
      caption.classList.add("canvas-caption");
      caption.textContent = message.metadata.canvas_caption;
      contentNode.appendChild(caption);
    }
  }

  return template;
}

function renderText(text) {
  if (!text) {
    return "";
  }
  const escaped = escapeHtml(text);
  const paragraphs = escaped.split(/\n{2,}/g).map((block) => block.replace(/\n/g, "<br>"));
  return `<p>${paragraphs.join("</p><p>")}</p>`;
}

function updateSummary(summary) {
  if (summary) {
    els.summary.textContent = summary;
    els.summary.classList.remove("hidden");
  } else {
    els.summary.textContent = "";
    els.summary.classList.add("hidden");
  }
}

function toggleInputs(disabled) {
  els.chatSend.disabled = disabled;
  els.canvasSend.disabled = disabled;
}

function formatTimestamp(value) {
  try {
    const date = new Date(value);
    return date.toLocaleString();
  } catch {
    return value;
  }
}

function escapeHtml(str = "") {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

async function fetchJSON(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const message = await safeReadError(response);
    throw new Error(message || response.statusText);
  }
  return response.json();
}

async function safeReadError(response) {
  try {
    const data = await response.json();
    return data?.detail || data?.message;
  } catch {
    return null;
  }
}

function initCanvas() {
  const ctx = els.canvas.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, els.canvas.width, els.canvas.height);
  ctx.strokeStyle = els.canvasColor.value;
  ctx.lineWidth = Number(els.canvasSize.value);
  ctx.lineCap = "round";

  let drawing = false;

  const getCoordinates = (event) => {
    const rect = els.canvas.getBoundingClientRect();
    const x = ((event.clientX || event.touches?.[0]?.clientX) - rect.left) * (els.canvas.width / rect.width);
    const y = ((event.clientY || event.touches?.[0]?.clientY) - rect.top) * (els.canvas.height / rect.height);
    return { x, y };
  };

  const startDraw = (event) => {
    drawing = true;
    ctx.beginPath();
    const { x, y } = getCoordinates(event);
    ctx.moveTo(x, y);
  };

  const draw = (event) => {
    if (!drawing) return;
    event.preventDefault();
    const { x, y } = getCoordinates(event);
    ctx.lineTo(x, y);
    ctx.stroke();
  };

  const endDraw = () => {
    drawing = false;
  };

  els.canvas.addEventListener("pointerdown", startDraw);
  els.canvas.addEventListener("pointermove", draw);
  els.canvas.addEventListener("pointerup", endDraw);
  els.canvas.addEventListener("pointerleave", endDraw);

  els.canvasColor.addEventListener("change", (event) => {
    ctx.strokeStyle = event.target.value;
  });

  els.canvasSize.addEventListener("input", (event) => {
    ctx.lineWidth = Number(event.target.value);
  });

  els.canvasClear.addEventListener("click", () => {
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, els.canvas.width, els.canvas.height);
    ctx.fillStyle = "#ffffff";
    ctx.strokeStyle = els.canvasColor.value;
  });

  els.canvasSend.addEventListener("click", async () => {
    const caption = els.canvasCaption.value.trim();
    const dataUrl = els.canvas.toDataURL("image/png");
    await sendMessage({
      prompt: caption || "Canvas submission",
      message_type: "canvas",
      canvas_image_base64: dataUrl,
      canvas_caption: caption || undefined,
    });
  });
}

async function initVoice() {
  if (!els.voiceTab) return;
  try {
    const status = await fetchJSON("/api/voice/status");
    if (!status.enabled) return;
  } catch {
    return;
  }

  // Show the Voice tab only when the xAI provider is selected
  function updateVoiceTabVisibility() {
    const show = state.provider === "xai";
    els.voiceTab.hidden = !show;
    if (!show && els.voiceMode && els.voiceMode.classList.contains("active")) {
      switchMode("chat");
    }
  }

  els.providerSelect.addEventListener("change", updateVoiceTabVisibility);
  updateVoiceTabVisibility();

  // Dynamically import VoiceSession to avoid loading it for non-xAI users
  const { VoiceSession } = await import("/static/voice.js");
  const session = new VoiceSession({
    transcriptEl: els.voiceTranscript,
    statusEl: els.voiceStatus,
    voiceSelect: els.voiceSelect,
  });

  els.voiceToggle.addEventListener("click", async () => {
    if (session.running) {
      session.stop();
      els.voiceToggle.textContent = "Start Voice";
    } else {
      els.voiceToggle.textContent = "Stop Voice";
      await session.start(els.systemPromptInput.value.trim());
    }
  });
}

init();
