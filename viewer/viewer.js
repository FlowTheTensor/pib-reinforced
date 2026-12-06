// viewer.js – pib 4 im Browser: 3D-Modell, Hand mit der Maus ziehen (inverse Kinematik),
// Regler in Cerebra-Grad, ROS 2 über rosbridge.
//
// Aufbau
//   1. Szene und Modell (modell/pib4.json)
//   2. Motoren und Regler (modell/zuordnung.json), Umrechnung Cerebra -> Zwilling:
//        winkel_zwilling = vorzeichen * winkel_cerebra + versatz   (Grad, siehe gemeinsam/pib_gelenke.py)
//   3. Hand ziehen: inverse Kinematik (gedämpfte kleinste Quadrate) + Kollisionswarnung
//   4. rosbridge: Pose weich an den Roboter schicken, Befehle mitlesen

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { STLLoader } from "three/addons/loaders/STLLoader.js";
import { uebergabeEinrichten } from "./uebergabe.js";
import { lidMaterial, STIMMUNGEN, neuesLid, blinzler, liderNachfuehren, LID_BREITE, LID_HOEHE } from "../augen/lider.js";

const GRAD = Math.PI / 180;
const $ = (id) => document.getElementById(id);
const speicher = {                                    // Einstellungen merken (falls erlaubt)
  lesen: (k, std) => { try { return localStorage.getItem("pib." + k) ?? std; } catch { return std; } },
  schreiben: (k, v) => { try { localStorage.setItem("pib." + k, v); } catch { /* egal */ } },
};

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

const himmel = new THREE.HemisphereLight(0xffffff, 0x8a8a8a, 1.6);
const sonne = new THREE.DirectionalLight(0xffffff, 1.8);
sonne.position.set(1.5, 3, 2);
for (const l of [himmel, sonne]) { l.layers.enableAll(); szene.add(l); }   // Licht auch in den Handfenstern
// Bodengitter in den Farben des Farbschemas (Schalter oben rechts, lib/farbschema.js)
let gitter = null;
function gitterFaerben() {
  const dunkel = window.farbschema ? window.farbschema.istDunkel() : true;
  if (gitter) { szene.remove(gitter); gitter.dispose(); }
  gitter = dunkel ? new THREE.GridHelper(2, 20, 0x6b1520, 0x1f2b38) : new THREE.GridHelper(2, 20, 0xf3cdd4, 0xd3dde6);
  szene.add(gitter);
}
gitterFaerben();
document.addEventListener("farbschemawechsel", gitterFaerben);

// Webots: z oben, vorne = -y   ->   three.js: y oben, vorne = +z
const welt = new THREE.Group();
welt.rotation.x = -Math.PI / 2;
szene.add(welt);

const gelenkDrehung = {};   // Gelenkname im Zwilling -> { gruppe, achse, min, max }
const koerper = {};         // Bauteilname -> three.js-Gruppe
const greifbar = [];        // Meshes der Hände (zum Anfassen)
const stlLader = new STLLoader();
const stlCache = {};

function achseWinkel(r) {
  return new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(r[0], r[1], r[2]).normalize(), r[3]);
}

// Farben wie am echten pib 4 (Foto): weiß gedruckt, Gelenkteile grau, Fingerkuppen rot.
// Die Grenzen beziehen sich auf die Koordinaten in den STL-Dateien (Arm zeigt dort nach −z).
const FARBE = { weiss: new THREE.Color("#ecedef"), grau: new THREE.Color("#9a9ea4"), rot: new THREE.Color("#d8283c"),
                schwarz: new THREE.Color("#141518") };
const FARBEN = {
  "urdf_shoulder_horizontal.stl": () => "grau",                  // Schulter-Bügel
  "urdf_elbow-lower.stl": () => "grau",                          // Ellbogen
  // Gesicht: vertiefte Fläche hinter dem weißen Rahmen (Bildschirm und Mund) schwarz
  "urdf_head.stl": (x, y, z) => (y > -0.0945 && y < -0.04 && Math.abs(x) < 0.08 && z > 0.065 && z < 0.232 ? "schwarz" : "weiss"),
  "urdf_finger_distal.stl": (x, y, z) => (z < -0.627 ? "rot" : "weiss"),   // Fingerkuppen (ca. 1,3 cm)
};

function faerben(stl, geo) {
  geo.computeVertexNormals();
  const pos = geo.attributes.position, farben = new Float32Array(pos.count * 3);
  const regel = FARBEN[stl] ?? (() => "weiss");
  // je Dreieck eine Farbe (nach seinem Mittelpunkt) – so entstehen scharfe Kanten statt Verläufen
  for (let i = 0; i + 2 < pos.count; i += 3) {
    let x = 0, y = 0, z = 0;
    for (let k = i; k < i + 3; k++) { x += pos.getX(k) / 3; y += pos.getY(k) / 3; z += pos.getZ(k) / 3; }
    const f = FARBE[regel(x, y, z)];
    for (let k = i; k < i + 3; k++) f.toArray(farben, k * 3);
  }
  geo.setAttribute("color", new THREE.BufferAttribute(farben, 3));
  return geo;
}

// Rumpf: wenige, sehr große Dreiecke – Färben je Dreieck reicht dort nicht. Stattdessen entscheidet
// der Shader je Bildpunkt: unterhalb der Höhe z (STL-Koordinaten) grau.
function unterhalbGrau(material, z) {
  material.onBeforeCompile = (shader) => {
    shader.uniforms.grenzeZ = { value: z };
    shader.uniforms.grau = { value: FARBE.grau };
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying float vLokalZ;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvLokalZ = position.z;");
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", "#include <common>\nvarying float vLokalZ;\nuniform float grenzeZ;\nuniform vec3 grau;")
      .replace("#include <color_fragment>", "#include <color_fragment>\nif (vLokalZ < grenzeZ) diffuseColor.rgb = grau;");
  };
}

function aufbauen(knoten, eltern, stlOrdner, hand, gelenk = null) {
  if (knoten.art === "koerper") {
    const g = new THREE.Group();
    g.position.fromArray(knoten.pos);
    g.quaternion.copy(achseWinkel(knoten.rot));
    eltern.add(g);
    if (!knoten.name) g.userData.optik = true;          // unbenannter Körper = nur Aussehen (STL-Teil)
    if (knoten.name) {
      koerper[knoten.name] = g;
      if (knoten.name === "urdf_palm_right") hand = "rechts";
      if (knoten.name === "urdf_palm_left") hand = "links";
      if (knoten.name === "urdf_head_base") hand = "kopf";   // Kopf ist ebenfalls greifbar
    }
    knoten.kinder.forEach((k) => aufbauen(k, g, stlOrdner, hand, gelenk));
  } else if (knoten.art === "teil") {
    // Farbe kommt aus den Eckpunkten (siehe FARBEN); der Zwilling färbt fast alles gleich hellgrau,
    // nur abweichende Teile (Kamera schwarz) behalten ihre Modellfarbe.
    const standard = knoten.farbe.every((v) => Math.abs(v - 0.9) < 0.01);
    const material = new THREE.MeshStandardMaterial({ color: standard ? 0xffffff : new THREE.Color(...knoten.farbe),
                                                      roughness: 0.75, vertexColors: true });
    if (knoten.stl === "urdf_body.stl") unterhalbGrau(material, -0.405);   // Band unten am Rumpf und Sockel
    if (knoten.stl === "urdf_head.stl") gesichtGruppe = eltern;             // hier kommen die Bildschirm-Augen hin
    const mesh = new THREE.Mesh(new THREE.BufferGeometry(), material);
    eltern.add(mesh);
    if (hand) { mesh.userData.hand = hand; mesh.userData.gelenk = gelenk; greifbar.push(mesh); }
    if (hand === "rechts" || hand === "links") mesh.layers.enable(hand === "rechts" ? 1 : 2);   // für die Handfenster
    const url = stlOrdner + knoten.stl;
    stlCache[url] ??= stlLader.loadAsync(url).then((geo) => faerben(knoten.stl, geo));
    stlCache[url].then((geo) => { mesh.geometry = geo; });
  } else if (knoten.art === "gelenk") {
    // Drehung um die Achse durch den Ankerpunkt: verschieben – drehen – zurückschieben
    const hin = new THREE.Group(); hin.position.fromArray(knoten.anker);
    const dreh = new THREE.Group();
    const zurueck = new THREE.Group(); zurueck.position.fromArray(knoten.anker.map((v) => -v));
    eltern.add(hin); hin.add(dreh); dreh.add(zurueck);
    gelenkDrehung[knoten.name] = { gruppe: dreh, achse: new THREE.Vector3(...knoten.achse).normalize(),
                                   min: knoten.min, max: knoten.max };
    aufbauen(knoten.ende, zurueck, stlOrdner, hand, knoten.name);
  }
}

function gelenkSetzen(name, rad) {
  const g = gelenkDrehung[name];
  if (!g) return;
  g.gruppe.quaternion.setFromAxisAngle(g.achse, Math.min(g.max, Math.max(g.min, rad)));
}

function groesseAnpassen() {
  const { clientWidth: b, clientHeight: h } = behaelter;
  renderer.setSize(b, h, false);
  kamera.aspect = b / h;
  kamera.updateProjectionMatrix();
}
window.addEventListener("resize", groesseAnpassen);
renderer.setAnimationLoop(() => { gesichtAktualisieren(); renderer.render(szene, kamera); handfensterZeichnen(); });

// ------------------------------------------------------------------ 2. Motoren und Regler
let zuordnung;
const cerebra = {};          // Cerebra-Motor -> aktueller Winkel in Grad (Anzeige)
const gesendet = {};         // Cerebra-Motor -> zuletzt an den Roboter geschickter Winkel
const regler = {};           // Cerebra-Motor -> { input, anzeige }
const grenzen = {};          // Cerebra-Motor -> [min, max] in Grad (Cerebra ±90 und Modellgrenzen)

const ARME = {
  rechts: { hand: "urdf_palm_right", teile: ["urdf_elbow-lower_2", "urdf_forearm_2", "urdf_palm_right"],
            motoren: ["shoulder_vertical_right", "shoulder_horizontal_right", "upper_arm_right_rotation",
                      "elbow_right", "lower_arm_right_rotation", "wrist_right"] },
  links: { hand: "urdf_palm_left", teile: ["urdf_elbow-lower", "urdf_forearm", "urdf_palm_left"],
           motoren: ["shoulder_vertical_left", "shoulder_horizontal_left", "upper_arm_left_rotation",
                     "elbow_left", "lower_arm_left_rotation", "wrist_left"] },
  // Kopf: angefasster Punkt folgt der Maus, dafür drehen und neigen (keine Kollisionsprüfung nötig)
  kopf: { hand: "urdf_head", teile: [], motoren: ["turn_head_motor", "tilt_forward_motor"] },
};

function zwillingGrad(motor, grad) {
  const m = zuordnung.motoren[motor];
  return m.vorzeichen * grad + m.versatz;
}

function cerebraAusZwilling(motor, gradZwilling) {
  const m = zuordnung.motoren[motor];
  return (gradZwilling - m.versatz) / m.vorzeichen;
}

function grenzenBerechnen() {
  for (const motor of Object.keys(zuordnung.motoren)) {
    let [lo, hi] = [-90, 90];
    for (const g of zuordnung.motoren[motor].gelenke) {
      const gl = gelenkDrehung[g];
      if (!gl) continue;
      const a = cerebraAusZwilling(motor, gl.min / GRAD), b = cerebraAusZwilling(motor, gl.max / GRAD);
      lo = Math.max(lo, Math.min(a, b)); hi = Math.min(hi, Math.max(a, b));
    }
    grenzen[motor] = [lo, hi];
  }
}

function begrenzen(motor, grad) {
  const [lo, hi] = grenzen[motor] ?? [-90, 90];
  return Math.min(hi, Math.max(lo, grad));
}

// Setzt nur das Modell (schnell, für die IK). anzeigen() bringt Regler und Warnung nach.
function motorRoh(motor, grad) {
  cerebra[motor] = grad;
  for (const g of zuordnung.motoren[motor].gelenke) gelenkSetzen(g, zwillingGrad(motor, grad) * GRAD);
}

function motorSetzen(motor, grad) {
  motorRoh(motor, begrenzen(motor, grad));
  anzeigen([motor]);
}

function anzeigen(motoren) {
  for (const motor of motoren) {
    const r = regler[motor];
    if (r) { r.input.value = cerebra[motor]; r.anzeige.textContent = `${Math.round(cerebra[motor])}°`; }
  }
  kollisionPruefen();
}

function reglerBauen() {
  const ziel = $("motoren");
  for (const gruppe of zuordnung.gruppen) {
    const d = document.createElement("details");
    d.innerHTML = `<summary>${gruppe.name}</summary>`;
    for (const motor of gruppe.motoren) {
      const m = zuordnung.motoren[motor];
      const [lo, hi] = grenzen[motor];
      const zeile = document.createElement("div");
      zeile.className = "motor";
      zeile.innerHTML = `<span class="name">${motor}${m.geprueft ? "" : " <small>(Richtung ungeprüft)</small>"}</span>
        <span class="wert">0°</span><input type="range" min="${Math.ceil(lo)}" max="${Math.floor(hi)}" step="1" value="0">`;
      const input = zeile.querySelector("input");
      regler[motor] = { input, anzeige: zeile.querySelector(".wert") };
      input.addEventListener("input", () => motorSetzen(motor, +input.value));
      input.addEventListener("change", () => { if ($("autoSenden").checked) senden([motor]); });
      d.appendChild(zeile);
    }
    ziel.appendChild(d);
  }
}

function poseSetzen(werte) {
  for (const motor of Object.keys(zuordnung.motoren)) motorRoh(motor, begrenzen(motor, werte[motor] ?? 0));
  anzeigen(Object.keys(zuordnung.motoren));
}

// ------------------------------------------------------------------ 3. Hand ziehen (inverse Kinematik)
//
// Gesucht: Gelenkwinkel, mit denen der angefasste Punkt der Hand am Mauszeiger liegt.
// Verfahren: gedämpfte kleinste Quadrate (Levenberg-Marquardt) mit numerischer Jacobi-Matrix.
//   J  = wie stark sich die Hand bewegt, wenn ein Gelenk ein wenig dreht (je Gelenk eine Spalte)
//   Δθ = Jᵀ (J Jᵀ + λ² I)⁻¹ · Fehler       – λ dämpft, damit nichts wild springt

function loesen(A, b) {                       // Gauß-Elimination für kleine Gleichungssysteme
  const n = b.length, M = A.map((z, i) => [...z, b[i]]);
  for (let i = 0; i < n; i++) {
    let p = i;
    for (let k = i + 1; k < n; k++) if (Math.abs(M[k][i]) > Math.abs(M[p][i])) p = k;
    [M[i], M[p]] = [M[p], M[i]];
    for (let k = i + 1; k < n; k++) {
      const f = M[k][i] / M[i][i];
      for (let j = i; j <= n; j++) M[k][j] -= f * M[i][j];
    }
  }
  const x = new Array(n).fill(0);
  for (let i = n - 1; i >= 0; i--) {
    let s = M[i][n];
    for (let j = i + 1; j < n; j++) s -= M[i][j] * x[j];
    x[i] = s / M[i][i];
  }
  return x;
}

const DREH_GEWICHT = 0.15;                   // 1 rad Drehfehler zählt wie 15 cm Lagefehler

function handLage(arm, lokal) {              // Punkt (Welt) und Drehung der Hand
  welt.updateMatrixWorld(true);
  const h = koerper[ARME[arm].hand];
  return { p: h.localToWorld(lokal.clone()), q: h.getWorldQuaternion(new THREE.Quaternion()) };
}

function fehlerVektor(lage, ziel, zielQ) {
  const e = [ziel.x - lage.p.x, ziel.y - lage.p.y, ziel.z - lage.p.z];
  if (zielQ) {                                // Drehfehler als Drehvektor
    const d = zielQ.clone().multiply(lage.q.clone().invert());
    if (d.w < 0) { d.x = -d.x; d.y = -d.y; d.z = -d.z; d.w = -d.w; }
    const s = Math.sqrt(1 - Math.min(1, d.w * d.w)), w = 2 * Math.acos(Math.min(1, d.w));
    const f = s > 1e-6 ? w / s : 2;
    e.push(d.x * f * DREH_GEWICHT, d.y * f * DREH_GEWICHT, d.z * f * DREH_GEWICHT);
  }
  return e;
}

// Ellbogen beim Ziehen nie strecken oder überstrecken. Im Modell ist der Arm bei Cerebra-Ellbogen
// 45° gerade (bei 0 steht der Unterarm 45° schräg); die Grundpose (55°) ist darin schon 10° überstreckt.
// Bei gestrecktem Arm kann die Rechnung die Hand nur heranholen, indem sie den Ellbogen beugt – in
// beide Richtungen gleich gut. Wählt sie das Überstrecken, läuft der Ellbogen in den Anschlag (57°)
// und bleibt dort hängen. Darum beim Ziehen höchstens 30° (deutlich gebeugt, auch links sicher).
// Gemeint sind Zwilling-Winkel (Ellbogen ≥ −30°, gebeugt ist bei beiden Armen positiv). In Cerebra hängt
// die Richtung davon ab, ob der Motor dort invertiert ist (rechts: höchstens +30°, links: mindestens −30°).
const ELLBOGEN_IK_MAX = 30;
function ikGrenzen(m) {
  const [lo, hi] = grenzen[m];
  if (!m.startsWith("elbow_")) return [lo, hi];
  const vz = zuordnung.motoren[m].vorzeichen;
  return vz < 0 ? [lo, Math.min(hi, ELLBOGEN_IK_MAX)] : [Math.max(lo, -ELLBOGEN_IK_MAX), hi];
}

// Spiegelung der Gelenkachsen im Zwilling (Geometrie des Modells, unabhängig von Cerebra):
// Für die gespiegelte Haltung gilt Zwilling links = SPIEGEL · Zwilling rechts (sv, sh, ua, el, la, wr).
const SPIEGEL = [-1, -1, -1, 1, -1, 1];
function rechtsZuLinks(pose) {             // Cerebra-Werte für den rechten Arm -> gespiegelte für links
  const aus = {};
  ARME.rechts.motoren.forEach((m, i) => {
    if (!(m in pose)) return;
    const l = ARME.links.motoren[i];
    aus[l] = pose[m] * zuordnung.motoren[m].vorzeichen * SPIEGEL[i] / zuordnung.motoren[l].vorzeichen;
  });
  return aus;
}

function ik(arm, lokal, ziel, zielQ, runden = 15) {
  const motoren = zielQ ? ARME[arm].motoren : ARME[arm].motoren.slice(0, 5);   // ohne Ausrichtung: Handgelenk bleibt
  const lambda = 0.03, schritt = 0.5;        // Dämpfung (m bzw. m/rad), Ableitungsschritt (Grad)
  for (const m of motoren) { const [lo, hi] = ikGrenzen(m); motorRoh(m, Math.min(hi, Math.max(lo, cerebra[m]))); }
  for (let r = 0; r < runden; r++) {
    const lage = handLage(arm, lokal);
    const e = fehlerVektor(lage, ziel, zielQ);
    if (Math.hypot(...e) < 0.001) break;
    const J = motoren.map((m) => {                       // Spalte je Motor: Änderung je Radiant
      const alt = cerebra[m];
      const h = alt + schritt > ikGrenzen(m)[1] ? -schritt : schritt;   // an der Grenze nach innen ableiten
      motorRoh(m, alt + h);
      const neu = handLage(arm, lokal);
      motorRoh(m, alt);
      const e2 = fehlerVektor(neu, ziel, zielQ);
      return e.map((v, i) => (v - e2[i]) / (h * GRAD));
    });
    // Gelenke, die an ihrer Grenze stehen und weiter hinaus wollen, festhalten und ohne sie neu
    // rechnen – sonst „verbraucht“ die Rechnung die Bewegung an einem Gelenk, das nicht kann.
    const frei = motoren.map(() => true);
    let d = [];
    for (let versuch = 0; versuch < motoren.length; versuch++) {
      const n = e.length;
      const A = Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) =>
        J.reduce((s, sp, k) => s + (frei[k] ? sp[i] * sp[j] : 0), 0) + (i === j ? lambda * lambda : 0)));
      const y = loesen(A, e);
      d = J.map((sp, k) => (frei[k] ? sp.reduce((s, v, i) => s + v * y[i], 0) / GRAD : 0));   // in Grad
      let neuFest = false;
      motoren.forEach((m, k) => {
        const [lo, hi] = ikGrenzen(m);
        if (frei[k] && ((cerebra[m] >= hi - 0.01 && d[k] > 0) || (cerebra[m] <= lo + 0.01 && d[k] < 0))) {
          frei[k] = false; neuFest = true;
        }
      });
      if (!neuFest) break;
    }
    // Nebenziel: Gelenke von ihren Grenzen fernhalten, ohne die Hand zu verschieben
    // (Bewegung im „Nullraum“: z minus der Anteil, der die Hand bewegen würde).
    // Sonst läuft ein Gelenk früh an den Anschlag, und der Arm findet nicht mehr heraus.
    const z = motoren.map((m, k) => {
      const [lo, hi] = ikGrenzen(m), mitte = (lo + hi) / 2;
      return frei[k] ? 0.1 * (mitte - cerebra[m]) * GRAD : 0;            // rad
    });
    const Jz = e.map((_, i) => J.reduce((s, sp, k) => s + sp[i] * z[k], 0));
    const A2 = Array.from({ length: e.length }, (_, i) => Array.from({ length: e.length }, (_, j) =>
      J.reduce((s, sp, k) => s + (frei[k] ? sp[i] * sp[j] : 0), 0) + (i === j ? lambda * lambda : 0)));
    const y2 = loesen(A2, Jz);
    motoren.forEach((m, k) => { if (frei[k]) d[k] += (z[k] - J[k].reduce((s, v, i) => s + v * y2[i], 0)) / GRAD; });
    const groesst = Math.max(...d.map(Math.abs));
    const f = groesst > 5 ? 5 / groesst : 1;             // höchstens 5° pro Runde, Richtung bleibt
    motoren.forEach((m, k) => { const [lo, hi] = ikGrenzen(m); motorRoh(m, Math.min(hi, Math.max(lo, cerebra[m] + d[k] * f))); });
  }
}

// Beim Ziehen: erst vom aktuellen Stand aus rechnen (ruhige, kleine Bewegungen). Bleibt die Hand
// mehr als 1 cm vom Ziel weg (Arm hängt an einem Anschlag fest), von einigen anderen Startstellungen
// aus neu rechnen und die Lösung nehmen, die das Ziel trifft und sich am wenigsten vom jetzigen Arm
// unterscheidet.
function ikZiehen(arm, lokal, ziel, zielQ) {
  const motoren = ARME[arm].motoren;
  const merken = () => Object.fromEntries(motoren.map((m) => [m, cerebra[m]]));
  const setzen = (p) => motoren.forEach((m) => motorRoh(m, p[m]));
  const fehler = () => handLage(arm, lokal).p.distanceTo(ziel);
  const vorher = merken();
  ik(arm, lokal, ziel, zielQ);
  if (arm === "kopf" || fehler() < 0.01) return;   // Kopf: zwei Gelenke, keine Neustarts nötig
  let beste = { pose: merken(), wert: fehler() };
  // Startstellungen für Neustarts, für den rechten Arm in Cerebra-Grad; links gespiegelt umgerechnet
  const [sv, sh, ua, el, la] = ARME.rechts.motoren;
  let starts = [{ [ua]: 0, [el]: -30 }, { [ua]: -45, [el]: -45 }, { [ua]: 45, [el]: -45 },
                { [sh]: -45, [ua]: 0, [el]: -60 }, { [sv]: -45, [ua]: 0, [el]: -45, [la]: 0 }];
  if (arm === "links") starts = starts.map(rechtsZuLinks);
  for (const s of starts) {
    setzen({ ...vorher, ...s });
    ik(arm, lokal, ziel, zielQ, 40);
    const weg = motoren.reduce((sum, m) => sum + Math.abs(cerebra[m] - vorher[m]), 0);   // Grad
    const wert = fehler() + weg * 0.0002;            // 1 cm Fehler wiegt wie 50° Umweg
    if (wert < beste.wert) beste = { pose: merken(), wert };
  }
  setzen(beste.pose);
}

// Kollisionswarnung: Ellbogen, Unterarm und Hand dürfen nicht in Rumpf oder Kopf ragen.
// Rumpf und Kopf werden als Quader (+1 cm Rand) genähert, die Armteile durch Stichproben
// ihrer Oberflächenpunkte (jeder 40. Eckpunkt der STL-Netze).
let kollision = false, kollisionBereit = false;
const hindernisse = [];       // { name, teile, box }
const armPunkte = [];         // { teil, punkte (im Bauteil-Koordinatensystem) }

function kollisionVorbereiten() {
  welt.updateMatrixWorld(true);
  for (const n of ["urdf_body", "urdf_head"]) {            // nur eigene Teile, nicht die angehängten Arme
    hindernisse.push({ name: n, teile: koerper[n].children.filter((k) => k.userData.optik), box: new THREE.Box3() });
  }
  for (const arm of Object.values(ARME)) {
    for (const t of arm.teile) {
      const k = koerper[t], inv = k.matrixWorld.clone().invert(), punkte = [];
      k.traverse((m) => {
        if (!m.isMesh) return;
        if (m.parent?.parent !== k) return;                  // nur Teile dieses Bauteils, keine Finger
        const pos = m.geometry.attributes.position, M = inv.clone().multiply(m.matrixWorld);
        for (let i = 0; i < pos.count; i += 40) punkte.push(new THREE.Vector3().fromBufferAttribute(pos, i).applyMatrix4(M));
      });
      armPunkte.push({ teil: t, punkte });
    }
  }
  kollisionBereit = true;
}

function kollisionPruefen() {
  if (!kollisionBereit) return;
  welt.updateMatrixWorld(true);
  kollision = false;
  for (const h of hindernisse) {             // jedes Mal neu: der Kopf kann sich gedreht haben
    h.box.makeEmpty();
    h.teile.forEach((m) => h.box.expandByObject(m));
    h.box.expandByScalar(0.01);
  }
  const v = new THREE.Vector3();
  for (const { teil, punkte } of armPunkte) {
    const M = koerper[teil].matrixWorld;
    for (const p of punkte) {
      v.copy(p).applyMatrix4(M);
      if (hindernisse.some((h) => h.box.containsPoint(v))) { kollision = true; break; }
    }
    if (kollision) break;
  }
  $("warnung").hidden = !kollision;
  $("senden").disabled = kollision || sendetGerade;
}

// Maus: Hand anklicken und ziehen. Gezogen wird in einer Ebene quer zur Blickrichtung;
// Mausrad beim Ziehen schiebt den Punkt näher heran oder weiter weg.
const strahl = new THREE.Raycaster();
const maus = new THREE.Vector2();
const zielMarke = new THREE.Mesh(new THREE.SphereGeometry(0.012, 16, 12),
  new THREE.MeshBasicMaterial({ color: 0xff3448, transparent: true, opacity: 0.85 }));
zielMarke.visible = false;
szene.add(zielMarke);
let zieh = null;

function strahlSetzen(ev) {
  const r = renderer.domElement.getBoundingClientRect();
  maus.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  strahl.setFromCamera(maus, kamera);
}

function ziehenAktualisieren() {
  zielMarke.position.copy(zieh.ziel);
  const ausrichten = zieh.arm !== "kopf" && $("ausrichtung").checked;
  ikZiehen(zieh.arm, zieh.lokal, zieh.ziel, ausrichten ? zieh.startQ : null);
  anzeigen(ARME[zieh.arm].motoren);
}

renderer.domElement.addEventListener("pointerdown", (ev) => {
  strahlSetzen(ev);
  const treffer = strahl.intersectObjects(greifbar, false)[0];
  if (!treffer) return;
  const arm = treffer.object.userData.hand;
  welt.updateMatrixWorld(true);
  const h = koerper[ARME[arm].hand];
  const blick = kamera.getWorldDirection(new THREE.Vector3());
  zieh = { arm, lokal: h.worldToLocal(treffer.point.clone()), ziel: treffer.point.clone(),
           ebene: new THREE.Plane().setFromNormalAndCoplanarPoint(blick, treffer.point),
           startQ: h.getWorldQuaternion(new THREE.Quaternion()) };
  steuerung.enabled = false;
  renderer.domElement.setPointerCapture(ev.pointerId);
  zielMarke.visible = true;
  zielMarke.position.copy(zieh.ziel);
});

renderer.domElement.addEventListener("pointermove", (ev) => {
  strahlSetzen(ev);
  if (!zieh) {
    renderer.domElement.style.cursor = strahl.intersectObjects(greifbar, false).length ? "grab" : "";
    return;
  }
  const p = strahl.ray.intersectPlane(zieh.ebene, new THREE.Vector3());
  if (p) { zieh.ziel.copy(p); ziehenAktualisieren(); }
});

renderer.domElement.addEventListener("wheel", (ev) => {
  if (!zieh) return;
  ev.preventDefault();
  const blick = kamera.getWorldDirection(new THREE.Vector3());
  const d = (ev.deltaY > 0 ? 1 : -1) * 0.01;            // 1 cm pro Raste
  zieh.ziel.addScaledVector(blick, d);
  zieh.ebene.setFromNormalAndCoplanarPoint(blick, zieh.ziel);
  ziehenAktualisieren();
}, { passive: false });

renderer.domElement.addEventListener("pointerup", (ev) => {
  if (!zieh) return;
  const arm = zieh.arm;
  zieh = null;
  steuerung.enabled = true;
  zielMarke.visible = false;
  renderer.domElement.releasePointerCapture(ev.pointerId);
  if ($("autoSenden").checked && !kollision) senden(ARME[arm].motoren);
});

// ------------------------------------------------------------------ 3b. Hände in eigenen Fenstern
//
// Links und rechts vom Modell je ein kleines Fenster mit einer Hand, von der Handfläche aus gesehen,
// Finger nach oben. Eine eigene Kamera folgt der Hand und sieht nur sie (three.js-Layer 1 = rechts,
// 2 = links). Finger anklicken und ziehen: der angefasste Punkt folgt der Maus (Finger beugen bzw.
// strecken); beim Daumen bewegen sich beide Motoren (beugen und zur Handfläche drehen).

function handMotoren(seite) {
  return zuordnung.gruppen.find((g) => g.name === (seite === "rechts" ? "Rechte Hand" : "Linke Hand")).motoren;
}

const handfenster = [];

function handfensterBauen() {
  for (const seite of ["rechts", "links"]) {
    const box = $(seite === "rechts" ? "handRechts" : "handLinks");
    const r = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    r.setPixelRatio(window.devicePixelRatio);
    box.appendChild(r.domElement);
    const cam = new THREE.PerspectiveCamera(32, 1, 0.05, 2);
    cam.layers.set(seite === "rechts" ? 1 : 2);

    // Handfläche, Fingerrichtung und Blickrichtung einmal im Koordinatensystem der Handfläche bestimmen
    welt.updateMatrixWorld(true);
    const palm = koerper[ARME[seite].hand], inv = palm.matrixWorld.clone().invert();
    const meshes = greifbar.filter((m) => m.userData.hand === seite);
    const mitte = new THREE.Box3(), flaeche = new THREE.Box3();
    const punkt = (art, name) => {           // Mittelpunkt eines Fingerglieds im Handflächen-System
      const m = meshes.find((x) => x.userData.gelenk === `${name}_${seite === "rechts" ? "right" : "left"}_${art}`);
      return new THREE.Box3().setFromObject(m).applyMatrix4(inv).getCenter(new THREE.Vector3());
    };
    for (const m of meshes) {
      const b = new THREE.Box3().setFromObject(m).applyMatrix4(inv);
      mitte.union(b);
      if (m.userData.gelenk === null) flaeche.union(b);                             // Handfläche selbst
    }
    const zentrum = mitte.getCenter(new THREE.Vector3());
    const pz = flaeche.getCenter(new THREE.Vector3());
    const vier = ["index", "middle", "ring", "pinky"];
    const prox = vier.map((n) => punkt("proximal", n)), dist = vier.map((n) => punkt("distal", n));
    const mittel = (l) => l.reduce((a, v) => a.add(v), new THREE.Vector3()).divideScalar(l.length);
    const finger = mittel(prox).sub(pz).normalize();                                 // Richtung der Finger
    const quer = prox[3].clone().sub(prox[0]);                                       // Zeigefinger → kleiner Finger
    const normale = new THREE.Vector3().crossVectors(finger, quer).normalize();
    // Vorzeichen: die Finger sind bei 0 leicht gebeugt, die Spitzen liegen also auf der Handflächenseite
    if (mittel(dist).sub(mittel(prox)).dot(normale) < 0) normale.negate();
    finger.addScaledVector(normale, -finger.dot(normale)).normalize();
    const f = { seite, box, r, cam, palm, zentrum, finger, normale, zieh: null };
    handfenster.push(f);
    handfensterGroesse(f);
    r.domElement.addEventListener("pointerdown", (ev) => fingerGreifen(f, ev));
    r.domElement.addEventListener("pointermove", (ev) => fingerZiehen(f, ev));
    r.domElement.addEventListener("pointerup", (ev) => fingerLoslassen(f, ev));
  }
  window.addEventListener("resize", () => handfenster.forEach(handfensterGroesse));
}

function handfensterGroesse(f) {
  const b = f.box.clientWidth, h = f.box.clientHeight;
  f.r.setSize(b, h, false);
  f.cam.aspect = b / h;
  f.cam.updateProjectionMatrix();
}

function handfensterZeichnen() {
  for (const f of handfenster) {
    if (!f.box.offsetParent) continue;                                             // ausgeblendet (Handy)
    const M = f.palm.matrixWorld;
    const z = f.zentrum.clone().applyMatrix4(M);
    const n = f.normale.clone().transformDirection(M), up = f.finger.clone().transformDirection(M);
    f.cam.position.copy(z).addScaledVector(n, 0.42);
    f.cam.up.copy(up);
    f.cam.lookAt(z);
    f.r.render(szene, f.cam);
  }
}

function fingerMotor(mesh) {
  const g = mesh.userData.gelenk;
  if (!g) return null;
  return Object.keys(zuordnung.motoren).find((m) => zuordnung.motoren[m].gelenke.includes(g)) ?? null;
}

function fensterStrahl(f, ev) {
  const rect = f.r.domElement.getBoundingClientRect();
  const p = new THREE.Vector2(((ev.clientX - rect.left) / rect.width) * 2 - 1, -((ev.clientY - rect.top) / rect.height) * 2 + 1);
  const ray = new THREE.Raycaster(); ray.layers.set(f.seite === "rechts" ? 1 : 2);
  ray.setFromCamera(p, f.cam);
  return ray.intersectObjects(greifbar.filter((m) => m.userData.hand === f.seite), false)[0];
}

function fingerGreifen(f, ev) {
  const t = fensterStrahl(f, ev);
  const motor = t && fingerMotor(t.object);
  if (!motor || !handMotoren(f.seite).includes(motor)) return;
  const s = f.seite === "rechts" ? "right" : "left";
  // Daumen: beide Motoren (beugen + zur Handfläche drehen), sonst nur der eine Finger
  const motoren = motor.startsWith("thumb") ? [`thumb_${s}_stretch`, `thumb_${s}_opposition`] : [motor];
  f.zieh = { mesh: t.object, lokal: t.object.worldToLocal(t.point.clone()), motoren };
  f.r.domElement.setPointerCapture(ev.pointerId);
  f.box.classList.add("aktiv");
}

// Der angefasste Punkt folgt der Maus – wie beim Arm, nur im Bild des Handfensters gerechnet:
// Wie weit wandert der Punkt (in Pixeln), wenn ein Fingermotor 1° dreht? Daraus die Winkeländerung.
function fingerZiehen(f, ev) {
  if (!f.zieh) {
    f.r.domElement.style.cursor = (() => { const t = fensterStrahl(f, ev); return t && fingerMotor(t.object); })() ? "grab" : "";
    return;
  }
  const z = f.zieh, rect = f.r.domElement.getBoundingClientRect();
  const maus = [ev.clientX - rect.left, ev.clientY - rect.top];
  const bild = () => {                       // Bildposition des angefassten Punkts in Pixeln
    welt.updateMatrixWorld(true);
    const p = z.mesh.localToWorld(z.lokal.clone()).project(f.cam);
    return [(p.x + 1) / 2 * rect.width, (1 - p.y) / 2 * rect.height];
  };
  for (let runde = 0; runde < 3; runde++) {
    const p0 = bild(), e = [maus[0] - p0[0], maus[1] - p0[1]];
    const J = z.motoren.map((m) => {         // Pixel je Grad
      const alt = cerebra[m], h = alt + 2 > grenzen[m][1] ? -2 : 2;
      motorRoh(m, alt + h); const p1 = bild(); motorRoh(m, alt);
      return [(p1[0] - p0[0]) / h, (p1[1] - p0[1]) / h];
    });
    const daempfung = 0.5;                   // verhindert Sprünge, wenn ein Motor den Punkt kaum bewegt
    const A = J.map((a) => J.map((b) => a[0] * b[0] + a[1] * b[1]));
    A.forEach((zeile, i) => { zeile[i] += daempfung; });
    const d = loesen(A, J.map((a) => a[0] * e[0] + a[1] * e[1]));
    z.motoren.forEach((m, k) => motorRoh(m, begrenzen(m, cerebra[m] + Math.max(-15, Math.min(15, d[k])))));
  }
  anzeigen(z.motoren);
}

function fingerLoslassen(f, ev) {
  if (!f.zieh) return;
  const z = f.zieh;
  f.zieh = null;
  f.box.classList.remove("aktiv");
  f.r.domElement.releasePointerCapture(ev.pointerId);
  if ($("autoSenden").checked) senden(z.motoren);
}

// ------------------------------------------------------------------ 3c. Augen auf pibs Bildschirm
//
// Wie die Seite augen/ auf dem echten pib: weißer Bildschirm, zwei Augen mit roter Iris und denselben
// Lidern und Stimmungen (gemeinsamer Code in augen/lider.js). Hier folgen sie dem Mauszeiger – in natürlichen Grenzen (seitlich ±25°, oben 17°, unten 20°, weich begrenzt).
// Alles liegt in den Koordinaten der Kopf-STL (x quer, z oben, −y nach vorn).

let gesichtGruppe = null;
const gesicht = { flaeche: null, augen: [], maus: new THREE.Vector2(), mausZeit: -1e9,
                  blick: new THREE.Vector2(), blinzeln: blinzler(), stimmung: "neutral", zeit: performance.now() };
const AUGE_R = 0.024;

renderer.domElement.addEventListener("pointermove", (ev) => {
  const r = renderer.domElement.getBoundingClientRect();
  gesicht.maus.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  gesicht.mausZeit = performance.now();
});

function rundesRechteck(x0, y0, x1, y1, r) {
  const f = new THREE.Shape();
  f.moveTo(x0 + r, y0); f.lineTo(x1 - r, y0); f.quadraticCurveTo(x1, y0, x1, y0 + r);
  f.lineTo(x1, y1 - r); f.quadraticCurveTo(x1, y1, x1 - r, y1); f.lineTo(x0 + r, y1);
  f.quadraticCurveTo(x0, y1, x0, y1 - r); f.lineTo(x0, y0 + r); f.quadraticCurveTo(x0, y0, x0 + r, y0);
  return f;
}

function rotIris() {
  const c = document.createElement("canvas"); c.width = c.height = 128;
  const g = c.getContext("2d"), v = g.createRadialGradient(64, 64, 10, 64, 64, 64);
  v.addColorStop(0, "#e2566a"); v.addColorStop(0.45, "#c8102e"); v.addColorStop(0.74, "#5a0715");
  v.addColorStop(0.84, "rgba(20,22,26,0.85)"); v.addColorStop(1, "rgba(255,255,255,0)");   // läuft weich ins Weiß aus
  g.fillStyle = v; g.fillRect(0, 0, 128, 128);
  for (let i = 0; i < 160; i++) {
    const w = Math.random() * Math.PI * 2;
    g.strokeStyle = `rgba(${Math.random() < 0.5 ? "255,255,255" : "0,0,0"},${0.08 + Math.random() * 0.1})`;
    g.beginPath(); g.moveTo(64 + Math.cos(w) * 18, 64 + Math.sin(w) * 18); g.lineTo(64 + Math.cos(w) * 54, 64 + Math.sin(w) * 54); g.stroke();
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function gesichtBauen() {
  if (!gesichtGruppe) return;
  const flaeche = new THREE.Group();                     // Ebene des Bildschirms: lokal x quer, y oben, +z nach vorn
  flaeche.rotation.x = Math.PI / 2;
  flaeche.position.y = -0.0937;
  gesichtGruppe.add(flaeche);
  const flach = (geo, farbe, z, extra = {}) => {
    const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: farbe, ...extra }));
    m.position.z = z;
    return m;
  };
  flaeche.add(flach(new THREE.ShapeGeometry(rundesRechteck(-0.0765, 0.108, 0.0765, 0.2265, 0.014)), 0xffffff, 0));
  const irisTex = rotIris();
  for (const x of [-0.034, 0.034]) {
    const auge = new THREE.Group();
    auge.position.set(x, 0.181, 0);
    auge.add(flach(new THREE.CircleGeometry(AUGE_R, 48), 0xf4f5f7, 0.0005));           // Augapfel
    const iris = new THREE.Group();
    iris.add(flach(new THREE.CircleGeometry(AUGE_R * 0.59, 40), 0xffffff, 0.0007, { map: irisTex, transparent: true }));
    iris.add(flach(new THREE.CircleGeometry(AUGE_R * 0.22, 32), 0x050607, 0.0009));    // Pupille
    auge.add(iris);
    const glanz = flach(new THREE.CircleGeometry(AUGE_R * 0.11, 20), 0xffffff, 0.0011);
    glanz.position.set(-AUGE_R * 0.22, AUGE_R * 0.26, 0.0011);
    auge.add(glanz);
    // Lider: Shader-Fläche vor dem Auge (Maße in Augapfel-Radien → mit AUGE_R skalieren). Mit Tiefentest,
    // damit ein Arm vor dem Gesicht die Lider verdeckt.
    const lider = new THREE.Mesh(new THREE.PlaneGeometry(LID_BREITE, LID_HOEHE),
      lidMaterial({ depthTest: true, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }));
    lider.scale.setScalar(AUGE_R);
    lider.position.z = 0.0015;
    lider.renderOrder = 10;
    auge.add(lider);
    flaeche.add(auge);
    gesicht.augen.push({ auge, iris, lider, lid: neuesLid() });
  }
  gesicht.flaeche = flaeche;
  const auswahl = $("augenStimmung");
  if (auswahl) {
    for (const name of Object.keys(STIMMUNGEN)) auswahl.add(new Option(name === "muede" ? "müde" : name, name));
    auswahl.value = gesicht.stimmung;
    auswahl.onchange = () => { gesicht.stimmung = auswahl.value; };
  }
  $("augenZeigen").onchange = () => { flaeche.visible = $("augenZeigen").checked; };
  flaeche.visible = $("augenZeigen").checked;
}

function gesichtAktualisieren() {
  if (!gesicht.flaeche?.visible) return;
  const jetzt = performance.now();
  welt.updateMatrixWorld(true);
  const kopf = gesicht.flaeche.getWorldPosition(new THREE.Vector3());
  // Ziel: Punkt auf dem Strahl unter dem Mauszeiger, auf halbem Weg zwischen Betrachter und pib.
  // Ohne Maus (5 s): pib schaut den Betrachter an.
  const ziel = kamera.position.clone();
  if (jetzt - gesicht.mausZeit < 5000) {
    const strahl = new THREE.Raycaster();
    strahl.setFromCamera(gesicht.maus, kamera);
    strahl.ray.at(kamera.position.distanceTo(kopf) * 0.5, ziel);
  }
  const inv = gesicht.flaeche.matrixWorld.clone().invert();
  const d = ziel.applyMatrix4(inv);                      // Ziel in Bildschirm-Koordinaten (+z = nach vorn)
  const weich = (w, max) => max * Math.tanh(w / max);
  const seite = weich(Math.atan2(d.x, Math.max(1e-3, d.z)), 0.44);
  const hoch = Math.atan2(d.y, Math.max(1e-3, d.z));
  const soll = new THREE.Vector2(seite, hoch > 0 ? weich(hoch, 0.3) : weich(hoch, 0.35));
  gesicht.blick.lerp(soll, 0.2);
  const dt = Math.min(0.05, (jetzt - gesicht.zeit) / 1000);
  gesicht.zeit = jetzt;
  const offen = gesicht.blinzeln.offen(jetzt);           // 1 = offen, 0 = zu
  gesicht.augen.forEach(({ iris, lider, lid }, i) => {
    iris.position.set(Math.sin(gesicht.blick.x) * AUGE_R * 0.6, Math.sin(gesicht.blick.y) * AUGE_R * 0.6, 0);
    iris.scale.set(Math.cos(gesicht.blick.x), Math.cos(gesicht.blick.y), 1);   // schräg gesehen: schmaler
    liderNachfuehren(lider.material, lid, gesicht.stimmung, i, gesicht.blick.y, offen, dt);
  });
}

// ------------------------------------------------------------------ 4. rosbridge
let ros = null, dienst = null, thema = null, zustandsThema = null, sendetGerade = false;
const letzterStand = {};   // zuletzt aus /joint_states übernommene Winkel (Cerebra-Grad) je Motor

function protokoll(richtung, text) {
  const p = $("protokoll");
  const zeile = document.createElement("div");
  zeile.className = richtung;
  zeile.textContent = `${new Date().toLocaleTimeString()} ${richtung === "aus" ? "→" : "←"} ${text}`;
  p.prepend(zeile);
  while (p.childElementCount > 120) p.lastChild.remove();
}

function status(text, verbunden, fehler = false) {
  $("status").className = verbunden ? "verbunden" : "";
  $("statustext").textContent = text;
  $("statustext").classList.toggle("fehler", fehler);
  $("verbinden").disabled = verbunden;
  $("trennen").disabled = !verbunden;
}

// Zwilling bekommt Zwilling-Winkel in Radiant, der echte pib Cerebra-Winkel (Einheit je nach Backend)
function rosWert(motor, grad) {
  if ($("ziel").value === "zwilling") return zwillingGrad(motor, grad) * GRAD;
  return $("einheit").value === "rad" ? grad * GRAD : Math.round(grad * 100);
}

function rosNachCerebra(motor, wert) {
  if ($("ziel").value === "zwilling") return cerebraAusZwilling(motor, wert / GRAD);
  return $("einheit").value === "rad" ? wert / GRAD : wert / 100;
}

// Ein Motor pro Nachricht: passt zu alten (ein Punkt je Motor) und neuen pib-backends
function einzeln(motor, grad, leise) {
  const n = { joint_names: [motor], points: [{ positions: [rosWert(motor, grad)], velocities: [],
              accelerations: [], effort: [], time_from_start: { sec: 0, nanosec: 1000000 } }] };
  const text = `${motor} = ${n.points[0].positions[0].toFixed(3)}`;
  if ($("ziel").value === "zwilling") {
    thema.publish(new ROSLIB.Message(n));
    if (!leise) protokoll("aus", `/joint_trajectory ${text}`);
  } else {
    dienst.callService(new ROSLIB.ServiceRequest({ joint_trajectory: n }),
      (a) => { if (a.successful === false) protokoll("ein", `/apply_joint_trajectory ${motor}: abgelehnt`); },
      (f) => protokoll("ein", `/apply_joint_trajectory ${motor}: Fehler ${f}`));
    if (!leise) protokoll("aus", `/apply_joint_trajectory ${text}`);
  }
}

// Weich hinfahren: in Zwischenschritten, damit alle Gelenke gleichzeitig ankommen und der
// Arm den Weg nimmt, den man im Viewer sieht (sonst wäre ein schnelles Gelenk früher fertig).
async function senden(motoren) {
  if (!ros) { protokoll("aus", "nicht verbunden – nichts gesendet"); return; }
  if (kollision) { protokoll("aus", "Kollision im Modell – nichts gesendet"); return; }
  if (sendetGerade) return;
  sendetGerade = true;
  $("senden").disabled = true;
  const ziel = Object.fromEntries(motoren.map((m) => [m, cerebra[m]]));
  const start = Object.fromEntries(motoren.map((m) => [m, gesendet[m] ?? ziel[m]]));
  const weit = Math.max(...motoren.map((m) => Math.abs(ziel[m] - start[m])));
  const schritte = Math.max(1, Math.min(30, Math.ceil(weit / 3)));     // etwa 3° pro Schritt
  const dauer = Math.max(0.3, weit / +$("tempo").value);              // Sekunden
  // Weg im Modell prüfen: auch die Zwischenstellungen dürfen nicht in Rumpf oder Kopf ragen
  for (let s = 1; s < schritte && !kollision; s++) {
    for (const m of motoren) motorRoh(m, start[m] + (ziel[m] - start[m]) * s / schritte);
    kollisionPruefen();
  }
  const wegFrei = !kollision;
  for (const m of motoren) motorRoh(m, ziel[m]);
  kollisionPruefen();
  if (!wegFrei) {
    protokoll("aus", "Weg dorthin führt durch Rumpf/Kopf – nichts gesendet (Zwischenpose wählen)");
    sendetGerade = false; $("senden").disabled = kollision;
    return;
  }
  const bewegt = motoren.filter((m) => start[m] !== ziel[m]).length;
  protokoll("aus", `fahre ${bewegt} Motoren in ${schritte} Schritten, ${dauer.toFixed(1)} s`);
  for (let s = 1; s <= schritte; s++) {
    for (const m of motoren) {
      if (start[m] === ziel[m]) continue;
      einzeln(m, start[m] + (ziel[m] - start[m]) * s / schritte, s < schritte);
    }
    await new Promise((r) => setTimeout(r, (dauer / schritte) * 1000));
  }
  Object.assign(gesendet, ziel);
  sendetGerade = false;
  $("senden").disabled = kollision;
}

function empfangen(msg) {
  if (!$("mitlesen").checked || sendetGerade) return;
  const jt = msg.joint_trajectory ?? msg;               // manche Backends verpacken die Nachricht
  const namen = jt.joint_names ?? [];
  const punkte = jt.points ?? [];
  namen.forEach((motor, i) => {
    if (!zuordnung.motoren[motor]) return;
    // alt: ein Punkt je Motor (positions[0]); neu: ein Punkt mit allen Positionen
    const wert = punkte.length === namen.length ? punkte[i].positions[0] : punkte[0]?.positions[i];
    if (wert === undefined) return;
    const grad = rosNachCerebra(motor, wert);
    gesendet[motor] = grad;
    motorSetzen(motor, grad);
    protokoll("ein", `/joint_trajectory ${motor} = ${Number(wert).toFixed(3)}`);
  });
}

// /joint_states (pib-backend ab v0.7): das Backend meldet laufend die Stellung ALLER Gelenke, in Radiant –
// egal ob Cerebra, unsere Kalibrierung oder ein Programm sie befohlen hat. So macht es auch isentos
// 3D-Ansicht in Cerebra. Achtung: Es sind die befohlenen Stellungen (die Tinkerforge-Servos melden ihre
// echte Lage nicht zurück) – Durchhang sieht man hier also nicht.
// Übernommen wird nur, was sich seit der letzten Meldung geändert hat: So bleiben eigene, noch nicht
// gesendete Reglerstellungen stehen, bis sich pib wirklich bewegt.
function zustandEmpfangen(msg) {
  if (!$("mitlesen").checked || sendetGerade || zieh) return;
  const namen = msg.name ?? [], werte = msg.position ?? [];
  namen.forEach((motor, i) => {
    if (!zuordnung.motoren[motor] || werte[i] === undefined || !Number.isFinite(werte[i])) return;
    const grad = werte[i] / GRAD;                       // /joint_states ist immer Radiant
    if (letzterStand[motor] !== undefined && Math.abs(letzterStand[motor] - grad) < 0.2) return;
    const erstes = letzterStand[motor] === undefined;
    letzterStand[motor] = grad;
    gesendet[motor] = grad;
    motorSetzen(motor, grad);
    if (!erstes) protokoll("ein", `/joint_states ${motor} = ${grad.toFixed(1)}°`);
  });
}

function verbinden() {
  const url = $("url").value.trim();
  if (HTTPS && !/^wss:|^ws:\/\/(localhost|127\.0\.0\.1)[:/]/.test(url)) {
    status("über https blockiert der Browser ws:// – Viewer vom pib öffnen: http://pib.local:8000/viewer/", false, true);
    return;
  }
  speicher.schreiben("url." + $("ziel").value, url);
  status("verbinde …", false);
  ros = new ROSLIB.Ros({ url });
  ros.on("connection", () => {
    status(`verbunden mit ${url}`, true);
    thema = new ROSLIB.Topic({ ros, name: "/joint_trajectory", messageType: "trajectory_msgs/JointTrajectory" });
    thema.subscribe(empfangen);
    zustandsThema = new ROSLIB.Topic({ ros, name: "/joint_states", messageType: "sensor_msgs/JointState",
                                       throttle_rate: 100 });   // höchstens 10 Meldungen je Sekunde
    zustandsThema.subscribe(zustandEmpfangen);
    dienst = new ROSLIB.Service({ ros, name: "/apply_joint_trajectory", serviceType: "datatypes/ApplyJointTrajectory" });
    protokoll("ein", `verbunden (${$("ziel").selectedOptions[0].text})`);
  });
  ros.on("error", () => status(`keine Verbindung zu ${url} – läuft rosbridge?`, false, true));
  ros.on("close", () => { if (ros) status("Verbindung getrennt", false); ros = null; });
}

function trennen() {
  if (thema) thema.unsubscribe();
  if (zustandsThema) zustandsThema.unsubscribe();
  const r = ros; ros = null; r?.close();
  status("nicht verbunden", false);
}

// ------------------------------------------------------------------ Start
// Seite kommt vom pib selbst? (über http, nicht localhost – GitHub Pages läuft über https)
const AUF_PIB = location.protocol === "http:" && !["localhost", "127.0.0.1", ""].includes(location.hostname);
// Über https (GitHub Pages) blockiert der Browser unverschlüsselte ws://-Verbindungen –
// erlaubt ist nur ws://localhost (Zwilling auf demselben Rechner).
const HTTPS = location.protocol === "https:";

function zielGewechselt() {
  const echt = $("ziel").value === "echt";
  $("einheitZeile").style.display = echt ? "" : "none";
  const std = echt ? `ws://${AUF_PIB ? location.hostname : "pib.local"}:9090` : "ws://localhost:9090";
  $("url").value = speicher.lesen("url." + $("ziel").value, std);
  speicher.schreiben("ziel", $("ziel").value);
}

$("ziel").value = speicher.lesen("ziel", AUF_PIB ? "echt" : "zwilling");
// Neuer Speicher-Name: Browser, die noch "centi" (altes Backend) gemerkt haben, starten jetzt mit Radiant.
$("einheit").value = speicher.lesen("einheit_v07", "rad");
$("einheit").onchange = () => speicher.schreiben("einheit_v07", $("einheit").value);
$("ziel").onchange = zielGewechselt;
zielGewechselt();
$("verbinden").onclick = verbinden;
$("trennen").onclick = trennen;
$("autoSenden").onchange = () => {
  if ($("autoSenden").checked && $("ziel").value === "echt" &&
      !confirm("Jede Änderung bewegt jetzt den echten pib. Arbeitsbereich frei?")) $("autoSenden").checked = false;
};
$("tempo").oninput = () => { $("tempoWert").textContent = `${$("tempo").value} °/s`; };
$("tempo").oninput();

const [modell, zuo] = await Promise.all([
  fetch("modell/pib4.json").then((r) => r.json()),
  fetch("modell/zuordnung.json").then((r) => r.json()),
]);
zuordnung = zuo;
aufbauen(modell.baum, welt, modell.stl_ordner, null);
grenzenBerechnen();
reglerBauen();
$("null").onclick = () => poseSetzen({});
$("grund").onclick = () => poseSetzen(zuordnung.grundpose);
$("senden").onclick = () => senden([...ARME.rechts.motoren, ...ARME.links.motoren, ...ARME.kopf.motoren,
                                     ...handMotoren("rechts"), ...handMotoren("links")]);
poseSetzen(zuordnung.grundpose);
Object.assign(gesendet, cerebra);            // Annahme: pib steht anfangs in der Grundpose
groesseAnpassen();
await Promise.all(Object.values(stlCache));  // Hindernisse erst nach dem Laden der Teile messen
await new Promise((r) => setTimeout(r, 0));  // Geometrien sind jetzt eingesetzt
kollisionVorbereiten();
kollisionPruefen();
handfensterBauen();
gesichtBauen();
// Würfel hinhalten – pib nimmt ihn mit dem gelernten Netz (eigene Datei, siehe uebergabe.js)
const uebergabe = await uebergabeEinrichten({ szene, welt, kamera, renderer, steuerung, koerper, gelenkDrehung,
                                              zuordnung, motorRoh, anzeigen, gelenkSetzen });

// Für Tests und eigene Experimente in der Browser-Konsole
window.pib = { gesicht, uebergabe, steuerung, kamera, greifbar, handfenster, ikZiehen, motorSetzen, poseSetzen, cerebra, gesendet, ik, handLage, koerper, kollisionPruefen,
               get kollision() { return kollision; } };
