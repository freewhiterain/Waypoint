type Turnstile = {
  render: (host: HTMLElement, options: Record<string, unknown>) => string;
  remove: (id: string) => void;
};

async function loadChallenge(): Promise<Turnstile> {
  const browser = window as Window & { turnstile?: Turnstile };
  if (!browser.turnstile) {
    await new Promise<void>((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
      script.async = true;
      const timer = window.setTimeout(() => reject(new Error("验证加载超时，请重试")), 15000);
      script.onload = () => { clearTimeout(timer); resolve(); };
      script.onerror = () => { clearTimeout(timer); reject(new Error("无法连接验证服务")); };
      document.head.append(script);
    });
  }
  if (!browser.turnstile) throw new Error("安全验证暂不可用");
  return browser.turnstile;
}

// Triggered only by an authentication endpoint's 428 response.
export async function verify(base: string, email?: string): Promise<Record<string, string>> {
  const policy = await fetch(base + "/guard/policy");
  const key = policy.ok && (await policy.json()).sitekey;
  if (!key) throw new Error("安全验证尚未配置，请联系管理员");
  const widget = await loadChallenge();
  const dialog = document.createElement("dialog");
  dialog.className = "access-proof";
  dialog.setAttribute("aria-label", "安全验证");
  dialog.innerHTML = '<style>.access-proof{box-sizing:border-box;width:min(386px,94vw);padding:26px;margin:auto;border:none;border-radius:22px;background:#fbfcff;color:#182d40;font:16px/1.6 system-ui;box-shadow:0 22px 80px #00193440}.access-proof::backdrop{background:#0b213c66;backdrop-filter:blur(6px)}.access-proof small{font-weight:700;color:#155cce}.access-proof h2{font-size:24px;margin:6px 0}.access-proof p{font-size:14px;overflow-wrap:anywhere;margin:10px 0 18px}.access-proof input{width:100%;font:24px monospace;letter-spacing:.26em;text-align:center;border:1px solid #cad7df;background:white;color:#15253b;border-radius:10px;padding:10px;box-sizing:border-box}.access-proof footer{display:flex;gap:10px;justify-content:end;margin-top:18px}.access-proof button{padding:9px 17px;border:0;border-radius:12px;background:#e7eff4;color:#193455;font:inherit;cursor:pointer}.access-proof button[type=submit]{background:#155cce;color:white;font-weight:600}.access-proof [hidden]{display:none}</style>' +
    '<small>WayPoint</small><h2>安全验证</h2><p role="status"></p><div></div>' +
    '<form><input aria-label="邮箱验证码" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}" required hidden>' +
    '<footer><button type="button">取消</button><button type="submit" hidden>验证并注册</button></footer></form>';
  const status = dialog.querySelector("p")!;
  const input = dialog.querySelector("input")!;
  const confirm = dialog.querySelector<HTMLButtonElement>("button[type=submit]")!;
  status.textContent = email ? "完成验证后，我们会向 " + email + " 发送验证码。" : "请先完成人机验证，再继续登录。";
  document.body.append(dialog);
  dialog.showModal();
  let id: string | undefined;
  let sent = false;
  try {
    return await new Promise<Record<string, string>>((resolve, reject) => {
      dialog.oncancel = dialog.querySelector("button")!.onclick = () => reject(new Error("已取消验证"));
      dialog.querySelector("form")!.onsubmit = (event) => {
        event.preventDefault();
        if (sent) resolve({ "X-Email-Code": input.value });
      };
      const host = dialog.querySelector("div")!;
      id = widget.render(host, {
        sitekey: key, action: email ? "signup" : "login", size: "flexible",
        "error-callback": () => reject(new Error("验证失败，请重试")),
        callback: async (token: string) => {
          if (!dialog.open) return;
          if (!email) return resolve({ "X-Human-Token": token });
          try {
            const result = await fetch(base + "/guard/code", {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ email, token }),
            });
            if (!result.ok) {
              const err = await result.json().catch(() => ({}));
              throw new Error(err.message || err.detail || "发送失败，请稍后重试");
            }
            sent = true;
            status.textContent = "请输入发到 " + email + " 的 6 位验证码，5 分钟内有效。";
            host.hidden = true;
            input.hidden = confirm.hidden = false;
            input.focus();
          } catch (error) { reject(error); }
        },
      });
    });
  } finally {
    if (id) widget.remove(id);
    dialog.close();
    dialog.remove();
  }
}
