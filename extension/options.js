const provider = document.getElementById("provider");
const customBox = document.getElementById("customBox");
const baseUrl = document.getElementById("base_url");
const model = document.getElementById("model");
const apiKey = document.getElementById("api_key");
const msg = document.getElementById("msg");

function toggleCustom() {
  customBox.style.display = provider.value === "custom" ? "block" : "none";
}
provider.addEventListener("change", toggleCustom);

async function load() {
  const s = await chrome.storage.local.get("llmConfig");
  const c = s.llmConfig || {};
  provider.value = c.provider || "deepseek";
  baseUrl.value = c.baseUrl || "";
  model.value = c.model || "";
  apiKey.value = c.apiKey || "";
  toggleCustom();
}

document.getElementById("save").addEventListener("click", async () => {
  msg.textContent = "保存中…"; msg.className = "";
  await chrome.storage.local.set({
    llmConfig: {
      provider: provider.value,
      baseUrl: baseUrl.value.trim(),
      model: model.value.trim(),
      apiKey: apiKey.value.trim(),
    },
  });
  msg.textContent = "已保存 ✓"; msg.className = "ok";
  setTimeout(() => { msg.textContent = ""; }, 1500);
});

load();
