"use strict";
const $ = id => document.getElementById(id), view = $("view"), pen = view.getContext("2d");
let all = [], shown = [], now = null, boxes = [], tags = [], chosen = -1, drag = null, changed = false, choices = {};
const image = new Image();
const nobody = b => b.label === "nonplayer" || b.label === "screen";
const say = text => { $("message").textContent = text; };

async function api(path, method = "GET", data) {
  const r = await fetch("/api/" + path, {method, headers: {"X-Playertrain": "1", "Content-Type": "application/json"}, body: data && JSON.stringify(data)});
  const answer = await r.json();
  if (!r.ok) throw new Error(answer.error);
  return answer;
}
const run = work => async () => { try { await work(); } catch (e) { say(e.message); } };

function options(select, values, value) {
  select.replaceChildren(...values.map(v => new Option(v, v, false, v === value)));
  return select;
}

function draw() {
  pen.drawImage(image, 0, 0);
  pen.lineWidth = Math.max(2, view.width / 500);
  pen.font = `${Math.round(view.width / 55)}px sans-serif`;
  boxes.forEach((b, i) => {
    const [l, u, r, d] = b.box;
    pen.strokeStyle = pen.fillStyle = i === chosen ? "#ffd479" : b.label === "screen" ? "#79b8ff" : b.label === "nonplayer" ? "#ff7b72" : "#58d68d";
    pen.strokeRect(l, u, r - l, d - u);
    pen.fillText(`${i + 1} ${b.label}${b.player === "none" ? "" : " " + b.player}${b.aiming === "yes" ? " aims" : ""}${b.shooter ? " SHOOTER" : ""}`, l, Math.max(u - 5, view.width / 55));
    if (i === chosen) for (const [x, y] of [[l, u], [r, u], [l, d], [r, d]]) pen.fillRect(x - grab() / 3, y - grab() / 3, grab() / 1.5, grab() / 1.5);
  });
}
const grab = () => 12 * view.width / view.clientWidth;  // corner size: 12 screen pixels

function rows() {
  $("boxes").replaceChildren(...boxes.map((b, i) => {
    const row = document.createElement("div"), number = document.createElement("button"), remove = document.createElement("button");
    row.className = i === chosen ? "on" : "";
    number.textContent = i + 1;
    number.title = "Choose this box";
    number.onclick = () => { chosen = i; update(); };
    row.append(number);
    for (const [key, values] of [["label", choices.labels], ["player", choices.players], ["aiming", choices.aiming]]) {
      const select = options(document.createElement("select"), values, b[key]);
      select.title = key;
      select.disabled = nobody(b) && key !== "label";
      select.onchange = () => {
        b[key] = select.value;
        if (nobody(b)) Object.assign(b, {player: "none", aiming: "no", shooter: false});
        update(true);
      };
      row.append(select);
    }
    const shooter = document.createElement("label"), tick = document.createElement("input");
    Object.assign(tick, {type: "checkbox", checked: b.shooter, disabled: nobody(b)});
    tick.onchange = () => { boxes.forEach(o => { o.shooter = o === b && tick.checked; }); update(true); };
    shooter.append(tick, " shooter");
    remove.textContent = "Delete";
    remove.onclick = () => { boxes.splice(i, 1); chosen = -1; update(true); };
    row.append(shooter, remove);
    return row;
  }));
}
function ticks() {
  $("tags").replaceChildren(...choices.tags.map(t => {
    const label = document.createElement("label"), tick = document.createElement("input");
    Object.assign(tick, {type: "checkbox", checked: tags.includes(t)});
    tick.onchange = () => { tags = tags.filter(o => o !== t).concat(tick.checked ? [t] : []); changed = true; };
    label.append(tick, " " + t);
    return label;
  }));
}
function update(edit = false) { changed ||= edit; draw(); rows(); }

function point(e) {
  const r = view.getBoundingClientRect();
  return [Math.min(Math.max((e.clientX - r.left) * view.width / r.width, 0), view.width), Math.min(Math.max((e.clientY - r.top) * view.height / r.height, 0), view.height)].map(Math.round);
}
view.onpointerdown = e => {
  if (!now) return;
  const [x, y] = point(e), near = (a, b) => Math.abs(a - b) <= grab(), b = boxes[chosen]?.box;
  if (b && (near(x, b[0]) || near(x, b[2])) && (near(y, b[1]) || near(y, b[3]))) drag = [near(x, b[0]) ? b[2] : b[0], near(y, b[1]) ? b[3] : b[1], chosen];
  else drag = [x, y, -1];
  view.setPointerCapture(e.pointerId);
};
view.onpointermove = e => {
  if (!drag) return;
  const [x, y] = point(e), [a, b, i] = drag, box = [Math.min(a, x), Math.min(b, y), Math.max(a, x), Math.max(b, y)];
  if (box[2] - box[0] < 6 || box[3] - box[1] < 6) return;
  if (i < 0) { boxes.push({box, label: "person", player: "none", aiming: "unclear", shooter: false}); chosen = drag[2] = boxes.length - 1; changed = true; }
  else boxes[i].box = box;
  update(true);
};
view.onpointerup = e => {
  if (drag && drag[2] < 0) {  // a click chooses the smallest box under it
    const [x, y] = point(e), size = b => (b[2] - b[0]) * (b[3] - b[1]);
    const under = boxes.map((b, i) => i).filter(i => { const [l, u, r, d] = boxes[i].box; return x >= l && x <= r && y >= u && y <= d; });
    chosen = under.sort((a, b) => size(boxes[a].box) - size(boxes[b].box))[0] ?? -1;
    update();
  }
  drag = null;
};

async function open(key) {
  if (changed && !confirm("Leave this picture without saving?")) { $("list").value = now.id; return; }
  const p = all.find(p => p.id === key);
  if (!p) return;
  const label = await api("pictures/" + key);
  image.src = `/picture/${key}.jpg`;
  await image.decode();
  now = p; boxes = label.boxes; tags = label.tags; chosen = -1; changed = false;
  view.width = image.naturalWidth; view.height = image.naturalHeight;
  $("list").value = key; $("time").value = p.time;
  say(label.verified ? `Verified by ${label.verified_by}` : boxes.length ? "Proposal or draft: not verified yet" : "No boxes yet");
  update(); ticks(); await events();
}
function fill() {
  shown = all.filter(p => !$("filter").value || !p.verified || p === now);
  $("list").replaceChildren(...shown.map(p => new Option(`${p.verified ? "✓ " : ""}${p.match} ${p.time.toFixed(2)} s (${p.split})`, p.id)));
  if (now) $("list").value = now.id;
  $("count").textContent = `${all.filter(p => p.verified).length} of ${all.length} verified`;
}
const step = by => run(async () => { const p = shown[shown.indexOf(now) + by]; if (p) await open(p.id); else say("No more pictures"); });

async function save(name) {
  if (!now) return;
  const label = await api("pictures/" + now.id, "PUT", {boxes, tags, verified_by: name});
  changed = false; now.verified = label.verified; fill();
  if (name) await step(1)(); else say("Saved as draft");
}
async function events() {
  const mine = (await api("events")).filter(e => e.match === now.match);
  $("events").replaceChildren(...mine.map(e => {
    const row = document.createElement("li"), remove = document.createElement("button");
    row.textContent = `${e.time} s ${e.type}${e.observable ? "" : " (cannot be seen)"}, ${e.by} `;
    remove.textContent = "Delete";
    remove.onclick = run(async () => { await api("events/" + e.id, "DELETE"); await events(); });
    row.append(remove);
    return row;
  }));
}
$("list").onchange = run(() => open($("list").value));
$("filter").onchange = fill;
$("back").onclick = step(-1);
$("next").onclick = step(1);
$("draft").onclick = run(() => save(""));
$("verify").onclick = run(async () => {
  const name = $("name").value.trim();
  if (!name) { $("name").focus(); throw new Error("Write your name first. It says who checked these boxes."); }
  await save(name);
});
$("mark").onclick = run(async () => {
  await api("events", "POST", {picture: now?.id, time: $("time").valueAsNumber, type: $("kind").value, observable: $("seen").checked, by: $("name").value.trim()});
  await events();
});
addEventListener("beforeunload", e => { if (changed) e.preventDefault(); });
run(async () => {
  choices = await api("pictures");
  all = choices.pictures;
  options($("kind"), choices.events);
  fill();
  if (all.length) await open(all[0].id); else say("No pictures yet. Run extract first.");
})();
