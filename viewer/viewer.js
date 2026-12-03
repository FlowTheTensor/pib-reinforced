// viewer.js – pib 4 im Browser: 3D-Modell, Schieberegler in Cerebra-Grad, ROS 2 über rosbridge.
//
// Aufbau
//   1. Modell laden (modell/pib4.json) und als three.js-Szene aufbauen
//   2. Schieberegler je Cerebra-Motor (modell/zuordnung.json)
//   3. rosbridge: Befehle senden und mitlesen
//
// Umrechnung Cerebra -> Zwilling (siehe pib_gelenke.py):
//   winkel_zwilling = vorzeichen * winkel_cerebra + versatz   (Grad)

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { STLLoader } from "three/addons/loaders/STLLoader.js";

const GRAD = Math.PI / 180;
const $ = (id) => document.getElementById(id);

// ------------------------------------------------------------------ 1. Szene
const behaelter = $("szene");
const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
renderer.setPixelRatio(window.devicePixelRatio);
behaelter.appendChild(renderer.domElement);

const szene = new THREE.Scene();
const kamera = new THREE.PerspectiveCamera(40, 1, 0.01, 20);
kamera.position.set(0.9, 1.15, 1.6);
const steuerung = new OrbitControls(kamera, renderer.domElement);
steuerung.target.set(0, 0.75, 0);
steuerung.update();

szene.add(new THREE.HemisphereLight(0xffffff, 0x8a8a8a, 1.6));
const sonne = new THREE.DirectionalLight(0xffffff, 1.8);
sonne.position.set(1.5, 3, 2);
szene.add(sonne);
const boden = new THREE.GridHelper(2, 20, 0x999999, 0xcccccc);
szene.add(boden);

// Webots: z oben, vorne = -y   ->   three.js: y oben, vorne = +z
const welt = new THREE.Group();
welt.rotation.x = -Math.PI / 2;
szene.add(welt);

const gelenkDrehung = {};   // Gelenkname im Zwilling -> { gruppe, achse, min, max }
const stlLader = new STLLoader();
const stlCache = {};

function achseWinkel(r) {
  const q = new THREE.Quaternion();
  q.setFromAxisAngle(new THREE.Vector3(r[0], r[1], r[2]).normalize(), r[3]);
  return q;
}

function aufbauen(knoten, eltern, stlOrdner) {
  if (knoten.art === "koerper") {
    const g = new THREE.Group();
    g.position.fromArray(knoten.pos);
    g.quaternion.copy(achseWinkel(knoten.rot));
    eltern.add(g);
    knoten.kinder.forEach((k) => aufbauen(k, g, stlOrdner));
  } else if (knoten.art === "teil") {
    const material = new THREE.MeshStandardMaterial({ color: new THREE.Color(...knoten.farbe), roughness: 0.75 });
    const mesh = new THREE.Mesh(new THREE.BufferGeometry(), material);
    eltern.add(mesh);
    const url = stlOrdner + knoten.stl;
    stlCache[url] ??= stlLader.loadAsync(url);
    stlCache[url].then((geo) => { geo.computeVertexNormals(); mesh.geometry = geo; });
  } else if (knoten.art === "gelenk") {
    // Drehung um die Achse durch den Ankerpunkt: verschieben – drehen – zurückschieben
    const hin = new THREE.Group(); hin.position.fromArray(knoten.anker);
    const dreh = new THREE.Group();
    const zurueck = new THREE.Group(); zurueck.position.fromArray(knoten.anker.map((v) => -v));
    eltern.add(hin); hin.add(dreh); dreh.add(zurueck);
    gelenkDrehung[knoten.name] = { gruppe: dreh, achse: new THREE.Vector3(...knoten.achse).normalize(),
                                   min: knoten.min, max: knoten.max };
    aufbauen(knoten.ende, zurueck, stlOrdner);
  }
}

function gelenkSetzen(name, rad) {
  const g = gelenkDrehung[name];
  if (!g) return;
  const w = Math.min(g.max, Math.max(g.min, rad));          // Grenzen wie im Zwilling
  g.gruppe.quaternion.setFromAxisAngle(g.achse, w);
}

function groesseAnpassen() {
  const { clientWidth: b, clientHeight: h } = behaelter;
  renderer.setSize(b, h, false);
  kamera.aspect = b / h;
  kamera.updateProjectionMatrix();
}
window.addEventListener("resize", groesseAnpassen);
renderer.setAnimationLoop(() => renderer.render(szene, kamera));

// ------------------------------------------------------------------ 2. Regler
let zuordnung;
const cerebra = {};          // Cerebra-Motor -> aktueller Winkel in Grad
const regler = {};           // Cerebra-Motor -> { input, anzeige }

function zwillingGrad(motor, grad) {
  const m = zuordnung.motoren[motor];
  return m.vorzeichen * grad + m.versatz;
}

function cerebraAusZwilling(motor, gradZwilling) {
  const m = zuordnung.motoren[motor];
  return (gradZwilling - m.versatz) / m.vorzeichen;
}

function motorSetzen(motor, grad, quelle) {
  grad = Math.max(-90, Math.min(90, grad));
  cerebra[motor] = grad;
  for (const g of zuordnung.motoren[motor].gelenke) gelenkSetzen(g, zwillingGrad(motor, grad) * GRAD);
  const r = regler[motor];
  if (r) { r.input.value = grad; r.anzeige.textContent = `${Math.round(grad)}°`; }
  if (quelle === "regler" && $("senden").checked) senden([motor]);
}

function reglerBauen() {
  const ziel = $("motoren");
  for (const gruppe of zuordnung.gruppen) {
    const d = document.createElement("details");
    if (gruppe.name === "Rechter Arm") d.open = true;
    d.innerHTML = `<summary>${gruppe.name}</summary>`;
    for (const motor of gruppe.motoren) {
      const m = zuordnung.motoren[motor];
      const zeile = document.createElement("div");
      zeile.className = "motor";
      zeile.innerHTML = `<span class="name">${motor}${m.geprueft ? "" : " <small>(Richtung ungeprüft)</small>"}</span>
        <span class="wert">0°</span><input type="range" min="-90" max="90" step="1" value="0">`;
      const input = zeile.querySelector("input");
      regler[motor] = { input, anzeige: zeile.querySelector(".wert") };
      input.addEventListener("input", () => motorSetzen(motor, +input.value, "vorschau"));
      input.addEventListener("change", () => motorSetzen(motor, +input.value, "regler"));   // erst beim Loslassen senden
      d.appendChild(zeile);
    }
    ziel.appendChild(d);
  }
}

function poseSetzen(werte) {
  const motoren = Object.keys(zuordnung.motoren);
  for (const motor of motoren) motorSetzen(motor, werte[motor] ?? 0, "pose");
  if ($("senden").checked) senden(motoren);
}

// ------------------------------------------------------------------ 3. rosbridge
let ros = null, dienst = null, thema = null;

function protokoll(richtung, text) {
  const p = $("protokoll");
  const zeile = document.createElement("div");
  zeile.className = richtung;
  zeile.textContent = `${new Date().toLocaleTimeString()} ${richtung === "aus" ? "→" : "←"} ${text}`;
  p.prepend(zeile);
  while (p.childElementCount > 80) p.lastChild.remove();
}

function status(text, verbunden, fehler = false) {
  $("status").className = verbunden ? "verbunden" : "";
  $("statustext").textContent = text;
  $("statustext").classList.toggle("fehler", fehler);
  $("verbinden").disabled = verbunden;
  $("trennen").disabled = !verbunden;
}

// Wert für ROS: Zwilling bekommt Zwilling-Winkel in Radiant, der echte pib Cerebra-Winkel
function rosWert(motor) {
  if ($("ziel").value === "zwilling") return zwillingGrad(motor, cerebra[motor]) * GRAD;
  return $("einheit").value === "rad" ? cerebra[motor] * GRAD : Math.round(cerebra[motor] * 100);
}

function rosNachCerebra(motor, wert) {
  if ($("ziel").value === "zwilling") return cerebraAusZwilling(motor, wert / GRAD);
  return $("einheit").value === "rad" ? wert / GRAD : wert / 100;
}

// Ein Motor pro Nachricht: passt zu alten (ein Punkt je Motor) und neuen pib-backends
function nachricht(motor) {
  return {
    joint_names: [motor],
    points: [{ positions: [rosWert(motor)], velocities: [], accelerations: [], effort: [],
               time_from_start: { sec: 0, nanosec: 1000000 } }],
  };
}

function senden(motoren) {
  if (!ros) return;
  for (const motor of motoren) {
    const n = nachricht(motor);
    const text = `${motor} = ${n.points[0].positions[0].toFixed(3)}`;
    if ($("ziel").value === "zwilling") {
      thema.publish(new ROSLIB.Message(n));
      protokoll("aus", `/joint_trajectory ${text}`);
    } else {
      dienst.callService(new ROSLIB.ServiceRequest({ joint_trajectory: n }),
        (antwort) => protokoll("ein", `/apply_joint_trajectory ${motor}: ${antwort.successful === false ? "abgelehnt" : "ok"}`),
        (fehler) => protokoll("ein", `/apply_joint_trajectory ${motor}: Fehler ${fehler}`));
      protokoll("aus", `/apply_joint_trajectory ${text}`);
    }
  }
}

function empfangen(msg) {
  if (!$("mitlesen").checked) return;
  const jt = msg.joint_trajectory ?? msg;               // manche Backends verpacken die Nachricht
  const namen = jt.joint_names ?? [];
  const punkte = jt.points ?? [];
  namen.forEach((motor, i) => {
    if (!zuordnung.motoren[motor]) return;
    // alt: ein Punkt je Motor (positions[0]); neu: ein Punkt mit allen Positionen
    const wert = punkte.length === namen.length ? punkte[i].positions[0] : punkte[0]?.positions[i];
    if (wert === undefined) return;
    motorSetzen(motor, rosNachCerebra(motor, wert), "ros");
    protokoll("ein", `/joint_trajectory ${motor} = ${Number(wert).toFixed(3)}`);
  });
}

function verbinden() {
  const url = $("url").value.trim();
  status("verbinde …", false);
  ros = new ROSLIB.Ros({ url });
  ros.on("connection", () => {
    status(`verbunden mit ${url}`, true);
    thema = new ROSLIB.Topic({ ros, name: "/joint_trajectory", messageType: "trajectory_msgs/JointTrajectory" });
    thema.subscribe(empfangen);
    dienst = new ROSLIB.Service({ ros, name: "/apply_joint_trajectory", serviceType: "datatypes/ApplyJointTrajectory" });
    protokoll("ein", `verbunden (${$("ziel").selectedOptions[0].text})`);
  });
  ros.on("error", () => status(`keine Verbindung zu ${url} – läuft rosbridge?`, false, true));
  ros.on("close", () => { if (ros) status("Verbindung getrennt", false); ros = null; });
}

function trennen() {
  if (thema) thema.unsubscribe();
  const r = ros; ros = null; r?.close();
  status("nicht verbunden", false);
}

// ------------------------------------------------------------------ Start
$("verbinden").onclick = verbinden;
$("trennen").onclick = trennen;
$("ziel").onchange = () => {
  $("einheitZeile").style.display = $("ziel").value === "echt" ? "" : "none";
  $("url").value = $("ziel").value === "echt" ? "ws://pib.local:9090" : "ws://localhost:9090";
};
$("ziel").onchange();
$("senden").onchange = () => {
  if ($("senden").checked && $("ziel").value === "echt" &&
      !confirm("Regler bewegen jetzt den echten pib. Arbeitsbereich frei?")) $("senden").checked = false;
};

const [modell, zuo] = await Promise.all([
  fetch("modell/pib4.json").then((r) => r.json()),
  fetch("modell/zuordnung.json").then((r) => r.json()),
]);
zuordnung = zuo;
aufbauen(modell.baum, welt, modell.stl_ordner);
reglerBauen();
$("null").onclick = () => poseSetzen({});
$("grund").onclick = () => poseSetzen(zuordnung.grundpose);
poseSetzen(zuordnung.grundpose);
groesseAnpassen();

// Für Tests und eigene Experimente in der Browser-Konsole
window.pib = { motorSetzen, poseSetzen, cerebra, gelenkDrehung };
