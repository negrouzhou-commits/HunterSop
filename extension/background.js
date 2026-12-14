// Hunter Capture — 点击工具栏图标，抓取当前页并发送到本地服务
const SERVER_URL = "http://127.0.0.1:8765";

chrome.action.onClicked.addListener(async (tab) => {
  console.log("[Hunter] 点击事件触发", tab && tab.id, tab && tab.url);
  if (!tab || !tab.id) return;
  try {
    await setBadge("…", "#888888");
    const data = await extract(tab.id);
    console.log("[Hunter] 抽取完成，字符数", data && data.markdown && data.markdown.length);
    const result = await postCapture(data);
    console.log("[Hunter] 服务返回", result);
    if (result && result.ok) {
      await setBadge("✓", "#1a7f37");
      notify("已保存", `${result.name || result.page_type || "档案"} → ${result.filename}`);
      showToast(tab.id, `✓ 已保存：${result.filename}`, true);
    } else {
      await setBadge("✗", "#cf222e");
      const msg = (result && result.error) || "未知错误";
      notify("抓取失败", msg);
      showToast(tab.id, `✗ ${msg}`, false);
    }
  } catch (e) {
    await setBadge("✗", "#cf222e");
    const msg = (e && e.message) ? e.message : String(e);
    notify("抓取失败", msg);
    showToast(tab.id, `✗ ${msg}`, false);
    console.error("[Hunter]", e);
  }
  // 角标保留结果（不清除）；下次点击时会被 "…" 覆盖。页面内 toast 才是主反馈。
});

// 在页面右上角弹一个提示（在页面上下文执行，setTimeout 可靠）
function showToast(tabId, text, ok) {
  chrome.scripting.executeScript({
    target: { tabId },
    func: (msg, success) => {
      try {
        const d = document.createElement("div");
        d.textContent = msg;
        Object.assign(d.style, {
          position: "fixed", top: "16px", right: "16px", zIndex: "2147483647",
          background: success ? "#1a7f37" : "#cf222e", color: "#fff",
          padding: "10px 16px", borderRadius: "8px", fontSize: "14px",
          fontFamily: "system-ui,-apple-system,sans-serif",
          boxShadow: "0 4px 16px rgba(0,0,0,.25)", maxWidth: "360px",
          transition: "opacity .3s", opacity: "1",
        });
        document.body.appendChild(d);
        setTimeout(() => {
          d.style.opacity = "0";
          setTimeout(() => d.remove(), 400);
        }, 2600);
      } catch (e) { /* 页面不可注入时忽略 */ }
    },
    args: [text, !!ok],
  }).catch(() => {});
}

// 注入 turndown 库 + 抽取正文（两次 executeScript 共享同一隔离 world）
async function extract(tabId) {
  await chrome.scripting.executeScript({
    target: { tabId },
    files: ["lib/turndown.js"],
  });
  const results = await chrome.scripting.executeScript({
    target: { tabId },
    func: extractPage,
  });
  const r = results && results[0] && results[0].result;
  if (!r) throw new Error("无法从页面提取内容");
  return r;
}

function extractPage() {
  const body = document.body;
  if (!body) return null;
  const clone = body.cloneNode(true);
  const remove = [
    "script", "style", "noscript", "iframe", "svg", "canvas", "form",
    "button", "input", "select", "textarea", "video", "audio", "template",
    "nav", "header", "footer", "aside", "img", "picture",
    "[aria-hidden='true']", "[role='navigation']", "[role='banner']",
    "[class*='advertisement']", "[class*='cookie']", "[class*='modal']",
    "[id*='cookie']", "[id*='ads']", "[class*='ads']",
  ];
  clone.querySelectorAll(remove.join(",")).forEach((el) => el.remove());

  let md;
  try {
    const td = new window.TurndownService({
      headingStyle: "atx",
      codeBlockStyle: "fenced",
      bulletListMarker: "-",
    });
    md = td.turndown(clone.innerHTML);
  } catch (e) {
    md = clone.innerText || "";
  }
  md = md
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();

  return {
    url: document.location.href,
    title: document.title,
    markdown: md,
  };
}

async function postCapture(data) {
  const res = await fetch(`${SERVER_URL}/capture`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  let json;
  try {
    json = await res.json();
  } catch (e) {
    json = { error: `服务返回 ${res.status}` };
  }
  return json;
}

function setBadge(text, color) {
  return new Promise((resolve) => {
    chrome.action.setBadgeBackgroundColor({ color }, () => {
      chrome.action.setBadgeText({ text }, resolve);
    });
  });
}

function notify(title, message) {
  try {
    chrome.notifications.create({
      type: "basic",
      iconUrl: "icons/icon128.png",
      title,
      message,
    });
  } catch (e) {
    console.log(`[Hunter] ${title}: ${message}`);
  }
}
