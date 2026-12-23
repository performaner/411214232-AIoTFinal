const $ = (id) => document.getElementById(id);
const socket = io();

const FRAME_INTERVAL_MS = 200; // 每秒最多 5 張
const FRAME_TIMEOUT_MS = 5000;

let owner = false;
let mediaReady = false;
let frameSentAt = 0;
let waitingFrame = false;
let audioSeq = 0;
let state = "idle";
let joined = false; // 這個網頁曾經取得控制權
let reported = false; // 已經收到這次報告的評分
let interrupted = false; // 斷線時正在報告

// 重新連線後，板子用這個編號認出同一個網頁
const client = sessionStorage.getItem("client") ?? crypto.randomUUID();
sessionStorage.setItem("client", client);

const isActive = (s) => ["calibrating", "running", "scoring"].includes(s);

const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function notice(text) {
  $("notice").textContent = text;
  $("notice").hidden = !text;
}

// --- 連線 -------------------------------------------------------------------

const claim = () => socket.emit("claim", { client, resume: joined, reported });
socket.on("connect", claim);
setInterval(() => {
  if (socket.connected && !owner) claim(); // 其他裝置離開後自動接手
}, 3000);

socket.on("claim_response", ({ ok, kept, errors }) => {
  const lost = ok && interrupted && !kept;
  if (ok) interrupted = false;
  owner = ok;
  joined ||= ok;
  waitingFrame = false;
  $("connection").textContent = ok ? "已連上板子" : "其他裝置使用中";
  $("connection").classList.toggle("on", ok);
  if (!ok) notice("另一個分頁或裝置正在使用教練。關閉它之後，這裡會自動連上。");
  else if (lost) notice("連線中斷太久，這次報告已經取消。請重新開始。");
  else notice(errors.length ? `${errors.join("；")}。其他功能仍可使用。` : "");
});

socket.on("disconnect", () => {
  owner = false;
  interrupted ||= isActive(state);
  $("connection").textContent = "連線中斷，重新連線中";
  $("connection").classList.remove("on");
  $("start").disabled = $("finish").disabled = $("cancel").disabled = true; // 連回來後由 status 恢復
  notice(interrupted ? "和板子的連線中斷了。30 秒內連回來就會繼續，中斷時的聲音不會計分。" : "和板子的連線中斷了。請確認筆電和板子在同一個網路，或改用 USB 線。");
});

// 板子端處理訊息時發生錯誤
socket.on("error", (message) => {
  waitingFrame = false;
  notice(String(message));
});

// --- 鏡頭和麥克風 -----------------------------------------------------------

const MEDIA_ERRORS = {
  NotAllowedError: "瀏覽器或系統不允許使用鏡頭或麥克風。請在網址列左側允許，並檢查系統的隱私權設定。",
  NotFoundError: "這台電腦找不到鏡頭或麥克風。請接上後再試一次。",
  NotReadableError: "鏡頭或麥克風正被其他程式使用。請關閉視訊會議或相機程式，再試一次。",
};

/** 把麥克風接到 16 kHz 的處理器。Firefox 不能直接轉換取樣率，改由 pcm-worklet.js 轉換。 */
async function captureAudio(stream) {
  let context = new AudioContext({ sampleRate: 16000 });
  let source;
  try {
    source = context.createMediaStreamSource(stream);
  } catch {
    context.close();
    context = new AudioContext();
    source = context.createMediaStreamSource(stream).connect(new BiquadFilterNode(context, { type: "lowpass", frequency: 7000 }));
  }
  await context.audioWorklet.addModule("pcm-worklet.js");
  const worklet = new AudioWorkletNode(context, "pcm-worklet");
  worklet.port.onmessage = ({ data }) => {
    const seq = audioSeq++; // 斷線時也要編號，之後的時間才對得上
    if (owner && socket.connected) socket.emit("audio", { seq, pcm: data });
  };
  source.connect(worklet);
  worklet.connect(context.destination); // 沒有輸出聲音，只是讓瀏覽器持續處理
  await context.resume(); // 有些瀏覽器預設是暫停
}

$("enable").onclick = async () => {
  if (!navigator.mediaDevices) {
    notice("瀏覽器不允許這個網頁使用鏡頭。請確認網址以 https:// 開頭。");
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 1280 }, height: { ideal: 720 } },
      // 關閉自動處理，否則瀏覽器會自動調整音量，評分就不準。
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    });
    const video = $("preview");
    video.onloadedmetadata = () => {
      video.parentElement.style.aspectRatio = `${video.videoWidth} / ${video.videoHeight}`;
    };
    video.srcObject = stream;

    await captureAudio(new MediaStream(stream.getAudioTracks()));
    mediaReady = true;
    $("enable").hidden = true;
    setInterval(sendFrame, FRAME_INTERVAL_MS);
  } catch (error) {
    stream?.getTracks().forEach((track) => track.stop());
    notice(MEDIA_ERRORS[error.name] ?? `無法開啟鏡頭或麥克風：${error.message}`);
  }
};

const canvas = document.createElement("canvas");
const FRAME_WIDTH = 960; // 解析度夠高，站遠一點也能找到臉

function sendFrame() {
  const now = performance.now();
  if (waitingFrame && now - frameSentAt < FRAME_TIMEOUT_MS) return;
  const video = $("preview");
  if (!owner || !socket.connected || !video.videoWidth) return;
  waitingFrame = true;
  frameSentAt = now;
  canvas.width = Math.min(FRAME_WIDTH, video.videoWidth);
  canvas.height = Math.round(canvas.width * video.videoHeight / video.videoWidth);
  canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
  canvas.toBlob(async (blob) => socket.emit("frame", await blob.arrayBuffer()), "image/jpeg", 0.7);
}

socket.on("frame_response", ({ box }) => {
  waitingFrame = false;
  $("face").hidden = !box;
  if (box) {
    const [left, top, width, height] = box.map((v) => `${v * 100}%`);
    Object.assign($("face").style, { right: left, top, width, height }); // 預覽是鏡像，所以左右相反
  }
  $("latency").textContent = `板子分析一張畫面約 ${Math.round(performance.now() - frameSentAt)} 毫秒`;
});

// --- 操作 -------------------------------------------------------------------

$("start").onclick = () => {
  if (!$("minutes").reportValidity()) return;
  $("report").hidden = true;
  reported = false;
  socket.emit("start", { target: Number($("minutes").value) * 60, now: Date.now() / 1000 });
};
$("finish").onclick = () => socket.emit("finish", {});
$("cancel").onclick = () => socket.emit("reset", {});
$("again").onclick = () => socket.emit("reset", {});

socket.on("status", (s) => {
  if (state !== s.state && s.state === "idle") $("report").hidden = true;
  state = s.state;
  const active = isActive(state);
  $("cancel").disabled = false;
  $("setup").hidden = active;
  $("running").hidden = !active;
  $("live").hidden = !active;

  $("check-video").classList.toggle("on", s.video);
  $("check-face").classList.toggle("on", s.face);
  $("check-audio").classList.toggle("on", s.audio);
  $("check-leds").classList.toggle("on", s.leds);
  showVolume(s);
  $("speech").hidden = !active;
  $("transcript").textContent = s.transcript || (state === "running" ? "正在聽你說話" : "");
  $("lag").textContent = s.lag > 2 ? `落後 ${Math.round(s.lag)} 秒` : "";
  $("speech-model").textContent = s.speech_model || "高精準度語音辨識已就緒";
  $("start").disabled = !(owner && mediaReady && s.audio);

  if (!active) return;
  const calibrating = state === "calibrating";
  const scoring = state === "scoring";
  $("phase").textContent = calibrating ? "校正中" : scoring ? "評分中" : "報告中";
  const messages = calibrating ? ["請看著觀眾，先不要說話"]
    : scoring ? [s.pending ? `正在校正逐字稿，剩 ${s.pending} 句` : "正在整理評分"]
    : s.messages.length ? s.messages : ["表現很好，繼續保持"];
  $("messages").replaceChildren(...messages.map((text) => {
    const span = document.createElement("span");
    span.textContent = text;
    return span;
  }));
  $("live").classList.toggle("warn", calibrating || (!scoring && s.messages.length > 0));
  $("finish").disabled = calibrating || scoring;
  if (scoring) return;
  $("clock").textContent = calibrating ? Math.max(1, Math.ceil(3 - s.elapsed)) : clock(s.elapsed);
  const progress = calibrating ? 0 : s.elapsed / s.target;
  $("progress").style.width = `${Math.min(100, progress * 100)}%`;
  $("progress").classList.toggle("over", progress > 1);
  $("target").textContent = clock(s.target);
  $("fillers").textContent = `${s.fillers} 次`;
  $("rate").textContent = s.rate ? `每分鐘約 ${Math.round(s.rate)} 字` : "計算中";
});

const ZONES = { quiet: "安靜", low: "偏小", good: "清楚" };

function showVolume({ volume, volume_zone: zone }) {
  $("volume").textContent = volume === null ? "--" : Math.round(volume);
  $("volume-zone").textContent = ZONES[zone] ?? "";
  $("volume-zone").className = $("meter").className = zone ?? "";
  $("meter").style.width = `${Math.min(100, (volume ?? 0) * 2)}%`; // 50 dB 為滿格
}

// --- 評分報告 ---------------------------------------------------------------

const signed = (n) => (n > 0 ? `+${n}` : String(n));

socket.on("report", (report) => {
  reported = true;
  $("total").textContent = report.total;
  $("change").textContent = report.previous ? `比上次 ${signed(report.total - report.previous.total)} 分` : "";
  $("items").replaceChildren(...report.items.map((item) => {
    const li = document.createElement("li");
    const row = document.createElement("div");
    row.className = "row";
    const name = document.createElement("span");
    name.textContent = item.name;
    const score = document.createElement("span");
    score.textContent = item.score === null ? "不計分" : `${item.score} / ${item.max}`;
    const before = report.previous?.items[item.key];
    if (item.score !== null && before != null) {
      const delta = document.createElement("span");
      delta.className = "delta";
      delta.textContent = `比上次 ${signed(item.score - before)}`;
      score.prepend(delta);
    }
    row.append(name, score);
    const bar = document.createElement("div");
    bar.className = "progress";
    const fill = document.createElement("i");
    fill.style.width = `${((item.score ?? 0) / item.max) * 100}%`;
    bar.append(fill);
    const detail = document.createElement("small");
    detail.textContent = item.detail;
    li.append(row, bar, detail);
    return li;
  }));
  $("tips").replaceChildren(...report.tips.map((tip) => {
    const li = document.createElement("li");
    li.textContent = tip;
    return li;
  }));
  showTranscript(report.transcript, report.fillers);
  $("words").textContent = report.words ? `共 ${report.words} 字` : "";
  $("report").hidden = false;
  drawTimeline(report.timeline);
  notice(report.audio_complete ? "" : "有部分聲音沒有傳到板子，分數可能不準。請改用較穩定的網路。");
  $("report").scrollIntoView({ behavior: "smooth" });
});

function drawTimeline(timeline) {
  const view = $("timeline");
  const g = view.getContext("2d");
  g.clearRect(0, 0, view.width, view.height);
  if (!timeline.length) return;
  const step = view.width / timeline.length;
  const width = Math.max(1, step - (step > 4 ? 2 : 0));
  timeline.forEach(({ volume, gaze }, i) => {
    g.fillStyle = "#00797f";
    const height = Math.min(1, (volume ?? 0) / 45) * 145;
    g.fillRect(i * step, 150 - height, width, height);
    if (gaze === null) return;
    g.fillStyle = gaze >= 0.5 ? "#1d8a4e" : "#d5dedf";
    g.fillRect(i * step, 162, width, 14);
  });
}

function showTranscript(text, fillers) {
  const parts = [];
  let end = 0;
  for (const [from, to] of fillers) {
    const mark = document.createElement("mark");
    mark.textContent = text.slice(from, to);
    parts.push(text.slice(end, from), mark);
    end = to;
  }
  parts.push(text.slice(end) || (parts.length ? "" : "沒有辨識到內容"));
  $("full-transcript").replaceChildren(...parts);
  $("filler-key").hidden = !fillers.length;
}

// --- 歷次成績 ---------------------------------------------------------------

const ITEM_NAMES = { gaze: "看觀眾", rate: "語速", volume: "音量", pause: "停頓", filler: "贅詞", time: "時間控制" };
const CHART_RECORDS = 20; // 折線圖只畫最近幾次，表格列出全部
let records = [];

const when = (seconds) =>
  new Date(seconds * 1000).toLocaleString("zh-TW", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });

socket.on("history", (list) => {
  records = list;
  $("history").hidden = !records.length;
  if (!records.length) return;

  const first = records[0].total;
  const last = records.at(-1).total;
  const best = Math.max(...records.map((r) => r.total));
  $("history-summary").textContent =
    records.length === 1 ? "再練習一次就能比較" : `共 ${records.length} 次，最高 ${best} 分，比第一次 ${signed(last - first)} 分`;

  const cell = (tag, text) => {
    const element = document.createElement(tag);
    element.textContent = text;
    return element;
  };
  $("history-names").replaceChildren(...["時間", "長度", "總分", ...Object.values(ITEM_NAMES)].map((name) => cell("th", name)));
  $("history-rows").replaceChildren(...records.map((record) => {
    const row = document.createElement("tr");
    const scores = Object.keys(ITEM_NAMES).map((key) => record.items[key] ?? "不計分");
    row.append(...[when(record.time), clock(record.duration), record.total, ...scores].map((text) => cell("td", text)));
    return row;
  }).reverse());
  drawTrend();
});

$("clear-history").onclick = () => {
  if (confirm("要刪除板子上的所有成績紀錄嗎？刪除後無法復原。")) socket.emit("clear_history", {});
};

window.addEventListener("resize", drawTrend);

function drawTrend() {
  if (!records.length) return;
  const svg = $("trend");
  const make = (tag, attributes, text = "") => {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    element.textContent = text;
    return element;
  };
  const shown = records.slice(-CHART_RECORDS);
  const offset = records.length - shown.length;
  const [width, height, left, right, top, bottom] = [svg.clientWidth, 220, 36, 44, 16, 28];
  const x = (i) => (shown.length === 1 ? (left + width - right) / 2 : left + 12 + (i * (width - left - right - 24)) / (shown.length - 1));
  const y = (score) => height - bottom - (score / 100) * (height - top - bottom);

  const parts = [0, 50, 100].flatMap((score) => [
    make("line", { class: "grid", x1: left, x2: width - right, y1: y(score), y2: y(score) }),
    make("text", { x: left - 8, y: y(score) + 4, "text-anchor": "end" }, score),
  ]);
  parts.push(make("polyline", { class: "line", points: shown.map((r, i) => `${x(i)},${y(r.total)}`).join(" ") }));
  const every = Math.ceil((shown.length * 48) / width);
  shown.forEach((record, i) => {
    if ((shown.length - 1 - i) % every === 0) {
      parts.push(make("text", { x: x(i), y: height - 6, "text-anchor": "middle" }, `第${offset + i + 1}次`));
    }
    const label = `第 ${offset + i + 1} 次，${when(record.time)}，${record.total} 分`;
    const point = make("g", { tabindex: 0, role: "img", "aria-label": label });
    point.append(make("circle", { class: "hit", cx: x(i), cy: y(record.total), r: 16 }), make("circle", { class: "dot", cx: x(i), cy: y(record.total), r: 5 }));
    const show = () => {
      $("tip").textContent = label;
      $("tip").hidden = false;
      const half = $("tip").offsetWidth / 2;
      $("tip").style.left = `${Math.min(width - half, Math.max(half, x(i)))}px`;
      $("tip").style.top = `${Math.max(48, y(record.total))}px`;
    };
    const hide = () => ($("tip").hidden = true);
    point.addEventListener("pointerenter", show);
    point.addEventListener("focus", show);
    point.addEventListener("pointerleave", hide);
    point.addEventListener("blur", hide);
    parts.push(point);
  });
  const latest = shown.at(-1).total;
  parts.push(make("text", { class: "latest", x: x(shown.length - 1) + 12, y: y(latest) + 6 }, latest));
  svg.replaceChildren(...parts);
}
