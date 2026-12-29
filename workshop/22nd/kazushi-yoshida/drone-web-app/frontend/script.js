"use strict";

const TRACK_LIMIT = 1000; // 軌跡に残す点の上限
const LOG_LIMIT = 50;
const $ = (id) => document.getElementById(id);

// ---- 地図 ----

const map = L.map("map").setView([35.681236, 139.767125], 17);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap contributors",
}).addTo(map);
new ResizeObserver(() => map.invalidateSize()).observe($("map"));

const marker = L.marker([0, 0]).bindPopup("");
const track = L.polyline([], { color: "#d9480f", weight: 3 }).addTo(map);
let points = [];

function updateMap({ latitude, longitude, altitude }) {
  if (latitude === 0 && longitude === 0) return; // まだ位置を受け取っていない
  const position = [latitude, longitude];
  const last = points[points.length - 1];
  if (last && last[0] === latitude && last[1] === longitude && marker.getPopup().altitude === altitude) return;

  marker.setLatLng(position).addTo(map);
  marker.setPopupContent(
    `緯度 ${latitude.toFixed(6)}<br>経度 ${longitude.toFixed(6)}<br>高度 ${altitude.toFixed(2)} m`);
  marker.getPopup().altitude = altitude;
  points.push(position);
  if (points.length > TRACK_LIMIT) points.shift();
  track.setLatLngs(points);
  map.setView(position, map.getZoom(), { animate: false });
}

// ---- 表示 ----

let state = null;

function render(next) {
  state = next;
  $("connected").textContent = state.connected ? "接続中" : "未接続";
  $("connected").classList.toggle("good", state.connected);
  $("armed").textContent = state.armed ? "ARMED" : "DISARMED";
  $("armed").classList.toggle("alert", state.armed);
  $("mode").textContent = state.mode;
  $("latitude").textContent = state.latitude.toFixed(6);
  $("longitude").textContent = state.longitude.toFixed(6);
  $("altitude").textContent = state.altitude.toFixed(2);
  $("heading").textContent = Math.round(state.heading);
  updateMap(state);
}

function log(message) {
  const item = document.createElement("li");
  const time = document.createElement("time");
  time.textContent = new Date().toLocaleTimeString("ja-JP");
  item.append(time, message);
  $("log").prepend(item);
  while ($("log").childElementCount > LOG_LIMIT) $("log").lastChild.remove();
}

// ---- WebSocket ----

let ws;

function openSocket() {
  ws = new WebSocket(`ws://${window.location.host}/ws`);
  ws.onopen = () => {
    points = [];
    track.setLatLngs([]);
    $("server").textContent = "サーバー接続中";
    $("server").classList.add("good");
  };
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "state") render(msg.state);
    if (msg.type === "status") log(msg.message);
  };
  ws.onclose = () => {
    $("server").textContent = "サーバー未接続";
    $("server").classList.remove("good");
    if (state) render({ ...state, connected: false, armed: false, mode: "UNKNOWN" });
    setTimeout(openSocket, 3000);
  };
}

function send(command) {
  if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(command));
  else log("サーバーに接続していないため、送信できません");
}

// ---- 操作 ----

// 空欄は null のまま送り、サーバー側の検証で理由を返してもらう
const value = (form, name) => (form.elements[name].value === "" ? null : Number(form.elements[name].value));

function onSubmit(id, build) {
  $(id).addEventListener("submit", (event) => {
    event.preventDefault();
    send(build(event.currentTarget));
  });
}

$("connect").addEventListener("click", () => send({ type: "connect" }));
document.querySelectorAll("[data-command]").forEach((button) => {
  button.addEventListener("click", () => send({ type: button.dataset.command }));
});
onSubmit("mode-form", (form) => ({ type: "mode", mode: form.elements.mode.value }));
onSubmit("takeoff-form", (form) => ({ type: "takeoff", altitude: value(form, "altitude") }));
onSubmit("goto-form", (form) => ({
  type: "goto",
  latitude: value(form, "latitude"),
  longitude: value(form, "longitude"),
  altitude: value(form, "altitude"),
}));
$("use-current").addEventListener("click", () => {
  if (!state || (state.latitude === 0 && state.longitude === 0)) return log("現在地をまだ受信していません");
  $("goto-form").elements.latitude.value = state.latitude.toFixed(6);
  $("goto-form").elements.longitude.value = state.longitude.toFixed(6);
});

openSocket();
