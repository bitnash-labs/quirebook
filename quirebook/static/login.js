// Sign-in page: scan the QR code shown on a signed-in device with this device's camera.
// It works inside the installed app too, where the phone's camera app would open the link in the
// browser instead. Only the one-time code is taken from the QR: the page stays on this server.
(function () {
  "use strict";
  const btn = document.getElementById("scan");
  if (!btn) return;                                   // the page already carries a code
  const box = document.getElementById("scanbox"), video = box.querySelector("video");
  const msg = document.getElementById("scanmsg");
  if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    msg.textContent = "Scanning needs the camera, which browsers allow only over HTTPS: type the key instead.";
    return;
  }
  btn.hidden = false;
  const CODE = /^[A-Za-z0-9_-]{20,64}$/;
  let stream = null, timer = null, decode = null;

  function codeFrom(text) {
    try {
      const u = new URL(String(text).trim());
      const c = u.searchParams.get("code") || "";
      return u.pathname === "/login" && CODE.test(c) ? c : null;
    } catch (e) { return null; }
  }

  function stop() {
    clearTimeout(timer); timer = null;
    if (stream) stream.getTracks().forEach(t => t.stop());
    stream = null; video.srcObject = null; box.hidden = true; btn.textContent = "Scan the QR code";
  }

  function loadJsQR() {                               // only when the browser cannot read QR codes itself
    return new Promise((ok, fail) => {
      if (window.jsQR) return ok();
      const s = document.createElement("script");
      s.src = "/static/vendor/jsQR.js"; s.onload = ok; s.onerror = () => fail(new Error("QR reader not loaded"));
      document.head.appendChild(s);
    });
  }

  async function decoder() {
    if ("BarcodeDetector" in window) {
      try {
        if ((await BarcodeDetector.getSupportedFormats()).includes("qr_code")) {
          const d = new BarcodeDetector({ formats: ["qr_code"] });
          return async () => { const r = await d.detect(video); return r.length ? r[0].rawValue : null; };
        }
      } catch (e) { /* fall back to jsQR */ }
    }
    await loadJsQR();
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    return async () => {
      const w = video.videoWidth, h = video.videoHeight;
      if (!w || !h) return null;
      canvas.width = w; canvas.height = h; ctx.drawImage(video, 0, 0, w, h);
      const r = window.jsQR(ctx.getImageData(0, 0, w, h).data, w, h, { inversionAttempts: "dontInvert" });
      return r ? r.data : null;
    };
  }

  async function tick() {
    if (!stream) return;
    let text = null;
    try { if (video.readyState >= 2) text = await decode(); } catch (e) { /* next frame */ }
    if (text) {
      const code = codeFrom(text);
      if (code) { stop(); location.assign("/login?code=" + encodeURIComponent(code)); return; }
      msg.textContent = "This is not a Quirebook sign-in QR code.";
    }
    timer = setTimeout(tick, 200);
  }

  async function start() {
    msg.textContent = "";
    try {
      decode = decode || await decoder();
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
    } catch (e) {
      msg.textContent = e && e.name === "NotAllowedError"
        ? "Camera permission denied: allow it in the browser or app settings, or type the key."
        : "Camera not available (" + ((e && e.message) || e) + "): type the key instead.";
      stop(); return;
    }
    video.srcObject = stream;
    box.hidden = false; btn.textContent = "Stop scanning";
    try { await video.play(); } catch (e) { /* autoplay: muted + playsinline should allow it */ }
    tick();
  }

  btn.addEventListener("click", () => (stream ? stop() : start()));
})();
