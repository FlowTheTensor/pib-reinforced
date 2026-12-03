// viewer.js – pib 4 im Browser: 3D-Modell, Hand mit der Maus ziehen (inverse Kinematik),
// Regler in Cerebra-Grad, ROS 2 über rosbridge.
//
// Aufbau
//   1. Szene und Modell (modell/pib4.json)
//   2. Motoren und Regler (modell/zuordnung.json), Umrechnung Cerebra -> Zwilling:
//        winkel_zwilling = vorzeichen * winkel_cerebra + versatz   (Grad, siehe pib_gelenke.py)
//   3. Hand ziehen: inverse Kinematik (gedämpfte kleinste Quadrate) + Kollisionswarnung
//   4. rosbridge: Pose weich an den Roboter schicken, Befehle mitlesen

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { STLLoader } from "three/addons/loaders/STLLoader.js";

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

szene.add(new THREE.HemisphereLight(0xffffff, 0x8a8a8a, 1.6));
const sonne = new THREE.DirectionalLight(0xffffff, 1.8);
sonne.position.set(1.5, 3, 2);
szene.add(sonne);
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
const FARBE = { weiss: new THREE.Color("#ecedef"), grau: new THREE.Color("#9a9ea4"), rot: new THREE.Color("#d8283c") };
const FARBEN = {
  "urdf_shoulder_horizontal.stl": () => "grau",                  // Schulter-Bügel
  "urdf_elbow-lower.stl": () => "grau",                          // Ellbogen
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

function aufbauen(knoten, eltern, stlOrdner, hand) {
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
    knoten.kinder.forEach((k) => aufbauen(k, g, stlOrdner, hand));
  } else if (knoten.art === "teil") {
    // Farbe kommt aus den Eckpunkten (siehe FARBEN); der Zwilling färbt fast alles gleich hellgrau,
    // nur abweichende Teile (Kamera schwarz) behalten ihre Modellfarbe.
    const standard = knoten.farbe.every((v) => Math.abs(v - 0.9) < 0.01);
    const material = new THREE.MeshStandardMaterial({ color: standard ? 0xffffff : new THREE.Color(...knoten.farbe),
                                                      roughness: 0.75, vertexColors: true });
    if (knoten.stl === "urdf_body.stl") unterhalbGrau(material, -0.405);   // Band unten am Rumpf und Sockel
    const mesh = new THREE.Mesh(new THREE.BufferGeometry(), material);
    eltern.add(mesh);
    if (hand) { mesh.userData.hand = hand; greifbar.push(mesh); }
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
    aufbauen(knoten.ende, zurueck, stlOrdner, hand);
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
renderer.setAnimationLoop(() => renderer.render(szene, kamera));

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
const ELLBOGEN_IK_MAX = 30;
function ikGrenzen(m) {
  const [lo, hi] = grenzen[m];
  return m.startsWith("elbow_") ? [lo, Math.min(hi, ELLBOGEN_IK_MAX)] : [lo, hi];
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
  const [sv, sh, ua, el, la] = motoren;
  const starts = [{ [ua]: 0, [el]: -30 }, { [ua]: -45, [el]: -45 }, { [ua]: 45, [el]: -45 },
                  { [sh]: -45, [ua]: 0, [el]: -60 }, { [sv]: -45, [ua]: 0, [el]: -45, [la]: 0 }];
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

// ------------------------------------------------------------------ 4. rosbridge
let ros = null, dienst = null, thema = null, sendetGerade = false;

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
$("einheit").value = speicher.lesen("einheit", "centi");
$("einheit").onchange = () => speicher.schreiben("einheit", $("einheit").value);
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
$("senden").onclick = () => senden([...ARME.rechts.motoren, ...ARME.links.motoren, ...ARME.kopf.motoren]);
poseSetzen(zuordnung.grundpose);
Object.assign(gesendet, cerebra);            // Annahme: pib steht anfangs in der Grundpose
groesseAnpassen();
await Promise.all(Object.values(stlCache));  // Hindernisse erst nach dem Laden der Teile messen
await new Promise((r) => setTimeout(r, 0));  // Geometrien sind jetzt eingesetzt
kollisionVorbereiten();
kollisionPruefen();

// Für Tests und eigene Experimente in der Browser-Konsole
window.pib = { kamera, greifbar, ikZiehen, motorSetzen, poseSetzen, cerebra, gesendet, ik, handLage, koerper, kollisionPruefen,
               get kollision() { return kollision; } };
