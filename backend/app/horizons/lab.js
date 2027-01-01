"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const set = (id, value) => { $(id).textContent = value; };
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const missing = "—";
  const num = n => n == null ? missing : Number(n).toLocaleString("en-AU");
  const fixed = (n, d = 2) => n == null ? missing : Number(n).toFixed(d);
  const bp = n => n == null ? missing : fixed(n) + " bp";
  const rate = (a,b) => b ? fixed(100*a/b, 1)+"%" : missing;
  const money = (n, plus=false) => n == null ? missing :
    (n < 0 ? "−" : plus && n > 0 ? "+" : "")+"$"+fixed(Math.abs(n),4);
  const pnl = n => money(n, true);
  const tone = n => n > 0 ? "mint" : n < 0 ? "red" : "";
  const display = id => id[0].toUpperCase() + id.slice(1).replaceAll("_"," ");
  const period = n => n < 60 ? n+" s" : n < 3600 ? n/60+" min" : n/3600+" h";
  const duration = ms => {
    const m = Math.floor(ms/60000);
    return m ? Math.floor(m/60)+" h "+m%60+" min" : Math.floor(ms/1000)+" s";
  };
  const zone = "Australia/Brisbane";
  const clock = new Intl.DateTimeFormat("en-AU", {timeZone:zone,hourCycle:"h23",
    hour:"2-digit", minute:"2-digit",second:"2-digit"});
  const date = new Intl.DateTimeFormat("en-AU", {timeZone:zone,dateStyle:"medium"});
  const time = t => clock.format(t);
  const full = t => date.format(t)+" · "+time(t);
  const ids = ["cash","btc","eth","momentum","mean","reversal","logistic","ridge",
    "forest","ensemble","consensus","adaptive"];
  const symbols = ["BTCUSDT","ETHUSDT"];
  const horizons = [5,10,30,60,120,300,900,1800,3600,14400];
  const models = ["logistic","ridge","forest","ensemble"];
  const labels = ["Cash","Hold BTC","Hold ETH","Momentum","Mean reversion","Reversal",
    "Logistic","Ridge","Forest","Ensemble","Consensus","Adaptive"];
  const research = [
    ["bottom","Bottom Reversal","Looks for a dip followed by two rises. Estimates recovery using the lower of the two earlier prices."],
    ["peak","Peak Exit","Looks for a rise that could cover costs if repeated. Requests an exit after two declines following a gain."],
    ["trailing","Dynamic Trailing","Uses the same entry as Peak Exit. Raises the exit floor as gains grow."],
    ["adaptive_exit","Adaptive Entry and Exit","Needs two forecast horizons. Checks recent errors and uses peak and trailing exits."]
  ];
  ids.forEach((id,i) => $("account").add(new Option(labels[i],id)));
  models.forEach(m => $("model").add(new Option(display(m),m)));
  horizons.forEach(n => {
    $("seconds").add(new Option(period(n), String(n)));
    $("strategySeconds").add(new Option(period(n), String(n)));
  });
  $("account").value = "adaptive";
  $("model").value = "ridge";
  $("seconds").value = "10";
  const blank = $("dashboard").cloneNode(true);
  let session, data, current, observed, inspect, cursor;
  const stamp = () => ({wall:Date.now(), tick:performance.now()});
  const elapsed = t => Math.max(Date.now()-t.wall, performance.now()-t.tick);
  const count = n => Number.isSafeInteger(n) && n >= 0;
  const numeric = n => n === null || Number.isFinite(n);
  const cash = n => typeof n === "string" && /^-?\d+(?:\.\d+)?$/.test(n) && Number.isFinite(Number(n));
  const within = (x,y) => Math.abs(Number(x) - Number(y)) < 1e-8;
  const complete = (list, keys, field="id") => list.length === keys.length &&
    keys.every(key => list.some(item => item[field] === key));

  function check(ok) {
    if (!ok) throw new Error("Unverified lab data");
  }
  function checkBalance(d, {point:p,summary:s}) {
    check(p.at_ms === d.at_ms && p.slot === d.slot && [p.cash,p.available_aud,p.reserved_aud,p.fees]
      .every(x => cash(x) && x >= 0) && within(p.cash,Number(p.available_aud)+Number(p.reserved_aud)) &&
      (p.equity === null ? s.net_aud === null && p.asset_aud === null :
        cash(p.equity) && cash(p.asset_aud) && cash(s.net_aud) &&
        within(p.equity,Number(p.cash)+Number(p.asset_aud)) && within(s.net_aud,p.equity-50)));
  }
  function checkGroup(d, rows, seconds) {
    check(Array.isArray(rows) && rows.length === research.length);
    rows.forEach((row,i)=>{
      const {point:p,summary:s} = row;
      checkBalance(d,row);
      check(row.id === research[i][0] && row.name === research[i][1] &&
        [s.closed,s.wins,s.losses,row.loss_breaches,row.triggers].every(count) &&
        s.wins+s.losses <= s.closed && row.loss_breaches <= s.losses &&
        cash(s.fees_aud) && within(s.fees_aud,p.fees) && cash(s.drawdown_pct) && s.drawdown_pct >= 0 &&
        cash(row.worst_overrun_aud) && row.worst_overrun_aud >= 0 &&
        (row.worst_overrun_aud > 0) === (row.loss_breaches > 0) &&
        [row.position_net_aud,row.peak_aud,row.exit_floor_aud].every(x=>x===null || cash(x)) &&
        (row.budget_aud===null || cash(row.budget_aud) && row.budget_aud >= 0) &&
        (row.horizon_s===null || horizons.includes(row.horizon_s) &&
          (seconds===null || row.horizon_s===seconds)) &&
        (p.asset===null || symbols.includes(p.asset)) && typeof s.pending === "boolean" &&
        typeof p.action === "string" && p.action.length && typeof p.reason === "string" &&
        [p.stop,row.exit_reason].every(x=>x===null || typeof x==="string" && x.length));
    });
  }
  function checkStrategies(d) {
    check([d.costs.taker_bps,d.costs.fx_bps].every(n=>count(n) && n>0));
    checkGroup(d,d.strategies,null);
    const groups = d.fixed_strategies;
    if (observed) check(observed.fixed === (groups !== undefined));
    if (groups === undefined) return;
    check(Array.isArray(groups) && groups.length === horizons.length);
    groups.forEach((group,i)=>{
      check(group.seconds === horizons[i] && group.pattern_s === Math.max(8,group.seconds) &&
        symbols.every(s=>typeof group.history_ready[s] === "boolean"));
      checkGroup(d,group.accounts,group.seconds);
    });
  }
  function validate(d) {
    check(d.scope === "m13_horizons" && d.credit === 0 && /^[a-f0-9]{32}$/.test(d.run_id) &&
      ["following","paused","stale"].includes(d.status) && d.profile === $("profile").value &&
      d.id === $("account").value && d.start_ms <= d.at_ms && d.at_ms <= d.now_ms &&
      [d.start_ms,d.slot,d.at_ms,d.now_ms,d.lab_start_ms,d.samples,d.eligible,
        d.free_bytes,d.ledger_bytes].every(count) && d.lab_start_ms <= d.now_ms &&
      d.samples && d.eligible <= d.samples && d.samples <= d.slot+1 &&
      Math.floor((d.at_ms-d.start_ms)/2000) === d.slot && complete(d.accounts,ids) &&
      (d.status !== "following" || d.now_ms-d.at_ms <= 6000));
    if (observed) check(observed.run === d.run_id && observed.slot <= d.slot &&
      observed.now <= d.now_ms && observed.samples <= d.samples && observed.eligible <= d.eligible);
    checkStrategies(d);
    for (const account of d.accounts) {
      checkBalance(d,account);
      check(account.reasons.every(r => count(r.count) && typeof r.reason === "string"));
    }
    let last = -1;
    for (const p of d.history) {
      check(count(p.at_ms) && p.at_ms > last && p.at_ms <= d.at_ms && count(p.segment) &&
        cash(p.available_aud) && (p.equity === null || cash(p.equity)) &&
        (p.asset_aud === null || cash(p.asset_aud)));
      last = p.at_ms;
    }
    const selected=d.accounts.find(a=>a.id===d.id).point, lastPoint=d.history.at(-1);
    check(lastPoint.slot===d.slot && lastPoint.available_aud===selected.available_aud &&
      (lastPoint.equity===null || lastPoint.equity===selected.equity && lastPoint.asset_aud===selected.asset_aud));
    check(last === d.at_ms && d.learning.rows.length === 20 &&
      complete(d.costs.accounts,ids) && complete(d.costs.screen,symbols,"symbol"));
    for (const sample of d.costs.accounts) {
      const account=d.accounts.find(a=>a.id===sample.id).summary;
      check(count(sample.fills) && sample.closed===account.closed &&
        [sample.net_aud,sample.fees_aud,sample.maker_aud,sample.alternate_aud,
          sample.retained_aud,sample.usdt,sample.exposure_aud,sample.reused_usdt].every(numeric) &&
        within(sample.fees_aud,account.fees_aud) &&
        (account.net_aud===null ? sample.net_aud===null : sample.net_aud!==null &&
          within(sample.net_aud,account.net_aud)));
    }
    for (const s of symbols) {
      const rows = d.learning.rows.filter(r => r.symbol === s);
      check(complete(rows,horizons,"seconds"));
      for (const r of rows) {
        check([r.updates,r.positive,r.pending,r.discarded].every(count) && r.positive <= r.updates &&
          (r.next_ms === null || count(r.next_ms) && r.next_ms > d.at_ms) && complete(r.models,models));
        for (const m of r.models) {
          check([m.scored,m.tp,m.tn,m.fp,m.fn].every(count) && m.scored <= r.updates &&
            m.tp+m.tn+m.fp+m.fn === m.scored && [m.forecast_bps,m.mae_bps,m.flat_mae_bps].every(numeric) &&
            m.history.length <= 32 && m.history.every(p => count(p.start_ms) && count(p.segment) &&
              p.at_ms <= d.at_ms && p.at_ms-p.start_ms >= r.seconds*1000 &&
              p.at_ms-p.start_ms <= r.seconds*1000+2000 &&
              [p.mae_bps,p.flat_mae_bps,p.forecast_bps,p.actual_bps].every(Number.isFinite)));
        }
      }
    }
  }

  function clear() {
    data = inspect = cursor = null;
    $("dashboard").replaceWith(blank.cloneNode(true));
    $("account").value = "adaptive";
    $("model").value = "ridge";
    $("seconds").value = "10";
  }
  function lock(error="") {
    session?.request?.abort();
    clearTimeout(session?.next);
    clearInterval(session?.timer);
    session = observed = null;
    current = "learning";
    clear();
    $("lock").hidden = $("message").hidden = true;
    $("access").hidden = false;
    $("code").value = "";
    set("error", error);
  }
  function waiting() {
    const selected = ["profile","account","symbol","seconds","model","range","strategySeconds"]
      .map(id=>[id,$(id).value]);
    clear();
    for (const [id,val] of selected) $(id).value = val;
    $("message").hidden = false;
    set("message","Waiting for a verified record. A long history can take several minutes to check.");
  }
  function clockTick() {
    if (!data) return;
    const ms = elapsed(data.requested);
    if (ms >= 6000) {
      lock("Lab response expired. Check the terminal and reconnect.");
      return;
    }
    const lag = data.now_ms + ms - data.at_ms;
    if (data.status === "following" && lag > 6000) {
      waiting();
      return;
    }
    const live = data.status === "following";
    set("state",live ? "Following · "+fixed(lag/1000,1)+" s old" :
      data.status === "paused" ? "Paused · history" : "Stale · history");
    $("state").className = live ? "mint" : "gold";
    if (current === "strategies") {
      set("strategyState",$("state").textContent+" · "+time(data.at_ms)+" AEST");
      $("strategyState").className = $("state").className;
    }
    if (current === "learning") {
      const due = study().next_ms;
      const wait = Math.ceil((due-data.now_ms-ms)/1000);
      set("due", !live || due == null ? missing : wait>0 ? (wait>=60 ? Math.floor(wait/60)+"m "+wait%60+"s" : wait+"s") : "Due");
    }
  }
  async function poll(active) {
    if (active !== session) return;
    clearTimeout(active.next);
    active.request?.abort();
    const request = active.request = new AbortController();
    const here = () => active === session && request === active.request;
    const timeout = setTimeout(() => request.abort(), 4600);
    const requested = stamp();
    try {
      const profile = $("profile").value, id = $("account").value;
      check(["Baseline","Stress"].includes(profile) && ids.includes(id));
      const response = await fetch("/api/lab/"+profile+"/"+id, {
        headers:{Authorization:"Bearer "+active.token}, signal:request.signal, credentials:"omit",
        mode:"same-origin",cache:"no-store",redirect:"error",referrerPolicy:"no-referrer"
      });
      if (!here()) return;
      if (response.status === 401 || response.status === 403) {
        lock("Access denied. Use the latest code from the lab terminal.");
        return;
      }
      if (response.status === 503) {
        waiting();
      } else {
        check(response.ok);
        const d = await response.json();
        if (!here()) return;
        validate(d);
        observed = {run:d.run_id,slot:d.slot,samples:d.samples,eligible:d.eligible,now:d.now_ms,
          fixed:d.fixed_strategies !== undefined};
        data = d;
        data.requested = requested;
        $("dashboard").hidden = false;
        $("message").hidden = true;
        render();
      }
      if (here()) active.next = setTimeout(() => poll(active), 2000);
    } catch {
      if (here()) lock("Invalid response or connection lost. Check the lab terminal before reconnecting.");
    } finally { clearTimeout(timeout); }
  }
  function connect() {
    if (session) return;
    if (location.origin !== "http://127.0.0.1:8766") {
      lock("Use the local lab address shown in the terminal.");
      return;
    }
    const token = $("code").value.trim();
    $("code").value = "";
    if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
      set("error","Enter the 43-character code from the lab terminal.");
      return;
    }
    $("access").hidden = true;
    $("lock").hidden = $("message").hidden = false;
    set("message","Checking the private lab…");
    current = "learning";
    session = {token,timer:setInterval(clockTick,250)};
    poll(session);
  }

  function stats(id, entries) {
    $(id).replaceChildren(...entries.map(([label,value,cls,key]) => {
      const item = node("div");
      const result = node("dd",value,cls);
      if (key) result.id = key;
      item.append(node("dt",label),result);
      return item;
    }));
  }
  function table(id, titles, rows, focus=-1) {
    const el = node("table"), head = el.createTHead().insertRow(), body = el.createTBody();
    for (const label of titles) head.append(node("th",label));
    rows.forEach((cells,i) => {
      const row = body.insertRow();
      if (i===focus) row.className="focus";
      for (const cell of cells) row.append(node("td",cell));
    });
    $(id).replaceChildren(el);
  }
  const palette = {mint:"#61e3c6",blue:"#acb7ff",gold:"#ffd18b"};
  const dashed = {mint:[],blue:[7,5],gold:[2,4]};
  function plot(id, points, lines, selected, axis) {
    const c=$(id), ctx=c.getContext("2d");
    const w=c.clientWidth, h=c.clientHeight, scale=Math.min(2,window.devicePixelRatio||1);
    if (!w || !h) return;
    c.onclick=null;
    c.width=w*scale;
    c.height=h*scale;
    ctx.scale(scale,scale);
    ctx.font="11px Segoe UI, Arial, sans-serif";
    ctx.fillStyle="#a9bdd4";
    ctx.textAlign="center";
    const values=lines.flatMap(([key]) => points.filter(p=>p[key]!=null).map(p=>Number(p[key])));
    if (!values.length) {
      ctx.fillText(points.length ? "Valuation unavailable" : "Waiting for scored outcomes",w/2,h/2);
      return;
    }
    const top=9, bottom=h-22, right=w-8;
    const lo=Math.min(...values), hi=Math.max(...values);
    const pad=(hi-lo)*0.11 || (axis==="aud" ? 0.01 : 0.5);
    const min=lo-pad,max=hi+pad;
    const digits=Math.max(axis==="aud" ? 2 : 1,Math.min(6,Math.ceil(-Math.log10(max-min))+2));
    const label=v=>(axis==="aud" ? (v<0 ? "−$":"$")+fixed(Math.abs(v),digits) : fixed(v,digits));
    const left=Math.ceil(Math.max(...[min,max].map(v=>ctx.measureText(label(v)).width)))+12;
    const start=points[0].at_ms,end=points.at(-1).at_ms;
    const x=p=>end===start ? right : left+(right-left)*(p.at_ms-start)/(end-start);
    const y=v=>bottom-(bottom-top)*(v-min)/(max-min);
    const line=(x1,y1,x2,y2,colour) => {
      ctx.beginPath(); ctx.moveTo(x1,y1); ctx.lineTo(x2,y2);
      ctx.strokeStyle=colour; ctx.lineWidth=1; ctx.stroke();
    };
    const divisions=h>120?4:h>65?2:1;
    for (let i=0;i<=divisions;i++) {
      const val=min+(max-min)*i/divisions;
      line(left,y(val),right,y(val),"#2a3e54");
      ctx.textAlign="right";
      ctx.fillText(label(val),left-8,y(val)+4);
    }
    if (lo<0 && hi>0) line(left,y(0),right,y(0),"#6a809c");
    const ticks=end===start?0:Math.max(1,Math.min(6,Math.floor((right-left)/80)));
    for (let i=0;i<=ticks;i++) {
      const f=ticks?i/ticks:1;
      ctx.textAlign=f===1?"right":f===0?"left":"center";
      ctx.fillText(time(start+(end-start)*f),left+(right-left)*f,h-3);
    }
    if (selected) line(x(selected),top,x(selected),bottom,"#8598ac");
    for (const [key,colour] of lines) {
      ctx.beginPath();
      let prev=null;
      for (const p of points) {
        if (p[key]==null) { prev=null; continue; }
        if (prev && prev.segment===p.segment) ctx.lineTo(x(p),y(p[key]));
        else { ctx.moveTo(x(p),y(p[key])); ctx.lineTo(x(p)+0.9,y(p[key])); }
        prev=p;
      }
      ctx.lineWidth=2;
      ctx.strokeStyle=palette[colour];
      ctx.setLineDash(dashed[colour]);
      ctx.stroke();
      ctx.setLineDash([]);
      const mark=selected||points.at(-1);
      if (mark[key]!=null) {
        ctx.fillStyle=palette[colour];
        ctx.beginPath(); ctx.arc(x(mark),y(mark[key]),3.5,0,2*Math.PI); ctx.fill();
      }
    }
    if (id!=="balance") c.onclick=ev=>{
      const closest=points.reduce((a,b) => Math.abs(ev.offsetX-x(a)) < Math.abs(ev.offsetX-x(b)) ? a : b);
      if (id==="profit") cursor=closest.at_ms;
      else inspect=closest.start_ms;
      draw();
    };
  }

  function study() {
    return data.learning.rows.find(r=>r.symbol===$("symbol").value && r.seconds===Number($("seconds").value));
  }
  const model = r => r.models.find(m=>m.id===$("model").value);
  const selectedAccount = () => data.accounts.find(a=>a.id===data.id);
  const history = () => data.history.filter(p=>data.at_ms-p.at_ms<=Number($("range").value)*1000);
  function legend(id,a,b) {
    $(id).replaceChildren(node("span",a,"mint"),node("span",b,"blue"));
  }
  function slider(id,button,points,index) {
    const input=$(id);
    input.max=String(Math.max(0,points.length-1));
    input.value=String(index);
    input.disabled=points.length<2;
    $(button).disabled=index===points.length-1;
  }
  function draw() {
    if (!data) return;
    const series=history();
    plot("balance",series,[["equity","mint"],["available_aud","blue"],["asset_aud","gold"]],null,"aud");
    if (current==="learning") {
      const list=model(study()).history;
      const p=list.find(v=>v.start_ms===inspect)||list.at(-1);
      if (p?.start_ms!==inspect) inspect=null;
      slider("inspect","follow",list,list.indexOf(p));
      set("inspectTime",p ? time(p.at_ms)+" AEST · "+fixed((p.at_ms-p.start_ms)/1000,1)+" s elapsed" : "No result yet");
      legend("forecastLegend","Predicted "+bp(p?.forecast_bps),"Actual "+bp(p?.actual_bps));
      legend("errorLegend","Model "+bp(p?.mae_bps),"Flat "+bp(p?.flat_mae_bps));
      plot("forecast",list,[["forecast_bps","mint"],["actual_bps","blue"]],p);
      plot("progress",list,[["mae_bps","mint"],["flat_mae_bps","blue"]],p);
    }
    if (current==="accounts") {
      const values=series.map(p=>({...p,net:p.equity===null ? null : p.equity-50}));
      const p=values.find(v=>v.at_ms===cursor)||values.at(-1);
      if (p.at_ms!==cursor) cursor=null;
      slider("cursor","reset",values,values.indexOf(p));
      set("pointTime",full(p.at_ms));
      set("point","Net P&L "+pnl(p.net)+" · Net worth "+money(p.equity)+
        " · Available "+money(p.available_aud)+" · Assets "+money(p.asset_aud));
      plot("profit",values,[["net","mint"]],p,"aud");
    }
  }
  function learning() {
    const r=study(), m=model(r);
    const rows=data.learning.rows.filter(item=>item.symbol===r.symbol);
    set("horizonNote",r.symbol+" · "+period(r.seconds)+" · "+display(m.id)+" · "+data.profile+
      " · Outcomes use the first eligible sample within 2 s after the target.");
    stats("activity",[
      ["Latest estimate",bp(m.forecast_bps),tone(m.forecast_bps)],
      ["Next target",missing,"blue","due"],
      ["Learning updates",num(r.updates)],["Scored",num(m.scored)],
      ["Profitable targets",num(r.positive)+" / "+num(r.updates)],
      ["Pending / discarded",num(r.pending)+" / "+num(r.discarded)]
    ]);
    const positives=m.tp+m.fn;
    const enough=m.scored && positives && positives<m.scored;
    $("evidence").className = enough ? "notice" : "notice gold";
    const text=!m.scored ? "Waiting for scored forecasts. Updates and profitable targets include warm-up." :
      !positives ? "No profitable scored outcomes. Always predicting no gain would also score 100%." :
      positives===m.scored ? "Every scored target was profitable. No losing case has tested this model yet." :
      num(m.tp)+" of "+num(positives)+" profitable outcomes detected. "+num(m.fn)+" missed. "+
      num(m.fp)+" false signals. Profitable targets above include warm-up.";
    set("evidence",text);
    const metrics=s=>[num(s.scored),num(s.tp),num(s.fn),num(s.fp),num(s.tn),rate(s.tp+s.tn,s.scored),
      bp(s.mean_signal_bps),bp(s.mean_all_bps)];
    table("conditions",["At issue","Scored","Detected","Missed","False signals","Correct waits",
      "Accuracy","Mean on signal","Mean on all"],[["All",...metrics(m)],
      ...Object.entries(m.conditions).map(([key,s])=>[display(key),...metrics(s)])]);
    set("cash","Always waiting would score "+rate(m.cash_correct,m.scored)+
      " with a return of 0 bp. No trades are placed by these forecasts.");
    set("researchNote",r.symbol+" · "+display(m.id)+" · Positive targets include warm-up. Compare errors on similar samples. A dash means unavailable.");
    table("horizons",["Horizon","Updates","Positive","Scored","Estimate","Model error","Flat error",
      "Detected","Missed","False signals","Mean on signal"],rows.map(item=>{
        const v=model(item);
        return [period(item.seconds),num(item.updates),num(item.positive),num(v.scored),bp(v.forecast_bps),
          bp(v.mae_bps),bp(v.flat_mae_bps),num(v.tp),num(v.fn),num(v.fp),bp(v.mean_signal_bps)];
      }),rows.indexOf(r));
    table("models",["Model","Estimate","Error","Flat error","Last 32 error","Last 32 flat",
      "Detected","Missed","False signals"],r.models.map(v=>[display(v.id),bp(v.forecast_bps),
        bp(v.mae_bps),bp(v.flat_mae_bps),bp(v.rolling_mae_bps),bp(v.rolling_flat_mae_bps),
        num(v.tp),num(v.fn),num(v.fp)]),r.models.indexOf(m));
  }
  function accounts() {
    const a=selectedAccount();
    set("pnlTitle",a.name+" · Net profit and loss");
    set("net",pnl(a.summary.net_aud)+" AUD");
    $("net").className=tone(a.summary.net_aud);
    set("pnlNote","Automatic scale · Up to 24 hours of history. Older points are sampled. Lines break at gaps.");
    const sorted=[...data.accounts].sort((x,y)=>{
      const left=x.summary.net_aud,right=y.summary.net_aud;
      return left==null ? Number(right!=null) : right==null ? -1 : right-left;
    });
    let rank=0;
    table("standings",["Rank","Strategy","Net worth","Net P&L","Realised","Unrealised","Fees",
      "Wins / closed","Drawdown","Gaps","Status"],sorted.map(({point:p,summary:s,name},i)=>{
      if (s.net_aud!=null && (!i || Number(s.net_aud)!==Number(sorted[i-1].summary.net_aud))) rank=i+1;
      return [s.net_aud==null?missing:rank,name,money(p.equity),pnl(s.net_aud),pnl(s.realised_aud),
        pnl(s.unrealised_aud),money(s.fees_aud),num(s.wins)+" / "+num(s.closed),
        fixed(s.drawdown_pct)+"%",num(s.missing),display(p.stop||p.action)];
    }),sorted.indexOf(a));
    set("reasonTitle",a.name+" · Waits, gaps and blocked trades");
    set("decision","Latest action · "+display(a.point.action)+" · "+a.point.reason+
      ". Up to 20 common reasons are grouped below. A wait is a strategy decision. A refusal blocks a request.");
    if (a.reasons.length) table("reasons",["Action","Reason","Occurrences"],
      a.reasons.map(item=>[display(item.action),display(item.reason),num(item.count)]));
    else set("reasons","No grouped reasons yet.");
  }
  function strategies() {
    const c=data.costs, groups=data.fixed_strategies;
    $("strategyControl").hidden = $("strategyRule").hidden = !groups;
    const value=$("strategySeconds").value;
    const group=groups && value!=="control" ? groups.find(g=>g.seconds===Number(value)) : null;
    const rows=group ? group.accounts : data.strategies;
    const title=data.profile+" · Results in AUD"+(groups ? " · "+(group ? period(group.seconds) : "Control") : "");
    if ($("strategyProfile").textContent !== title) set("strategyProfile",title);
    if (group) {
      const rule=$("strategyRule");
      rule.replaceChildren("Entries use five net sale prices across "+period(group.pattern_s)+
        ". A gap resets the price history. Each market needs 8 scored forecasts and a net forecast "+
        "above 10 bp. Pattern and risk checks apply. Exits can occur early.");
      for (const r of data.learning.rows.filter(r=>r.seconds===group.seconds)) {
        const m=r.models.find(model=>model.id==="ensemble"), ready=group.history_ready[r.symbol];
        rule.append(node("br"),node("strong",r.symbol)," · ",
          node("span",ready ? "Price history ready" : "Waiting for price history",ready ? "mint" : "gold"),
          " · "+num(m.scored)+" scored · Net forecast "+bp(m.forecast_bps));
      }
    } else if (groups) {
      set("strategyRule","Controls use the last five consecutive net sale prices and their original deadlines. "+
        "Choose a fixed horizon to see four separate accounts. Switching horizons only changes the view.");
    }
    set("strategyCosts","Per side · Exchange "+bp(c.taker_bps)+" · Conversion "+bp(c.fx_bps)+
      ". One basis point (bp) is 0.01%.");
    table("strategyResults",["Strategy","Net worth","Net P&L","Fees paid","Wins / closed",
      "Worst drawdown","Loss triggers","Overruns","Largest overrun"],rows.map(r=>{
        const s=r.summary;
        return [r.name,money(r.point.equity),pnl(s.net_aud),money(s.fees_aud),
          num(s.wins)+" / "+num(s.closed),fixed(s.drawdown_pct)+"%",num(r.triggers),
          num(r.loss_breaches),r.loss_breaches ? "$"+r.worst_overrun_aud : missing];
      }));
    $("strategyCards").replaceChildren(...rows.map((r,i)=>{
      const card=node("article",null,"panel"), p=r.point;
      const header=node("div",null,"row"), values=node("dl");
      header.append(node("h3",r.name),node("strong",p.asset||"Cash","blue"));
      const status=[display(p.action),p.reason.replaceAll("_"," ")];
      if (r.summary.pending && p.action!=="pending") status.push("Pending");
      card.append(header,node("p",research[i][2]),node("p",status.filter(Boolean).join(" · "),"notice"));
      if (p.stop) card.append(node("p","Risk block · "+display(p.stop),"gold"));
      if (r.exit_reason) card.append(node("p","Exit triggered · "+display(r.exit_reason),"gold"));
      const metrics=[
        ["Position P&L",pnl(r.position_net_aud),tone(r.position_net_aud)],
        ["Peak P&L",pnl(r.peak_aud)],["Horizon",r.horizon_s==null?missing:period(r.horizon_s)],
        ["Loss budget",money(r.budget_aud)],["Exit floor",pnl(r.exit_floor_aud)]
      ];
      for (const [name,value,cls] of metrics) {
        const field=node("div");
        field.append(node("dt",name),node("dd",value,cls));
        values.append(field);
      }
      card.append(values);
      return card;
    }));
  }
  function costs() {
    const c=data.costs;
    set("costNote",data.profile+" · Taker "+bp(c.taker_bps)+" · Conversion "+bp(c.fx_bps)+
      " · Maker "+bp(c.maker_bps)+" · Alternative "+bp(c.alternate_bps)+
      ". These are fee assumptions. One basis point is 0.01%.");
    const card=(title,description,id)=>{
      const el=node("article",null,"panel"), scroll=node("div",null,"scroll");
      scroll.id=id;
      scroll.tabIndex=0;
      scroll.setAttribute("role","region");
      scroll.setAttribute("aria-label",title);
      el.append(node("h3",title),node("p",description),scroll);
      $("costResults").append(el);
    };
    if (!$("screen")) {
      card("Immediate round trip","Estimated costs for buying and selling a minimum lot with unchanged quotes. "+
        "The last column assumes USDT is already available and excludes both currency conversions.","screen");
      card("Net profit or loss · AUD","Same simulated fills, times and quantities. Maker pricing assumes the same fills were possible. "+
        "Retaining USDT reuses sale proceeds, funds shortfalls in AUD and includes estimated exit costs.","routes");
      card("Fees by scenario · AUD","Cumulative posted fees exclude future sales and conversion of any USDT still held.","charges");
      card("Turnover and currency exposure","Fees include posted charges only. Net results above also include estimated exit costs. "+
        "Holding USDT adds currency risk. A dash means there is insufficient evidence.","turnover");
    }
    table("screen",["Market","Minimum AUD","Taker","Maker","Alternative","Already in USDT"],
      c.screen.map(r=>[r.symbol,money(r.minimum_aud),bp(r.taker_bps),bp(r.maker_bps),
        bp(r.alternate_bps),bp(r.retained_bps)]));
    const active=c.accounts.findIndex(a=>a.id===data.id);
    const name=a=>labels[ids.indexOf(a.id)];
    table("routes",["Account","Fills","Closed","Original","Maker","Alternative","Retain USDT"],
      c.accounts.map(a=>[name(a),num(a.fills),num(a.closed),pnl(a.net_aud),pnl(a.maker_aud),
        pnl(a.alternate_aud),pnl(a.retained_aud)]),active);
    table("charges",["Account","Original","Maker","Alternative","Retain USDT"],
      c.accounts.map(a=>[name(a),money(a.fees_aud),money(a.maker_fees_aud),money(a.alternate_fees_aud),
        money(a.retained_fees_aud)]),active);
    table("turnover",["Account","Fills · last hour","Fees","Fee / fill","Held USDT",
      "Reused USDT","Exposure AUD"],c.accounts.map(a=>[name(a),num(a.fills_hour),money(a.fees_aud),
        money(a.fees_per_fill_aud),fixed(a.usdt,4),fixed(a.reused_usdt,4),
        money(a.exposure_aud)]),active);
  }
  function health() {
    set("run","Paper run "+data.run_id.slice(0,8)+" · Started "+full(data.start_ms)+" AEST");
    stats("coverage",[["Saved / scheduled",num(data.samples)+" / "+num(data.slot+1)],
      ["Missed intervals",num(data.slot+1-data.samples)],["Eligible / saved",num(data.eligible)+" / "+num(data.samples)],
      ["Eligible share",rate(data.eligible,data.samples)]]);
    set("healthNote","Most recent record · "+full(data.at_ms)+
      " AEST. Eligibility covers paired quotes. Each research horizon needs its own uninterrupted evidence.");
    stats("resources",[["Lab uptime",duration(data.now_ms-data.lab_start_ms)],
      ["Recorded span",duration(data.at_ms-data.start_ms)],["Paper ledger",fixed(data.ledger_bytes/1048576,1)+" MiB"],
      ["Disk free",fixed(data.free_bytes/1073741824,2)+" GiB",data.free_bytes<=1073741824?"gold":""]]);
  }
  function render() {
    if (!data) return;
    const a=selectedAccount();
    set("source","Paper research · "+date.format(data.at_ms));
    set("selected",a.name+" · "+data.profile);
    set("worth",money(a.point.equity));
    set("available",money(a.point.available_aud));
    set("assets",money(a.point.asset_aud));
    set("stamp",time(data.at_ms)+" AEST · "+(a.point.stop ? display(a.point.stop) :
      a.point.action==="gap" ? "Gap · "+display(a.point.reason) :
      "Latest AUD values after estimated exit costs"));
    $("stamp").className=a.point.stop || a.point.action==="gap" ? "gold" : "";
    for (const b of document.querySelectorAll("[data-view]")) {
      const show=b.dataset.view===current;
      b.setAttribute("aria-pressed",String(show));
      $(b.dataset.view).hidden=!show;
    }
    for (const id of ["accountControl","rangeControl","tracker"]) {
      $(id).hidden=current==="strategies";
    }
    ({learning,accounts,strategies,costs,health})[current]();
    draw();
    clockTick();
  }

  $("connect").addEventListener("click",connect);
  $("code").addEventListener("keydown",e=>{ if (e.key==="Enter") connect(); });
  $("lock").addEventListener("click",()=>lock());
  document.addEventListener("click",e=>{
    if (!data) return;
    if (e.target.dataset.view) {
      current=e.target.dataset.view;
      render();
    }
    if (e.target.id==="reset") { cursor=null; draw(); }
    if (e.target.id==="follow") { inspect=null; draw(); }
  });
  document.addEventListener("input",e=>{
    if (!data) return;
    if (e.target.id==="cursor") { cursor=history()[e.target.value]?.at_ms; draw(); }
    if (e.target.id==="inspect") { inspect=model(study()).history[e.target.value]?.start_ms; draw(); }
  });
  document.addEventListener("change",e=>{
    if (!session) return;
    const key=e.target.id;
    if (key==="account" || key==="profile") {
      data=cursor=inspect=null;
      $("dashboard").hidden=true;
      $("message").hidden=false;
      set("message","Loading verified history…");
      poll(session);
    } else if (key==="strategySeconds" && data?.fixed_strategies) {
      strategies();
    } else if (key==="range") {
      cursor=null;
      draw();
    } else if (["seconds","model","symbol"].includes(key)) {
      inspect=null;
      render();
    }
  });
  window.addEventListener("resize",draw);
  window.addEventListener("pagehide",()=>lock());
  document.addEventListener("visibilitychange",()=>{ if (!document.hidden) clockTick(); });
})();
