"use strict";

(() => {
  const byId = id => document.getElementById(id);
  const put = (id, value) => { byId(id).textContent = value; };
  function node(tag, text, cls) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  }
  const empty = "—";
  const human = text => text.replaceAll("_", " ");
  const stamp = () => ({wall:Date.now(), tick:performance.now()});
  const elapsed = t => Math.max(Date.now() - t.wall, performance.now() - t.tick);
  const zone = "Australia/Brisbane";
  const date = new Intl.DateTimeFormat("en-AU", {timeZone:zone, dateStyle:"medium"});
  const clock = new Intl.DateTimeFormat("en-AU", {
    timeZone:zone, hourCycle:"h23", hour:"2-digit", minute:"2-digit", second:"2-digit"
  });
  const time = at => clock.format(at);
  const sign = n => n > 0 ? "up" : n < 0 ? "down" : "";
  const pct = n => n == null ? empty : Number(n).toFixed(2) + "%";
  const bp = n => n == null ? empty : Number(n).toFixed(2) + " bp";
  const age = n => n == null ? empty : (n/1000).toFixed(1) + " s";
  function money(value, signed = false) {
    if (value == null) return empty;
    const n = Number(value), abs = Math.abs(n);
    const prefix = n < 0 ? "−" : signed && n > 0 ? "+" : "";
    if (abs > 0 && abs < 0.0001) return prefix + "<$0.0001";
    return prefix + "$" + abs.toFixed(4);
  }
  function change(el, value) {
    el.className = sign(value);
    el.textContent = money(value, true);
  }
  function require(ok) {
    if (!ok) throw new Error("Unverified account history");
  }
  const interval = 2000, expiry = 6000, capital = 50;
  const ids = ["cash","btc","eth","momentum","mean","reversal","logistic","ridge",
    "forest","ensemble","consensus","adaptive"];
  const symbols = ["BTCUSDT","ETHUSDT","USDTAUD"];
  const actions = ["hold","wait","request_buy","request_sell","gap","pending","refused","buy","sell","stopped"];
  const count = n => Number.isSafeInteger(n) && n >= 0;
  const decimal = n => typeof n === "string" && /^-?\d+(?:\.\d+)?$/.test(n) && Number.isFinite(Number(n));
  const optional = n => n === null || decimal(n);
  const matches = (x, y) => Math.abs(x - y) < 1e-8;
  const list = (xs, max) => Array.isArray(xs) && xs.length <= max;
  const sameSet = (xs, keys) => xs.length === keys.length && keys.every(k => xs.includes(k));

  const blank = byId("dashboard").cloneNode(true);
  let session = null;
  let snapshot = null;
  let selection = null;
  let accountId = "btc";
  let peerId = "cash";
  let tab = "trades";

  function checkAccount(a, data) {
    const s = a.summary;
    require(typeof a.name === "string" && typeof a.description === "string" &&
      list(a.points, 120) && list(a.trades, 40) && a.points.at(-1)?.slot === data.slot &&
      a.points.at(-1).at_ms === data.at_ms &&
      [s.net_aud,s.realised_aud,s.unrealised_aud,s.fees_aud,s.drawdown_pct,
        s.minute_aud,s.hour_aud,s.day_aud,s.week_aud,s.average_aud,s.profit_factor].every(optional) &&
      [s.closed,s.wins,s.losses,s.missing].every(count) && s.wins+s.losses <= s.closed && typeof s.pending === "boolean");
    let previous = -1;
    a.history = new Map();
    for (const p of a.points) {
      require(count(p.slot) && p.slot > previous && count(p.at_ms) && p.at_ms <= data.at_ms &&
        Math.floor((p.at_ms-data.start_ms)/interval) === p.slot &&
        [p.cash,p.reserved_aud,p.available_aud,p.qty,p.fees].every(n => decimal(n) && n >= 0) &&
        [p.equity,p.asset_aud,p.drawdown_pct].every(optional) && decimal(p.realised) &&
        matches(Number(p.cash), Number(p.available_aud) + Number(p.reserved_aud)) &&
        (p.equity == null || (p.asset_aud != null &&
          matches(Number(p.equity), Number(p.cash) + Number(p.asset_aud)))) &&
        (p.asset === null || p.asset === "BTCUSDT" || p.asset === "ETHUSDT") &&
        actions.includes(p.action) && typeof p.reason === "string" &&
        (p.stop === null || typeof p.stop === "string"));
      previous = p.slot;
      a.history.set(p.slot, p);
    }
    const latest = a.points.at(-1);
    require(matches(Number(s.realised_aud), Number(latest.realised)) &&
      matches(Number(s.fees_aud), Number(latest.fees)) &&
      (latest.equity === null ? s.net_aud === null && s.unrealised_aud === null :
        s.net_aud !== null && s.unrealised_aud !== null &&
        matches(Number(s.net_aud), Number(latest.equity) - capital) &&
        matches(Number(s.net_aud), Number(latest.realised) + Number(s.unrealised_aud))));
    for (const t of a.trades) {
      require(count(t.slot) && t.slot <= data.slot && count(t.at_ms) && t.at_ms <= data.at_ms &&
        Math.floor((t.at_ms-data.start_ms)/interval) === t.slot &&
        (t.side === "buy" || t.side === "sell") &&
        [t.qty,t.price_usdt,t.fees_aud,t.cash_change_aud].every(decimal) && optional(t.realised_aud));
    }
  }

  function parse(data, requested) {
    require(data.scope === "m13_forward_paper" && data.credit === 0 &&
      typeof data.run_id === "string" && /^[a-f0-9]{32}$/.test(data.run_id) &&
      ["running", "paused", "stopped"].includes(data.status) &&
      [data.start_ms,data.now_ms,data.at_ms,data.slot,data.samples,data.eligible].every(count) &&
      Math.floor((data.at_ms-data.start_ms)/interval) === data.slot &&
      data.start_ms <= data.at_ms && data.at_ms <= data.now_ms &&
      data.eligible <= data.samples && data.samples >= 1 && data.samples <= data.slot+1 &&
      Array.isArray(data.gap_reasons) && data.gap_reasons.every(s => typeof s === "string"));
    if (snapshot) {
      require(snapshot.run_id === data.run_id && snapshot.start_ms === data.start_ms &&
        snapshot.slot <= data.slot && snapshot.at_ms <= data.at_ms && snapshot.now_ms <= data.now_ms &&
        snapshot.samples <= data.samples && snapshot.eligible <= data.eligible);
    }
    require(sameSet(data.profiles.map(p => p.name), ["Baseline","Stress"]));
    for (const profile of data.profiles) {
      require(count(profile.fee_bps) && count(profile.latency_ms) &&
        sameSet(profile.accounts.map(a => a.id), ids) &&
        sameSet(profile.models.map(m => m.id), ["logistic","ridge","forest","ensemble"]));
      for (const account of profile.accounts) checkAccount(account, data);
      for (const m of profile.models) {
        require([m.scored,m.updates,m.pending,m.discarded].every(count) &&
          m.scored <= m.updates && typeof m.version === "string" && typeof m.explanation === "string" &&
          [m.mae_bps,m.accuracy_pct].every(n => n === null || Number.isFinite(n)));
        for (const key of ["BTCUSDT", "ETHUSDT"]) {
          const a = m.assets[key], v = m.latest[key];
          require(count(a.updates) && count(a.wins) && a.wins <= a.updates &&
            (v.predicted_net === null || (Number.isFinite(v.predicted_net) &&
              count(v.revision) && v.slot === data.slot)));
        }
        require(m.assets.BTCUSDT.updates + m.assets.ETHUSDT.updates === m.updates);
      }
    }
    for (const key of symbols) {
      const q = data.prices[key];
      require(q === null || (decimal(q.bid) && decimal(q.ask) && Number(q.bid) > 0 &&
        Number(q.bid) < Number(q.ask) && count(q.age_ms)));
    }
    require(list(data.markets, 50));
    for (const q of data.markets) {
      require(typeof q.symbol === "string" && typeof q.state === "string" &&
        [q.bid,q.ask,q.spread_bps,q.minimum_aud,q.cost_bps].every(optional) &&
        (q.age_ms === null || count(q.age_ms)) && (q.rank === null || count(q.rank)));
    }
    // Include network delay, tab suspension and repeated responses in the freshness check.
    data.requested = requested;
    data.anchor = snapshot?.anchor ?? {time:data.now_ms, requested};
    return data;
  }

  function sampleAge(data) {
    const now = Math.max(data.now_ms + elapsed(data.requested),
      data.anchor.time + elapsed(data.anchor.requested));
    return Math.max(0, now - data.at_ms);
  }

  function lock(message = "") {
    if (session) {
      clearInterval(session.check);
      clearTimeout(session.next);
      session.request?.abort();
      session.token = "";
    }
    session = snapshot = selection = null;
    accountId = "btc";
    peerId = "cash";
    tab = "trades";
    byId("dashboard").replaceWith(blank.cloneNode(true));
    byId("message").hidden = byId("lock").hidden = true;
    byId("access").hidden = false;
    byId("code").value = "";
    put("error", message);
  }

  function refreshAge() {
    if (!snapshot || snapshot.status !== "running") return;
    const ms = sampleAge(snapshot);
    if (ms >= expiry || elapsed(snapshot.requested) >= expiry) {
      lock("Update expired. Check the terminal and enter the current session code.");
      return;
    }
    put("age", age(ms));
  }

  async function poll(active) {
    if (session !== active || active.request) return;
    const request = new AbortController();
    active.request = request;
    const timeout = setTimeout(() => request.abort(), 4500);
    const requested = stamp();
    try {
      const response = await fetch("/api/forward", {
        headers:{Authorization:"Bearer " + active.token}, signal:request.signal,
        credentials:"omit", mode:"same-origin", cache:"no-store", redirect:"error", referrerPolicy:"no-referrer"
      });
      if (session !== active) return;
      if (response.status === 401 || response.status === 403) {
        lock("Access denied. Enter the latest session code from the terminal.");
        return;
      }
      if (response.status === 503 && !snapshot) {
        put("message", "Waiting for the first observation…");
        active.next = setTimeout(() => poll(active), 1300);
        return;
      }
      require(response.ok);
      const data = await response.json();
      if (session !== active) return;
      const first = snapshot === null;
      snapshot = parse(data, requested);
      refreshAge();
      if (session !== active) return;
      byId("dashboard").hidden = false;
      byId("message").hidden = true;
      render(first);
      const delay = snapshot.status === "running"
        ? Math.max(300, interval - ((snapshot.now_ms - snapshot.start_ms) % interval) + 100)
        : interval;
      active.next = setTimeout(() => poll(active), delay);
    } catch {
      if (active === session) lock("Connection lost or invalid data. Check the terminal before reconnecting.");
    } finally {
      clearTimeout(timeout);
      active.request = null;
    }
  }

  function connect() {
    if (session) return;
    if (location.origin !== "http://127.0.0.1:8765") {
      lock("Use only the local address shown in the terminal.");
      return;
    }
    const token = byId("code").value.trim();
    byId("code").value = "";
    if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
      put("error", "Paste the 43-character session code from the terminal.");
      byId("code").focus();
      return;
    }
    put("error", "");
    byId("access").hidden = true;
    byId("message").hidden = byId("lock").hidden = false;
    put("message", "Connecting to the local simulation…");
    session = {token, check:setInterval(refreshAge, 250)};
    poll(session);
  }

  // Keep charts on common scheduled instants. Never compress an outage into a price move.
  function context() {
    const profile = snapshot.profiles.find(p => p.name === byId("profile").value);
    const selected = profile.accounts.find(a => a.id === accountId);
    const peer = profile.accounts.find(a => a.id === peerId);
    const last = snapshot.slot;
    const range = Number(byId("range").value) || 238;
    const first = Math.max(selected.points[0].slot, last - range*1000/interval);
    if (selection != null && (selection < first || selection > last)) selection = null;
    const slot = selection ?? last;
    const at = i => selected.history.get(i)?.at_ms ?? snapshot.start_ms + i*interval;
    return {profile, selected, peer, first, last, slot, at};
  }
  const chartLeft = canvas => canvas.id === "balances" ? 34 : 68;
  const right = 10;
  const balanceSeries = [
    {key:"equity", colour:"#60e0c6", dash:[], width:2.8, radius:4.5},
    {key:"available_aud", colour:"#b1b6ff", dash:[7, 7], width:2.6, radius:3},
    {key:"asset_aud", colour:"#ffce84", dash:[2.5, 4.5], width:2.8, radius:2}
  ];
  const net = p => p?.equity == null ? null : Number(p.equity)-capital;
  function chart(canvas, view, lines, base) {
    const {first, last, slot, at, selected} = view;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    const ctx = canvas.getContext("2d");
    const compact = canvas.id === "balances";
    const percent = lines[0].key === "drawdown_pct";
    const left = chartLeft(canvas);
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
    ctx.scale(ratio, ratio);
    const x = i => left + (i-first) / Math.max(1, last-first) * (w-left-right);
    function value(line, i) {
      const p = (line.account ?? selected).history.get(i);
      if (!p || (p.action === "gap" && line.key !== "available_aud")) return null;
      const v = line.key === "net" ? net(p) : p[line.key];
      return v == null ? null : Number(v);
    }
    let low = compact ? 0 : base, high = base;
    for (const line of lines) {
      for (let i = first; i <= last; i++) {
        const v = value(line, i);
        if (v == null) continue;
        low = Math.min(low, v);
        high = Math.max(high, v);
      }
    }
    if (compact) high = Math.max(capital+2, Math.ceil(high/2)*2);
    else {
      const margin = Math.max((high-low)/8, .0005);
      if (!percent) low -= margin;
      high += margin;
    }
    const bottom = h-(compact ? 18 : 27);
    const y = v => 10 + (bottom-10) * (high-v)/(high-low);
    function rule(x1, y1, x2, y2, colour) {
      ctx.strokeStyle = colour;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
    }
    ctx.font = "11px 'Segoe UI', Arial, sans-serif";
    ctx.fillStyle = "#aab8cb";
    ctx.textAlign = "right";
    const levels = compact ? 2 : 4;
    for (let i = 0; i <= levels; i++) {
      const v = low + (high-low)*i/levels;
      rule(left, y(v), w-right, y(v), "#2a3a50");
      const label = compact ? "$" + v.toFixed(0) :
        v.toFixed(high-low < .04 ? 4 : 3) + (percent ? "%" : "");
      ctx.fillText(label, left-7, y(v)+4, left-8);
    }
    const ticks = Math.min(last-first, Math.max(1, Math.floor((w-left-right)/89)));
    for (let i = 0; i <= ticks; i++) {
      ctx.textAlign = i === 0 ? "left" : i === ticks ? "right" : "center";
      const index = first + Math.round(i*(last-first)/Math.max(1, ticks));
      ctx.fillText(time(at(index)), x(index), h-3);
    }
    if (!compact) rule(left, y(base), w-right, y(base), "#58718d");
    rule(x(slot), 5, x(slot), bottom+3, "#8ea4ba");
    for (const line of lines) {
      ctx.strokeStyle = ctx.fillStyle = line.colour;
      ctx.lineWidth = line.width;
      ctx.setLineDash(line.dash);
      ctx.beginPath();
      let previous = null;
      for (let i = first; i <= last; i++) {
        const v = value(line, i);
        if (v != null) {
          if (previous == null) ctx.moveTo(x(i), y(v));
          else ctx.lineTo(x(i), y(v));
          if (previous == null && (i === last || value(line,i+1) == null)) {
            ctx.fillRect(x(i)-1, y(v)-1, 2, 2);
          }
        }
        previous = v;
      }
      ctx.stroke();
      const current = value(line, slot);
      if (current != null) {
        ctx.beginPath();
        ctx.arc(x(slot), y(current), line.radius, 0, Math.PI*2);
        ctx.fill();
      }
    }
    if (compact) return;
    ctx.textAlign = "center";
    for (const p of selected.points) {
      if (p.slot < first) continue;
      const stop = p.stop && selected.history.get(p.slot-1)?.stop !== p.stop;
      const mark = stop ? "■" : p.action === "buy" ? "▲" : p.action === "sell" ? "▼" : "";
      if (mark) {
        ctx.fillStyle = stop ? "#ffce84" : mark === "▲" ? "#60e0c6" : "#ff9a91";
        ctx.fillText(mark,x(p.slot),bottom+11);
      }
    }
  }
  function draw(view) {
    const key = byId("measure").value;
    const lines = [{key, account:view.selected, colour:"#60e0c6", dash:[], width:2.2, radius:4}];
    if (view.peer) lines.push({key, account:view.peer, colour:"#b1b6ff", dash:[5,4], width:1.8, radius:3});
    chart(byId("plot"), view, lines, key === "equity" ? capital : 0);
    chart(byId("balances"), view, balanceSeries, capital);
  }

  function table(columns, rows) {
    const result = node("table");
    result.setAttribute("aria-labelledby", "sectionTitle");
    const head = result.createTHead().insertRow();
    for (const name of columns) head.append(node("th", name, name === "Reason" ? "left" : ""));
    const body = result.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      for (const cell of row) tr.append(cell instanceof Element ? cell : node("td", cell ?? empty));
    }
    return result;
  }
  const delta = n => node("td", money(n, true), sign(n));
  const reason = p => node("td", [p.reason, p.stop].filter(Boolean).map(human).join(" · "), "reason");
  function card(title, note, facts) {
    const item = node("article");
    const dl = node("dl");
    for (const [label, value] of facts) dl.append(node("dt", label), node("dd", value ?? empty));
    item.append(node("h3", title), node("p", note), dl);
    return item;
  }

  function details(view) {
    const {profile, selected, slot} = view;
    for (const b of document.querySelectorAll("[data-tab]")) {
      b.setAttribute("aria-pressed", String(b.dataset.tab === tab));
    }
    const records = byId("records"), cards = byId("cards");
    const top = records.scrollTop, left = records.scrollLeft;
    cards.replaceChildren();
    records.replaceChildren();
    const show = (title, note) => { put("sectionTitle", title); put("note", note); };
    if (tab === "trades") {
      const trades = selected.trades.filter(t => t.slot <= slot).reverse();
      show(selected.name + " · Simulated fills",
        "Through the selected time. Up to 40 recent fills. Cash changes include fees. No exchange orders.");
      if (trades.length) records.append(table(
        ["Time","Side","Market","Quantity","Price · USDT","Fees · AUD","Cash change","Realised","Reason"],
        trades.map(t => [time(t.at_ms),t.side,t.symbol,t.qty,t.price_usdt,money(t.fees_aud),
          delta(t.cash_change_aud),delta(t.realised_aud),reason(t)])));
      else records.append(node("p","No simulated fills in this part of the recent history."));
    } else if (tab === "decisions") {
      show(selected.name + " · Decisions", "Recent intervals through the selected time. A request can expire before it fills.");
      const rows = [];
      for (let i = slot; i >= Math.max(view.first, slot-24); i--) {
        const p = selected.history.get(i);
        rows.push([time(view.at(i)), human(p?.action ?? "gap"), p?.asset,p?.qty, money(p?.cash),
          money(p?.reserved_aud), money(p?.equity), p ? reason(p) : "No observation"]);
      }
      records.append(table(["Time","Action","Holding","Quantity","Cash","Reserved","Net worth","Reason"], rows));
    } else if (tab === "comparison") {
      const other = snapshot.profiles.find(p => p !== profile);
      show("Latest comparison · AUD", "Net results include estimated exit costs. A missing valuation can withhold a result. Costs affect decisions as well as returns.");
      records.append(table(["Strategy",profile.name + " net",other.name + " net",
        "Realised","Unrealised","Fees","Wins / closed","Losses","Win rate","Mean result",
        "Profit factor","Worst drawdown","Gaps","Status"],
        profile.accounts.map(a => {
          const s = a.summary;
          const p = a.points.at(-1);
          return [a.name,delta(s.net_aud),delta(other.accounts.find(b => b.id === a.id).summary.net_aud),
            delta(s.realised_aud),delta(s.unrealised_aud),money(s.fees_aud),s.wins + " / " + s.closed,
            s.losses,pct(s.closed ? 100*s.wins/s.closed : null),delta(s.average_aud),
            s.profit_factor == null ? null : Number(s.profit_factor).toFixed(2),pct(s.drawdown_pct),s.missing,
            p.stop || (s.pending ? "Pending" : human(p.action))];
        })));
      const s = selected.summary;
      cards.append(card(selected.name + " · Net P&L", "Latest changes. Incomplete periods remain unavailable.",
        [["Minute",money(s.minute_aud,true)],["Hour",money(s.hour_aud,true)],
          ["Day",money(s.day_aud,true)],["Week",money(s.week_aud,true)],["Since start",money(s.net_aud,true)]]));
    } else if (tab === "markets") {
      show("Latest market comparison · Baseline", "Rank 1 has the lowest estimated immediate round-trip cost with baseline fees, spreads and conversion. Extra markets are for observation only. One basis point (bp) is 0.01%.");
      records.append(table(["Pair","State","Age at sample","Bid","Ask","Spread","Minimum AUD","Cost","Cost rank"],
        snapshot.markets.map(q => [q.symbol,human(q.state),age(q.age_ms),q.bid,q.ask,
          bp(q.spread_bps),money(q.minimum_aud),bp(q.cost_bps),q.rank])));
      for (const key of symbols) {
        const q = snapshot.prices[key];
        cards.append(card(key === "USDTAUD" ? "USDT / AUD" : key.replace("USDT"," / USDT"),
          q ? "Observed bid and offer at " + time(snapshot.at_ms) + " AEST" : "Unavailable at sample",
          [["Bid",q?.bid],["Ask",q?.ask],["Age at sample",age(q?.age_ms)]]));
      }
    } else {
      const choice = profile.leader ? "Earlier error favours " + profile.leader + "." : "Waiting for enough scores.";
      show("Latest research · " + profile.name,
        choice + " Each model predicts ten seconds ahead. Overlapping forecasts share prices. High direction accuracy can mean that every outcome was a loss.");
      for (const m of profile.models) {
        const facts = [["Scored",m.scored],["Discarded",m.discarded],["Pending",m.pending],["Updates",m.updates],
          ["Direction accuracy",pct(m.accuracy_pct)],["Mean absolute error",bp(m.mae_bps)]];
        const assets = Object.values(m.assets);
        const wins = assets.reduce((n,a) => n+a.wins,0);
        facts.push(["Profitable targets, inc. warm-up",wins + " / " + m.updates]);
        for (const [key,v] of Object.entries(m.latest)) {
          const value = v.predicted_net;
          const label = value == null ? key : key + " v" + v.revision;
          facts.push([label + " forecast", pct(value == null ? null : 100*value)]);
        }
        cards.append(card(m.version,m.explanation,facts));
      }
    }
    records.scrollTop = top;
    records.scrollLeft = left;
  }

  function render(rebuild = false) {
    if (!snapshot) return;
    const view = context();
    const {profile, selected, peer, first, last, slot, at} = view;
    const p = selected.history.get(slot);
    const gap = snapshot.gap_reasons.length > 0;
    const status = snapshot.status === "running" ? (gap ? "Market gap" : "Receiving updates")
      : "History · " + snapshot.status;
    put("connection", status + " · " + date.format(snapshot.at_ms));
    byId("connection").classList.toggle("warn", gap || snapshot.status !== "running");
    put("run","Run " + snapshot.run_id.slice(0,8) + " · Started " + date.format(snapshot.start_ms) +
      " at " + time(snapshot.start_ms) + " AEST");
    put("updated",time(snapshot.at_ms));
    if (snapshot.status !== "running") put("age","Historical");
    put("samples",snapshot.samples + " / " + (last+1));
    put("eligible",snapshot.eligible + " / " + snapshot.samples);
    put("cost",pct(profile.fee_bps/100) + " exchange · " + pct((profile.fx_bps ?? profile.fee_bps)/100) +
      " FX · " + profile.latency_ms + " ms delay");
    put("listTime","Latest · " + time(snapshot.at_ms) + " AEST · AUD");
    const tbody = byId("accounts").tBodies[0];
    const compare = byId("compare");
    if (rebuild) {
      compare.replaceChildren(new Option("None",""));
      if (!tbody.rows.length) {
        for (const a of profile.accounts) {
          const row = tbody.insertRow();
          row.dataset.account = a.id;
          row.insertCell().append(node("button",a.name));
          row.insertCell();
          row.insertCell();
        }
      }
      for (const a of profile.accounts) {
        if (a !== selected) compare.add(new Option(a.name,a.id));
      }
      compare.value = peerId;
    }
    for (const row of tbody.rows) {
      const a = profile.accounts.find(x => x.id === row.dataset.account);
      const marker = a.points.at(-1);
      row.toggleAttribute("data-selected", a === selected);
      row.querySelector("button").setAttribute("aria-pressed",String(a === selected));
      row.toggleAttribute("data-alert", marker.action === "gap" || a.summary.pending);
      row.toggleAttribute("data-stop", Boolean(marker.stop));
      row.title = marker.stop || human(marker.action);
      row.cells[1].textContent = money(marker.equity);
      change(row.cells[2],a.summary.net_aud);
    }

    const history = selection !== null;
    const clockLabel = time(at(slot)) + " AEST";
    const label = (history ? "Inspect " : snapshot.status === "running" ? "" : "Last ") + clockLabel;
    put("trackTime",label);
    put("trackAccount",selected.name + " · " + profile.name);
    put("worth",money(p?.equity));
    put("available",money(p?.available_aud));
    put("assetValue",money(p?.asset_aud));
    const note = !p ? "Missing observation" : p.stop || (p.action === "gap" ? "Market gap" :
      p.reserved_aud > 0 ? money(p.reserved_aud) + " reserved · included in net worth" :
      "Net worth includes holdings after estimated exit costs");
    put("trackNote",note);
    for (const id of ["latest","follow"]) byId(id).disabled = !history;
    put("account",selected.name);
    put("description",selected.description);
    const gain = slot === last ? selected.summary.net_aud : net(p);
    change(byId("net"), gain);
    change(byId("realised"),p?.realised);
    change(byId("open"),gain == null ? null : Number(gain) - Number(p.realised));
    put("paid",money(p?.fees));
    put("selectedLine",selected.name);
    put("peerLine",peer?.name ?? "");
    byId("peerLine").hidden = !peer;
    put("instant",label);
    const cursor = byId("cursor");
    cursor.max = last;
    cursor.min = first;
    cursor.disabled = first === last;
    cursor.value = slot;
    cursor.setAttribute("aria-valuetext", label + (p ? " · " + human(p.action) : " · Missing"));
    const reasons = p ? [p.reason,p.stop].filter(Boolean).map(human) : ["No observation"];
    if (!history && gap && p && p.action !== "gap") reasons.push(...snapshot.gap_reasons.map(human));
    byId("state").replaceChildren(node("strong",human(p?.action ?? "gap")),reasons.join(" · "));
    const holding = p?.asset ? p.qty + " " + p.asset.replace(/USDT$/,"") : "No holding";
    const exposure = p?.equity > 0 && p.asset_aud != null ? 100*p.asset_aud/p.equity : null;
    put("position", p ? holding + " · Exposure " + pct(exposure) + " · Return " +
      pct(gain == null ? null : 100*gain/capital) + " · Drawdown " + pct(p.drawdown_pct) : "");
    draw(view);
    details(view);
  }

  function inspect(i) {
    if (!snapshot) return;
    selection = i == null || i === snapshot.slot ? null : i;
    render();
  }

  byId("connect").addEventListener("click",connect);
  byId("code").addEventListener("keydown",e => { if (e.key === "Enter") connect(); });
  byId("lock").addEventListener("click",() => { lock(); byId("code").focus(); });
  document.addEventListener("click",e => {
    if (!snapshot) return;
    const target = e.target;
    const row = target.closest("[data-account]");
    if (row) {
      if (peerId === row.dataset.account) peerId = accountId;
      accountId = row.dataset.account;
      render(true);
    } else if (target.dataset.tab) {
      tab = target.dataset.tab;
      byId("records").scrollTo(0,0);
      details(context());
    } else if (["latest","follow"].includes(target.id)) {
      inspect(null);
    } else if (["balances","plot"].includes(target.id)) {
      const left = chartLeft(target);
      const box = target.getBoundingClientRect();
      const ratio = Math.max(0,Math.min(1,(e.clientX-box.left-left)/(box.width-left-right)));
      const {first,last} = context();
      inspect(first + Math.round(ratio*(last-first)));
    }
  });
  document.addEventListener("change",e => {
    if (!snapshot || e.target.tagName !== "SELECT") return;
    if (e.target.id === "compare") peerId = e.target.value;
    render(e.target.id === "profile");
  });
  document.addEventListener("input",e => {
    if (e.target.id === "cursor") inspect(e.target.valueAsNumber);
  });
  window.addEventListener("resize",() => { if (snapshot) draw(context()); });
  window.addEventListener("pagehide",() => lock());
  document.addEventListener("visibilitychange",refreshAge);
})();
