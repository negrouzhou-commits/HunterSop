async function init() {
  const s = await chrome.storage.local.get("lastResult");
  const r = s.lastResult;
  if (!r) {
    document.body.textContent = "没有可显示的结果，请先打开候选人页面点插件图标。";
    return;
  }
  const contentEl = document.getElementById("content");
  const modeTag = document.getElementById("modeTag");
  const downloadBtn = document.getElementById("download");
  const copyBtn = document.getElementById("copy");
  const hintEl = document.getElementById("hint");

  contentEl.value = r.content;
  modeTag.textContent =
    r.mode === "structured" ? "✓ 已结构化" :
    r.mode === "list" ? "✓ 列表粗筛" :
    "待结构化（复制后粘贴给 AI）";

  if (r.mode === "structured" || r.mode === "list") {
    downloadBtn.style.display = "inline-block";
    hintEl.textContent = r.mode === "list"
      ? "粗筛完成，可复制或下载清单 .md，发给 Claude 或人工挑人细抓。"
      : "已结构化完成，可复制或下载为 .md 保存。";
  } else {
    hintEl.textContent = "点「复制全文」，粘贴到豆包 / 千问 / WorkBuddy 即可得到结构化档案。";
    try {
      await navigator.clipboard.writeText(r.content);
      hintEl.textContent += "（已自动复制到剪贴板）";
    } catch (e) { /* 无手势时可能失败，保留按钮兜底 */ }
  }

  copyBtn.addEventListener("click", async () => {
    await navigator.clipboard.writeText(r.content);
    copyBtn.textContent = "已复制 ✓";
    setTimeout(() => { copyBtn.textContent = "复制全文"; }, 1500);
  });

  downloadBtn.addEventListener("click", () => {
    const blob = new Blob([r.content], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    chrome.downloads.download({ url, filename: r.filename || ("hunter-" + Date.now() + ".md") });
  });

  document.getElementById("options").addEventListener("click", (e) => {
    e.preventDefault();
    chrome.runtime.openOptionsPage();
  });
}

init();
