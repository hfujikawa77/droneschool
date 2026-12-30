"use strict";

const TRACK_LIMIT = 1000;
const LOG_LIMIT = 50;
const $ = (id) => document.getElementById(id);

// ---- 地図 ----
const map = L.map("map").setView([35.681236, 139.767125], 18);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap contributors",
}).addTo(map);
const track = L.polyline([], { color: "#d9480f", weight: 4 }).addTo(map);
const marker = L.marker([0, 0]).bindPopup("");
const target = L.circleMarker([0, 0], { radius: 8, color: "#1d4ed8" });
const gotoForm = $("goto-form");

function setTarget(latitude, longitude) {
  gotoForm.elements.latitude.value = latitude.toFixed(6);
  gotoForm.elements.longitude.value = longitude.toFixed(6);
}

map.on("click", (event) => {
  const { lat, lng } = event.latlng.wrap();
  setTarget(lat, lng);
  target.setLatLng([lat, lng]).addTo(map);
});

function showPosition({ latitude, longitude, altitude }) {
  if (latitude === 0 && longitude === 0) return; // まだ位置が届いていない
  const point = [latitude, longitude];
  if (!map.hasLayer(marker)) {
    marker.addTo(map);
    if (!gotoForm.elements.latitude.value) setTarget(latitude, longitude);
  }
  const last = track.getLatLngs().at(-1);
  if (last && last.lat === latitude && last.lng === longitude) {
    marker.setPopupContent(popupText(latitude, longitude, altitude));
    return;
  }
  marker.setLatLng(point).setPopupContent(popupText(latitude, longitude, altitude));
  track.addLatLng(point);
  if (track.getLatLngs().length > TRACK_LIMIT) {
    track.setLatLngs(track.getLatLngs().slice(-TRACK_LIMIT));
  }
  map.panTo(point, { animate: false });
}

function popupText(latitude, longitude, altitude) {
  return `緯度 ${latitude.toFixed(6)}<br>経度 ${longitude.toFixed(6)}<br>高度 ${altitude.toFixed(2)} m`;
}

// ---- 表示 ----
function badge(id, text, tone) {
  $(id).textContent = text;
  $(id).dataset.tone = tone;
}

function showState(state) {
  badge("connected", state.connected ? "接続中" : "未接続", state.connected ? "good" : "");
  badge("armed", state.armed ? "ARMED" : "DISARMED", state.armed ? "alert" : "");
  badge("mode", state.mode, "");
  $("altitude").textContent = state.altitude.toFixed(2);
  $("heading").textContent = Math.round(state.heading);
  $("latitude").textContent = state.latitude.toFixed(6);
  $("longitude").textContent = state.longitude.toFixed(6);
  showPosition(state);
}

function addLog(text) {
  const item = document.createElement("li");
  const time = document.createElement("time");
  time.textContent = new Date().toLocaleTimeString("ja-JP");
  item.append(time, text);
  $("log").prepend(item);
  while ($("log").children.length > LOG_LIMIT) $("log").lastChild.remove();
}

// ---- WebSocket ----
let socket;

function openSocket() {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  socket = new WebSocket(`${scheme}://${location.host}/ws`);
  socket.onopen = () => {
    track.setLatLngs([]);
    badge("server", "サーバー接続中", "good");
  };
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.type === "state") showState(message.state);
    else if (message.type === "status") addLog(message.message);
  };
  socket.onclose = () => {
    badge("server", "サーバー未接続", "alert");
    badge("connected", "未接続", "");
    setTimeout(openSocket, 3000);
  };
}

function send(command) {
  if (socket.readyState !== WebSocket.OPEN) {
    addLog("サーバーにつながっていないため、送れませんでした");
    return;
  }
  socket.send(JSON.stringify(command));
}

// 空欄は null のまま送り、サーバーが理由を返す(0 とみなさない)
const numberOf = (input) => (Number.isNaN(input.valueAsNumber) ? null : input.valueAsNumber);

function onSubmit(id, build) {
  $(id).addEventListener("submit", (event) => {
    event.preventDefault();
    send(build(event.target.elements));
  });
}

document.querySelectorAll("[data-command]").forEach((button) => {
  button.addEventListener("click", () => send({ type: button.dataset.command }));
});
onSubmit("mode-form", (form) => ({ type: "mode", mode: form.mode.value }));
onSubmit("takeoff-form", (form) => ({ type: "takeoff", altitude: numberOf(form.altitude) }));
onSubmit("goto-form", (form) => ({
  type: "goto",
  latitude: numberOf(form.latitude),
  longitude: numberOf(form.longitude),
  altitude: numberOf(form.altitude),
}));

openSocket();
