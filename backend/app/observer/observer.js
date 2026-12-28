"use strict";

(() => {
  const cadence = 2000;
  const duration = 30 * 60 * 1000;
  const byId = id => document.getElementById(id);
  const code = byId("code");
  const slider = byId("history");
  const status = byId("status");
  const markets = {btc: "BTC / USDT", eth: "ETH / USDT", aud: "USDT / AUD"};
  const sources = {
    binance_spot: "Binance", kraken_spot: "Kraken", okx_spot: "OKX",
    btc_markets: "BTC Markets", independent_reserve: "Independent Reserve", coinjar: "CoinJar"
  };
  const reasons = {
    fresh: "Fresh", last_trade: "Last trade", quote_midpoint: "Quote midpoint",
    stale: "Expired", disagreement: "Sources disagree", recovery: "Recovering",
    unavailable: "Unavailable", missing: "Missing"
  };
  const clock = new Intl.DateTimeFormat("en-AU", {
    timeZone: "Australia/Brisbane", hourCycle: "h23", hour: "2-digit", minute: "2-digit", second: "2-digit"
  });
  const price = new Intl.NumberFormat("en-AU", {minimumFractionDigits: 2, maximumFractionDigits: 8});
  const estimate = new Intl.NumberFormat("en-AU", {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const cards = {};
  let session = null;
  let snapshot = null;
  let selection = null;

  const time = ms => clock.format(ms);
  const money = n => price.format(Number(n));
  const seconds = ms => (ms / 1000).toFixed(1) + " s";
  const stamp = () => ({wall: Date.now(), tick: performance.now()});
  // Include request latency, sleep and background-tab pauses when testing expiry.
  const since = t => Math.max(Date.now() - t.wall, performance.now() - t.tick);
  const positive = n => typeof n === "string" && /^\d+(?:\.\d+)?$/.test(n) &&
    Number.isFinite(Number(n)) && Number(n) > 0;

  function validate(ok) {
    if (!ok) throw new Error("Invalid observation");
  }

  function reading(quote, key, at) {
    if (quote.value === null) {
      return {value: null, reason: ["stale", "unavailable", "recovery", "disagreement"].includes(quote.reason)
        ? quote.reason : "missing"};
    }
    const allowed = key === "aud" ? ["last_trade", "quote_midpoint"] : ["fresh"];
    validate(allowed.includes(quote.reason) && positive(quote.value) &&
      Object.hasOwn(sources, quote.source) && [quote.event_ms, quote.received_ms, quote.valid_until_ms].every(Number.isSafeInteger) &&
      quote.event_ms <= at && quote.received_ms <= at && at <= quote.valid_until_ms);
    return quote;
  }

  function parse(data, requested) {
    const {start_ms: start, now_ms: now, end_ms: end, frames, status: state} = data;
    validate([start, now, end].every(Number.isSafeInteger) && start >= 0 && start <= now && end === start + duration &&
      ["running", "complete", "stopped", "failed"].includes(state) &&
      Array.isArray(frames) && frames.length <= duration / cadence);
    if (snapshot) validate(start === snapshot.start && now >= snapshot.now);
    // Leave skipped intervals empty. The in-progress slot need not have arrived yet.
    const slots = Array(state === "complete" ? duration / cadence :
      Math.floor((Math.min(now, end) - start) / cadence));
    let previous = -1;
    for (const frame of frames) {
      const {slot, at_ms: at} = frame;
      validate(Number.isSafeInteger(at) && at <= now && at < end && slot > previous &&
        slot === Math.floor((at - start) / cadence));
      slots[slot] = {at};
      for (const key in markets) slots[slot][key] = reading(frame[key], key, at);
      previous = slot;
    }
    const anchor = snapshot?.anchor ?? {now, requested};
    return {start, end, now, state, slots, requested, anchor};
  }

  function message(text, ok = false) {
    if (status.textContent !== text) status.textContent = text;
    status.classList.toggle("ok", ok);
  }

  function showLatest() {
    if (!snapshot) return;
    const {state, start, end, now, slots, requested, anchor} = snapshot;
    const elapsed = since(requested);
    // A repeated response must not make an expired observation fresh again.
    const current = Math.max(now + elapsed, anchor.now + since(anchor.requested));
    const running = state === "running";
    if (running && (elapsed > 4000 || current > end + 4000)) {
      disconnect();
      return;
    }
    const left = Math.max(0, Math.ceil((end - current) / 1000));
    byId("left").textContent = running ? [Math.floor(left / 60), left % 60]
      .map(n => String(n).padStart(2, "0")).join(":") : "Ended";
    byId("elapsed").value = (Math.min(running ? current : now, end) - start) / 1000;
    const frame = slots.at(-1);
    const timely = frame && current - frame.at <= 4000;
    const open = running && current < end;
    const available = q => open && timely && q.value !== null && current < q.valid_until_ms;
    let count = 0;
    for (const key in cards) {
      const card = cards[key];
      const q = frame?.[key];
      const fresh = available(q);
      if (fresh) count++;
      card.state.textContent = !open ? "Ended" : !q ? "Waiting" : !timely ? "Delayed" :
        fresh || q.value === null ? reasons[q.reason] : "Expired";
      card.state.classList.toggle("ok", Boolean(fresh));
      card.price.textContent = fresh ? money(q.value) : "—";
      card.source.textContent = fresh ? sources[q.source] : "No current price";
      const last = fresh ? null : slots.findLast(row => row?.[key].value != null);
      card.age.textContent = fresh ? "Event age " + seconds(current - q.event_ms) +
        " · Received " + seconds(current - q.received_ms) + " ago" :
        last ? "Last valid sample " + time(last.at) + " AEST" : "No valid sample yet";
      if (key === "aud") {
        card.estimate.textContent = "Australian dollars per USDT";
      } else {
        card.estimate.textContent = fresh && available(frame.aud) && positive(q.indicative_aud)
          ? "≈ AUD " + estimate.format(q.indicative_aud) : "AUD estimate unavailable";
      }
    }
    if (!running) message("Session " + state + ". History only. Check the terminal for verification.");
    else if (!open) message("Time is up. Waiting for final coverage.");
    else if (!slots.length) message("Waiting for the first readings.");
    else if (!timely) message("No recent frame. Current prices withheld.");
    else message(count + " of 3 current · Sampled " + time(frame.at) + " AEST", count === 3);
  }

  function chart(card, slots, key) {
    const canvas = card.canvas;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    const scale = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);
    const series = getComputedStyle(canvas).getPropertyValue("--series");
    const values = slots.map(row => row[key].value === null ? null : Number(row[key].value));
    const valid = values.filter(n => n !== null);
    const x = i => 4 + i * (w - 8) / Math.max(1, slots.length - 1);
    ctx.fillStyle = "#aab8cb";
    ctx.font = "12px Segoe UI, sans-serif";
    if (!valid.length) {
      ctx.textAlign = "center";
      ctx.fillText("No readings", w / 2, h / 2);
      return;
    }
    const low = Math.min(...valid);
    const high = Math.max(...valid);
    const y = n => high === low ? h / 2 : 22 + (high - n) / (high - low) * (h - 44);
    ctx.fillText(money(high), 0, 12);
    if (high !== low) ctx.fillText(money(low), 0, h - 2);
    for (const line of [22, h / 2, h - 22]) {
      ctx.fillStyle = "#2a3a50";
      ctx.fillRect(0, line, w, 1);
    }
    ctx.strokeStyle = series;
    ctx.fillStyle = series;
    ctx.lineWidth = 2;
    ctx.beginPath();
    values.forEach((n, i) => {
      if (n === null) return;
      if (values[i - 1] == null) ctx.moveTo(x(i), y(n));
      else ctx.lineTo(x(i), y(n));
      if (values[i - 1] == null && values[i + 1] == null) ctx.fillRect(x(i) - 2, y(n) - 2, 4, 4);
    });
    ctx.stroke();
    // At 900 slots, a single missing observation can be narrower than a pixel.
    for (let i = 0; i < slots.length; i++) {
      if (values[i] == null) ctx.clearRect(Math.floor(x(i)) - 1, 17, 2, h - 34);
    }
    if (selection !== null) {
      ctx.fillStyle = "#aab8cb";
      ctx.fillRect(x(selection), 18, 1, h - 36);
      ctx.fillStyle = series;
    }
    const i = selection ?? slots.length - 1;
    if (values[i] != null) {
      ctx.beginPath();
      ctx.arc(x(i), y(values[i]), 4, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function inspect(index) {
    const slots = snapshot?.slots ?? [];
    const last = slots.length - 1;
    selection = index !== null && index >= 0 && index <= last ? index : null;
    slider.disabled = !slots.length;
    slider.max = Math.max(0, last);
    slider.value = selection ?? slider.max;
    byId("latest").disabled = selection === null;
    const label = i => time(slots[i]?.at ?? snapshot.start + i * cadence);
    const caption = selection === null ? "Latest" : label(selection) + " AEST";
    byId("time").textContent = caption;
    slider.setAttribute("aria-valuetext", caption);
    for (const key in cards) {
      const card = cards[key];
      const q = slots[selection]?.[key];
      card.reading.hidden = selection === null;
      card.reading.textContent = selection === null ? "" : caption + " · " +
        (q?.value ? money(q.value) + " " + card.unit.textContent + " · " + sources[q.source] :
          "Gap · " + reasons[q?.reason ?? "missing"]);
      chart(card, slots, key);
    }
  }

  function summary() {
    const slots = snapshot?.slots ?? [];
    byId("start").textContent = snapshot ? time(snapshot.start) + " AEST" : "—";
    byId("end").textContent = snapshot ? time(snapshot.end) + " AEST" : "—";
    for (const key in cards) {
      const card = cards[key];
      const good = slots.filter(row => row[key].value !== null).length;
      const gaps = slots.length - good;
      card.first.textContent = slots.length ? time(snapshot.start) : "";
      card.last.textContent = slots.length ? time(snapshot.start + (slots.length - 1) * cadence) : "";
      card.coverage.textContent = snapshot ? good + " / " + slots.length + " covered" : "Coverage unavailable";
      card.gaps.textContent = snapshot ? gaps + (gaps === 1 ? " gap" : " gaps") : "";
    }
    inspect(selection);
  }

  function unavailable(text) {
    snapshot = null;
    message(text);
    for (const card of Object.values(cards)) {
      card.state.textContent = "Unavailable";
      card.state.classList.remove("ok");
      card.price.textContent = "—";
      card.estimate.textContent = card.source.textContent = card.age.textContent = "";
    }
    byId("left").textContent = "—";
    byId("elapsed").value = 0;
    summary();
  }

  function forget() {
    if (!session) return;
    clearTimeout(session.poll);
    clearInterval(session.tick);
    session.request?.abort();
    session.token = "";
    session = null;
  }

  function lock(error = "") {
    forget();
    byId("dashboard").hidden = byId("lock").hidden = true;
    byId("access").hidden = false;
    code.value = "";
    byId("error").textContent = error;
    unavailable("");
  }

  function disconnect() {
    lock("Connection lost. Check that the same session is running in the terminal before you re-enter the code.");
  }

  async function poll(active) {
    if (session !== active || active.request) return;
    if (snapshot && since(snapshot.requested) > 4000) {
      disconnect();
      return;
    }
    const request = new AbortController();
    active.request = request;
    const timeout = setTimeout(() => request.abort(), 3500);
    const requested = stamp();
    try {
      const response = await fetch("/api/observation", {
        headers: {Authorization: "Bearer " + active.token}, signal: request.signal,
        credentials: "omit", mode: "same-origin", cache: "no-store", redirect: "error", referrerPolicy: "no-referrer"
      });
      if (active !== session) return;
      if (response.status === 401 || response.status === 403) {
        lock("Access denied. Check the session code in the terminal.");
        return;
      }
      validate(response.ok);
      const data = await response.json();
      if (active !== session) return;
      snapshot = parse(data, requested);
      summary();
      showLatest();
      if (snapshot && snapshot.state !== "running") forget();
      else if (snapshot && active === session) {
        // Align the next poll just after the local sampling boundary.
        const delay = cadence - ((snapshot.now - snapshot.start) % cadence) + 80;
        active.poll = setTimeout(() => poll(active), delay);
      }
    } catch {
      if (session === active) disconnect();
    } finally {
      clearTimeout(timeout);
      active.request = null;
    }
  }

  function connect() {
    if (session) return;
    const token = code.value.trim();
    code.value = "";
    if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
      byId("error").textContent = "Paste the 43-character code from the terminal.";
      code.focus();
      return;
    }
    byId("error").textContent = "";
    byId("access").hidden = true;
    byId("dashboard").hidden = byId("lock").hidden = false;
    unavailable("Connecting to the local session…");
    const active = {token};
    session = active;
    active.tick = setInterval(showLatest, 250);
    poll(active);
  }

  for (const [key, name] of Object.entries(markets)) {
    const article = byId(key);
    article.append(byId("market").content.cloneNode(true));
    article.querySelector("h2").textContent = name;
    const card = {canvas: article.querySelector("canvas")};
    for (const node of article.querySelectorAll("[class]")) card[node.className] = node;
    cards[key] = card;
    card.unit.textContent = key === "aud" ? "AUD" : "USDT";
    function point(event) {
      if (!snapshot?.slots.length) return;
      const box = card.canvas.getBoundingClientRect();
      const ratio = Math.min(1, Math.max(0, (event.clientX - box.left - 4) / (box.width - 8)));
      const index = Math.round(ratio * (snapshot.slots.length - 1));
      if (index !== selection) inspect(index);
    }
    card.canvas.addEventListener("pointermove", point);
    card.canvas.addEventListener("pointerdown", point);
  }
  byId("connect").addEventListener("click", connect);
  code.addEventListener("keydown", event => { if (event.key === "Enter") connect(); });
  byId("lock").addEventListener("click", () => { lock(); code.focus(); });
  slider.addEventListener("input", () => inspect(slider.valueAsNumber));
  byId("latest").addEventListener("click", () => inspect(null));
  window.addEventListener("pagehide", () => lock());
  window.addEventListener("resize", () => inspect(selection));
  document.addEventListener("visibilitychange", showLatest);
})();
