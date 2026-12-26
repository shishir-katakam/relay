let data,
  day,
  days = [],
  week = 0,
  turn = { start: 0, name: "" },
  moving = null,
  log = [],
  lang = "en",
  auto = false,
  sound = true,
  local = true;
let active = false,
  stopAudio = () => {},
  energy = 0,
  voiceGeneration = 0,
  speaking = false;
const messages = {
  en: ["When would you like to meet?", "Try “Tomorrow at 10 AM” or choose a time."],
  hi: ["आपको कौन सा समय ठीक लगेगा?", "समय चुनें या बोलें"],
  te: ["మీకు ఏ సమయం కావాలి?", "సమయం ఎంచుకోండి లేదా మాట్లాడండి"],
};
const locales = { en: "en-IN", hi: "hi-IN", te: "te-IN" };
const formats = new Map();
function fmt(t, opts) {
  const k = data.zone + JSON.stringify(opts);
  if (!formats.has(k))
    formats.set(k, new Intl.DateTimeFormat("en-US", { ...opts, timeZone: data.zone }));
  return formats.get(k).format(t * 1000);
}
const hh = (t) => fmt(t, { hour: "numeric", minute: "2-digit" }).replace(/\s/g, " ");
const key = (t) => fmt(t, { year: "numeric", month: "2-digit", day: "2-digit" });
const dateLabel = (t) => fmt(t, { month: "short", day: "numeric", weekday: "short" });
let turnVersion = 0;
let cache = new Map(),
  slotsByDay = new Map();
function localDay(t) {
  if (!cache.has(t)) cache.set(t, key(t));
  return cache.get(t);
}
function available(t = day) {
  return slotsByDay.get(localDay(t)) || [];
}
function apply(d, select) {
  if (data !== d) {
    data = d;
    days = d.days;
    cache.clear();
    slotsByDay.clear();
    for (const t of d.slots) {
      const k = localDay(t);
      if (!slotsByDay.has(k)) slotsByDay.set(k, []);
      slotsByDay.get(k).push(t);
    }
    renderAgenda();
  }
  const wanted = select || day;
  day =
    days.find((t) => wanted && localDay(t) === localDay(wanted) && available(t).length) ||
    days.find((t) => available(t).length) ||
    days[0];
  week = days.indexOf(day) >= 7 ? 1 : 0;
  if (!turn.start && !moving && lang === "en") {
    messages.en[1] = d.slots.length
      ? "Try “First available” or choose a time."
      : "No openings in the next two weeks.";
    $("example").textContent = messages.en[1].replace(" below", "");
  }
  $("date").textContent = fmt(days[0], { weekday: "long", month: "long", day: "numeric" });
  $("zone").textContent =
    d.zone.replaceAll("_", " ") +
    " · " +
    fmt(days[0], { timeZoneName: "shortOffset" }).split(", ").pop();
  render();
}
function render() {
  const visible = days.slice(week * 7, week * 7 + 7);
  const month = (v) => fmt(v, { month: "short" });
  $("month").textContent =
    month(visible[0]) === month(visible[6])
      ? fmt(visible[0], { month: "long", year: "numeric" })
      : month(visible[0]) + " – " + fmt(visible[6], { month: "short", year: "numeric" });
  $("back").disabled = !week;
  $("forward").disabled = !!week;
  $("days").innerHTML = visible
    .map(
      (t, i) =>
        `<button data-day="${t}" title="${dateLabel(t)}" aria-pressed="${t === day}" class="${t === day ? "active" : ""}" ${available(t).length ? "" : "disabled"}><span>${fmt(t, { weekday: "short" })}</span>${fmt(t, { day: "numeric" })}</button>`,
    )
    .join("");
  $("times").innerHTML =
    available()
      .map(
        (t) =>
          `<button data-pick="${t}" class="${turn.start === t ? "active" : ""}">${hh(t)}</button>`,
      )
      .join("") || "<small>No openings</small>";
}
function renderAgenda() {
  const query = $("search").value.trim().toLowerCase();
  const people = (list) =>
    list
      .map(
        (b, i) =>
          `<div class="row person"><span class="avatar">${esc(
            b.guest
              .split(" ")
              .slice(0, 2)
              .map((s) => s[0])
              .join("")
              .toUpperCase(),
          )}</span><div class="grow"><strong>${esc(b.guest)}</strong><small>${dateLabel(b.start)} · ${esc(b.channel)}</small></div><time>${hh(b.start)}</time><button class="iconbtn" data-booking="${b.id}" aria-label="Manage ${esc(b.guest)}">${ic("ellipsis")}</button></div>`,
      )
      .join("") || '<p style="padding:24px 0">No matching appointments.</p>';
  $("next").innerHTML = people(data.bookings.slice(0, 3));
  $("schedule").innerHTML = people(
    !query
      ? data.bookings
      : data.bookings.filter((b) =>
          (b.guest + " " + dateLabel(b.start)).toLowerCase().includes(query),
        ),
  );
}
function tab(desk) {
  $("workspace").hidden = !desk;
  $("calendar").hidden = desk;
  $("desk").classList.toggle("active", desk);
  $("agenda").classList.toggle("active", !desk);
  $("headline").textContent = desk ? "Voice desk" : "Schedule";
  if (!desk) {
    turnVersion++;
    quiet();
  }
}
function interrupt() {
  voiceGeneration++;
  speaking = false;
  window.speechSynthesis?.cancel();
}
function quiet() {
  interrupt();
  stopAudio(true);
}
function say(msg, read = true, listen = false) {
  $("reply").textContent = msg;
  $("reply")
    .getAnimations()
    .forEach((a) => a.cancel());
  if (!motion.matches)
    $("reply").animate(
      [
        { opacity: 0.2, transform: "translateY(6px)" },
        { opacity: 1, transform: "none" },
      ],
      { duration: 280 },
    );
  log.push(["Relay", msg]);
  interrupt();
  const gen = voiceGeneration;
  const end = () => {
    if (gen !== voiceGeneration) return;
    speaking = false;
    if (auto && listen && !dialog.open && !document.hidden)
      setTimeout(() => {
        if (gen === voiceGeneration) listenNow();
      }, 280);
  };
  if (read && sound && window.speechSynthesis) {
    const u = new SpeechSynthesisUtterance(msg);
    u.lang = locales[lang];
    u.onend = end;
    u.onerror = () => {
      if (gen === voiceGeneration) speaking = false;
    };
    speaking = true;
    speechSynthesis.speak(u);
  } else end();
}
function clearTurn(greet = true) {
  turnVersion++;
  quiet();
  $("answer").value = "";
  turn = { start: 0, name: "" };
  moving = null;
  if (greet) {
    $("example").textContent = messages[lang][1];
    say(messages[lang][0], false);
  }
  render();
}
function choose(t) {
  turnVersion++;
  quiet();
  if (innerWidth <= 800)
    document
      .querySelector(".stage")
      .scrollIntoView({ behavior: motion.matches ? "instant" : "smooth" });
  if (moving) {
    turn = { start: t, name: moving.guest, stage: "check" };
    log.push(["You", hh(t)]);
    review("Move " + moving.guest + " to " + dateLabel(t) + " at " + hh(t) + "?");
    render();
    return;
  }
  if (turn.name && turn.stage === "check") {
    turn = { ...turn, start: t };
    log.push(["You", dateLabel(t) + " " + hh(t)]);
    review(dateLabel(t) + " · " + hh(t) + " · " + turn.name + ". " + confirmPrompt());
    render();
    return;
  }
  turn = { start: t, name: "", stage: "name" };
  log.push(["You", dateLabel(t) + " " + hh(t)]);
  $("example").textContent = "Say your name or type a reply.";
  say(
    hh(t) +
      ". " +
      { en: "Who should I book it for?", hi: "किस नाम से बुक करूँ?", te: "ఎవరి పేరుతో బుక్ చేయాలి?" }[lang],
  );
  render();
}
function confirmPrompt() {
  return {
    en: "Say yes to confirm, or restart.",
    hi: "पुष्टि के लिए हाँ कहें या फिर से शुरू करें।",
    te: "నిర్ధారించడానికి అవును చెప్పండి లేదా మళ్లీ ప్రారంభించండి.",
  }[lang];
}
function editDraft() {
  if (working || !turn.start) return;
  quiet();
  const version = ++turnVersion;
  const options = data.slots
    .map(
      (t) =>
        '<option value="' +
        t +
        '" ' +
        (t === turn.start ? "selected" : "") +
        ">" +
        esc(dateLabel(t) + " · " + hh(t)) +
        "</option>",
    )
    .join("");
  modal(
    "Edit appointment",
    '<label>Guest name<input id="draftGuest" maxlength="64" autocomplete="off" ' +
      (moving ? "readonly" : "") +
      "></label>" +
      "<label>Time · " +
      esc(data.zone) +
      '<select id="draftTime">' +
      options +
      "</select></label>" +
      "<p>Review these details and confirm separately to save.</p>" +
      btn("reviewDraft", "Review changes", "check", "primary"),
  );
  $("draftGuest").value = turn.name;
  $("reviewDraft").onclick = () =>
    task(async () => {
      const control = $("reviewDraft");
      const start = Number($("draftTime").value),
        name = $("draftGuest").value.trim();
      if (!name) return note("Enter a guest name.");
      const out = await api("turn", { start, text: "My name is " + name, language: lang });
      if (version !== turnVersion || !dialog.open || !control.isConnected) return;
      if (out.stage !== "check") return note("Check the guest name and time.");
      dialog.close();
      turn = out;
      apply(data, start);
      log.push(["You", name + " · " + dateLabel(start) + " · " + hh(start)]);
      review(out.message);
    }, $("reviewDraft"));
}
function review(msg, voice = false) {
  $("example").innerHTML =
    btn("confirm", "Confirm", "check", "") +
    btn("editDraft", "Edit", "", "") +
    btn("retryTime", "Start over", "", "");
  $("editDraft").onclick = editDraft;
  $("confirm").onclick = () => answer("yes");
  $("retryTime").onclick = () => clearTurn();
  say(msg, true, voice);
}
function answer(text, voice = false) {
  if (!text.trim() || working) return;
  if (moving && !turn.start) {
    note("Select a new time on the calendar first.");
    return;
  }
  quiet();
  $("answer").value = "";
  log.push(["You", text]);
  const version = ++turnVersion,
    replacing = moving;
  task(async () => {
    try {
      const out = await api("turn", {
        start: turn.start,
        name: turn.name,
        ref: replacing?.id || "",
        text,
        language: lang,
        choices: available(),
      });
      if (version !== turnVersion) return;
      if (out.stage === "ready") {
        const d = await api(replacing ? "move" : "book", {
          start: out.start,
          name: out.name,
          ref: replacing?.id || "",
          revision: replacing?.revision || "",
        });
        apply(d);
        if (version !== turnVersion) {
          note("Appointment saved. Check Schedule for details.");
          return;
        }
        clearTurn(false);
        $("example").innerHTML = btn(
          "detail",
          dateLabel(out.start) + " · " + hh(out.start),
          "calendar-check",
          "",
        );
        $("detail").onclick = () => manage(d.bookings.find((b) => b.id === d.saved));
        say(out.message);
        return;
      }
      turn = out;
      if (out.start) apply(data, out.start);
      else render();
      if (out.stage === "check") {
        review(out.message, voice);
        return;
      }
      if (out.stage === "pick" || out.stage === "full") moving = null;
      $("example").textContent =
        out.stage === "name" ? "Say your name or type a reply." : messages[lang][1];
      say(out.message, true, voice && out.stage !== "full");
    } catch (e) {
      if (e.status === 409) {
        apply(await api("list"));
        clearTurn();
      }
      throw e;
    }
  });
}
function manage(b) {
  quiet();
  if (!b) return note("Refresh the desk first.");
  modal(
    b.guest,
    `<p>${dateLabel(b.start)} · ${hh(b.start)} · 30 minutes</p>${btn("ics", "Add to calendar", "calendar-plus")}${btn("move", "Reschedule", "calendar-clock")}${btn("cancel", "Cancel appointment", "trash-2", "danger")}`,
  );
  $("ics").onclick = () => {
    const iso = (t) => new Date(t * 1000).toISOString().replace(/[-:]/g, "").split(".")[0] + "Z";
    download(
      "appointment.ics",
      [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Relay//Bookings//EN",
        "BEGIN:VEVENT",
        "UID:" + b.id + "@relay.local",
        "DTSTAMP:" + iso(Date.now() / 1000),
        "DTSTART:" + iso(b.start),
        "DTEND:" + iso(b.start + 1800),
        "SUMMARY:Meeting with " + b.guest,
        "END:VEVENT",
        "END:VCALENDAR",
        "",
      ].join("\r\n"),
      "text/calendar",
    );
  };
  $("move").onclick = () => {
    dialog.close();
    tab(true);
    clearTurn(false);
    moving = b;
    $("example").textContent = "Select a new time on the calendar.";
    say("Reschedule " + b.guest, false);
  };
  $("cancel").onclick = () => {
    modal(
      "Cancel appointment?",
      `<p>${esc(b.guest)} · ${dateLabel(b.start)} · ${hh(b.start)}</p>${btn("erase", "Confirm cancellation", "trash-2", "primary")}`,
    );
    $("erase").onclick = () =>
      task(async () => {
        apply(await api("cancel", { ref: b.id, revision: b.revision }));
        clearTurn();
        dialog.close();
        note("Appointment cancelled");
      });
  };
}
function state(on) {
  active = on;
  $("mic").classList.toggle("hot", on);
  $("mic").innerHTML = ic(on ? "square" : "mic");
  $("mic").title = on ? "Stop listening" : "Start listening";
  $("mic").setAttribute("aria-label", $("mic").title);
  $("miclabel").textContent = on ? "Tap to stop" : "Tap to speak";
  $("state").textContent = on ? "Listening" : "Ready";
  if (on) {
    $("composer").hidden = true;
    $("miclabel").hidden = false;
  }
  if (!on) energy = 0;
}
function typeMode() {
  quiet();
  $("composer").hidden = false;
  $("miclabel").hidden = true;
  $("answer").focus();
}
async function listenNow() {
  if (active || working || dialog.open || document.hidden || $("workspace").hidden) return;
  interrupt();
  state(true);
  let ended = false,
    socket,
    stream,
    ctx,
    recognizer,
    timer;
  const finish = (text = "", error = "") => {
    if (ended) return;
    ended = true;
    clearTimeout(timer);
    stopAudio = () => {};
    stream?.getTracks().forEach((t) => t.stop());
    ctx?.close();
    socket?.close();
    recognizer?.abort();
    state(false);
    if (error) {
      typeMode();
      note(error);
    }
    if (text) answer(text, true);
  };
  stopAudio = () => finish();
  timer = setTimeout(() => finish("", "No speech detected. Please retry."), 30000);
  try {
    if (lang !== "en" || !local) {
      const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!Rec) return finish("", "Browser speech is unavailable. Type or choose Local English.");
      recognizer = new Rec();
      recognizer.lang = locales[lang];
      recognizer.interimResults = true;
      recognizer.onresult = (e) => {
        if (ended) return;
        const item = e.results[e.resultIndex];
        if (item.isFinal) finish(item[0].transcript);
        else $("miclabel").textContent = item[0].transcript;
      };
      recognizer.onerror = () => finish("", "Speech service unavailable. Type your reply.");
      recognizer.onend = () => finish();
      recognizer.start();
      return;
    }
    ctx = new AudioContext({ sampleRate: 16000 });
    await ctx.resume();
    await ctx.audioWorklet.addModule("/static/pcm.js");
    if (ended) return;
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
    });
    if (ended) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    socket = new WebSocket(
      (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/listen",
    );
    socket.onmessage = (e) => {
      if (ended) return;
      const obj = JSON.parse(e.data);
      if ("final" in obj) finish(obj.final, obj.final ? "" : "No clear speech. Try again.");
      else $("miclabel").textContent = obj.partial || "Listening…";
    };
    socket.onerror = () => finish("", "Speech connection failed. Please retry.");
    socket.onclose = () => finish("", "Voice session ended.");
    socket.onopen = () => {
      if (ended) return;
      const source = ctx.createMediaStreamSource(stream),
        node = new AudioWorkletNode(ctx, "pcm");
      node.port.onmessage = (e) => {
        if (!ended && socket.readyState === 1) {
          socket.send(e.data.pcm);
          energy = e.data.power;
        }
      };
      source.connect(node);
      node.connect(ctx.destination);
      stopAudio = (abort = false) => {
        if (abort) return finish();
        if (socket.readyState === 1) socket.send(new ArrayBuffer(0));
        stream.getTracks().forEach((t) => t.stop());
        stopAudio = () => finish();
      };
    };
  } catch {
    finish("", "Check microphone permission and use HTTPS or localhost.");
  }
}
function settings() {
  quiet();
  modal(
    "Voice settings",
    `<section class="mic-test" aria-label="Microphone check">
<div class="between"><strong>Input level</strong><button id="testMic" class="outline">Test microphone</button></div>
<progress id="micLevel" max="1" value="0" aria-label="Microphone level"></progress>
<p id="micResult" role="status">Speak for four seconds, then play it back. Audio stays in this tab and clears when you close settings.</p>
<div class="row"><button id="micPlayback" hidden>Play back</button><button id="micReport" hidden>Save levels</button></div>
</section><label>Conversation language<select id="lang"><option value="en">English</option><option value="hi">हिन्दी · Hindi</option><option value="te">తెలుగు · Telugu</option></select></label><label>English recognition<select id="engine"><option value="local">Local server · Vosk</option><option value="browser">Browser speech service</option></select></label><label class="row"><input id="auto" type="checkbox" ${auto ? "checked" : ""}>Listen automatically after voice replies</label><p>Local English streams audio to this server. Browser recognition for Hindi, Telugu or English and spoken replies may send data to your device’s speech provider. A matching voice must be installed. Tap the mic to interrupt playback.</p>${btn("save", "Save settings", "", "primary")}`,
  );
  microphoneTest();
  $("lang").value = lang;
  $("engine").value = local ? "local" : "browser";
  $("save").onclick = () => {
    lang = $("lang").value;
    local = $("engine").value === "local";
    auto = $("auto").checked;
    dialog.close();
    clearTurn();
  };
}
function orb() {
  const cv = $("orb"),
    c = cv.getContext("2d");
  let w,
    h,
    t = 0,
    last = 0,
    amp = 0;
  const stars = Array.from({ length: 150 }, (_, i) => [
    0.5 + 0.5 * Math.sin(i * 42.7),
    ((i * 73) % 151) / 151,
    i % 5,
  ]);
  // Precompute the angular basis. Per-frame work only changes each ring's phase.
  const angles = Array.from({ length: 161 }, (_, k) => {
    const u = (k * Math.PI) / 80;
    return {
      x: Math.cos(u),
      y: Math.sin(u),
      c2: Math.cos(2 * u),
      s2: Math.sin(2 * u),
      c3: Math.cos(3 * u),
      s3: Math.sin(3 * u),
      c5: Math.cos(5 * u),
      s5: Math.sin(5 * u),
    };
  });
  // Cache the mountain silhouettes instead of generating terrain at microphone rate.
  const landscape = document.createElement("canvas");
  function horizon(scale) {
    landscape.width = cv.width;
    landscape.height = cv.height;
    const ctx = landscape.getContext("2d");
    ctx.scale(scale, scale);
    const sky = ctx.createRadialGradient(w * .35,h*.46,0,w*.35,h*.46,w*.59);
    sky.addColorStop(0, "#ffebd6cc"); sky.addColorStop(1, "#ffd5ab00");
    ctx.fillStyle=sky; ctx.fillRect(0,0,w,h);
    ["#aac4d4", "#739bb9", "#49759c", "#294d72", "#112e4e"].forEach((color,j)=>{
      ctx.beginPath(); ctx.moveTo(0,h);
      for (let x = 0; x <= w + 1; x++) {
        const z = x / w, u = j * 34.583 + z;
        let y = .41 + j*.038 + .038*Math.sin(u*5.1) + .014*Math.cos(u*13.1);
        for(let k=1;k<7;k++) y+=.012*Math.sin(u*17*2**k)/2**k;
        ctx.lineTo(x,h*y);
      }
      ctx.lineTo(w,h);ctx.closePath();ctx.fillStyle=color;ctx.fill();
    });
  }
  function draw(now) {
    if (document.hidden || $("workspace").hidden) return;
    if (now - last < 1000 / 64 && !motion.matches) return;
    if (!motion.matches) t += Math.min(now - last, 50) * 0.00052;
    last = now;
    const scale = Math.min(2, devicePixelRatio);
    if (w !== cv.clientWidth || h !== cv.clientHeight || cv.width !== Math.floor(cv.clientWidth * scale)) {
      w = cv.clientWidth;
      h = cv.clientHeight;
      cv.width = w * scale;
      cv.height = h * scale;
      c.setTransform(scale, 0, 0, scale, 0, 0);
      horizon(scale);
    }
    c.clearRect(0, 0, w, h);
    c.drawImage(landscape, 0, 0, w, h);
    amp +=
      (Math.min(1, active ? 0.16 + energy * 6 : speaking ? 0.38 + 0.24 * Math.cos(t * 16) : 0) -
        amp) *
      0.2;
    const room = document.querySelector(".speech").offsetTop - 60,
      y = 60 + room / 2,
      r = Math.max(1, Math.min(w * 0.276, room * 0.396)) * (1 + 0.06 * amp);
    c.save();
    c.translate(w / 2, y);
    c.globalCompositeOperation = "lighter";
    for (let [a, b, k] of stars) {
      c.fillStyle = "rgba(200,210,255," + (0.16 + 0.13 * Math.sin(k + t * 2)) + ")";
      c.fillRect((a - 0.5) * w, (b - 0.5) * h * 0.64, 1 + k * 0.15, 1 + k * 0.15);
    }
    const gradient = c.createLinearGradient(-r, -r, r, r);
    ["#a1dcff", "#63e0ff", "#c8ddff", "#ffe3c5", "#a2fcff"].forEach((s, i) =>
      gradient.addColorStop(i / 4, s),
    );
    c.strokeStyle = gradient;
    for (let j = 0; j < 26; j++) {
      c.globalAlpha = 0.055;
      c.lineWidth = 0.8;
      c.beginPath();
      for (let i = -w / 2; i <= w / 2; i += 3)
        c.lineTo(
          i,
          Math.sin(i * 0.017 + t + j * 0.076) * r * (0.14 + amp * 0.1) +
            j * 0.77 +
            Math.cos(i * 0.005 + j * 0.14 + t) * r * 0.17,
        );
      c.stroke();
    }
    const halo = c.createRadialGradient(0, 0, r * 0.3, 0, 0, r * 1.38);
    halo.addColorStop(0, "#4398ff1c");
    halo.addColorStop(0.66, "#22adff28");
    halo.addColorStop(1, "#0047ac00");
    c.globalAlpha = 1;
    c.fillStyle = halo;
    c.fillRect(-2 * r, -2 * r, 4 * r, 4 * r);
    c.globalCompositeOperation = "source-over";
    const water=c.createRadialGradient(-r*.25,-r*.45,r*.1,0,0,r*.93);
    water.addColorStop(0,"#1781d5cc"); water.addColorStop(.7,"#0954b9e6"); water.addColorStop(1,"#328df900");
    c.fillStyle=water;
    c.beginPath(); c.arc(0,0,r*.93,0,Math.PI*2); c.fill();
    c.globalCompositeOperation = "lighter";
    c.rotate(-0.45 + 0.17 * Math.cos(t));
    for (let j = 0; j <= 68; j++) {
      const f = j / 68,
        a = f * Math.PI * 2;
      c.globalAlpha = 0.14 + 0.13 * (0.5 + 0.5 * Math.sin(4 * a + t));
      c.lineWidth = 0.78;
      c.beginPath();
      const phase = 0.6 * Math.sin(a) - 2 * t,
        p = a + t,
        q = 2 * a + t;
      const x0 = Math.sin(p) * r * 0.103,
        y0 = Math.cos(a - t) * r * 0.158;
      const c2 = 0.13 * Math.cos(p),
        s2 = -0.13 * Math.sin(p),
        wave = 0.115 + amp * 0.09,
        s3 = wave * Math.cos(phase),
        c3 = wave * Math.sin(phase),
        s5 = 0.055 * Math.cos(q),
        c5 = 0.055 * Math.sin(q);
      for (let k = 0; k < angles.length; k++) {
        const u = angles[k];
        const radius =
          r * (0.78 + c2 * u.c2 + s2 * u.s2 + s3 * u.s3 + c3 * u.c3 + s5 * u.s5 + c5 * u.c5);
        c.lineTo(u.x * radius + x0, u.y * radius + y0);
      }
      c.closePath();
      c.stroke();
    }
    c.restore();
  }
  let inView = false,
    animation = 0;
  function frame(now) {
    animation = 0;
    if (!inView || document.hidden || $("workspace").hidden) return;
    draw(now);
    if (!motion.matches) animation = requestAnimationFrame(frame);
  }
  function restart() {
    cancelAnimationFrame(animation);
    last = 0;
    if (inView && !document.hidden) animation = requestAnimationFrame(frame);
  }
  new IntersectionObserver(([entry]) => {
    inView = entry.isIntersecting;
    restart();
  }).observe(cv);
  new ResizeObserver(restart).observe(cv);
  document.addEventListener("visibilitychange", restart);
  motion.addEventListener("change", restart);
}
async function init() {
  apply(await api("list"));
  orb();
  log.push(["Relay", messages.en[0]]);
  $("days").onclick = (e) => {
    const t = e.target.closest("[data-day]");
    if (t) {
      day = +t.dataset.day;
      render();
    }
  };
  function shift(by) {
    week += by;
    const w = days.slice(week * 7, week * 7 + 7);
    day = w.find((d) => available(d).length) || w[0];
    render();
  }
  $("back").onclick = () => shift(-1);
  $("forward").onclick = () => shift(1);
  $("times").onclick = (e) => {
    if (e.target.dataset.pick && !working) choose(+e.target.dataset.pick);
  };
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-booking]");
    if (b) manage(data.bookings.find((v) => v.id === b.dataset.booking));
  });
  $("desk").onclick = () => tab(true);
  $("all").onclick = $("agenda").onclick = () => tab(false);
  $("create").onclick = () => {
    clearTurn();
    tab(true);
  };
  $("search").oninput = renderAgenda;
  $("refresh").onclick = () =>
    task(async () => {
      apply(await api("list"));
      clearTurn();
      note("Desk refreshed");
    });
  $("transcript").onclick = () => {
    quiet();
    modal(
      "Conversation",
      '<div class="stack" id="translog">' +
        log.map(([a, s]) => "<div><strong>" + a + "</strong><p>" + esc(s) + "</p></div>").join("") +
        "</div>" +
        btn("wipe", "Clear transcript", "trash-2"),
    );
    $("wipe").onclick = () => {
      log = [];
      dialog.close();
    };
  };
  $("speaker").onclick = () => {
    sound = !sound;
    interrupt();
    $("speaker").innerHTML = ic(sound ? "volume-2" : "volume-x");
    note(sound ? "Spoken replies on" : "Spoken replies off");
  };
  $("prefs").onclick = settings;
  $("reset").onclick = () => clearTurn();
  $("keyboard").onclick = () => {
    if ($("composer").hidden) typeMode();
    else {
      $("composer").hidden = true;
      $("miclabel").hidden = false;
    }
  };
  $("mic").onclick = () => (active ? stopAudio() : listenNow());
  $("composer").onsubmit = (e) => {
    e.preventDefault();
    answer($("answer").value);
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) quiet();
  });
  $("account").addEventListener("click", quiet);
  dialog.addEventListener("beforetoggle", (e) => {
    if (e.newState === "open") quiet();
  });
}
boot();
